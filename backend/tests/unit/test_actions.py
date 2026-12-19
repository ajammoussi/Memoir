from __future__ import annotations

import uuid
from datetime import date

from app.domain.models import ChunkRecord
from app.kg.actions import parse_date, rule_actions, validate_actions


def _chunk(text: str, index: int = 0) -> ChunkRecord:
    return ChunkRecord(
        id=uuid.uuid4(),
        doc_id=uuid.uuid4(),
        chunk_index=index,
        text=text,
        embed_text=text,
        content_hash=f"hash-{index}",
        token_count=20,
        char_start=0,
        char_end=len(text),
        page_start=None,
        page_end=None,
        section_path=(),
        metadata={},
    )


def test_parse_date_formats():
    assert parse_date("2026-01-15") == date(2026, 1, 15)
    assert parse_date("January 15, 2026") == date(2026, 1, 15)
    assert parse_date("15 January 2026") == date(2026, 1, 15)
    assert parse_date("01/15/2026") == date(2026, 1, 15)
    assert parse_date("no date here") is None


def test_rule_actions_extract_todo_with_due_date():
    chunk = _chunk("# Plan\n\nTODO: send the revised pricing deck to Acme by 2026-01-15.")
    drafts = rule_actions([chunk])
    assert drafts
    draft = drafts[0]
    assert "revised pricing deck" in draft.text
    assert draft.due_date == date(2026, 1, 15)
    assert draft.evidence_quote in chunk.text or draft.evidence_quote.strip() in chunk.text


def test_validate_actions_drops_unquoted_and_deduplicates():
    chunk = _chunk("TODO: send the revised pricing deck to Acme by 2026-01-15.")
    drafts = rule_actions([chunk])
    sources = {chunk.id: chunk.text}
    kept = validate_actions(drafts + drafts, sources, "")
    assert len(kept) == 1

    from app.kg.actions import ActionDraft

    fabricated = ActionDraft(
        text="Book a flight to Mars",
        kind="task",
        due_date=None,
        owner=None,
        evidence_quote="this quote is not in the chunk",
        confidence=0.9,
        extractor="llm",
        chunk_id=chunk.id,
    )
    assert validate_actions([fabricated], sources, "") == []


def test_action_kind_is_a_deadline_when_due_date_present():
    chunk = _chunk("Deadline: submit the audit report by 2026-02-01.")
    drafts = rule_actions([chunk])
    assert drafts[0].kind == "deadline"
