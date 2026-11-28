# Model & API Compliance

- Status: **FAIL**
- Chat model: ministral-3:3b (local, Ollama)
- VLM model: qwen2.5vl:3b (local, Ollama)
- Embeddings/reranker: BAAI/bge-small-en-v1.5, Qdrant/bm25, Xenova/ms-marco-MiniLM-L-6-v2 (non-generative, local ONNX)
- External LLM APIs: none detected
- Ollama URL: http://localhost:11434
- Commit: 9eab49f
- Checked at: 2026-11-28T22:32:26.770004+00:00

## Failures

- Ollama unreachable at http://localhost:11434: [WinError 10061] Aucune connexion n’a pu être établie car l’ordinateur cible l’a expressément refusée
- no Ollama models could be enumerated

