import { useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import type {
  ActionView,
  DocumentSummary,
  InspectorStats,
  RelatedDocument,
  WhyRelated,
  WorkspaceNode,
} from "../types";
import { getCollectionColor, getExtColor, relativeTime } from "../data/theme";
import { useDocumentDetail } from "../data/useDocumentDetail";
import { documentFileUrl } from "../data/api";
import FileIcon from "./FileIcon";
import { IconArrowUpRight, IconClose, IconFit } from "./icons";

function cleanSummary(text?: string | null): string {
  return (text || "")
    .replace(/\[([^\]]+)\]\([^)]+\)/g, "$1")
    .replace(/[ \t]*#{1,6}[ \t]+/g, " ")
    .replace(/[*_]{2,}/g, "")
    .replace(/[ \t]{2,}/g, " ")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
}

function tidyTopics(values?: string[]): string[] {
  const generic = new Set([
    "scope",
    "analysis",
    "findings",
    "overview",
    "summary",
    "details",
    "notes",
    "document",
    "documents",
    "section",
    "table",
    "introduction",
    "conclusion",
  ]);
  const out: string[] = [];
  for (const raw of values ?? []) {
    const topic = String(raw || "")
      .replace(/[_-]+/g, " ")
      .replace(/\s+/g, " ")
      .trim();
    if (!topic) continue;
    const words = topic.toLowerCase().split(" ");
    if (generic.has(words[0] ?? "") || generic.has(words.join(" "))) continue;
    if (
      out.some(
        (item) =>
          item.toLowerCase().includes(topic.toLowerCase()) ||
          topic.toLowerCase().includes(item.toLowerCase())
      )
    ) {
      continue;
    }
    out.push(topic);
    if (out.length >= 7) break;
  }
  return out;
}

function reasonFor(why?: WhyRelated): string {
  const topics = Array.isArray(why?.shared_topics) ? why.shared_topics.filter(Boolean) : [];
  const entities = Array.isArray(why?.shared_entities)
    ? why.shared_entities
        .map((item) => item?.name)
        .filter((name): name is string => Boolean(name))
    : [];
  if (entities.length) {
    const first = entities.slice(0, 2).join(" and ");
    return entities.length > 2
      ? `Shares ${first} and ${entities.length - 2} other ${entities.length === 3 ? "entity" : "entities"}.`
      : `Shares ${first} with this document.`;
  }
  if (topics.length) {
    return `Covers related material in ${topics.slice(0, 2).join(" and ")}.`;
  }
  let text = (why?.explanation || "")
    .replace(/\s*\([^)]*(?:cosine|overlap)[^)]*\)/gi, "")
    .replace(/\s*and links here:.*$/i, "")
    .replace(/^is semantically close.*$/i, "Covers related ground.")
    .replace(/\s*\([^)]*\)\s*$/g, "")
    .replace(/\s+/g, " ")
    .trim();
  if (text) text = text.charAt(0).toUpperCase() + text.slice(1);
  if (!text && why?.kinds?.length) {
    text = `Linked by ${why.kinds.join(", ").replace(/_/g, " ")}.`;
  }
  if (text.length > 120) text = `${text.slice(0, 117).trimEnd()}…`;
  return text;
}

interface SectionProps {
  num: string;
  label: string;
  children: ReactNode;
}

function Section({ num, label, children }: SectionProps) {
  return (
    <section className="insp-section">
      <div className="insp-label">
        <span className="num">{num}</span>
        {label}
      </div>
      {children}
    </section>
  );
}

function SkeletonBlock({ rows = 2 }: { rows?: number }) {
  return (
    <div aria-hidden="true">
      <div className="skeleton skel-line" style={{ width: "92%" }} />
      <div className="skeleton skel-line" style={{ width: "84%" }} />
      <div className="skeleton skel-line" style={{ width: "60%" }} />
      {Array.from({ length: rows }).map((_, index) => (
        <div key={index} className="skeleton skel-row" />
      ))}
    </div>
  );
}

function Overview({ stats }: { stats: InspectorStats }) {
  const labels = Array.isArray(stats.collectionLabels) ? stats.collectionLabels.slice(0, 6) : [];
  return (
    <div className="insp-section workspace-overview">
      <h3>Workspace</h3>
      <div className="overview-stats">
        <div className="overview-row">
          <span>Documents</span>
          <span className="mono">{stats.documents}</span>
        </div>
        <div className="overview-row">
          <span>Themes</span>
          <span className="mono">{stats.themes}</span>
        </div>
        <div className="overview-row">
          <span>Open actions</span>
          <span className="mono">{stats.actions}</span>
        </div>
      </div>
      {labels.length > 0 && (
        <div className="chip-row" style={{ marginTop: 12 }}>
          {labels.map((label) => (
            <span key={label} className="chip brass">
              <span
                style={{
                  display: "inline-block",
                  width: 5,
                  height: 5,
                  borderRadius: "50%",
                  background: getCollectionColor(label) ?? "var(--faint)",
                  marginRight: 5,
                }}
              />
              {label}
            </span>
          ))}
        </div>
      )}
      <p className="overview-hint">Select a document or entity to inspect it.</p>
    </div>
  );
}

interface InspectorProps {
  selectedNode: WorkspaceNode | null;
  neighborMap: Map<string, Set<string>>;
  graphNodes?: WorkspaceNode[];
  focusChunkId?: string | null;
  revision?: string;
  onSelectNode?: (node: WorkspaceNode) => void;
  onOpenDocument?: (docId: string, chunkId: string | null) => void;
  onFocusChunk?: (docId: string, chunkId: string) => void;
  onClose: () => void;
  onLocate?: (nodeId: string) => void;
  stats: InspectorStats;
}

export default function Inspector({
  selectedNode,
  neighborMap,
  graphNodes = [],
  focusChunkId = null,
  revision = "",
  onSelectNode,
  onOpenDocument,
  onFocusChunk,
  onClose,
  onLocate,
  stats,
}: InspectorProps) {
  const selectedDocId = selectedNode?.kind === "document" ? selectedNode.docId : null;
  const isEntity = selectedNode?.kind === "entity";
  const [summaryState, setSummaryState] = useState<{ id: string | null; open: boolean }>({
    id: null,
    open: false,
  });
  const [linksState, setLinksState] = useState<{ id: string | null; open: boolean }>({
    id: null,
    open: false,
  });
  const bodyRef = useRef<HTMLElement | null>(null);

  const { detail, loading, refreshing, error, retry } = useDocumentDetail({
    docId: selectedDocId,
    revision,
  });

  const summaryOpen = summaryState.id === selectedNode?.id ? summaryState.open : false;
  const showAllLinks = linksState.id === selectedNode?.id ? linksState.open : false;

  useEffect(() => {
    bodyRef.current?.scrollTo({ top: 0 });
  }, [selectedNode?.id]);

  useEffect(() => {
    if (!focusChunkId || !detail) return;
    const node = bodyRef.current?.querySelector(`[data-chunk="${focusChunkId}"]`);
    node?.scrollIntoView({ block: "center", behavior: "smooth" });
  }, [focusChunkId, detail]);

  const connectedDocs = useMemo(() => {
    if (!selectedNode || !isEntity) return [];
    const ids = neighborMap.get(selectedNode.id);
    if (!ids) return [];
    return Array.from(ids)
      .map((id) => graphNodes.find((node) => node.id === id))
      .filter((node): node is WorkspaceNode => node?.kind === "document");
  }, [selectedNode, isEntity, neighborMap, graphNodes]);

  if (!selectedNode) {
    return (
      <div className="inspector">
        <div className="inspector-head">
          <div className="inspector-head-main">
            <span className="inspector-title">Inspector</span>
            <span className="badge">Idle</span>
          </div>
        </div>
        <article className="inspector-body" ref={bodyRef}>
          <Overview stats={stats} />
        </article>
      </div>
    );
  }

  const documentInfo: DocumentSummary | null = detail?.document || null;
  const summary = cleanSummary(documentInfo?.summary || selectedNode.summary || "");
  const topics = tidyTopics(detail?.topics?.length ? detail.topics : selectedNode.topics || []);
  const related: RelatedDocument[] = detail?.related || [];
  const actions: ActionView[] = detail?.action_items || [];
  const chunks = detail?.chunks || [];
  const enriching = Boolean(documentInfo?.enriching);
  const visibleRelated = showAllLinks ? related : related.slice(0, 4);
  const title = documentInfo?.title || selectedNode.label || selectedNode.name || "Untitled";
  const path = documentInfo?.file_path || selectedNode.path || "";

  return (
    <div className="inspector">
      <div className="inspector-head">
        <div className="inspector-head-main">
          <span style={{ display: "inline-flex", color: isEntity ? "var(--verdigris)" : getExtColor(selectedNode.ext) }}>
            <FileIcon ext={selectedNode.ext} kind={selectedNode.kind} size={16} />
          </span>
          <span className="inspector-title">{title}</span>
          {isEntity && <span className="badge">{selectedNode.entityType || "entity"}</span>}
          {!isEntity && documentInfo?.status && <span className="badge">{documentInfo.status}</span>}
          {!isEntity && selectedDocId && path.startsWith("file://") && (
            <a
              className="open-file-btn"
              href={documentFileUrl(selectedDocId)}
              target="_blank"
              rel="noreferrer"
              title="Open original file"
            >
              <IconArrowUpRight size={10} />
              Open
            </a>
          )}
          <button
            type="button"
            className="panel-icon-btn"
            title="Locate in graph"
            aria-label="Locate in graph"
            onClick={() => onLocate?.(selectedNode.id)}
          >
            <IconFit size={13} />
          </button>
          <button type="button" className="panel-icon-btn" onClick={onClose} aria-label="Close details">
            <IconClose size={14} />
          </button>
        </div>
        <div className="inspector-sub">
          <span>{isEntity ? "Entity" : path || "Document"}</span>
          {documentInfo?.collection_label && (
            <span
              className="badge"
              style={{ color: getCollectionColor(documentInfo.collection_label) ?? undefined }}
            >
              {documentInfo.collection_label}
            </span>
          )}
          {refreshing && <span style={{ marginLeft: "auto", color: "var(--brass)" }}>Updating…</span>}
        </div>
        {refreshing && <div className="refresh-line" />}
      </div>

      <article className="inspector-body" ref={bodyRef} aria-busy={loading || refreshing}>
        {isEntity ? (
          <Section num="01" label="Entity">
            <div className="meta-row">
              <span className="meta-key">Type</span>
              <span className="meta-val">{selectedNode.entityType || "unknown"}</span>
            </div>
            <div className="meta-row">
              <span className="meta-key">Mentions</span>
              <span className="meta-val">{selectedNode.degree ?? connectedDocs.length}</span>
            </div>
          </Section>
        ) : loading && !detail ? (
          <Section num="01" label="Summary">
            <div className="reading-label">Reading document…</div>
            <SkeletonBlock rows={3} />
          </Section>
        ) : error && !detail ? (
          <Section num="01" label="Summary">
            <div className="empty-note">Couldn't load this document.</div>
            <button type="button" className="retry-btn" onClick={retry}>
              Retry
            </button>
          </Section>
        ) : (
          <>
            <Section num="01" label="Summary">
              {summary ? (
                <>
                  <div className={`insp-summary ${summaryOpen ? "" : "clamp"}`}>{summary}</div>
                  {summary.length > 320 && (
                    <button
                      type="button"
                      className="text-btn"
                      onClick={() => setSummaryState({ id: selectedNode.id, open: !summaryOpen })}
                    >
                      {summaryOpen ? "Less" : "More"}
                    </button>
                  )}
                </>
              ) : (
                <div className="empty-note">{enriching ? "Mapping connections…" : "No summary available."}</div>
              )}
            </Section>

            <Section num="02" label="Themes">
              {topics.length > 0 ? (
                <div className="chip-row">
                  {topics.map((topic) => (
                    <span key={topic} className="chip" style={{ textTransform: "capitalize" }}>
                      {topic}
                    </span>
                  ))}
                </div>
              ) : (
                <div className="empty-note mono">{enriching ? "Classifying…" : "No themes yet."}</div>
              )}
            </Section>
          </>
        )}

        {!isEntity && detail && (
          <>
            <Section num="03" label={`Connections${related.length > 0 || !enriching ? ` (${related.length})` : ""}`}>
              {related.length === 0 ? (
                enriching ? (
                  <>
                    <div className="empty-note mono">Mapping connections…</div>
                    <SkeletonBlock rows={2} />
                  </>
                ) : (
                  <div className="empty-note">Nothing linked yet.</div>
                )
              ) : (
                <>
                  {visibleRelated.map((item) => {
                    const why = item.why_related;
                    const sharedTopics = Array.isArray(why?.shared_topics) ? why.shared_topics.slice(0, 3) : [];
                    return (
                      <div key={item.doc_id} className="related-block">
                        <button
                          type="button"
                          className="link-row"
                          onClick={() => onOpenDocument?.(item.doc_id, null)}
                        >
                          <FileIcon ext={(item.file_name || "").split(".").pop()} size={13} />
                          <span style={{ minWidth: 0 }}>
                            <span className="link-title">{item.title || item.file_name}</span>
                            {reasonFor(why) && <span className="link-why">{reasonFor(why)}</span>}
                            {sharedTopics.length > 0 && (
                              <span className="link-chips">
                                {sharedTopics.map((topic) => (
                                  <span key={topic} className="chip">
                                    {topic}
                                  </span>
                                ))}
                              </span>
                            )}
                          </span>
                          <span className="link-arrow">
                            <IconArrowUpRight size={12} />
                          </span>
                        </button>
                        {Array.isArray(item.evidence) && item.evidence.length > 0 && (
                          <details className="evidence">
                            <summary>Evidence</summary>
                            {item.evidence.slice(0, 2).map((evidence) => (
                              <blockquote key={`${evidence.id}-${evidence.chunk_id}`}>
                                <button
                                  type="button"
                                  className="also-link"
                                  onClick={() => onOpenDocument?.(item.doc_id, evidence.chunk_id)}
                                >
                                  <span className="mono" style={{ color: "var(--brass)" }}>
                                    {evidence.id}
                                  </span>
                                  <span>“{evidence.quote}”</span>
                                </button>
                              </blockquote>
                            ))}
                          </details>
                        )}
                      </div>
                    );
                  })}
                  {related.length > 4 && (
                    <button
                      type="button"
                      className="text-btn"
                      onClick={() => setLinksState({ id: selectedNode.id, open: !showAllLinks })}
                    >
                      {showAllLinks ? "Show less" : `Show ${related.length - 4} more`}
                    </button>
                  )}
                </>
              )}
            </Section>

            <Section num="04" label={`Open actions${actions.length > 0 || !enriching ? ` (${actions.length})` : ""}`}>
              {actions.length === 0 ? (
                enriching ? (
                  <>
                    <div className="empty-note mono">Scanning for actions…</div>
                    <SkeletonBlock rows={1} />
                  </>
                ) : (
                  <div className="empty-note">No open actions.</div>
                )
              ) : (
                actions.map((action) => (
                  <button
                    key={action.id}
                    type="button"
                    className="action-item"
                    onClick={() => onOpenDocument?.(action.doc_id, action.chunk_id)}
                  >
                    <span className="action-dot" />
                    <span>
                      <span className="action-copy">{action.text}</span>
                      <span className="action-line-meta">
                        {action.kind}
                        {action.due_date ? ` · due ${action.due_date}` : ""}
                        {action.owner ? ` · ${action.owner}` : ""}
                      </span>
                    </span>
                  </button>
                ))
              )}
            </Section>

            <details className="passages" open={focusChunkId ? true : undefined}>
              <summary>
                <span className="num">05</span>
                Passages{chunks.length > 0 || !enriching ? ` (${chunks.length})` : ""}
              </summary>
              {chunks.length === 0 ? (
                enriching ? (
                  <SkeletonBlock rows={1} />
                ) : (
                  <div className="empty-note" style={{ marginTop: 8 }}>
                    No passages stored.
                  </div>
                )
              ) : (
                chunks.map((chunk) => {
                  const focused = focusChunkId && chunk.id === focusChunkId;
                  return (
                    <div key={chunk.id} className={`passage ${focused ? "focus" : ""}`} data-chunk={chunk.id}>
                      <div className="passage-head">
                        <span>#{chunk.chunk_index}</span>
                        {chunk.section_path.length > 0 && <span>{chunk.section_path.join(" › ")}</span>}
                        {chunk.page_start != null && (
                          <span>
                            p.{chunk.page_start}
                            {chunk.page_end != null && chunk.page_end !== chunk.page_start
                              ? `–${chunk.page_end}`
                              : ""}
                          </span>
                        )}
                      </div>
                      <button
                        type="button"
                        className="passage-text"
                        style={{ background: "none", border: 0, padding: 0, textAlign: "left", cursor: "pointer" }}
                        onClick={() => {
                          if (selectedDocId) onFocusChunk?.(selectedDocId, chunk.id);
                        }}
                      >
                        {cleanSummary(chunk.text)}
                      </button>
                    </div>
                  );
                })
              )}
            </details>

            <details className="passages">
              <summary>
                <span className="num">06</span>
                Metadata
              </summary>
              <div style={{ marginTop: 8 }}>
                <div className="meta-row">
                  <span className="meta-key">Path</span>
                  <span className="meta-val">{path || "—"}</span>
                </div>
                <div className="meta-row">
                  <span className="meta-key">Modality</span>
                  <span className="meta-val">{documentInfo?.modality || selectedNode.modality || "—"}</span>
                </div>
                <div className="meta-row">
                  <span className="meta-key">Chunks</span>
                  <span className="meta-val">{enriching ? "—" : (documentInfo?.num_chunks ?? chunks.length)}</span>
                </div>
                <div className="meta-row">
                  <span className="meta-key">Updated</span>
                  <span className="meta-val">{relativeTime(documentInfo?.updated_at)}</span>
                </div>
                <div className="meta-row">
                  <span className="meta-key">Version</span>
                  <span className="meta-val">{documentInfo?.version ?? "—"}</span>
                </div>
              </div>
            </details>
          </>
        )}

        {isEntity && (
          <Section num="02" label={`Mentioned in (${connectedDocs.length})`}>
            {connectedDocs.length === 0 ? (
              <div className="empty-note">No connected documents.</div>
            ) : (
              connectedDocs.map((node) => (
                <button key={node.id} type="button" className="link-row" onClick={() => onSelectNode?.(node)}>
                  <FileIcon ext={node.ext} size={13} />
                  <span className="link-title">{node.label}</span>
                  <span className="link-arrow">
                    <IconArrowUpRight size={12} />
                  </span>
                </button>
              ))
            )}
          </Section>
        )}
      </article>
    </div>
  );
}
