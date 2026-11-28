# Memoir UI

React + Vite constellation workspace. The graph, documents, themes, actions, citations and related
documents all come from the backend; the client never fabricates edges.

## Run

```bash
npm install
npm run dev          # http://localhost:5173
npm run build
npm run lint
```

The API base URL defaults to `http://localhost:8000/api`; override with `VITE_API_BASE`.

Start the backend first (`cd ../backend && uvicorn app.main:app --port 8000` and
`python -m app.workers.main`), then add a source from the Ingest panel.

## Data flow

```
mount    -> GET /api/graph + /api/documents + /api/collections (parallel)
         -> poll GET /api/workspace/status every 3s
            revision changed -> refetch graph + documents

chat     -> POST /api/chat -> answer, citations, related documents, graph highlight
         -> citation click selects the document and opens the quoted chunk
         -> related card click selects the related document

search   -> POST /api/search -> hits + related + graph

ingest   -> POST /api/sources or /api/ingest -> poll GET /api/jobs/{id} until terminal
```

## Key files

| File | Purpose |
| --- | --- |
| `src/data/api.js` | typed API client, `ApiError` with status + detail |
| `src/data/graphAdapter.js` | backend graph → force-graph, neighbor map, sidebar file tree (no edges) |
| `src/data/theme.js` | visual system |
| `src/App.jsx` | state, polling, selection, tabs |
| `src/ConstellationGraph.jsx` | canvas renderer (backend collections, highlight dimming) |
| `src/components/*` | chat, sidebars, search, ingest, status |

## Notes

- `Ctrl/Cmd+K` focuses search, `Enter` sends, `Shift+Enter` inserts a newline, `Escape` closes panels.
- Motion respects `prefers-reduced-motion`.
- Node size comes from backend `degree`/`score`; hull colors come from backend `collection_label`.
