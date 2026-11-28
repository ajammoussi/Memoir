import { useState, useCallback, useMemo, useRef, useEffect } from "react";
import ConstellationGraph from "./ConstellationGraph";
import TopBar from "./components/TopBar";
import LeftSidebar from "./components/LeftSidebar";
import RightSidebar from "./components/RightSidebar";
import ChatPanel from "./components/ChatPanel";
import IngestPanel from "./components/IngestPanel";
import SearchBar from "./components/SearchBar";
import StatusBar from "./components/StatusBar";
import {
  fetchDocuments,
  fetchGraph,
  fetchCollections,
  fetchActions,
  fetchWorkspaceStatus,
  getHealthStatus,
  searchDocuments,
} from "./data/api";
import { buildGraphData, buildNeighborMap, buildFileTree, findDocumentNode } from "./data/graphAdapter";
import { COLORS } from "./data/theme";

const LEFT_WIDTH = 240;
const RIGHT_WIDTH = 400;
const STATUS_POLL_MS = 3000;
const HEALTH_POLL_MS = 15000;

export default function App() {
  // ── Selection / panels ──
  const [selectedNode, setSelectedNode] = useState(null);
  const [hoveredNode, setHoveredNode] = useState(null);
  const [openTabs, setOpenTabs] = useState([]);
  const [activeTabId, setActiveTabId] = useState(null);
  const [showRight, setShowRight] = useState(false);
  const [rightPanelMode, setRightPanelMode] = useState("document");
  const [zoom, setZoom] = useState(1);

  // ── Workspace data ──
  const [graph, setGraph] = useState({ nodes: [], links: [] });
  const [graphRevision, setGraphRevision] = useState("");
  const [documents, setDocuments] = useState([]);
  const [collections, setCollections] = useState([]);
  const [actions, setActions] = useState([]);
  const [workspaceStatus, setWorkspaceStatus] = useState(null);
  const [health, setHealth] = useState(null);
  const [highlight, setHighlight] = useState({ doc_ids: [], entity_ids: [] });
  const [focusChunkId, setFocusChunkId] = useState(null);

  // ── UI state ──
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [searchError, setSearchError] = useState(null);
  const [searchInfo, setSearchInfo] = useState(null);
  const [searchResults, setSearchResults] = useState([]);
  const [statusError, setStatusError] = useState(null);

  const centerRef = useRef(null);
  const [centerSize, setCenterSize] = useState({ width: 800, height: 600 });

  const revisionRef = useRef("");
  const loadInFlightRef = useRef(false);
  const docNodeByIdRef = useRef(new Map());

  // ── Derived graph data ──
  const graphData = useMemo(() => ({ nodes: graph.nodes, links: graph.links }), [graph]);
  const neighborMap = useMemo(() => buildNeighborMap(graph.links), [graph.links]);
  const fileTree = useMemo(() => buildFileTree(documents), [documents]);

  const docNodeById = useMemo(() => {
    const map = new Map();
    for (const node of graph.nodes) {
      if (node.kind === "document" && node.docId) map.set(node.docId, node);
    }
    return map;
  }, [graph.nodes]);
  docNodeByIdRef.current = docNodeById;

  // ── Resize observer for the center canvas ──
  useEffect(() => {
    const el = centerRef.current;
    if (!el) return undefined;
    const ro = new ResizeObserver((entries) => {
      for (const entry of entries) {
        const { width, height } = entry.contentRect;
        setCenterSize({ width: Math.floor(width), height: Math.floor(height) });
      }
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, [showRight]);

  // ── Snapshot loader (graph + documents + collections + actions) ──
  const loadSnapshot = useCallback(async ({ initial = false } = {}) => {
    if (loadInFlightRef.current) return;
    loadInFlightRef.current = true;
    if (initial) setLoading(true);

    try {
      const [graphResponse, documentsResponse, collectionsResponse, actionsResponse] = await Promise.all([
        fetchGraph({ limit: 300 }),
        fetchDocuments(500),
        fetchCollections(),
        fetchActions({ status: "open", limit: 200 }),
      ]);

      const mapped = buildGraphData(graphResponse);
      const revision = graphResponse?.revision ?? "";
      setGraph(mapped);
      setGraphRevision(revision);
      revisionRef.current = revision;
      setDocuments(Array.isArray(documentsResponse?.items) ? documentsResponse.items : []);
      setCollections(Array.isArray(collectionsResponse?.items) ? collectionsResponse.items : []);
      setActions(Array.isArray(actionsResponse?.items) ? actionsResponse.items : []);
      setError(null);

      setSelectedNode((previous) => {
        if (!previous) return previous;
        return mapped.nodes.find((node) => node.id === previous.id) || previous;
      });
    } catch (err) {
      setError(err?.detail || err?.message || "Failed to load the workspace");
    } finally {
      loadInFlightRef.current = false;
      if (initial) setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadSnapshot({ initial: true });
  }, [loadSnapshot]);

  // ── Health polling ──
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
    loadHealth();
    const interval = setInterval(loadHealth, HEALTH_POLL_MS);
    return () => {
      cancelled = true;
      clearInterval(interval);
    };
  }, []);

  // ── Workspace status polling; refetch graph/docs only on revision change ──
  useEffect(() => {
    let cancelled = false;
    const poll = async () => {
      try {
        const status = await fetchWorkspaceStatus();
        if (cancelled) return;
        setWorkspaceStatus(status);
        setStatusError(null);
        const revision = status?.revision ?? "";
        if (revision && revision !== revisionRef.current) {
          await loadSnapshot();
        }
      } catch (err) {
        if (!cancelled) setStatusError(err?.detail || err?.message || "Status polling failed");
      }
    };
    poll();
    const interval = setInterval(poll, STATUS_POLL_MS);
    return () => {
      cancelled = true;
      clearInterval(interval);
    };
  }, [loadSnapshot]);

  // ── Node selection ──
  const handleSelectNode = useCallback((node, chunkId = null) => {
    if (!node) return;
    setSelectedNode(node);
    setShowRight(true);
    setRightPanelMode("document");
    setFocusChunkId(chunkId ?? null);
    setOpenTabs((previous) => {
      if (previous.some((tab) => tab.id === node.id)) {
        return previous.map((tab) => (tab.id === node.id ? { ...tab, name: node.label || node.name, ext: node.ext } : tab));
      }
      return [...previous, { id: node.id, name: node.label || node.name, ext: node.ext, kind: node.kind }];
    });
    setActiveTabId(node.id);
  }, []);

  const openDocumentById = useCallback(
    async (docId, chunkId = null) => {
      if (!docId) return;
      const existing = docNodeByIdRef.current.get(docId);
      if (existing) {
        handleSelectNode(existing, chunkId);
        return;
      }
      try {
        const response = await fetchGraph({ limit: 300 });
        const mapped = buildGraphData(response);
        setGraph(mapped);
        const revision = response?.revision ?? "";
        setGraphRevision(revision);
        revisionRef.current = revision;
        const node = findDocumentNode(mapped.nodes, docId);
        if (node) {
          handleSelectNode(node, chunkId);
        } else {
          setSearchError("That document is not present in the workspace graph.");
        }
      } catch (err) {
        setSearchError(err?.detail || err?.message || "Failed to open the document");
      }
    },
    [handleSelectNode]
  );

  const handleFocusChunk = useCallback((docId, chunkId) => {
    if (!docId) return;
    const node = docNodeByIdRef.current.get(docId);
    if (node) setSelectedNode(node);
    setFocusChunkId(chunkId ?? null);
  }, []);

  const handleSelectAction = useCallback(
    (action) => {
      if (!action?.doc_id) return;
      openDocumentById(action.doc_id, action.chunk_id);
    },
    [openDocumentById]
  );

  // ── Tabs ──
  const handleTabClick = useCallback(
    (id) => {
      const node = graph.nodes.find((candidate) => candidate.id === id);
      if (node) {
        setActiveTabId(id);
        setSelectedNode(node);
        setShowRight(true);
        setRightPanelMode("document");
        setFocusChunkId(null);
      }
    },
    [graph.nodes]
  );

  const handleTabClose = useCallback(
    (id) => {
      const nextTabs = openTabs.filter((tab) => tab.id !== id);
      setOpenTabs(nextTabs);

      if (activeTabId !== id) return;
      const nextActive = nextTabs.length > 0 ? nextTabs[nextTabs.length - 1] : null;
      if (!nextActive) {
        setActiveTabId(null);
        setSelectedNode(null);
        setShowRight(false);
        setFocusChunkId(null);
        return;
      }
      const node = graph.nodes.find((candidate) => candidate.id === nextActive.id);
      setActiveTabId(nextActive.id);
      if (node) {
        setSelectedNode(node);
        setShowRight(true);
        setRightPanelMode("document");
      }
    },
    [openTabs, activeTabId, graph.nodes]
  );

  // Closing a panel (document, chat, or ingest) never clears the selection.
  const handleCloseRight = useCallback(() => {
    setShowRight(false);
  }, []);

  const handleToggleChat = useCallback(() => {
    if (showRight && rightPanelMode === "chat") {
      setShowRight(false);
    } else {
      setShowRight(true);
      setRightPanelMode("chat");
    }
  }, [showRight, rightPanelMode]);

  const handleToggleIngest = useCallback(() => {
    if (showRight && rightPanelMode === "ingest") {
      setShowRight(false);
    } else {
      setShowRight(true);
      setRightPanelMode("ingest");
    }
  }, [showRight, rightPanelMode]);

  // ── Search ──
  const handleSearch = useCallback(
    async (query) => {
      setSearchError(null);
      setSearchInfo(null);
      setSearchResults([]);
      try {
        const response = await searchDocuments(query, 10);
        const results = Array.isArray(response?.results) ? response.results : [];
        setSearchResults(results);
        setSearchInfo({
          query,
          count: results.length,
          relatedCount: Array.isArray(response?.related_documents) ? response.related_documents.length : 0,
        });
        if (response?.graph?.highlight) setHighlight(response.graph.highlight);
        if (results.length > 0) {
          await openDocumentById(results[0].doc_id, results[0].chunk_id);
        }
      } catch (err) {
        setSearchError(err?.detail || err?.message || "Search failed");
      }
    },
    [openDocumentById]
  );

  const handleHighlightGraph = useCallback((graphView) => {
    setHighlight(graphView?.highlight || { doc_ids: [], entity_ids: [] });
  }, []);

  const handleIngestComplete = useCallback(async () => {
    try {
      const status = await fetchWorkspaceStatus();
      setWorkspaceStatus(status);
      const revision = status?.revision ?? "";
      if (revision && revision !== revisionRef.current) {
        await loadSnapshot();
      }
    } catch (err) {
      setStatusError(err?.detail || err?.message || "Failed to refresh workspace status");
    }
  }, [loadSnapshot]);

  return (
    <div style={styles.shell}>
      <TopBar
        openTabs={openTabs}
        activeTabId={activeTabId}
        onTabClick={handleTabClick}
        onTabClose={handleTabClose}
      />

      <div style={styles.main}>
        <LeftSidebar
          selectedNodeId={selectedNode?.id}
          onSelectNode={handleSelectNode}
          onSelectAction={handleSelectAction}
          fileTree={fileTree}
          collections={collections}
          actions={actions}
          graphNodes={graph.nodes}
          width={LEFT_WIDTH}
        />

        <div ref={centerRef} style={styles.center}>
          <ConstellationGraph
            graphData={graphData}
            neighborMap={neighborMap}
            hoveredNode={hoveredNode}
            selectedNodeId={selectedNode?.id}
            highlight={highlight}
            onHoverNode={setHoveredNode}
            onClickNode={handleSelectNode}
            onZoomChange={setZoom}
            width={centerSize.width}
            height={centerSize.height}
          />

          {(loading || error) && (
            <div style={styles.centerOverlay}>
              <div style={styles.centerCard}>
                <div style={styles.centerTitle}>{loading ? "Loading workspace…" : "Failed to load"}</div>
                {error && <div style={styles.centerSub}>{error}</div>}
                {error && (
                  <button type="button" style={styles.retryBtn} onClick={() => loadSnapshot({ initial: true })}>
                    Retry
                  </button>
                )}
              </div>
            </div>
          )}

          {(statusError || searchError || (searchInfo && searchInfo.count === 0)) && (
            <div style={styles.notice}>
              {searchError && <div style={{ color: COLORS.accentRed }}>Search: {searchError}</div>}
              {!searchError && searchInfo?.count === 0 && (
                <div style={{ color: COLORS.accentYellow }}>
                  No results for “{searchInfo.query}”. Try different wording.
                </div>
              )}
              {!searchError && statusError && (
                <div style={{ color: COLORS.textMuted }}>Status: {statusError}</div>
              )}
            </div>
          )}

          {searchResults.length > 0 && (
            <div style={styles.searchResults}>
              <div style={styles.searchResultsHead}>
                <span style={styles.searchResultsTitle}>
                  Search results{searchInfo?.query ? ` for “${searchInfo.query}”` : ""} ({searchResults.length})
                </span>
                <button
                  type="button"
                  style={styles.searchClose}
                  onClick={() => {
                    setSearchResults([]);
                    setSearchInfo(null);
                  }}
                  aria-label="Close search results"
                >
                  ✕
                </button>
              </div>
              {searchResults.map((hit) => (
                <button
                  key={`${hit.doc_id}-${hit.chunk_id}`}
                  type="button"
                  style={styles.searchHit}
                  onClick={() => {
                    setSearchResults([]);
                    setSearchInfo(null);
                    openDocumentById(hit.doc_id, hit.chunk_id);
                  }}
                >
                  <div style={styles.searchHitHead}>
                    <span style={styles.searchHitTitle}>{hit.title || hit.file_name}</span>
                    <span style={styles.searchHitScore}>
                      {(((hit.rerank_score ?? hit.score) ?? 0) * 100).toFixed(0)}%
                    </span>
                  </div>
                  {hit.section && <div style={styles.searchHitMeta}>{hit.section}</div>}
                  <div style={styles.searchHitQuote}>{hit.chunk_text}</div>
                </button>
              ))}
            </div>
          )}

          <SearchBar onSelectNode={handleSelectNode} onSearch={handleSearch} graphNodes={graph.nodes} />

          <button
            type="button"
            style={{
              ...styles.chatToggle,
              background: showRight && rightPanelMode === "chat" ? COLORS.accent : COLORS.bgPanel,
              color: showRight && rightPanelMode === "chat" ? COLORS.bg : COLORS.text,
            }}
            onClick={handleToggleChat}
            title="Toggle AI Chat"
            aria-label="Toggle AI Chat"
          >
            💬
          </button>

          <button
            type="button"
            style={{
              ...styles.ingestToggle,
              background: showRight && rightPanelMode === "ingest" ? COLORS.accentGreen : COLORS.bgPanel,
              color: showRight && rightPanelMode === "ingest" ? COLORS.bg : COLORS.text,
            }}
            onClick={handleToggleIngest}
            title="Ingest Documents"
            aria-label="Toggle ingest panel"
          >
            ➕
          </button>
        </div>

        {showRight && (
          <>
            {rightPanelMode === "document" ? (
              <RightSidebar
                selectedNode={selectedNode}
                neighborMap={neighborMap}
                onSelectNode={handleSelectNode}
                onOpenDocument={openDocumentById}
                onFocusChunk={handleFocusChunk}
                onClose={handleCloseRight}
                fileTree={fileTree}
                graphNodes={graph.nodes}
                focusChunkId={focusChunkId}
                revision={graphRevision}
                width={RIGHT_WIDTH}
              />
            ) : rightPanelMode === "chat" ? (
              <ChatPanel
                sessionId="default"
                onClose={handleCloseRight}
                onSelectDocument={openDocumentById}
                onHighlightGraph={handleHighlightGraph}
                width={RIGHT_WIDTH}
              />
            ) : (
              <IngestPanel onClose={handleCloseRight} onIngestComplete={handleIngestComplete} width={RIGHT_WIDTH} />
            )}
          </>
        )}
      </div>

      <StatusBar
        documentCount={documents.length}
        nodeCount={graph.nodes.length}
        edgeCount={graph.links.length}
        jobCounts={workspaceStatus?.jobs || null}
        selectedNode={selectedNode}
        health={health}
        zoom={zoom}
      />
    </div>
  );
}

const styles = {
  shell: {
    width: "100vw",
    height: "100vh",
    display: "flex",
    flexDirection: "column",
    background: COLORS.bg,
    overflow: "hidden",
    fontFamily: "'Inter', 'SF Pro', system-ui, sans-serif",
  },
  main: { flex: 1, display: "flex", overflow: "hidden", minHeight: 0 },
  center: { flex: 1, position: "relative", overflow: "hidden", minWidth: 0 },
  centerOverlay: {
    position: "absolute",
    inset: 0,
    display: "flex",
    alignItems: "center",
    justifyContent: "center",
    pointerEvents: "none",
    zIndex: 10,
  },
  centerCard: {
    background: "#0c0c22cc",
    border: `1px solid ${COLORS.border}`,
    borderRadius: 12,
    padding: "14px 18px",
    textAlign: "center",
    boxShadow: "0 10px 30px #00000066",
    pointerEvents: "auto",
  },
  centerTitle: { color: COLORS.text, fontSize: 14, fontWeight: 600 },
  centerSub: { color: COLORS.textMuted, fontSize: 12, marginTop: 6, maxWidth: 320 },
  retryBtn: {
    marginTop: 10,
    background: COLORS.accent,
    color: COLORS.bg,
    border: "none",
    borderRadius: 6,
    padding: "6px 14px",
    fontSize: 12,
    fontWeight: 600,
    cursor: "pointer",
  },
  searchResults: {
    position: "absolute",
    bottom: 92,
    left: "50%",
    transform: "translateX(-50%)",
    width: "min(700px, 85%)",
    maxHeight: 260,
    overflowY: "auto",
    background: `${COLORS.bgPanel}f5`,
    border: `1px solid ${COLORS.border}`,
    borderRadius: 10,
    boxShadow: "0 8px 32px #00000066",
    zIndex: 13,
    padding: "6px",
  },
  searchResultsHead: {
    display: "flex",
    alignItems: "center",
    justifyContent: "space-between",
    padding: "4px 8px 6px",
    borderBottom: `1px solid ${COLORS.borderSubtle}`,
  },
  searchResultsTitle: {
    fontSize: 10,
    fontWeight: 600,
    color: COLORS.textMuted,
    textTransform: "uppercase",
    letterSpacing: "0.06em",
  },
  searchClose: {
    background: "none",
    border: "none",
    color: COLORS.textMuted,
    cursor: "pointer",
    fontSize: 12,
    padding: "2px 6px",
  },
  searchHit: {
    display: "block",
    width: "100%",
    textAlign: "left",
    background: "transparent",
    border: "none",
    borderBottom: `1px solid ${COLORS.borderSubtle}`,
    borderRadius: 6,
    padding: "8px 10px",
    cursor: "pointer",
  },
  searchHitHead: { display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 },
  searchHitTitle: { fontSize: 12, fontWeight: 600, color: COLORS.accentCyan },
  searchHitScore: { fontSize: 10, color: COLORS.textMuted },
  searchHitMeta: { fontSize: 9, color: COLORS.textFaint, marginTop: 2 },
  searchHitQuote: {
    fontSize: 11,
    color: COLORS.textDim,
    lineHeight: 1.45,
    marginTop: 4,
    whiteSpace: "nowrap",
    overflow: "hidden",
    textOverflow: "ellipsis",
  },
  notice: {
    position: "absolute",
    top: 60,
    left: "50%",
    transform: "translateX(-50%)",
    background: "#0c0c22dd",
    border: `1px solid ${COLORS.border}`,
    borderRadius: 8,
    padding: "8px 12px",
    fontSize: 11,
    display: "flex",
    flexDirection: "column",
    gap: 4,
    zIndex: 12,
    maxWidth: 420,
  },
  chatToggle: {
    position: "absolute",
    top: 24,
    right: 24,
    width: 50,
    height: 50,
    borderRadius: "50%",
    border: `1px solid ${COLORS.border}`,
    fontSize: 20,
    cursor: "pointer",
    zIndex: 14,
    display: "flex",
    alignItems: "center",
    justifyContent: "center",
    boxShadow: "0 4px 16px #00000066",
  },
  ingestToggle: {
    position: "absolute",
    top: 86,
    right: 24,
    width: 50,
    height: 50,
    borderRadius: "50%",
    border: `1px solid ${COLORS.border}`,
    fontSize: 20,
    cursor: "pointer",
    zIndex: 14,
    display: "flex",
    alignItems: "center",
    justifyContent: "center",
    boxShadow: "0 4px 16px #00000066",
  },
};
