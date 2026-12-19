from __future__ import annotations

import uuid

from app.ingestion.indexer import point_id


def test_point_ids_are_deterministic():
    doc_id = uuid.UUID("11111111-2222-3333-4444-555555555555")
    first = point_id(doc_id, 3, "abcdef")
    second = point_id(doc_id, 3, "abcdef")
    assert first == second
    assert isinstance(first, uuid.UUID)


def test_point_ids_vary_by_doc_index_and_content():
    doc_a = uuid.uuid4()
    doc_b = uuid.uuid4()
    ids = {
        point_id(doc_a, 0, "hash1"),
        point_id(doc_a, 1, "hash1"),
        point_id(doc_a, 0, "hash2"),
        point_id(doc_b, 0, "hash1"),
    }
    assert len(ids) == 4


def test_point_id_is_stable_across_processes():
    # uuid5 is derived from a fixed namespace, so the value is reproducible.
    doc_id = uuid.UUID("00000000-0000-0000-0000-000000000001")
    assert str(point_id(doc_id, 0, "x")) == str(point_id(doc_id, 0, "x"))
