import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import ConstellationGraph from "./ConstellationGraph";
import TopBar from "./components/TopBar";
import LeftSidebar from "./components/LeftSidebar";
import Inspector from "./components/Inspector";
import ChatPanel from "./components/ChatPanel";
import IngestDialog from "./components/IngestDialog";
import StatusBar from "./components/StatusBar";
import type {
  ActionView,
  CollectionView,
  DocumentSummary,
  GraphData,
  GraphHighlight,
  GraphHighlightPayload,
  GraphScope,
  HealthStatus,
  InspectorStats,
  JobView,
  SearchInfo,
  ToastState,
  WorkspaceNode,
  WorkspaceStatus,
} from "./types";
import {
  errorMessage,
  fetchActions,
  fetchCollections,
  fetchDocuments,
  fetchGraph,
  fetchWorkspaceStatus,
  getHealthStatus,
  searchDocuments,
} from "./data/api";
import {
  buildFileTree,
  buildGraphData,
  buildNeighborMap,
  findDocumentNode,
  linkEndpointId,
} from "./data/graphAdapter";
import { relativeTime } from "./data/theme";

const STATUS_POLL_MS = 3000;
const HEALTH_POLL_MS = 15000;

export default function App() {
  const [selectedNode, setSelectedNode] = useState<WorkspaceNode | null>(null);
  const [graph, setGraph] = useState<GraphData>({ nodes: [], links: [] });
  const [graphView, setGraphView] = useState<GraphScope>("documents");
  const [graphRevision, setGraphRevision] = useState("");
  const [documents, setDocuments] = useState<DocumentSummary[]>([]);
  const [collections, setCollections] = useState<CollectionView[]>([]);
  const [actions, setActions] = useState<ActionView[]>([]);
  const [workspaceStatus, setWorkspaceStatus] = useState<WorkspaceStatus | null>(null);
  const [health, setHealth] = useState<HealthStatus | null>(null);
  const [highlight, setHighlight] = useState<GraphHighlight>({ doc_ids: [], entity_ids: [] });
  const [focusChunkId, setFocusChunkId] = useState<string | null>(null);
  const [locateSignal, setLocateSignal] = useState(0);
  const [librarySignal, setLibrarySignal] = useState(0);
  const [ingestOpen, setIngestOpen] = useState(false);
  const [chatOpen, setChatOpen] = useState(false);
  const [toast, setToast] = useState<ToastState | null>(null);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [searchError, setSearchError] = useState<string | null>(null);
  const [searchInfo, setSearchInfo] = useState<SearchInfo | null>(null);
  const [statusError, setStatusError] = useState<string | null>(null);

  const centerRef = useRef<HTMLElement | null>(null);
  const [centerSize, setCenterSize] = useState({ width: 800, height: 600 });
  const revisionRef = useRef("");
  const loadInFlightRef = useRef(false);
  const docNodeByIdRef = useRef(new Map<string, WorkspaceNode>());
  const graphNodesRef = useRef<WorkspaceNode[]>([]);
  const toastTimerRef = useRef<number | undefined>(undefined);

  graphNodesRef.current = graph.nodes;

  const neighborMap = useMemo(() => buildNeighborMap(graph.links), [graph.links]);
  const fileTree = useMemo(() => buildFileTree(documents), [documents]);

  const docNodeById = useMemo(() => {
    const map = new Map<string, WorkspaceNode>();
    for (const node of graph.nodes) {
      if (node.kind === "document" && node.docId) map.set(node.docId, node);
    }
    return map;
  }, [graph.nodes]);
  docNodeByIdRef.current = docNodeById;

  const documentsGraph = useMemo(() => {
    const nodes = graph.nodes.filter((node) => node.kind === "document");
    const ids = new Set(nodes.map((node) => node.id));
    const links = graph.links.filter((link) => {
      const source = linkEndpointId(link.source);
      const target = linkEndpointId(link.target);
      return source !== null && target !== null && ids.has(source) && ids.has(target) && (link.weight ?? 0) >= 0.3;
    });
    return { nodes, links };
  }, [graph]);

  const selectedEntityId = selectedNode?.kind === "entity" ? selectedNode.id : null;
  const knowledgeGraph = useMemo(() => {
    const entities = graph.nodes.filter(
      (node) => node.kind === "entity" && ((node.degree ?? 0) >= 2 || node.id === selectedEntityId)
    );
    const nodes = graph.nodes.filter((node) => node.kind === "document" || entities.includes(node));
    const ids = new Set(nodes.map((node) => node.id));
    return {
      nodes,
      links: graph.links.filter((link) => {
        const source = linkEndpointId(link.source);
        const target = linkEndpointId(link.target);
        return source !== null && target !== null && ids.has(source) && ids.has(target);
      }),
    };
  }, [graph, selectedEntityId]);

  const visibleGraph = graphView === "knowledge" ? knowledgeGraph : documentsGraph;

  useEffect(() => {
    const element = centerRef.current;
    if (!element) return undefined;
    const observer = new ResizeObserver((entries) => {
      for (const entry of entries) {
        const { width, height } = entry.contentRect;
        setCenterSize({ width: Math.floor(width), height: Math.floor(height) });
      }
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  useEffect(() => () => clearTimeout(toastTimerRef.current), []);

  const loadSnapshot = useCallback(async ({ initial = false }: { initial?: boolean } = {}) => {
    if (loadInFlightRef.current) return;
    loadInFlightRef.current = true;
    if (initial) setLoading(true);

    try {
      const [graphResponse, documentsResponse, collectionsResponse, actionsResponse] = await Promise.all([
        fetchGraph({ limit: 300, includeEntities: true }),
        fetchDocuments(500),
        fetchCollections(),
        fetchActions({ status: "open", limit: 200 }),
      ]);

      const mapped = buildGraphData(graphResponse, graphNodesRef.current);
      const revision = graphResponse.revision ?? "";
      setGraph(mapped);
      setGraphRevision(revision);
      revisionRef.current = revision;
      setDocuments(documentsResponse.items);
      setCollections(collectionsResponse.items);
      setActions(actionsResponse.items);
      setError(null);

      setSelectedNode((previous) => {
        if (!previous) return previous;
        return mapped.nodes.find((node) => node.id === previous.id) || previous;
      });
    } catch (err: unknown) {
      setError(errorMessage(err, "Failed to load the workspace"));
    } finally {
      loadInFlightRef.current = false;
      if (initial) setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadSnapshot({ initial: true });
  }, [loadSnapshot]);

  useEffect(() => {
    let cancelled = false;
    const loadHealth = async () => {
      try {
        const response = await getHealthStatus();
        if (!cancelled) setHealth(response);
      } catch {
        if (!cancelled) {
          setHealth({ status: "unreachable", postgres: false, qdrant: false, ollama: false });
        }
      }
    };
    void loadHealth();
    const interval = setInterval(() => void loadHealth(), HEALTH_POLL_MS);
    return () => {
      cancelled = true;
      clearInterval(interval);
    };
  }, []);

  useEffect(() => {
    let cancelled = false;
    const poll = async () => {
      try {
        const status = await fetchWorkspaceStatus();
        if (cancelled) return;
        setWorkspaceStatus(status);
        setStatusError(null);
        const revision = status.revision ?? "";
        if (revision && revision !== revisionRef.current) await loadSnapshot();
      } catch (err: unknown) {
        if (!cancelled) setStatusError(errorMessage(err, "Status polling failed"));
      }
    };
    void poll();
    const interval = setInterval(() => void poll(), STATUS_POLL_MS);
    return () => {
      cancelled = true;
      clearInterval(interval);
    };
  }, [loadSnapshot]);

  const handleSelectNode = useCallback((node: WorkspaceNode, chunkId: string | null = null) => {
    setSelectedNode(node);
    if (node.kind === "entity") setGraphView("knowledge");
    setFocusChunkId(chunkId);
  }, []);

  const openDocumentById = useCallback(
    async (docId: string | null | undefined, chunkId: string | null = null) => {
      if (!docId) return;
      const existing = docNodeByIdRef.current.get(docId);
      if (existing) {
        handleSelectNode(existing, chunkId);
        return;
      }
      try {
        const response = await fetchGraph({ limit: 300, includeEntities: true });
        const mapped = buildGraphData(response, graphNodesRef.current);
        setGraph(mapped);
        const revision = response.revision ?? "";
        setGraphRevision(revision);
        revisionRef.current = revision;
        const node = findDocumentNode(mapped.nodes, docId);
        if (node) handleSelectNode(node, chunkId);
        else setSearchError("That document is not present in the workspace graph.");
      } catch (err: unknown) {
        setSearchError(errorMessage(err, "Failed to open the document"));
      }
    },
    [handleSelectNode]
  );

  const handleFocusChunk = useCallback((docId: string, chunkId: string) => {
    const node = docNodeByIdRef.current.get(docId);
    if (node) setSelectedNode(node);
    setFocusChunkId(chunkId);
  }, []);

  const handleSelectAction = useCallback(
    (action: ActionView) => {
      if (!action.doc_id) return;
      void openDocumentById(action.doc_id, action.chunk_id);
    },
    [openDocumentById]
  );

  const handleSearch = useCallback(
    async (query: string) => {
      setSearchError(null);
      setSearchInfo(null);
      try {
        const response = await searchDocuments(query, 10);
        const results = response.results ?? [];
        setSearchInfo({ query, count: results.length });
        if (response.graph.highlight) setHighlight(response.graph.highlight);
        if (results.length > 0) {
          const first = results[0];
          if (first) await openDocumentById(first.doc_id, first.chunk_id);
        }
      } catch (err: unknown) {
        setSearchError(errorMessage(err, "Search failed"));
      }
    },
    [openDocumentById]
  );

  const handleHighlightGraph = useCallback((graphPayload: GraphHighlightPayload) => {
    setHighlight(graphPayload.highlight || { doc_ids: [], entity_ids: [] });
  }, []);

  const handleLocate = useCallback(() => {
    setLocateSignal((value) => value + 1);
  }, []);

  const handleCloseInspector = useCallback(() => {
    setSelectedNode(null);
    setFocusChunkId(null);
  }, []);

  const handleIngestComplete = useCallback(
    async (job: JobView) => {
      try {
        const status = await fetchWorkspaceStatus();
        setWorkspaceStatus(status);
        const revision = status.revision ?? "";
        if (revision && revision !== revisionRef.current) await loadSnapshot();
        const count = status.documents ?? 0;
        if (job.status === "succeeded") {
          setToast({ message: `Workspace updated · ${count} document${count === 1 ? "" : "s"}` });
          clearTimeout(toastTimerRef.current);
          toastTimerRef.current = window.setTimeout(() => setToast(null), 6000);
        }
      } catch (err: unknown) {
        setStatusError(errorMessage(err, "Failed to refresh workspace status"));
      }
    },
    [loadSnapshot]
  );

  const docCount = documents.length;
  const relationCount = graph.links.length;
  const updatedLabel = relativeTime(workspaceStatus?.last_indexed_at);
  const stats: InspectorStats = useMemo(
    () => ({
      documents: docCount,
      themes: collections.length,
      actions: actions.length,
      collectionLabels: collections.map((collection) => collection.label),
    }),
    [docCount, collections, actions.length]
  );

  return (
    <div className="app-shell">
      <TopBar
        onSearch={handleSearch}
        onSelectNode={handleSelectNode}
        graphNodes={graph.nodes}
        onAddSource={() => setIngestOpen(true)}
        onToggleChat={() => setChatOpen((value) => !value)}
        chatOpen={chatOpen}
        health={health}
      />

      <div className="workspace">
        <LeftSidebar
          key={librarySignal}
          selectedNodeId={selectedNode?.id}
          onSelectNode={handleSelectNode}
          onSelectAction={handleSelectAction}
          fileTree={fileTree}
          collections={collections}
          actions={actions}
          graphNodes={graph.nodes}
          workspaceStatus={workspaceStatus}
          onAddSource={() => setIngestOpen(true)}
        />

        <main ref={centerRef} className="center">
          <ConstellationGraph
            graphData={visibleGraph}
            neighborMap={neighborMap}
            selectedNodeId={selectedNode?.id}
            highlight={highlight}
            onClickNode={handleSelectNode}
            locateSignal={locateSignal}
            width={centerSize.width}
            height={centerSize.height}
          />

          <section className="atlas-head" aria-label="Graph view">
            <div className="atlas-eyebrow">Workspace atlas</div>
            <div className="atlas-title">Workspace graph</div>
            <div className="atlas-meta">
              {docCount} document{docCount === 1 ? "" : "s"} · {relationCount} relation
              {relationCount === 1 ? "" : "s"}
              {workspaceStatus?.last_indexed_at ? ` · updated ${updatedLabel}` : ""}
            </div>
            <div className="atlas-toggle" role="tablist" aria-label="Graph scope">
              <button
                type="button"
                role="tab"
                aria-selected={graphView === "documents"}
                className={graphView === "documents" ? "active" : ""}
                onClick={() => setGraphView("documents")}
              >
                Documents
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={graphView === "knowledge"}
                className={graphView === "knowledge" ? "active" : ""}
                onClick={() => setGraphView("knowledge")}
              >
                Knowledge
              </button>
            </div>
          </section>

          {(loading || error) && (
            <div className="center-overlay">
              <div className="center-card">
                <h2>{loading ? "Loading workspace…" : "Workspace unavailable"}</h2>
                {error && <p>{error}</p>}
                {error && (
                  <button
                    type="button"
                    className="ghost-btn"
                    onClick={() => void loadSnapshot({ initial: true })}
                  >
                    Retry
                  </button>
                )}
              </div>
            </div>
          )}

          {(searchError || statusError || searchInfo?.count === 0) && (
            <div className={`center-notice ${searchError ? "error" : ""}`}>
              {searchError
                ? `Search: ${searchError}`
                : searchInfo?.count === 0
                  ? `No results for “${searchInfo.query}”. Try different wording.`
                  : `Status: ${statusError}`}
            </div>
          )}
        </main>

        <aside className={`right-rail ${chatOpen ? "chat-open" : ""}`}>
          {chatOpen && (
            <ChatPanel
              sessionId="default"
              onSelectDocument={openDocumentById}
              onHighlightGraph={handleHighlightGraph}
              onClose={() => setChatOpen(false)}
            />
          )}
          <Inspector
            selectedNode={selectedNode}
            neighborMap={neighborMap}
            graphNodes={graph.nodes}
            focusChunkId={focusChunkId}
            revision={workspaceStatus?.revision || graphRevision}
            onSelectNode={handleSelectNode}
            onOpenDocument={openDocumentById}
            onFocusChunk={handleFocusChunk}
            onClose={handleCloseInspector}
            onLocate={handleLocate}
            stats={stats}
          />
        </aside>
      </div>

      <StatusBar
        documentCount={docCount}
        edgeCount={relationCount}
        jobCounts={workspaceStatus?.jobs || null}
        selectedNode={selectedNode}
        health={health}
      />

      {ingestOpen && (
        <IngestDialog onClose={() => setIngestOpen(false)} onIngestComplete={handleIngestComplete} />
      )}

      {toast && (
        <div className="toast" role="status">
          <span>{toast.message}</span>
          <button
            type="button"
            onClick={() => {
              setLibrarySignal((value) => value + 1);
              setToast(null);
            }}
          >
            View
          </button>
        </div>
      )}
    </div>
  );
}
