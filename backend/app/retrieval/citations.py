"""Citation parsing, validation and claim-support verification."""

from __future__ import annotations

import re

from app.domain.models import Citation, CitationReport, ClaimReport, ContextPack, Evidence

CITATION_RE = re.compile(r"\[S(\d+)\]")
CITATION_GROUP_RE = re.compile(r"\[(S\d+(?:\s*,\s*S\d+)+)\]")
_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(\[])|(?<=[.!?])$")
_NUMBER_RE = re.compile(r"\$?\d[\d,.]*\s?(?:%|percent|million|billion|k|m|bn)?", re.I)
_WORD_RE = re.compile(r"[a-z0-9][a-z0-9_.-]*", re.I)

STOPWORDS = {
    "the", "a", "an", "and", "or", "but", "if", "then", "than", "that", "this", "these", "those",
    "is", "are", "was", "were", "be", "been", "being", "to", "of", "in", "on", "at", "for", "with",
    "by", "from", "as", "it", "its", "we", "our", "you", "your", "they", "their", "he", "she",
    "his", "her", "not", "no", "do", "does", "did", "has", "have", "had", "will", "would", "can",
    "could", "should", "may", "might", "must", "also", "which", "who", "whom", "whose", "when",
    "where", "why", "how", "about", "into", "over", "under", "more", "most", "some", "any", "all",
    "each", "other", "such", "only", "own", "same", "so", "too", "very", "just", "there", "here",
}


def split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    return [part.strip() for part in parts if part.strip()]


def content_tokens(text: str) -> set[str]:
    tokens = set()
    for raw in _WORD_RE.findall(text):
        token = raw.lower().strip("._-")
        if len(token) > 1 and token not in STOPWORDS:
            tokens.add(token)
    return tokens


_MAGNITUDES = {"k": 1e3, "m": 1e6, "million": 1e6, "billion": 1e9, "bn": 1e9, "b": 1e9}


def _canonical_number(match: re.Match[str]) -> str | None:
    raw = match.group(0).strip().lower().replace(",", "").replace("$", "")
    unit = ""
    for suffix in ("percent", "%"):
        if raw.endswith(suffix):
            raw, unit = raw[: -len(suffix)].strip(), "%"
            break
    else:
        for suffix in ("billion", "million", "bn", "k", "m", "b"):
            if raw.endswith(suffix):
                raw, unit = raw[: -len(suffix)].strip(), suffix
                break
    try:
        value = float(raw)
    except ValueError:
        return None
    if unit == "%":
        return f"{value:g}%"
    if unit in _MAGNITUDES:
        return f"{value * _MAGNITUDES[unit]:g}"
    return f"{value:g}"


def numbers_in(text: str) -> set[str]:
    values: set[str] = set()
    for match in _NUMBER_RE.finditer(text):
        canonical = _canonical_number(match)
        if canonical is not None:
            values.add(canonical)
    return values


def build_citations(pack: ContextPack) -> list[Citation]:
    citations: list[Citation] = []
    for item in pack.evidence:
        citations.append(_to_citation(item))
    for brief in pack.related:
        for item in brief.evidence:
            citations.append(_to_citation(item))
    return citations


def _to_citation(item: Evidence) -> Citation:
    return Citation(
        id=item.citation_id,
        doc_id=item.doc_id,
        chunk_id=item.chunk_id,
        file_name=item.file_name,
        title=item.doc_title,
        section=item.section,
        page=item.page_start,
        quote=item.quote,
        char_start=item.char_start,
        char_end=item.char_end,
    )


def normalize_citation_tags(text: str) -> str:
    """Rewrite grouped tags like [S1, S2] into [S1][S2] so one parser handles both."""

    def _expand(match: re.Match[str]) -> str:
        return "".join(f"[{part.strip()}]" for part in match.group(1).split(","))

    return CITATION_GROUP_RE.sub(_expand, text)


def term_is_present(term: str, haystack: str) -> bool:
    tokens = content_tokens(term)
    if not tokens:
        return True
    return len(tokens & content_tokens(haystack)) / len(tokens) >= 0.6


def validate_citations(answer: str, evidence: list[Evidence]) -> CitationReport:
    answer = normalize_citation_tags(answer)
    known = {int(item.citation_id[1:]) for item in evidence if item.citation_id.startswith("S")}
    used_all = {int(match) for match in CITATION_RE.findall(answer)}
    unknown = sorted(used_all - known)
    cleaned = CITATION_RE.sub(
        lambda match: "" if int(match.group(1)) in unknown else match.group(0), answer
    )
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned).strip()
    used = used_all & known
    coverage = min(len(used) / 3.0, 1.0)
    return CitationReport(
        cleaned=cleaned,
        used=frozenset(used),
        unknown=tuple(unknown),
        citations=tuple(_to_citation(item) for item in evidence if int(item.citation_id[1:]) in used),
        coverage=coverage,
    )


def verify_claims(answer: str, evidence: list[Evidence]) -> ClaimReport:
    by_id = {
        int(item.citation_id[1:]): item
        for item in evidence
        if item.citation_id.startswith("S")
    }
    sentences = [sentence for sentence in split_sentences(answer) if len(sentence) > 15]
    supported = 0
    uncited = 0
    weak: list[str] = []
    factual = 0
    for sentence in sentences:
        ids = {int(match) for match in CITATION_RE.findall(sentence)}
        valid = ids & set(by_id)
        if not valid:
            uncited += 1
            factual += 1
            weak.append(sentence)
            continue
        factual += 1
        evidence_text = " ".join(
            f"{by_id[i].quote} {by_id[i].text}" for i in sorted(valid)
        )
        sentence_text = CITATION_RE.sub("", sentence)
        sentence_tokens = content_tokens(sentence_text)
        evidence_tokens = content_tokens(evidence_text)
        if not sentence_tokens:
            continue
        lexical = len(sentence_tokens & evidence_tokens) / len(sentence_tokens)
        from rapidfuzz import fuzz

        fuzzy = fuzz.token_set_ratio(" ".join(sorted(sentence_tokens)), " ".join(sorted(evidence_tokens))) / 100.0
        sentence_numbers = numbers_in(sentence_text)
        numbers_ok = sentence_numbers <= numbers_in(evidence_text)
        if (lexical >= 0.35 or fuzzy >= 0.55) and numbers_ok:
            supported += 1
        else:
            weak.append(sentence)
    support = supported / max(1, factual)
    return ClaimReport(
        supported=supported,
        total=factual,
        support=support,
        uncited=uncited,
        weak_sentences=tuple(weak[:8]),
    )


DEGENERATE_ENDINGS = (":", "as follows:", "as follows.", "below:", "below.")
_LEADIN_RE = re.compile(
    r"(as follows|as below|the following|listed below|below)\s*[:.]?\s*$", re.IGNORECASE
)


def is_degenerate_answer(answer: str) -> bool:
    """True for lead-ins that promise content but stop ('... are as follows:')."""
    text = CITATION_RE.sub("", answer).strip()
    text = re.sub(r"[*_`#>]+", "", text).strip()
    if not text:
        return True
    if text.rstrip().endswith(":"):
        return True
    if _LEADIN_RE.search(text):
        return True
    words = re.findall(r"[A-Za-z0-9$%]+", text)
    if len(words) < 12:
        return True
    if re.search(r"\b(here are|below are)\b", text, re.IGNORECASE) and len(split_sentences(text)) <= 2:
        return True
    return False


def related_coverage(answer: str, pack: ContextPack) -> float:
    expected = list(pack.expected_related_doc_ids)
    if not expected:
        return 1.0
    mentioned = 0
    lowered = answer.casefold()
    for brief in pack.related:
        if brief.doc_id not in expected:
            continue
        tokens = [brief.title.casefold(), brief.file_name.casefold()]
        if any(token and token in lowered for token in tokens):
            mentioned += 1
    return mentioned / len(expected)


__all__ = [
    "CITATION_GROUP_RE",
    "CITATION_RE",
    "build_citations",
    "content_tokens",
    "is_degenerate_answer",
    "normalize_citation_tags",
    "numbers_in",
    "related_coverage",
    "split_sentences",
    "term_is_present",
    "validate_citations",
    "verify_claims",
]
