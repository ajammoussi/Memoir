from __future__ import annotations

import pytest

from app.ingestion.chunker import chunk_document
from app.ingestion.extractors.base import (
    Block,
    ParsedDocument,
    build_parsed,
    markdown_blocks,
)


def _doc(text: str) -> ParsedDocument:
    blocks = markdown_blocks(text)
    return build_parsed(text=text, blocks=blocks, metadata={})


def test_overlap_must_be_smaller_than_max_tokens():
    doc = _doc("# Title\n\nSome text.")
    with pytest.raises(ValueError):
        chunk_document(doc, max_tokens=100, overlap_tokens=100)
    with pytest.raises(ValueError):
        chunk_document(doc, max_tokens=100, overlap_tokens=-1)


def test_chunks_are_bounded_and_nonempty():
    paragraphs = "\n\n".join(
        f"## Section {i}\n\n" + ("Sentence about pricing and churn. " * 40) for i in range(6)
    )
    doc = _doc(f"# Report\n\n{paragraphs}")
    chunks = chunk_document(doc, title="Report", max_tokens=200, overlap_tokens=40)
    assert chunks
    for chunk in chunks:
        assert chunk.text.strip()
        assert chunk.token_count > 0
        assert chunk.token_count <= 200 * 1.35
        assert chunk.char_start <= chunk.char_end
        assert chunk.embed_text.startswith('Document: "Report" (text).')
        assert chunk.embed_text.endswith(chunk.text)


def test_page_and_section_provenance_are_preserved():
    blocks = [
        Block(kind="heading", text="Results", char_start=0, char_end=7, page=4, section_path=("Results",)),
        Block(
            kind="paragraph",
            text="Revenue grew 18% in the quarter.",
            char_start=9,
            char_end=39,
            page=4,
            section_path=("Results",),
        ),
    ]
    doc = ParsedDocument(text="Results\n\nRevenue grew 18% in the quarter.", blocks=tuple(blocks), metadata={})
    chunks = chunk_document(doc, title="Q3", modality="pdf", max_tokens=200, overlap_tokens=20)
    assert len(chunks) == 1
    assert chunks[0].page_start == 4
    assert chunks[0].section_path == ("Results",)
    assert "18%" in chunks[0].text


def test_large_table_is_split_with_header_repeated():
    header = "| Quarter | Revenue | Margin |"
    rows = [f"| Q{i} | {i * 10}% | {i}% |" for i in range(1, 80)]
    table = "\n".join([header, "| --- | --- | --- |", *rows])
    doc = ParsedDocument(
        text=table,
        blocks=(Block(kind="table", text=table, char_start=0, char_end=len(table)),),
        metadata={},
    )
    chunks = chunk_document(doc, title="Table", modality="table", max_tokens=120, overlap_tokens=0)
    assert len(chunks) > 1
    assert all(chunk.text.startswith(header) for chunk in chunks)


def test_chunking_is_deterministic():
    doc = _doc("# Title\n\n" + "Word " * 500)
    first = chunk_document(doc, max_tokens=120, overlap_tokens=20)
    second = chunk_document(doc, max_tokens=120, overlap_tokens=20)
    assert [c.content_hash for c in first] == [c.content_hash for c in second]


def test_empty_document_yields_no_chunks():
    doc = ParsedDocument(text="   ", blocks=(), metadata={})
    assert chunk_document(doc, max_tokens=100, overlap_tokens=10) == []
