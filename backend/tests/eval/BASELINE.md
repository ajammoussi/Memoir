# Evaluation baseline

Measured on the reference development machine. These are **measured** numbers for this
repository's own golden corpus, not external benchmarks.

## Environment

| Item | Value |
| --- | --- |
| Date | 2026-11-28 |
| OS | Windows 10 Pro 19045 (x64) |
| CPU | Intel i7-13650HX (20 threads) |
| GPU | NVIDIA RTX 4050 Laptop 6 GB |
| Python | 3.12.8 |
| Postgres | 16.16 (`postgres:16-alpine` container) |
| Qdrant | 1.15.4 (container), `qdrant-client` 1.15.1 |
| Ollama | **not running during this measurement** |
| Corpus | `tests/eval/corpus` — 13 files: 8 text/markdown, 2 generated PDFs, 1 DOCX, 1 CSV, 1 PNG with text |
| Documents indexed | 13 (the eval corpus only) |
| Chunks | 14 |

## Configuration

| Setting | Value |
| --- | --- |
| Dense embeddings | `BAAI/bge-small-en-v1.5` (384-d, FastEmbed, CPU) |
| Sparse | `Qdrant/bm25` (FastEmbed, CPU) |
| Reranker | `Xenova/ms-marco-MiniLM-L-6-v2` (FastEmbed cross-encoder, CPU) |
| Fusion | Qdrant RRF over dense + sparse |
| Chunking | 500 tokens max, 60 overlap, structure-aware |
| Expansion | seeds = top docs + entity anchors, bounded subgraph, PPR, top 5 related |
| Context | 10 evidence chunks, 5 related briefs, 5000 tokens |
| Mode | `--retrieval-only` (no Ollama available) |

## Metrics (retrieval-only)

| Metric | Value | Gate |
| --- | --- | --- |
| recall@5 | **1.0000** | no regression > 5% |
| mrr@10 | **0.8030** | no regression > 5% |
| related_recall@3 | **0.6364** | ≥ 0.60 |
| liaison_coverage | **0.6364** | ≥ 0.60 |
| collection_assignment | **1.0000** | no regression > 5% |
| latency p50 | **11.141 s** | informational |
| latency p95 | **12.732 s** | informational |

Chat-dependent metrics (citation validity, groundedness, claim support, action
recall/precision) were **not measured**: they require a running local chat model. The harness
returns `503` with a retrieval-only hint in that case, which is verified by the API smoke test.

Per-question notes:

- `workspace-themes` has no expected document (its target is the collection set) and therefore
  contributes no MRR.
- `at-risk-renewals` and `open-actions` score MRR 0.33/0.50 because the expected document is not
  the first hit; both are still inside the top 5 (`recall@5 = 1.0`).
- Related-document recall is 0.636: three of four questions with an expected related document
  returned it in the top 3 with an explanation and evidence (the gate is ≥0.60).
- Collections found: `revenue / enterprise` (7 docs) and `security / paths` (6 docs); the
  `pricing` theme keyword is present in the first collection's top topics.

## Reproducing

```bash
cd backend
python -m app.workers.main &
uvicorn app.main:app --port 8000 &
python scripts/eval.py --retrieval-only --out tests/eval/report-retrieval.json
# full run (needs Ollama with ministral-3:3b and qwen2.5vl:3b):
python scripts/eval.py --out tests/eval/report.json
```

Regression gating reads `tests/eval/BASELINE.json`. A full-mode run additionally fails when
`citation_validity < 1.0` or any invented action is detected.

## Known gaps before quoting quality numbers

- Full-mode metrics need a local Ollama with the pinned models.
- The corpus is small (13 files); expand it with real workspace files before publishing quality
  claims.
- MRR is sensitive to how many near-duplicate chunks a document produces; keep one copy of
  each file in the workspace when recording a baseline.
