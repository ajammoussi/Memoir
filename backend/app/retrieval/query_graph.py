"""LangGraph query workflow: deterministic nodes, one bounded retry, no LLM routing."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from app.db.repositories import Repos
from app.domain.enums import Intent
from app.domain.errors import LLMUnavailable
from app.domain.models import (
    ActionRecord,
    ChunkHit,
    CitationReport,
    ClaimReport,
    Confidence,
    ContextPack,
    DocHit,
    QueryAnalysis,
)
from app.ingestion.embeddings import ModelRuntime
from app.ingestion.indexer import ChunkIndex
from app.llm.ollama import OllamaClient
from app.llm.schemas import QueryAnalysisSchema
from app.retrieval import context as context_mod
from app.retrieval.citations import (
    content_tokens,
    is_degenerate_answer,
    normalize_citation_tags,
    related_coverage,
    term_is_present,
    validate_citations,
    verify_claims,
)
from app.retrieval.confidence import compute_confidence
from app.retrieval.expand import Expansion, expand
from app.retrieval.hybrid import group_by_doc, retrieve
from app.retrieval.prompts import build_user_prompt, system_prompt
from app.retrieval.rerank import rerank
from app.retrieval.streaming import StreamHooks
from app.settings import Settings

log = logging.getLogger("memoir.query")

CITATION_GATE = 0.8
CLAIM_GATE = 0.6
RELATED_GATE = 0.6
MAX_ATTEMPTS = 2


class QueryState(TypedDict, total=False):
    query: str
    session_id: str
    top_k: int
    history: list[dict]
    analysis: QueryAnalysis
    hits: list[ChunkHit]
    doc_hits: list[DocHit]
    expansion: Expansion
    actions: list[ActionRecord]
    pack: ContextPack
    answer: str
    citation_report: CitationReport
    claim_report: ClaimReport
    related_coverage: float
    attempt: int
    strict_citations: bool
    strict_claims: bool
    degenerate: bool
    warnings: list[str]
    missing: list[str]
    confidence: Confidence


@dataclass
class QueryContext:
    repos: Repos
    index: ChunkIndex
    runtime: ModelRuntime
    llm: OllamaClient
    settings: Settings
    stream: StreamHooks | None = None


INTENT_KEYWORDS: tuple[tuple[Intent, tuple[str, ...]], ...] = (
    (Intent.ACTION, ("action item", "todo", "to-do", "deadline", "what should i do", "follow up")),
    (Intent.COMPARE, ("compare", "versus", " vs ", "difference", "trade-off", "tradeoff")),
    (
        Intent.RELATIONSHIP,
        ("related", "relate", "connection", "connected", "linked", "relationship", "how does", "why does"),
    ),
    (Intent.SUMMARIZE, ("summarize", "summary", "overview", "tl;dr")),
    (Intent.RECENT, ("recent", "latest", "newest", "last week", "this week")),
    (Intent.LIST, ("list", "which documents", "what documents", "show me")),
    (Intent.EXPLAIN, ("why", "explain", "how")),
)


def _clean_terms(values) -> tuple[str, ...]:
    terms: list[str] = []
    for value in values:
        term = " ".join(str(value).replace("_", " ").split())
        if term and term.casefold() not in {t.casefold() for t in terms}:
            terms.append(term[:120])
    return tuple(terms)


def fallback_analysis(query: str) -> QueryAnalysis:
    lowered = f" {query.lower()} "
    intent = Intent.LOOKUP
    for candidate, keywords in INTENT_KEYWORDS:
        if any(keyword in lowered for keyword in keywords):
            intent = candidate
            break
    hop_budget = 2 if intent in {Intent.RELATIONSHIP, Intent.COMPARE} else 1
    if intent == Intent.LOOKUP:
        hop_budget = 0
    from app.kg.entities import extract_mentions

    drafts = extract_mentions(query, use_gliner=False)
    entities = list(dict.fromkeys(draft.surface for draft in drafts))[:8]
    words = [w for w in query.split() if len(w) > 3][:10]
    return QueryAnalysis(
        intent=intent.value,
        entities=tuple(entities),
        keywords=tuple(words),
        modalities=(),
        source_ids=(),
        date_from=None,
        date_to=None,
        hop_budget=hop_budget,
        needs_related=intent != Intent.LOOKUP,
        parsed=False,
    )


def compile_query_graph(ctx: QueryContext):
    async def analyze(state: QueryState) -> dict[str, Any]:
        analysis = await analyze_query(state["query"], ctx)
        return {"analysis": analysis}

    async def retrieve_node(state: QueryState) -> dict[str, Any]:
        hits = await retrieve(
            state["query"],
            state["analysis"],
            repos=ctx.repos,
            index=ctx.index,
            runtime=ctx.runtime,
            settings=ctx.settings,
            top_k=min(state.get("top_k", ctx.settings.max_evidence_chunks), ctx.settings.max_evidence_chunks),
        )
        hits = await rerank(state["query"], hits, runtime=ctx.runtime, top_n=20)
        return {"hits": hits, "doc_hits": group_by_doc(hits)}

    async def expand_node(state: QueryState) -> dict[str, Any]:
        expansion = await expand(
            state["query"],
            state["analysis"],
            state.get("doc_hits", []),
            repos=ctx.repos,
            index=ctx.index,
            runtime=ctx.runtime,
            settings=ctx.settings,
        )
        return {"expansion": expansion}

    async def pack_node(state: QueryState) -> dict[str, Any]:
        analysis = state["analysis"]
        expansion = state.get("expansion") or Expansion()
        evidence_docs = [hit.doc.id for hit in state.get("hits", [])[: ctx.settings.max_evidence_chunks]]
        entity_map = await ctx.repos.graph.doc_entity_names(evidence_docs) if evidence_docs else {}
        names: dict[str, set[str]] = {}
        for doc_id, items in entity_map.items():
            for item in items:
                names.setdefault(item["name"], set()).add(str(doc_id))
        actions: list[ActionRecord] = []
        action_chunks: dict = {}
        if analysis.intent == Intent.ACTION.value:
            actions = await ctx.repos.actions.open_for_docs(evidence_docs, limit=10)
            chunk_ids = [action.chunk_id for action in actions if action.chunk_id]
            if chunk_ids:
                hydrated = await ctx.repos.chunks.hydrate(chunk_ids)
                action_chunks = {chunk_id: pair[0] for chunk_id, pair in hydrated.items()}
        collections: list[dict] = []
        lowered_query = state["query"].casefold()
        wants_themes = (
            "theme" in lowered_query
            or "collection" in lowered_query
            or "categor" in lowered_query
            or analysis.intent in {Intent.LIST.value, Intent.SUMMARIZE.value}
        )
        if wants_themes:
            from app.kg.collections import collection_facets

            for collection in (await ctx.repos.collections.list())[:5]:
                topics, _entities = await collection_facets(ctx.repos, collection.id)
                collections.append(
                    {
                        "label": collection.label,
                        "summary": collection.summary,
                        "doc_count": collection.doc_count,
                        "topics": topics,
                    }
                )
        pack = context_mod.build_pack(
            query=state["query"],
            analysis=analysis,
            hits=state.get("hits", []),
            expansion=expansion,
            actions=actions,
            history=state.get("history", []),
            settings=ctx.settings,
            evidence_entities=names,
            action_chunks=action_chunks,
            collections=collections,
        )
        return {"pack": pack, "actions": actions}

    async def synthesize(state: QueryState) -> dict[str, Any]:
        attempt = state.get("attempt", 0) + 1
        if attempt > 1 and ctx.stream and ctx.stream.on_reset:
            await ctx.stream.on_reset()
        pack = state["pack"]
        messages = [{"role": "system", "content": system_prompt(
            strict_citations=state.get("strict_citations", False),
            strict_claims=state.get("strict_claims", False),
        )}]
        messages.extend(state.get("history", []))
        messages.append(
            {
                "role": "user",
                "content": build_user_prompt(
                    state["query"],
                    pack,
                    strict_citations=state.get("strict_citations", False),
                    strict_claims=state.get("strict_claims", False),
                ),
            }
        )
        text = await synthesize_answer(ctx, messages, state["query"])
        return {"answer": text, "attempt": attempt}

    async def verify(state: QueryState) -> dict[str, Any]:
        evidence = context_mod.collect_evidence(state["pack"])
        citation_report = validate_citations(state.get("answer", ""), evidence)
        claim_report = verify_claims(citation_report.cleaned, evidence)
        coverage = related_coverage(citation_report.cleaned, state["pack"])
        strict_citations = (
            citation_report.coverage < CITATION_GATE or not citation_report.used
        )
        strict_claims = claim_report.support < CLAIM_GATE
        degenerate = is_degenerate_answer(citation_report.cleaned)
        return {
            "citation_report": citation_report,
            "claim_report": claim_report,
            "related_coverage": coverage,
            "strict_citations": strict_citations,
            "strict_claims": strict_claims,
            "degenerate": degenerate,
        }

    def should_retry(state: QueryState) -> str:
        if state.get("attempt", 0) >= MAX_ATTEMPTS:
            return "done"
        citation_report = state.get("citation_report")
        claim_report = state.get("claim_report")
        if citation_report is None or claim_report is None:
            return "done"
        if (
            citation_report.coverage < CITATION_GATE
            or claim_report.support < CLAIM_GATE
            or state.get("related_coverage", 1.0) < RELATED_GATE
            or state.get("degenerate", False)
        ):
            return "retry"
        return "done"

    async def finalize(state: QueryState) -> dict[str, Any]:
        pack = state["pack"]
        evidence = context_mod.collect_evidence(pack)
        citation_report = state.get("citation_report") or validate_citations(
            state.get("answer", ""), evidence
        )
        claim_report = state.get("claim_report") or verify_claims(
            citation_report.cleaned, evidence
        )
        answer = normalize_citation_tags(citation_report.cleaned)
        warnings: list[str] = []
        if citation_report.unknown:
            warnings.append("unknown_citations")
        if not citation_report.used:
            warnings.append("no_citations")
            answer = (
                answer
                + "\n\nNo citation could be attached to this answer; treat it as unverified."
            )
        if claim_report.support < CLAIM_GATE:
            warnings.append("weak_support")
            warnings.extend(f"weak: {sentence}" for sentence in claim_report.weak_sentences[:3])
        if is_degenerate_answer(answer):
            warnings.append("incomplete_answer")
            if pack.collections or pack.actions:
                answer = "The model could not produce a verified prose answer from this evidence."
        if state["analysis"].intent == Intent.ACTION.value:
            answer, action_notes = append_actions(answer, pack)
            if action_notes:
                warnings.append("actions_appended")
        if pack.collections:
            answer, theme_notes = append_collections(answer, pack)
            if theme_notes:
                warnings.append("themes_appended")
        if state.get("related_coverage", 1.0) < RELATED_GATE:
            answer, liaison_notes = append_liaison(answer, pack)
            if liaison_notes:
                warnings.append("liaison_appended")
        missing = compute_missing(state["query"], state["analysis"], evidence)
        confidence = compute_confidence(
            analysis=state["analysis"],
            hits=state.get("hits", []),
            related=list(pack.related),
            citation_report=citation_report,
            claim_report=claim_report,
            pack=pack,
        )
        return {
            "answer": answer.strip(),
            "warnings": warnings,
            "missing": missing,
            "confidence": confidence,
        }

    graph = StateGraph(QueryState)
    graph.add_node("analyze", analyze)
    graph.add_node("retrieve", retrieve_node)
    graph.add_node("expand", expand_node)
    graph.add_node("pack", pack_node)
    graph.add_node("synthesize", synthesize)
    graph.add_node("verify", verify)
    graph.add_node("finalize", finalize)
    graph.add_edge(START, "analyze")
    graph.add_edge("analyze", "retrieve")
    graph.add_edge("retrieve", "expand")
    graph.add_edge("expand", "pack")
    graph.add_edge("pack", "synthesize")
    graph.add_edge("synthesize", "verify")
    graph.add_conditional_edges("verify", should_retry, {"retry": "synthesize", "done": "finalize"})
    graph.add_edge("finalize", END)
    return graph.compile()


async def analyze_query(query: str, ctx: QueryContext) -> QueryAnalysis:
    normalized = " ".join(query.lower().split())[:400]
    cache_key = f"analysis:{ctx.settings.prompt_version}:{normalized}"
    cached = await ctx.repos.cache.get(cache_key)
    if cached and cached.get("intent"):
        return QueryAnalysis(
            intent=str(cached["intent"]),
            entities=_clean_terms(cached.get("entities", [])),
            keywords=_clean_terms(cached.get("keywords", [])),
            modalities=tuple(cached.get("modalities", [])),
            source_ids=(),
            date_from=None,
            date_to=None,
            hop_budget=int(cached.get("hop_budget", 1)),
            needs_related=bool(cached.get("needs_related", True)),
            parsed=True,
        )
    try:
        data = await ctx.llm.chat_json(
            [
                {
                    "role": "system",
                    "content": (
                        "Classify the workspace question. intent must be one of lookup, explain, "
                        "compare, summarize, relationship, recent, list, action. entities are the "
                        "named things the question asks about. hop_budget is 0 for simple lookup, "
                        "1 for context, 2 for relationship/compare. needs_related is true unless "
                        "the question is a pure fact lookup. Return JSON matching the schema."
                    ),
                },
                {"role": "user", "content": f"<question>{query}</question>"},
            ],
            schema=QueryAnalysisSchema.model_json_schema(),
            temperature=0.0,
            timeout=20.0,
        )
        intent_value = str(data.get("intent", "lookup"))
        if intent_value not in {i.value for i in Intent}:
            intent_value = Intent.LOOKUP.value
        analysis = QueryAnalysis(
            intent=intent_value,
            entities=_clean_terms(data.get("entities", []))[:8],
            keywords=_clean_terms(data.get("keywords", []))[:10],
            modalities=tuple(str(m) for m in data.get("modalities", []) if str(m)),
            source_ids=(),
            date_from=None,
            date_to=None,
            hop_budget=max(0, min(2, int(data.get("hop_budget", 1)))),
            needs_related=bool(data.get("needs_related", True)),
            parsed=True,
        )
        await ctx.repos.cache.set(
            cache_key,
            {
                "intent": analysis.intent,
                "entities": list(analysis.entities),
                "keywords": list(analysis.keywords),
                "modalities": list(analysis.modalities),
                "hop_budget": analysis.hop_budget,
                "needs_related": analysis.needs_related,
            },
            ttl_seconds=3600,
        )
        return analysis
    except Exception as exc:
        log.info("query analysis fallback: %s", exc)
        return fallback_analysis(query)


async def synthesize_answer(
    ctx: QueryContext, messages: list[dict], query: str
) -> str:
    """Plain prose synthesis, streamed when the caller provides hooks.

    Constrained JSON decoding on a 3B model intermittently fails inside Ollama
    (500 after the grammar sampler gives up) and lets the model park content in
    sibling fields. Prose plus citation parsing is both stabler and cheaper.
    """
    if ctx.stream is None or ctx.stream.on_token is None:
        return await ctx.llm.chat(
            messages, temperature=0.2, timeout=ctx.settings.ollama_timeout_s
        )
    if ctx.stream.on_stage is not None:
        await ctx.stream.on_stage("writing")
    chunks: list[str] = []
    async for token in ctx.llm.chat_stream(
        messages, temperature=0.2, timeout=ctx.settings.ollama_timeout_s
    ):
        chunks.append(token)
        await ctx.stream.on_token(token)
    text = "".join(chunks)
    if not text.strip():
        raise LLMUnavailable("Ollama returned an empty message")
    return text


def append_liaison(answer: str, pack: ContextPack) -> tuple[str, list[str]]:
    notes: list[str] = []
    for brief in pack.related:
        if brief.doc_id not in pack.expected_related_doc_ids:
            continue
        if brief.title.casefold() in answer.casefold():
            continue
        citation = f" [{brief.evidence[0].citation_id}]" if brief.evidence else ""
        notes.append(
            f"**{brief.title}** ({brief.file_name}) {brief.bridge}; it {brief.usefulness}.{citation}"
        )
    if not notes:
        return answer, []
    block = "Related documents in this workspace:\n\n" + "\n".join(f"- {note}" for note in notes)
    return f"{answer}\n\n{block}", notes


def append_actions(answer: str, pack: ContextPack) -> tuple[str, list[str]]:
    if not pack.actions:
        return answer, []
    answer_tokens = content_tokens(answer)
    lines: list[str] = []
    for action in pack.actions:
        tokens = content_tokens(action.text)
        if tokens and len(tokens & answer_tokens) / len(tokens) >= 0.6:
            continue
        tag = f" [{action.citation_id}]" if action.citation_id else ""
        due = f", due {action.due_date.isoformat()}" if action.due_date else ""
        lines.append(f"- **{action.file_name}** — {action.text} ({action.kind}{due}){tag}")
        answer_tokens |= tokens
    if not lines:
        return answer, []
    return f"{answer}\n\nAdditional open action items:\n" + "\n".join(lines), lines


def append_collections(answer: str, pack: ContextPack) -> tuple[str, list[str]]:
    if not pack.collections:
        return answer, []
    lowered = answer.casefold()
    missing = [
        item for item in pack.collections if item.get("label", "").casefold() not in lowered
    ]
    if not missing:
        return answer, []
    lines = [
        f"- **{item.get('label', '')}** ({item.get('doc_count', 0)} documents) — {item.get('summary', '')}"
        for item in missing
    ]
    return f"{answer}\n\nWorkspace themes:\n" + "\n".join(lines), lines


def compute_missing(query: str, analysis: QueryAnalysis, evidence: list) -> list[str]:
    haystack = " ".join(item.text or item.quote for item in evidence)
    missing: list[str] = []
    for entity in analysis.entities:
        if not term_is_present(entity, haystack) and entity not in missing:
            missing.append(entity)
    for keyword in analysis.keywords:
        if not term_is_present(keyword, haystack) and keyword not in missing:
            missing.append(keyword)
    if not evidence:
        missing.extend(term for term in query.split() if len(term) > 4 and term not in missing)
    return missing[:8]


async def run_query(
    query: str,
    *,
    session_id: str,
    history: list[dict],
    repos: Repos,
    index: ChunkIndex,
    runtime: ModelRuntime,
    llm: OllamaClient,
    settings: Settings,
    top_k: int = 10,
    stream: StreamHooks | None = None,
) -> QueryState:
    ctx = QueryContext(
        repos=repos, index=index, runtime=runtime, llm=llm, settings=settings, stream=stream
    )
    graph = compile_query_graph(ctx)
    state = await graph.ainvoke(
        {
            "query": query,
            "session_id": session_id,
            "history": history,
            "attempt": 0,
            "warnings": [],
            "top_k": top_k,
        }
    )
    return state


__all__ = [
    "QueryContext",
    "QueryState",
    "analyze_query",
    "compile_query_graph",
    "fallback_analysis",
    "run_query",
]
