# Evaluation baseline

Measured on the reference development machine with the local Ollama models running. These are
**measured** numbers for this repository's own golden corpus, not external benchmarks.

## Environment

| Item | Value |
| --- | --- |
| Date | 2026-11-29 |
| OS | Windows 10 Pro 19045 (x64) |
| CPU | Intel i7-13650HX (20 threads) |
| GPU | NVIDIA RTX 4050 Laptop 6 GB |
| Python | 3.12.8 |
| Postgres | 16.16 (`postgres:16-alpine` container) |
| Qdrant | 1.15.4 (container), `qdrant-client` 1.15.1 |
| Ollama | 0.40.19, `ministral-3:3b` (3.8B, Q4_K_M) loaded on GPU |
| Corpus | `tests/eval/corpus` (13 files) plus 3 audio files (`En-us-hello.ogg`, `En-us-water.ogg`, `spoken_note.wav`) |
| Documents indexed | 16 |
| Chunks | 17 |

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
| Generation | `num_ctx=8192`, `num_predict=700`, temperature 0.2 |
| Mode | full (`scripts/eval.py`, LLM synthesis enabled) |

## Metrics (full mode)

| Metric | Value | Gate |
| --- | --- | --- |
| recall@5 | **1.0000** | no regression > 5% |
| mrr@10 | **0.8030** | no regression > 5% |
| citation_validity | **1.0000** | must be 1.0 |
| related_recall@3 | **0.6364** | ≥ 0.60 |
| liaison_coverage | **0.6364** | ≥ 0.60 |
| groundedness | **0.9697** | no regression > 5% |
| claim_support | **0.5569** | informational (warning gate is 0.60) |
| action_recall | **0.9091** | no regression > 5% |
| action_precision | **1.0000** | must be 1.0 |
| collection_assignment | **1.0000** | no regression > 5% |
| latency p50 | **21.639 s** | informational |
| latency p95 | **33.561 s** | informational |

Every reported answer carried only existing citation ids (`citation_validity = 1.0`), no invented
actions were produced (`action_precision = 1.0`), and workspace themes were assigned correctly.

Per-question notes:

- `workspace-themes` has no expected document (its target is the collection set) and therefore
  contributes no MRR; the theme names it reports match the collections table.
- `at-risk-renewals` and `open-actions` score MRR 0.33/0.50 because the expected document is not
  the first hit; both are inside the top 5 (`recall@5 = 1.0`).
- Related-document recall is 0.636: three of four questions with an expected related document
  returned it in the top 3 with an explanation and evidence (gate is ≥0.60).
- `claim_support` 0.557 is the weakest metric: prose synthesis adds framing sentences that do not
  overlap lexically with the cited quote even when the claim is supported. Claims below the gate are
  surfaced as `weak` warnings rather than silently dropped.
- Audio retrieval is covered by the corpus: `spoken_note.wav` ranks first for
  “churn reached four point two percent” with its Whisper transcript as the chunk text.

## Reproducing

```bash
cd backend
docker compose up -d
ollama pull ministral-3:3b && ollama pull qwen2.5vl:3b
python -m app.workers.main &
uvicorn app.main:app --port 8000 &
python scripts/eval.py --out tests/eval/report.json
# retrieval-only run without a chat model:
python scripts/eval.py --retrieval-only --out tests/eval/report-retrieval.json
```

Regression gating reads `tests/eval/BASELINE.json`. A full-mode run additionally fails when
`citation_validity < 1.0` or any invented action is detected.

## Known gaps

- The corpus is small (16 files); expand it with real workspace files before publishing quality
  claims.
- `claim_support` uses lexical/numeric overlap, not entailment; a small local model paraphrases more
  than it quotes, so the metric is conservative.
- Latency is dominated by local 3.8B generation on a 6 GB laptop GPU (p50 ≈ 22 s per answer).
