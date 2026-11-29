import { useEffect, useMemo, useState } from "react";
import { COLORS, getExtColor, getExtIcon } from "../data/theme";
import { fetchDocument } from "../data/api";

function MetricRow({ label, value }) {
  return (
    <div style={styles.detailRow}>
      <span style={styles.detailLabel}>{label}</span>
      <span style={styles.detailValue}>{value}</span>
    </div>
  );
}

function cleanSummary(text) {
  return (text || "")
    .replace(/\[([^\]]+)\]\([^)]+\)/g, "$1")
    .replace(/\s*#{1,6}\s*/g, " ")
    .replace(/[ \t]{2,}/g, " ")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
}

function Section({ title, children, action }) {
  return (
    <div style={styles.section}>
      <div style={styles.sectionHead}>
        <span style={styles.sectionTitle}>{title}</span>
        {action}
      </div>
      {children}
    </div>
  );
}

function RelatedCard({ related, onOpen }) {
  const why = related.why_related || {};
  return (
    <div style={styles.relatedCard}>
      <button type="button" style={styles.relatedTitle} onClick={() => onOpen?.(related.doc_id, null)}>
        📄 {related.title || related.file_name}
      </button>
      {related.summary && <div style={styles.relatedSummary}>{cleanSummary(related.summary)}</div>}
      {why.explanation && <div style={styles.relatedLine}>{why.explanation}</div>}
      {why.usefulness && (
        <div style={styles.relatedLine}>
          <span style={styles.mutedStrong}>May help: </span>
          {why.usefulness}
        </div>
      )}
      {Array.isArray(why.shared_topics) && why.shared_topics.length > 0 && (
        <div style={styles.chipRow}>
          {why.shared_topics.slice(0, 5).map((topic) => (
            <span key={topic} style={styles.chip}>{topic}</span>
          ))}
        </div>
      )}
      {Array.isArray(related.evidence) &&
        related.evidence.slice(0, 2).map((item) => (
          <button
            key={`${item.id}-${item.chunk_id}`}
            type="button"
            style={styles.quoteBtn}
            onClick={() => onOpen?.(related.doc_id, item.chunk_id)}
          >
            <span style={styles.quoteId}>{item.id}</span>
            “{item.quote}”
          </button>
        ))}
    </div>
  );
}

export default function RightSidebar({
  selectedNode,
  neighborMap,
  onSelectNode,
  onOpenDocument,
  onFocusChunk,
  onClose,
  fileTree = [],
  graphNodes = [],
  focusChunkId = null,
  revision = "",
  width,
}) {
  const selectedDocId = selectedNode?.kind === "document" ? selectedNode.docId : null;
  const isEntity = selectedNode?.kind === "entity";
  const requestKey = selectedDocId ? `${selectedDocId}:${focusChunkId ?? ""}:${revision}` : null;

  const [fetchResult, setFetchResult] = useState({ key: null, detail: null, error: null });

  useEffect(() => {
    if (!requestKey) return undefined;
    let cancelled = false;
    fetchDocument(selectedDocId, focusChunkId)
      .then((response) => {
        if (!cancelled) setFetchResult({ key: requestKey, detail: response, error: null });
      })
      .catch((err) => {
        if (!cancelled) {
          setFetchResult({
            key: requestKey,
            detail: null,
            error: err?.detail || err?.message || "Failed to load document",
          });
        }
      });
    return () => {
      cancelled = true;
    };
  }, [requestKey, selectedDocId, focusChunkId]);

  const loading = Boolean(requestKey) && fetchResult.key !== requestKey;
  const detail = requestKey && fetchResult.key === requestKey ? fetchResult.detail : null;
  const error = requestKey && fetchResult.key === requestKey ? fetchResult.error : null;

  const documentInfo = detail?.document || null;
  const topics = detail?.topics?.length ? detail.topics : selectedNode?.topics || [];
  const entities = detail?.entities || [];
  const related = detail?.related || [];
  const actions = detail?.action_items || [];
  const chunks = detail?.chunks || [];

  const connectedNodes = useMemo(() => {
    if (!selectedNode) return [];
    const ids = neighborMap?.get(selectedNode.id);
    if (!ids) return [];
    return Array.from(ids)
      .map((id) => graphNodes.find((node) => node.id === id))
      .filter(Boolean);
  }, [selectedNode, neighborMap, graphNodes]);

  const parentFolder = useMemo(() => {
    if (!selectedNode) return null;
    return fileTree.find((folder) => folder.children?.some((child) => child.id === selectedNode.id))?.name || null;
  }, [fileTree, selectedNode]);

  // ── All hooks are above this early return ──
  if (!selectedNode) {
    return (
      <div style={{ ...styles.sidebar, width }}>
        <div style={styles.empty}>
          <span style={{ fontSize: 36, opacity: 0.4 }}>◇</span>
          <span style={{ color: COLORS.textMuted, fontSize: 12 }}>Select a node to inspect</span>
          <span style={{ color: COLORS.textFaint, fontSize: 11, textAlign: "center" }}>
            Click a graph node, a sidebar document, or a citation
          </span>
        </div>
      </div>
    );
  }

  const color = getExtColor(selectedNode.ext);
  const icon = getExtIcon(selectedNode.ext);
  const displaySummary = cleanSummary(documentInfo?.summary || selectedNode.summary || "");
  const collectionLabel = documentInfo?.collection_label || selectedNode.collectionLabel;
  const status = documentInfo?.status || selectedNode.status;
  const chunkCount = documentInfo?.num_chunks ?? selectedNode.numChunks ?? selectedNode.degree ?? 0;

  return (
    <div style={{ ...styles.sidebar, width }}>
      <div style={styles.header}>
        <div style={styles.headerTop}>
          <span style={{ fontSize: 16 }}>{isEntity ? "✦" : icon}</span>
          <span style={{ ...styles.headerName, color: isEntity ? COLORS.accentCyan : color }}>
            {selectedNode.label || selectedNode.name}
          </span>
          <button type="button" style={styles.closeBtn} onClick={onClose} aria-label="Close details">
            ✕
          </button>
        </div>
        <div style={styles.breadcrumb}>
          {parentFolder && (
            <>
              <span style={styles.crumbMuted}>{parentFolder}</span>
              <span style={styles.crumbSep}>›</span>
            </>
          )}
          <span style={styles.crumbMuted}>{isEntity ? "Entity" : "Document"}</span>
          {collectionLabel && (
            <>
              <span style={styles.crumbSep}>›</span>
              <span style={styles.collectionBadge}>{collectionLabel}</span>
            </>
          )}
          {status && <span style={styles.statusBadge}>{status}</span>}
        </div>
      </div>

      <div style={styles.contentArea}>
        {isEntity ? (
          <>
            <Section title="Entity">
              <MetricRow label="Type" value={selectedNode.entityType || "unknown"} />
              <MetricRow label="Documents" value={selectedNode.degree ?? 0} />
              <MetricRow label="ID" value={<span style={styles.mono}>{selectedNode.entityId}</span>} />
            </Section>
            <Section title={`Mentioned in (${connectedNodes.length})`}>
              {connectedNodes.length === 0 && <div style={styles.muted}>No connected documents.</div>}
              {connectedNodes.map((node) => (
                <button key={node.id} type="button" style={styles.nodeRow} onClick={() => onSelectNode?.(node)}>
                  <span style={{ marginRight: 6 }}>{getExtIcon(node.ext)}</span>
                  <span style={{ color: getExtColor(node.ext), flex: 1, textAlign: "left" }}>{node.label}</span>
                  <span style={styles.nodeMeta}>deg {node.degree ?? 0}</span>
                </button>
              ))}
            </Section>
          </>
        ) : (
          <>
            {loading && !detail && <div style={styles.inlineState}>Loading document…</div>}
            {error && <div style={styles.error}>{error}</div>}

            <Section title="Summary">
              {displaySummary ? (
                <div style={styles.summary}>{displaySummary}</div>
              ) : (
                <div style={styles.muted}>No summary available.</div>
              )}
            </Section>

            <Section title="Details">
              <MetricRow label="Modality" value={documentInfo?.modality || selectedNode.modality || "—"} />
              <MetricRow label="Chunks" value={chunkCount} />
              <MetricRow label="Connections" value={neighborMap?.get(selectedNode.id)?.size ?? 0} />
              {documentInfo?.updated_at && (
                <MetricRow label="Updated" value={new Date(documentInfo.updated_at).toLocaleString()} />
              )}
              {documentInfo?.file_path && (
                <MetricRow label="Path" value={<span style={styles.pathText}>{documentInfo.file_path}</span>} />
              )}
            </Section>

            {topics.length > 0 && (
              <Section title="Topics">
                <div style={styles.chipRow}>
                  {topics.map((topic) => (
                    <span key={topic} style={styles.chip}>{topic}</span>
                  ))}
                </div>
              </Section>
            )}

            {entities.length > 0 && (
              <Section title="Entities">
                <div style={styles.chipRow}>
                  {entities.map((entity) => (
                    <span key={entity.entity_id || entity.name} style={styles.entityChip}>
                      {entity.name}
                      {entity.type ? <span style={styles.entityType}> · {entity.type}</span> : null}
                      {typeof entity.doc_count === "number" ? <span style={styles.entityType}> · {entity.doc_count}</span> : null}
                    </span>
                  ))}
                </div>
              </Section>
            )}

            <Section title={`Related documents (${related.length})`}>
              {related.length === 0 && <div style={styles.muted}>No related documents found.</div>}
              {related.map((item) => (
                <RelatedCard key={item.doc_id} related={item} onOpen={onOpenDocument} />
              ))}
            </Section>

            <Section title={`Action items (${actions.length})`}>
              {actions.length === 0 && <div style={styles.muted}>No open action items.</div>}
              {actions.map((action) => (
                <div key={action.id} style={styles.actionItem}>
                  <div style={styles.actionText}>{action.text}</div>
                  <div style={styles.actionMeta}>
                    <span style={styles.actionKind}>{action.kind}</span>
                    {action.due_date && <span style={styles.dueBadge}>due {action.due_date}</span>}
                    {action.owner && <span style={styles.muted}>owner {action.owner}</span>}
                  </div>
                  {action.evidence_quote && (
                    <button
                      type="button"
                      style={styles.quoteBtn}
                      onClick={() => onOpenDocument?.(action.doc_id, action.chunk_id)}
                    >
                      “{action.evidence_quote}”
                    </button>
                  )}
                </div>
              ))}
            </Section>

            <Section title={`Chunks (${chunks.length})`}>
              {chunks.length === 0 && <div style={styles.muted}>No chunks stored for this document.</div>}
              {chunks.map((chunk) => {
                const isFocus = focusChunkId && chunk.id === focusChunkId;
                const isNearFocus = !focusChunkId && detail?.chunks?.[0]?.id === chunk.id;
                return (
                  <button
                    key={chunk.id}
                    type="button"
                    style={{
                      ...styles.chunk,
                      ...(isFocus || isNearFocus ? styles.chunkFocus : {}),
                    }}
                    onClick={() => onFocusChunk?.(selectedNode.docId, chunk.id)}
                  >
                    <div style={styles.chunkHead}>
                      <span style={styles.chunkIndex}>#{chunk.chunk_index}</span>
                      {chunk.section_path?.length > 0 && (
                        <span style={styles.chunkSection}>{chunk.section_path.join(" › ")}</span>
                      )}
                      {chunk.page_start != null && (
                        <span style={styles.chunkPage}>
                          p.{chunk.page_start}
                          {chunk.page_end != null && chunk.page_end !== chunk.page_start ? `–${chunk.page_end}` : ""}
                        </span>
                      )}
                    </div>
                    <div style={styles.chunkText}>{chunk.text}</div>
                  </button>
                );
              })}
            </Section>
          </>
        )}

        {connectedNodes.length > 0 && !isEntity && (
          <Section title={`Connected nodes (${connectedNodes.length})`}>
            {connectedNodes.map((node) => (
              <button key={node.id} type="button" style={styles.nodeRow} onClick={() => onSelectNode?.(node)}>
                <span style={{ marginRight: 5 }}>{getExtIcon(node.ext)}</span>
                <span style={{ color: getExtColor(node.ext), flex: 1, textAlign: "left" }}>{node.label}</span>
                <span style={styles.nodeMeta}>{node.kind}</span>
              </button>
            ))}
          </Section>
        )}
      </div>
    </div>
  );
}

const styles = {
  sidebar: {
    background: COLORS.bgPanel,
    borderLeft: `1px solid ${COLORS.border}`,
    display: "flex",
    flexDirection: "column",
    height: "100%",
    overflow: "hidden",
  },
  empty: {
    flex: 1,
    display: "flex",
    flexDirection: "column",
    alignItems: "center",
    justifyContent: "center",
    gap: 8,
  },
  header: {
    padding: "12px 14px 8px",
    borderBottom: `1px solid ${COLORS.border}`,
  },
  headerTop: { display: "flex", alignItems: "center", gap: 8 },
  headerName: {
    fontSize: 14,
    fontWeight: 600,
    flex: 1,
    overflow: "hidden",
    textOverflow: "ellipsis",
    whiteSpace: "nowrap",
  },
  closeBtn: {
    background: "none",
    border: "none",
    color: COLORS.textMuted,
    fontSize: 14,
    cursor: "pointer",
    padding: "2px 6px",
    borderRadius: 4,
    flexShrink: 0,
  },
  breadcrumb: { marginTop: 6, fontSize: 11, display: "flex", alignItems: "center", gap: 5, flexWrap: "wrap" },
  crumbMuted: { color: COLORS.textMuted },
  crumbSep: { color: COLORS.textFaint },
  collectionBadge: {
    color: COLORS.accentCyan,
    fontSize: 10,
    background: `${COLORS.accentCyan}14`,
    border: `1px solid ${COLORS.accentCyan}33`,
    borderRadius: 999,
    padding: "1px 7px",
  },
  statusBadge: {
    color: COLORS.textDim,
    fontSize: 9,
    border: `1px solid ${COLORS.border}`,
    borderRadius: 999,
    padding: "1px 6px",
    marginLeft: "auto",
    textTransform: "uppercase",
    letterSpacing: "0.05em",
  },
  contentArea: { flex: 1, overflowY: "auto", overflowX: "hidden" },
  section: { padding: "10px 14px", borderBottom: `1px solid ${COLORS.borderSubtle}` },
  sectionHead: { display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 8 },
  sectionTitle: {
    fontSize: 10,
    fontWeight: 600,
    color: COLORS.textMuted,
    textTransform: "uppercase",
    letterSpacing: "0.08em",
  },
  summary: { fontSize: 12, lineHeight: 1.6, color: COLORS.textDim, whiteSpace: "pre-wrap" },
  detailRow: { display: "flex", alignItems: "flex-start", gap: 8, fontSize: 12, marginBottom: 5 },
  detailLabel: { color: COLORS.textMuted, minWidth: 80, fontSize: 11 },
  detailValue: { color: COLORS.text, flex: 1, wordBreak: "break-word" },
  pathText: { fontSize: 10, color: COLORS.textMuted, wordBreak: "break-all" },
  mono: { fontFamily: "Consolas, monospace", fontSize: 10, color: COLORS.textMuted, wordBreak: "break-all" },
  chipRow: { display: "flex", flexWrap: "wrap", gap: 5 },
  chip: {
    fontSize: 10,
    color: COLORS.textDim,
    background: COLORS.bgActive,
    border: `1px solid ${COLORS.border}`,
    padding: "3px 7px",
    borderRadius: 999,
  },
  entityChip: {
    fontSize: 10,
    color: COLORS.textDim,
    background: `${COLORS.accentPurple}12`,
    border: `1px solid ${COLORS.accentPurple}33`,
    padding: "3px 7px",
    borderRadius: 999,
  },
  entityType: { color: COLORS.textFaint },
  relatedCard: {
    background: COLORS.bgInput,
    border: `1px solid ${COLORS.border}`,
    borderRadius: 8,
    padding: "8px 10px",
    marginBottom: 8,
  },
  relatedTitle: {
    background: "none",
    border: "none",
    padding: 0,
    color: COLORS.accentCyan,
    fontSize: 12,
    fontWeight: 600,
    cursor: "pointer",
    textAlign: "left",
  },
  relatedSummary: { fontSize: 11, color: COLORS.textDim, lineHeight: 1.5, marginTop: 5 },
  relatedLine: { fontSize: 11, color: COLORS.textMuted, lineHeight: 1.5, marginTop: 5 },
  mutedStrong: { color: COLORS.textDim, fontWeight: 600 },
  quoteBtn: {
    display: "block",
    width: "100%",
    textAlign: "left",
    background: `${COLORS.accent}0d`,
    border: `1px solid ${COLORS.borderSubtle}`,
    borderLeft: `2px solid ${COLORS.accent}66`,
    borderRadius: 4,
    padding: "5px 7px",
    color: COLORS.textDim,
    fontSize: 10,
    lineHeight: 1.5,
    cursor: "pointer",
    marginTop: 6,
  },
  quoteId: { color: COLORS.accentCyan, fontWeight: 600, marginRight: 4 },
  actionItem: {
    border: `1px solid ${COLORS.border}`,
    borderRadius: 6,
    padding: "7px 9px",
    marginBottom: 6,
    background: COLORS.bgInput,
  },
  actionText: { fontSize: 12, color: COLORS.text, lineHeight: 1.45 },
  actionMeta: { display: "flex", alignItems: "center", gap: 6, marginTop: 5, flexWrap: "wrap" },
  actionKind: {
    fontSize: 9,
    color: COLORS.accentYellow,
    border: `1px solid ${COLORS.accentYellow}44`,
    borderRadius: 999,
    padding: "1px 6px",
    textTransform: "uppercase",
  },
  dueBadge: {
    fontSize: 9,
    color: COLORS.accentOrange,
    border: `1px solid ${COLORS.accentOrange}44`,
    borderRadius: 999,
    padding: "1px 6px",
  },
  chunk: {
    display: "block",
    width: "100%",
    textAlign: "left",
    background: COLORS.bgInput,
    border: `1px solid ${COLORS.borderSubtle}`,
    borderRadius: 6,
    padding: "7px 9px",
    marginBottom: 6,
    cursor: "pointer",
  },
  chunkFocus: {
    borderColor: `${COLORS.accentCyan}88`,
    background: `${COLORS.accentCyan}0f`,
    boxShadow: `0 0 0 1px ${COLORS.accentCyan}33`,
  },
  chunkHead: { display: "flex", alignItems: "center", gap: 6, marginBottom: 4, flexWrap: "wrap" },
  chunkIndex: { fontSize: 9, color: COLORS.accentCyan, fontWeight: 600 },
  chunkSection: { fontSize: 9, color: COLORS.textMuted, flex: 1 },
  chunkPage: { fontSize: 9, color: COLORS.textFaint },
  chunkText: {
    fontSize: 11,
    color: COLORS.textDim,
    lineHeight: 1.5,
    whiteSpace: "pre-wrap",
    display: "-webkit-box",
    WebkitLineClamp: 5,
    WebkitBoxOrient: "vertical",
    overflow: "hidden",
  },
  nodeRow: {
    display: "flex",
    alignItems: "center",
    width: "100%",
    background: "transparent",
    border: "none",
    padding: "5px 8px",
    borderRadius: 6,
    cursor: "pointer",
    fontSize: 12,
    color: COLORS.textDim,
  },
  nodeMeta: { fontSize: 9, color: COLORS.textFaint },
  muted: { fontSize: 11, color: COLORS.textMuted },
  inlineState: { padding: "10px 14px", fontSize: 11, color: COLORS.textMuted },
  error: {
    margin: "10px 14px",
    padding: "8px 10px",
    background: `${COLORS.accentRed}15`,
    border: `1px solid ${COLORS.accentRed}44`,
    borderRadius: 6,
    color: COLORS.accentRed,
    fontSize: 11,
  },
};
