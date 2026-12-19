from __future__ import annotations

import uuid

from app.domain.models import ContextPack, Evidence, RelationBrief
from app.retrieval.citations import (
    related_coverage,
    validate_citations,
    verify_claims,
)
from app.retrieval.context import collect_evidence


def _evidence(citation_id: str, text: str, *, quote: str | None = None) -> Evidence:
    return Evidence(
        citation_id=citation_id,
        chunk_id=uuid.uuid4(),
        doc_id=uuid.uuid4(),
        doc_title="Q3 Report",
        file_name="q3.pdf",
        section_path=("Results",),
        page_start=4,
        quote=quote or text,
        rerank_score=1.0,
        char_start=0,
        char_end=len(text),
        text=text,
    )


def test_unknown_citation_tags_are_removed():
    evidence = [_evidence("S1", "Revenue grew 18% in the quarter.")]
    report = validate_citations("Revenue grew 18% [S1]. Margins fell [S9].", evidence)
    assert report.unknown == (9,)
    assert "[S9]" not in report.cleaned
    assert "[S1]" in report.cleaned
    assert report.coverage == 1 / 3


def test_coverage_saturates_at_three_citations():
    evidence = [_evidence(f"S{i}", f"Fact {i} about pricing.") for i in range(1, 5)]
    report = validate_citations("A [S1]. B [S2]. C [S3].", evidence)
    assert report.coverage == 1.0
    assert report.used == frozenset({1, 2, 3})


def test_claim_support_flags_numbers_absent_from_evidence():
    evidence = [_evidence("S1", "Churn rose to 4.2% in the first cohort.")]
    good = verify_claims("Churn rose to 4.2% in the first cohort [S1].", evidence)
    assert good.support == 1.0
    bad = verify_claims("Churn rose to 19.9% in the first cohort [S1].", evidence)
    assert bad.support < 0.6
    assert bad.weak_sentences


def test_numbers_are_compared_by_value_not_spelling():
    from app.retrieval.citations import numbers_in

    assert numbers_in("$2.9 million") == numbers_in("$2.9M") == {"2.9e+06"}
    assert numbers_in("4.2 percent") == numbers_in("4.2%") == {"4.2%"}
    assert numbers_in("1.5 billion") == {"1.5e+09"}


def test_uncited_sentences_lower_support():
    evidence = [_evidence("S1", "Pricing increased for enterprise accounts.")]
    report = verify_claims(
        "Pricing increased for enterprise accounts [S1]. The weather was pleasant that day.", evidence
    )
    assert report.uncited == 1
    assert report.support == 0.5


def test_related_coverage_counts_named_documents():
    doc_id = uuid.uuid4()
    brief = RelationBrief(
        doc_id=doc_id,
        title="pricing_experiments.md",
        file_name="pricing_experiments.md",
        summary="",
        topics=(),
        kinds=("semantic",),
        strength=0.6,
        bridge="is semantically close",
        usefulness="covers a similar theme",
    )
    pack = ContextPack(evidence=(), related=(brief,), expected_related_doc_ids=(doc_id,))
    assert related_coverage("nothing relevant here", pack) == 0.0
    assert related_coverage("See pricing_experiments.md for the experiment.", pack) == 1.0
    assert collect_evidence(pack) == []


def test_degenerate_lead_ins_are_detected():
    from app.retrieval.citations import is_degenerate_answer

    assert is_degenerate_answer("The metrics are as follows [S1]:")
    assert is_degenerate_answer("Q3 revenue and churn are as follows [S1], [S2].")
    assert is_degenerate_answer("See below [S1]:")
    assert is_degenerate_answer("[S1].")
    assert is_degenerate_answer(
        "The workspace contains themes in its documentation. Here are the key themes with citations to support each claim."
    )
    assert not is_degenerate_answer(
        "Revenue grew 18% year over year to $2.9M [S1], while enterprise churn reached 4.2% [S2]."
    )


def test_grouped_citations_are_normalised_and_validated():
    evidence = [_evidence("S1", "Revenue grew 18%."), _evidence("S2", "Churn reached 4.2%.")]
    report = validate_citations("Revenue grew 18% [S1, S2]. Margins fell [S9].", evidence)
    assert report.used == frozenset({1, 2})
    assert "[S1][S2]" in report.cleaned
    assert "[S9]" not in report.cleaned
    assert report.unknown == (9,)


def test_term_presence_uses_token_overlap():
    from app.retrieval.citations import term_is_present

    haystack = "The Q3 2025 revenue report covers enterprise growth and churn."
    assert term_is_present("Q3 revenue growth", haystack)
    assert term_is_present("enterprise churn", haystack)
    assert not term_is_present("renewal call", haystack)
