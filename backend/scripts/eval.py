"""Retrieval + answer evaluation harness.

    python scripts/eval.py --corpus tests/eval/corpus --questions tests/eval/questions.yaml
    python scripts/eval.py --retrieval-only     # no Ollama required

Metrics: recall@5, mrr@10, citation_validity, related_recall@3, liaison_coverage,
groundedness, claim_support, action_recall/precision, collection_assignment, latency.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import shutil
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx
import yaml

DEFAULT_BASE = "http://localhost:8000"
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
CORPUS = ROOT / "tests" / "eval" / "corpus"
QUESTIONS = Path(__file__).resolve().parent.parent / "tests" / "eval" / "questions.yaml"


DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def stage_corpus(corpus: Path) -> Path:
    """Copy the corpus under DATA_DIR so it is inside the API's allowed roots."""
    target = DATA_DIR / "eval-corpus"
    target.mkdir(parents=True, exist_ok=True)
    for path in corpus.iterdir():
        if path.is_file():
            shutil.copy2(path, target / path.name)
    return target


async def ensure_indexed(client: httpx.AsyncClient, corpus: Path, *, timeout: float) -> int:
    response = await client.post(
        "/api/sources",
        json={"kind": "local", "uri": str(corpus), "display_name": "eval corpus", "recursive": False},
    )
    if response.status_code >= 400:
        raise SystemExit(f"failed to create source: {response.status_code} {response.text[:300]}")
    expected = len([p for p in corpus.iterdir() if p.is_file()])
    deadline = time.time() + timeout
    while time.time() < deadline:
        status = (await client.get("/api/workspace/status")).json()
        docs = (await client.get("/api/documents?limit=1000")).json()
        if status["jobs"]["queued"] == 0 and status["jobs"]["running"] == 0:
            if docs.get("total", 0) >= expected:
                return docs["total"]
        await asyncio.sleep(3)
    docs = (await client.get("/api/documents?limit=1000")).json()
    return docs.get("total", 0)


def _expected_hit(hit: dict, expected: list[str]) -> bool:
    name = hit.get("file_name") or ""
    return name in expected


def score_question(question: dict, search: dict, chat: dict | None) -> dict:
    expected_docs = question.get("expected_docs", [])
    results = search.get("results", [])
    top5 = results[:5]
    recall = 1.0 if not expected_docs or any(_expected_hit(hit, expected_docs) for hit in top5) else 0.0
    mrr = 0.0
    for rank, hit in enumerate(results[:10], start=1):
        if _expected_hit(hit, expected_docs):
            mrr = 1.0 / rank
            break
    expected_related = question.get("expected_related", [])
    related = search.get("related_documents", [])
    related_names = [doc.get("file_name") for doc in related[:3]]
    related_recall = (
        1.0 if not expected_related else float(any(name in expected_related for name in related_names))
    )
    liaison = 1.0
    if expected_related:
        liaison = float(
            any(
                (doc.get("why_related") or {}).get("explanation")
                and (doc.get("evidence") or [])
                for doc in related
                if doc.get("file_name") in expected_related
            )
        )
    record = {
        "id": question["id"],
        "recall@5": recall,
        "mrr@10": mrr,
        "related_recall@3": related_recall,
        "liaison_coverage": liaison,
    }
    if chat is not None:
        answer = chat.get("answer", "")
        lowered = answer.lower()
        facts = question.get("key_facts", [])
        grounded = (
            sum(1 for fact in facts if fact.lower() in lowered) / len(facts) if facts else 1.0
        )
        cited = {citation["id"] for citation in chat.get("citations", [])}
        from app.retrieval.citations import normalize_citation_tags

        tags = {f"S{match}" for match in re.findall(r"\[S(\d+)\]", normalize_citation_tags(answer))}
        invalid = tags - cited
        expected_actions = [a.lower() for a in question.get("expected_actions", [])]
        found = sum(1 for action in expected_actions if action in lowered)
        action_recall = found / len(expected_actions) if expected_actions else 1.0
        forbidden = [a.lower() for a in question.get("forbidden_actions", [])]
        invented = sum(1 for action in forbidden if action in lowered)
        action_precision = 0.0 if invented else 1.0
        confidence = chat.get("confidence", {})
        record.update(
            {
                "citation_validity": 0.0 if invalid else 1.0,
                "groundedness": grounded,
                "claim_support": (confidence.get("components") or {}).get("claim_support", 0.0),
                "action_recall": action_recall,
                "action_precision": action_precision,
                "forbidden_answer": any(
                    phrase.lower() in lowered for phrase in question.get("forbidden", [])
                ),
                "confidence_label": confidence.get("label"),
                "warnings": chat.get("warnings", []),
            }
        )
    return record


async def run(args) -> dict:
    questions = yaml.safe_load(args.questions.read_text(encoding="utf-8"))
    report: dict = {"config": {"base_url": args.base_url, "retrieval_only": args.retrieval_only}}
    latencies: list[float] = []
    async with httpx.AsyncClient(base_url=args.base_url, timeout=600.0) as client:
        health = (await client.get("/api/health")).json()
        report["config"]["health"] = health
        if args.seed:
            staged = stage_corpus(args.corpus)
            total = await ensure_indexed(client, staged, timeout=args.index_timeout)
            report["config"]["documents"] = total
        collections = (await client.get("/api/collections")).json().get("items", [])
        report["collections"] = [item["label"] for item in collections]
        documents = (await client.get("/api/documents?limit=2000")).json().get("items", [])
        doc_collections = {item["file_name"]: item.get("collection_id") for item in documents}
        results = []
        for question in questions:
            started = time.time()
            search_response = await client.post(
                "/api/search", json={"query": question["query"], "top_k": 10}
            )
            if search_response.status_code >= 400:
                raise SystemExit(
                    f"search failed for {question['id']}: {search_response.status_code} "
                    f"{search_response.text[:300]}"
                )
            search = search_response.json()
            chat = None
            if not args.retrieval_only:
                chat_response = await client.post(
                    "/api/chat",
                    json={"query": question["query"], "session_id": f"eval-{question['id']}"},
                )
                if chat_response.status_code >= 500:
                    await asyncio.sleep(8)
                    chat_response = await client.post(
                        "/api/chat",
                        json={"query": question["query"], "session_id": f"eval-{question['id']}"},
                    )
                if chat_response.status_code >= 500:
                    raise SystemExit(
                        f"chat failed for {question['id']}: {chat_response.status_code} "
                        f"{chat_response.text[:300]}"
                    )
                chat = chat_response.json()
            elapsed = time.time() - started
            latencies.append(elapsed)
            record = score_question(question, search, chat)
            record["latency_s"] = round(elapsed, 3)
            expected_docs = question.get("expected_docs", [])
            if question["id"] == "workspace-themes":
                record["collection_assignment"] = float(
                    len([item for item in collections if item.get("doc_count", 0) > 0]) >= 2
                )
            elif expected_docs:
                record["collection_assignment"] = float(
                    all(doc_collections.get(name) for name in expected_docs)
                )
            results.append(record)
            print(
                f"{record['id']:<20} recall@5={record['recall@5']:.2f} "
                f"mrr={record['mrr@10']:.2f} "
                + (
                    f"cite={record.get('citation_validity', 0):.2f} "
                    f"ground={record.get('groundedness', 0):.2f}"
                    if chat is not None
                    else ""
                )
            )

    def mean(key: str) -> float | None:
        values = [item[key] for item in results if key in item]
        return round(statistics.fmean(values), 4) if values else None

    metrics = {
        "recall@5": mean("recall@5"),
        "mrr@10": mean("mrr@10"),
        "citation_validity": mean("citation_validity"),
        "related_recall@3": mean("related_recall@3"),
        "liaison_coverage": mean("liaison_coverage"),
        "groundedness": mean("groundedness"),
        "claim_support": mean("claim_support"),
        "action_recall": mean("action_recall"),
        "action_precision": mean("action_precision"),
        "collection_assignment": mean("collection_assignment"),
        "latency_p50_s": round(statistics.median(latencies), 3) if latencies else 0.0,
        "latency_p95_s": round(
            statistics.quantiles(latencies, n=20)[-1] if len(latencies) > 2 else max(latencies or [0]),
            3,
        ),
    }
    report["metrics"] = {key: value for key, value in metrics.items() if value is not None}
    report["results"] = results
    report["forbidden_hits"] = [item["id"] for item in results if item.get("forbidden_answer")]
    return report


def compare_baseline(report: dict, baseline_path: Path, tolerance: float) -> list[str]:
    if not baseline_path.exists():
        return []
    baseline = json.loads(baseline_path.read_text(encoding="utf-8")).get("metrics", {})
    failures = []
    for metric, value in report["metrics"].items():
        if metric not in baseline or not isinstance(value, (int, float)):
            continue
        if value + 1e-9 < baseline[metric] * (1 - tolerance):
            failures.append(f"{metric}: {value} < baseline {baseline[metric]}")
    return failures


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default=DEFAULT_BASE)
    parser.add_argument("--corpus", type=Path, default=CORPUS)
    parser.add_argument("--questions", type=Path, default=QUESTIONS)
    parser.add_argument("--out", type=Path, default=Path("tests/eval/report.json"))
    parser.add_argument("--retrieval-only", action="store_true")
    parser.add_argument("--no-seed", dest="seed", action="store_false")
    parser.add_argument("--index-timeout", type=float, default=900.0)
    parser.add_argument("--baseline", type=Path, default=Path("tests/eval/BASELINE.json"))
    parser.add_argument("--tolerance", type=float, default=0.05)
    args = parser.parse_args()
    report = asyncio.run(run(args))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report["metrics"], indent=2))
    failures = compare_baseline(report, args.baseline, args.tolerance)
    if report["forbidden_hits"]:
        print("forbidden answers:", report["forbidden_hits"], file=sys.stderr)
        raise SystemExit(1)
    if failures:
        print("baseline regression:", failures, file=sys.stderr)
        raise SystemExit(1)
    if not args.retrieval_only:
        if report["metrics"]["citation_validity"] < 1.0:
            print("citation validity below 1.0", file=sys.stderr)
            raise SystemExit(1)
        if report["metrics"]["action_precision"] < 1.0:
            print("invented actions detected", file=sys.stderr)
            raise SystemExit(1)


if __name__ == "__main__":
    main()
