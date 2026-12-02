# Memoir UI

React + TypeScript + Vite workspace atlas. The graph, documents, themes, actions, citations and related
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
`python -m app.workers.main`), then add a source from **Add source**.

## Data flow

```
mount    -> GET /api/graph?include_entities=true + /api/documents + /api/collections
         -> poll GET /api/workspace/status every 3s
            document/edge revision changed -> refetch snapshot
            job counts update the activity line without reheating the graph

chat     -> POST /api/chat/stream (SSE: stage, token, reset, done)
         -> citation click selects the document and opens the quoted chunk
         -> related document click selects that document

search   -> POST /api/search -> hits + related + graph

ingest   -> Add source dialog -> POST /api/sources -> poll GET /api/jobs/{id} until terminal
```

## Key files

| File | Purpose |
| --- | --- |
| `src/types.ts` | shared API and UI types |
| `src/data/api.ts` | typed API client, `ApiError` with status + detail |
| `src/data/graphAdapter.ts` | backend graph → force-graph, neighbor map, sidebar file tree (no edges) |
| `src/data/theme.ts` | design tokens and display helpers |
| `src/data/useDocumentDetail.ts` | cached document detail with skeleton/refresh states |
| `src/App.tsx` | workspace state, polling, selection, graph scope |
| `src/ConstellationGraph.tsx` | stable canvas renderer (labels, entities, camera) |
| `src/components/*` | chat, inspector, library, search, ingest dialog, status |

## Notes

- Chat is hidden by default; open it from the top-bar **Chat** button. The inspector fills the right rail
  until chat is opened.
- `Open` in the inspector header serves the original local file from the API in a new tab.
- `Ctrl/Cmd+K` focuses search, `Enter` sends, `Shift+Enter` inserts a newline, `Escape` closes the dialog or search.
- Motion respects `prefers-reduced-motion`.
- Node size comes from backend `degree`/`score`; collection colors come from `collection_label`.
- The inspector never renders zero-count placeholders while a document is loading or enriching.
