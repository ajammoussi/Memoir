from __future__ import annotations

import httpx
import pytest
import respx

from app.db.base import SessionFactory
from app.db.repositories import Repos
from app.domain.models import SourceRecord
from app.ingestion.extractors.registry import mime_for, modality_for
from app.settings import get_settings
from app.sources.cloud.base import CloudItem, ScanResult
from app.sources.cloud.onedrive import OneDriveProvider
from app.sources.cloud.poller import poll_source, signature
from tests.fakes import FakeCloudProvider

pytestmark = pytest.mark.integration


def _source_record(kind: str = "onedrive", uri: str = "https://1drv.ms/f/s!abc") -> SourceRecord:
    import uuid

    return SourceRecord(
        id=uuid.uuid4(),
        kind=kind,
        uri=uri,
        display_name="cloud",
        recursive=True,
        include_globs=(),
        exclude_globs=(),
        enabled=True,
        cursor={},
        last_scan_at=None,
        last_error=None,
    )


@respx.mock
async def test_onedrive_rate_limit_is_not_deletion_evidence():
    respx.get(url__startswith="https://graph.microsoft.com/v1.0/shares/").mock(
        return_value=httpx.Response(429, json={"error": "throttled"})
    )
    provider = OneDriveProvider(get_settings())
    result = await provider.scan(_source_record())
    assert result.complete is False
    assert result.items == ()
    assert result.error


@respx.mock
async def test_onedrive_scan_returns_items_from_folder():
    def handler(request: httpx.Request) -> httpx.Response:
        if "children" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "value": [
                        {
                            "id": "file-1",
                            "name": "pricing.md",
                            "size": 120,
                            "lastModifiedDateTime": "2026-01-01T10:00:00Z",
                            "webUrl": "https://onedrive.example/pricing.md",
                            "file": {
                                "mimeType": "text/markdown",
                                "hashes": {"quickXorHash": "abc"},
                            },
                            "@microsoft.graph.downloadUrl": "https://download.example/pricing.md",
                        }
                    ]
                },
            )
        return httpx.Response(
            200,
            json={"id": "root", "name": "root", "folder": {"childCount": 1}},
        )

    respx.get(url__startswith="https://graph.microsoft.com/v1.0/shares/").mock(side_effect=handler)
    provider = OneDriveProvider(get_settings())
    result = await provider.scan(_source_record())
    assert result.complete is True
    assert len(result.items) == 1
    item = result.items[0]
    assert item.provider_file_id == "file-1"
    assert item.rel_path == "pricing.md"
    assert item.checksum == "abc"
    assert item.download_url


async def _make_cloud_source(settings) -> SourceRecord:
    async with SessionFactory() as session:
        async with session.begin():
            return await Repos.from_session(session).sources.create(
                kind="onedrive", uri="https://1drv.ms/f/s!fake", display_name="fake cloud"
            )


async def _make_doc(source: SourceRecord, settings):
    async with SessionFactory() as session:
        async with session.begin():
            doc = await Repos.from_session(session).documents.ensure_document(
                source_id=source.id,
                canonical_uri="https://onedrive.example/pricing.md",
                provider_file_id="file-1",
                rel_path="pricing.md",
                title="pricing",
                mime_type=mime_for(__import__("pathlib").Path("pricing.md")),
                modality=modality_for(__import__("pathlib").Path("pricing.md")),
                size_bytes=100,
                file_mtime=None,
                raw_hash=None,
                parser_version=settings.parser_version,
                embedding_model=settings.embedding_model,
                embedding_version=settings.embedding_version,
            )
    return doc.id


async def test_incomplete_scan_never_deletes_documents(workspace, monkeypatch):
    _, sources, settings = workspace
    source = await _make_cloud_source(settings)
    sources.append(source.id)
    doc_id = await _make_doc(source, settings)
    fake = FakeCloudProvider([ScanResult(complete=False, error="429")])
    import app.sources.cloud.poller as poller_module

    monkeypatch.setattr(poller_module, "provider_for", lambda source, settings: fake)
    result = await poll_source(source.id, settings=settings)
    assert result["complete"] is False
    async with SessionFactory() as session:
        jobs = await Repos.from_session(session).jobs.list(limit=50)
    assert not any(
        job.kind == "delete_doc" and job.payload.get("doc_id") == str(doc_id) for job in jobs
    )


async def test_complete_empty_scan_deletes_missing_documents(workspace, monkeypatch):
    _, sources, settings = workspace
    source = await _make_cloud_source(settings)
    sources.append(source.id)
    doc_id = await _make_doc(source, settings)
    fake = FakeCloudProvider([ScanResult(items=(), complete=True)])
    import app.sources.cloud.poller as poller_module

    monkeypatch.setattr(poller_module, "provider_for", lambda source, settings: fake)
    result = await poll_source(source.id, settings=settings)
    assert result["complete"] is True
    assert result["deleted"] == 1
    async with SessionFactory() as session:
        jobs = await Repos.from_session(session).jobs.list(limit=50)
    assert any(
        job.kind == "delete_doc" and job.payload.get("doc_id") == str(doc_id) for job in jobs
    )


async def test_unchanged_items_are_not_redownloaded(workspace, monkeypatch):
    _, sources, settings = workspace
    source = await _make_cloud_source(settings)
    sources.append(source.id)
    await _make_doc(source, settings)
    item = CloudItem(
        provider_file_id="file-1",
        name="pricing.md",
        rel_path="pricing.md",
        mime_type="text/markdown",
        size=100,
        modified="2026-01-01T10:00:00Z",
        download_url="https://download.example/pricing.md",
        web_url="https://onedrive.example/pricing.md",
        checksum="abc",
    )
    async with SessionFactory() as session:
        async with session.begin():
            await Repos.from_session(session).sources.update(
                source.id, cursor={"items": {"file-1": signature(item)}}
            )
    fake = FakeCloudProvider([ScanResult(items=(item,), complete=True)])
    import app.sources.cloud.poller as poller_module

    monkeypatch.setattr(poller_module, "provider_for", lambda source, settings: fake)
    result = await poll_source(source.id, settings=settings)
    assert result["unchanged"] == 1
    assert fake.download_calls == []
