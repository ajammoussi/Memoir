from __future__ import annotations

import uuid

from app.domain.models import DocumentRecord
from app.kg.edges import _entity_edges, _prune_and_build, _topic_edges


def _doc(name: str, topics: list[str]) -> DocumentRecord:
    doc_id = uuid.uuid4()
    return DocumentRecord(
        id=doc_id,
        source_id=uuid.uuid4(),
        canonical_uri=f"file:///{name}",
        provider_file_id=None,
        rel_path=name,
        title=name.rsplit(".", 1)[0],
        mime_type="text/markdown",
        modality="text",
        size_bytes=10,
        file_mtime=None,
        content_hash=doc_id.hex,
        raw_hash=None,
        version=1,
        language="en",
        summary="",
        topics=tuple(topics),
        status="ready",
        parser_version="v2",
        embedding_model="bge",
        embedding_version=1,
        chunk_count=1,
        error=None,
        indexed_at=None,
        deleted_at=None,
        created_at=None,  # type: ignore[arg-type]
        updated_at=None,  # type: ignore[arg-type]
    )


def test_topic_overlap_creates_idf_weighted_edges():
    left = _doc("a.md", ["pricing", "churn"])
    right = _doc("b.md", ["pricing", "enterprise"])
    unrelated = _doc("c.md", ["weather"])
    scores: dict = {}
    _topic_edges([left, right, unrelated], scores=scores)
    edges = _prune_and_build([left, right, unrelated], scores)
    assert len(edges) == 1
    edge = edges[0]
    assert {edge.src_doc_id, edge.dst_doc_id} == {left.id, right.id}
    assert edge.kind == "topic_overlap"
    assert edge.evidence["shared_topics"] == ["pricing"]
    assert 0 < edge.score <= 1


def test_entity_overlap_uses_shared_entities():
    left = _doc("a.md", [])
    right = _doc("b.md", [])
    shared = uuid.uuid4()
    entity_map = {
        left.id: [{"entity_id": shared, "name": "Acme", "type": "organization"}],
        right.id: [{"entity_id": shared, "name": "Acme", "type": "organization"}],
    }
    scores: dict = {}
    _entity_edges([left, right], entity_map, scores=scores)
    edges = _prune_and_build([left, right], scores)
    assert len(edges) == 1
    assert edges[0].kind == "entity_overlap"
    assert edges[0].evidence["shared_entities"][0]["name"] == "Acme"


def test_edges_are_canonical_and_capped():
    docs = [_doc(f"doc{i}.md", ["pricing"]) for i in range(12)]
    scores: dict = {}
    _topic_edges(docs, scores=scores)
    edges = _prune_and_build(docs, scores)
    assert edges
    assert all(edge.src_doc_id < edge.dst_doc_id for edge in edges)
    per_source_doc: dict[str, int] = {}
    for edge in edges:
        source_doc = edge.evidence["doc"]
        per_source_doc[source_doc] = per_source_doc.get(source_doc, 0) + 1
    assert max(per_source_doc.values()) <= 8


def test_no_self_edges():
    doc = _doc("solo.md", ["pricing"])
    scores: dict = {}
    _topic_edges([doc], scores=scores)
    assert _prune_and_build([doc], scores) == []
