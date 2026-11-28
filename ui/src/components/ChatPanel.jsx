import { useState, useRef, useEffect, useCallback } from "react";
import { COLORS } from "../data/theme";
import { sendChatMessage, fetchChatHistory, clearChat } from "../data/api";

const CITATION_RE = /(\[S\d+\]|\*\*[^*]+\*\*|`[^`]+`)/g;

function InlineText({ text, citations, onOpen }) {
  const parts = String(text ?? "").split(CITATION_RE).filter((part) => part !== "");
  return (
    <>
      {parts.map((part, index) => {
        if (/^\[S\d+\]$/.test(part)) {
          const id = part.slice(1, -1);
          const citation = citations?.find((c) => c.id === id);
          return (
            <button
              key={`${id}-${index}`}
              type="button"
              className="citation-chip"
              style={styles.citationChip}
              title={citation ? `${citation.title || citation.file_name}${citation.section ? ` › ${citation.section}` : ""}` : id}
              onClick={(e) => {
                e.stopPropagation();
                if (citation) onOpen?.(citation.doc_id, citation.chunk_id);
              }}
            >
              {id}
            </button>
          );
        }
        if (part.startsWith("**") && part.endsWith("**")) {
          return <strong key={index}>{part.slice(2, -2)}</strong>;
        }
        if (part.startsWith("`") && part.endsWith("`")) {
          return (
            <code key={index} style={styles.inlineCode}>
              {part.slice(1, -1)}
            </code>
          );
        }
        return <span key={index}>{part}</span>;
      })}
    </>
  );
}

function AnswerBody({ content, citations, onOpen }) {
  const lines = String(content ?? "").split("\n");
  return (
    <div style={styles.answerBody}>
      {lines.map((line, index) => {
        if (!line.trim()) return <div key={index} style={styles.answerGap} />;
        const heading = line.match(/^(#{1,6})\s+(.*)$/);
        if (heading) {
          return (
            <div key={index} style={{ ...styles.answerHeading, fontSize: heading[1].length <= 2 ? 14 : 13 }}>
              <InlineText text={heading[2]} citations={citations} onOpen={onOpen} />
            </div>
          );
        }
        const bullet = line.match(/^\s*[-*•]\s+(.*)$/);
        if (bullet) {
          return (
            <div key={index} style={styles.answerBullet}>
              <span style={styles.bulletDot}>•</span>
              <span>
                <InlineText text={bullet[1]} citations={citations} onOpen={onOpen} />
              </span>
            </div>
          );
        }
        const numbered = line.match(/^\s*(\d+\.)\s+(.*)$/);
        if (numbered) {
          return (
            <div key={index} style={styles.answerBullet}>
              <span style={styles.bulletDot}>{numbered[1]}</span>
              <span>
                <InlineText text={numbered[2]} citations={citations} onOpen={onOpen} />
              </span>
            </div>
          );
        }
        return (
          <div key={index} style={styles.answerParagraph}>
            <InlineText text={line} citations={citations} onOpen={onOpen} />
          </div>
        );
      })}
    </div>
  );
}

function confidenceColor(label) {
  if (label === "high") return COLORS.accentGreen;
  if (label === "medium") return COLORS.accentYellow;
  return COLORS.accentRed;
}

function RelatedCard({ related, onOpen }) {
  const why = related.why_related || {};
  const kinds = Array.isArray(why.kinds) ? why.kinds : [];
  return (
    <div style={styles.relatedCard}>
      <button
        type="button"
        style={styles.relatedTitleBtn}
        onClick={() => onOpen?.(related.doc_id, null)}
      >
        📄 {related.title || related.file_name}
      </button>
      {related.summary && <div style={styles.relatedSummary}>{related.summary}</div>}
      {why.explanation && (
        <div style={styles.relatedWhy}>
          <span style={styles.relatedWhyLabel}>Why related: </span>
          {why.explanation}
        </div>
      )}
      {why.usefulness && (
        <div style={styles.relatedUseful}>
          <span style={styles.relatedWhyLabel}>May help: </span>
          {why.usefulness}
        </div>
      )}
      {kinds.length > 0 && (
        <div style={styles.kindRow}>
          {kinds.map((kind) => (
            <span key={kind} style={styles.kindChip}>
              {kind}
            </span>
          ))}
          {typeof why.strength === "number" && (
            <span style={styles.kindStrength}>strength {why.strength.toFixed(2)}</span>
          )}
        </div>
      )}
      {Array.isArray(related.evidence) && related.evidence.length > 0 && (
        <div style={styles.evidenceList}>
          {related.evidence.slice(0, 2).map((item) => (
            <button
              key={`${item.id}-${item.chunk_id}`}
              type="button"
              style={styles.evidenceQuote}
              onClick={() => onOpen?.(related.doc_id, item.chunk_id)}
              title="Open this quote in the document"
            >
              <span style={styles.evidenceId}>{item.id}</span>
              “{item.quote}”
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

export default function ChatPanel({
  sessionId = "default",
  onClose,
  onSelectDocument,
  onHighlightGraph,
  width = 400,
}) {
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [historyLoading, setHistoryLoading] = useState(true);
  const [error, setError] = useState(null);
  const messagesEndRef = useRef(null);
  const inputRef = useRef(null);

  useEffect(() => {
    let cancelled = false;
    setHistoryLoading(true);
    fetchChatHistory(sessionId, 20)
      .then((response) => {
        if (cancelled) return;
        setMessages(Array.isArray(response?.messages) ? response.messages : []);
      })
      .catch(() => {
        if (!cancelled) setMessages([]);
      })
      .finally(() => {
        if (!cancelled) setHistoryLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [sessionId]);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, loading]);

  const handleOpenDocument = useCallback(
    (docId, chunkId) => {
      onSelectDocument?.(docId, chunkId ?? null);
    },
    [onSelectDocument]
  );

  const handleSend = async () => {
    const query = input.trim();
    if (!query || loading) return;

    const userMessage = { id: `local-${Date.now()}`, role: "user", content: query };
    setMessages((prev) => [...prev, userMessage]);
    setInput("");
    setLoading(true);
    setError(null);

    try {
      const response = await sendChatMessage(query, { sessionId, topK: 10 });
      const assistantMessage = {
        id: response.message_id,
        role: "assistant",
        content: response.answer,
        citations: response.citations || [],
        related: response.related_documents || [],
        confidence: response.confidence || null,
        warnings: response.warnings || [],
        graph: response.graph || null,
      };
      setMessages((prev) => [...prev, assistantMessage]);
      if (response.graph && onHighlightGraph) onHighlightGraph(response.graph);
      if (response.warnings?.length > 0) {
        setError(null);
      }
    } catch (err) {
      setError(err?.detail || err?.message || "Failed to get an answer");
    } finally {
      setLoading(false);
      inputRef.current?.focus();
    }
  };

  const handleKeyDown = (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  const handleClear = async () => {
    if (!window.confirm("Clear conversation history?")) return;
    try {
      await clearChat(sessionId);
      setMessages([]);
      setError(null);
      onHighlightGraph?.({ doc_ids: [], entity_ids: [] });
    } catch (err) {
      setError(err?.detail || err?.message || "Failed to clear conversation");
    }
  };

  return (
    <div style={{ ...styles.panel, width }}>
      <div style={styles.header}>
        <span style={styles.headerIcon}>💬</span>
        <span style={styles.headerTitle}>AI Chat</span>
        <button type="button" style={styles.iconBtn} onClick={handleClear} title="Clear conversation">
          🗑️
        </button>
        <button type="button" style={styles.iconBtn} onClick={onClose} aria-label="Close chat">
          ✕
        </button>
      </div>

      <div style={styles.messages} aria-live="polite">
        {historyLoading && messages.length === 0 && (
          <div style={styles.emptyState}>
            <span style={{ color: COLORS.textMuted, fontSize: 12 }}>Loading history…</span>
          </div>
        )}

        {!historyLoading && messages.length === 0 && (
          <div style={styles.emptyState}>
            <span style={{ fontSize: 36, opacity: 0.4 }}>💭</span>
            <span style={{ color: COLORS.textMuted, fontSize: 13 }}>
              Ask questions grounded in your workspace
            </span>
            <span style={{ color: COLORS.textFaint, fontSize: 11, textAlign: "center" }}>
              Every answer cites evidence and lists related documents.
            </span>
          </div>
        )}

        {messages.map((msg, i) => {
          const citations = Array.isArray(msg.citations) ? msg.citations : [];
          const related = Array.isArray(msg.related) ? msg.related : [];
          const warnings = Array.isArray(msg.warnings) ? msg.warnings : [];
          const confidence = msg.confidence;
          return (
            <div key={msg.id || `msg-${i}`} style={styles.messageWrapper}>
              <div style={{ ...styles.message, ...(msg.role === "user" ? styles.userMessage : styles.assistantMessage) }}>
                <div style={styles.messageRole}>{msg.role === "user" ? "You" : "Memoir"}</div>

                {msg.role === "user" ? (
                  <div style={styles.messageContent}>{msg.content}</div>
                ) : (
                  <>
                    <AnswerBody content={msg.content} citations={citations} onOpen={handleOpenDocument} />

                    {confidence?.label && (
                      <div style={styles.confidenceRow}>
                        <span
                          style={{
                            ...styles.confidenceBadge,
                            color: confidenceColor(confidence.label),
                            borderColor: `${confidenceColor(confidence.label)}66`,
                            background: `${confidenceColor(confidence.label)}18`,
                          }}
                        >
                          {confidence.label} confidence
                          {typeof confidence.score === "number" ? ` · ${(confidence.score * 100).toFixed(0)}%` : ""}
                        </span>
                      </div>
                    )}

                    {warnings.length > 0 && (
                      <div style={styles.warnings}>
                        {warnings.map((warning, wi) => (
                          <div key={wi} style={styles.warning}>⚠ {warning}</div>
                        ))}
                      </div>
                    )}

                    {related.length > 0 && (
                      <div style={styles.relatedSection}>
                        <div style={styles.sectionLabel}>Related workspace documents</div>
                        {related.map((item) => (
                          <RelatedCard key={item.doc_id} related={item} onOpen={handleOpenDocument} />
                        ))}
                      </div>
                    )}
                  </>
                )}
              </div>
            </div>
          );
        })}

        {loading && (
          <div style={styles.messageWrapper}>
            <div style={{ ...styles.message, ...styles.assistantMessage }}>
              <div style={styles.messageRole}>Memoir</div>
              <div style={styles.loadingIndicator}>
                <span style={styles.dot}>●</span>
                <span style={{ ...styles.dot, animationDelay: "0.2s" }}>●</span>
                <span style={{ ...styles.dot, animationDelay: "0.4s" }}>●</span>
              </div>
            </div>
          </div>
        )}

        {error && (
          <div style={styles.error}>
            <span style={{ marginRight: 6 }}>⚠️</span>
            {error}
          </div>
        )}

        <div ref={messagesEndRef} />
      </div>

      <div style={styles.inputArea}>
        <textarea
          ref={inputRef}
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={handleKeyDown}
          placeholder="Ask about your workspace… (Enter to send, Shift+Enter for a new line)"
          style={styles.input}
          rows={3}
          disabled={loading}
        />
        <button
          type="button"
          onClick={handleSend}
          disabled={!input.trim() || loading}
          style={{
            ...styles.sendBtn,
            opacity: !input.trim() || loading ? 0.5 : 1,
            cursor: !input.trim() || loading ? "not-allowed" : "pointer",
          }}
        >
          {loading ? "Thinking…" : "Send"}
        </button>
      </div>
    </div>
  );
}

const styles = {
  panel: {
    display: "flex",
    flexDirection: "column",
    height: "100%",
    background: COLORS.bgPanel,
    borderLeft: `1px solid ${COLORS.border}`,
  },
  header: {
    display: "flex",
    alignItems: "center",
    gap: 8,
    padding: "12px 14px",
    borderBottom: `1px solid ${COLORS.border}`,
  },
  headerIcon: { fontSize: 16 },
  headerTitle: { fontSize: 14, fontWeight: 600, color: COLORS.text, flex: 1 },
  iconBtn: {
    background: "none",
    border: "none",
    color: COLORS.textMuted,
    fontSize: 14,
    cursor: "pointer",
    padding: "2px 6px",
    borderRadius: 4,
  },
  messages: {
    flex: 1,
    overflowY: "auto",
    padding: "12px",
    display: "flex",
    flexDirection: "column",
    gap: 12,
  },
  emptyState: {
    display: "flex",
    flexDirection: "column",
    alignItems: "center",
    justifyContent: "center",
    gap: 8,
    height: "100%",
  },
  messageWrapper: { display: "flex", flexDirection: "column" },
  message: { padding: "10px 12px", borderRadius: 10, maxWidth: "92%" },
  userMessage: {
    alignSelf: "flex-end",
    background: `${COLORS.accent}22`,
    border: `1px solid ${COLORS.accent}44`,
  },
  assistantMessage: {
    alignSelf: "stretch",
    background: COLORS.bgActive,
    border: `1px solid ${COLORS.border}`,
  },
  messageRole: {
    fontSize: 10,
    fontWeight: 600,
    color: COLORS.textMuted,
    textTransform: "uppercase",
    letterSpacing: "0.05em",
    marginBottom: 6,
  },
  messageContent: {
    fontSize: 13,
    lineHeight: 1.6,
    color: COLORS.text,
    whiteSpace: "pre-wrap",
  },
  answerBody: { fontSize: 13, lineHeight: 1.6, color: COLORS.text },
  answerParagraph: { marginBottom: 6 },
  answerHeading: { fontWeight: 700, marginBottom: 6, marginTop: 4 },
  answerBullet: { display: "flex", gap: 6, marginBottom: 4, paddingLeft: 2 },
  bulletDot: { color: COLORS.accentCyan, flexShrink: 0, minWidth: 12 },
  answerGap: { height: 6 },
  inlineCode: {
    background: COLORS.bgInput,
    border: `1px solid ${COLORS.border}`,
    borderRadius: 4,
    padding: "0 4px",
    fontSize: 12,
    fontFamily: "Consolas, monospace",
  },
  citationChip: {
    display: "inline-flex",
    alignItems: "center",
    margin: "0 2px",
    padding: "1px 6px",
    borderRadius: 999,
    border: `1px solid ${COLORS.accent}66`,
    background: `${COLORS.accent}22`,
    color: COLORS.accentCyan,
    fontSize: 10,
    fontWeight: 600,
    cursor: "pointer",
    verticalAlign: "baseline",
  },
  confidenceRow: { marginTop: 10 },
  confidenceBadge: {
    display: "inline-block",
    padding: "2px 8px",
    borderRadius: 999,
    border: "1px solid",
    fontSize: 10,
    fontWeight: 600,
    textTransform: "capitalize",
  },
  warnings: { marginTop: 8, display: "flex", flexDirection: "column", gap: 4 },
  warning: { fontSize: 11, color: COLORS.accentYellow, lineHeight: 1.4 },
  relatedSection: {
    marginTop: 12,
    paddingTop: 10,
    borderTop: `1px solid ${COLORS.borderSubtle}`,
  },
  sectionLabel: {
    fontSize: 10,
    fontWeight: 600,
    color: COLORS.textMuted,
    textTransform: "uppercase",
    letterSpacing: "0.06em",
    marginBottom: 8,
  },
  relatedCard: {
    background: COLORS.bgInput,
    border: `1px solid ${COLORS.border}`,
    borderRadius: 8,
    padding: "8px 10px",
    marginBottom: 8,
  },
  relatedTitleBtn: {
    background: "none",
    border: "none",
    padding: 0,
    color: COLORS.accentCyan,
    fontSize: 12,
    fontWeight: 600,
    cursor: "pointer",
    textAlign: "left",
  },
  relatedSummary: {
    fontSize: 11,
    color: COLORS.textDim,
    lineHeight: 1.5,
    marginTop: 5,
  },
  relatedWhy: { fontSize: 11, color: COLORS.textMuted, lineHeight: 1.5, marginTop: 5 },
  relatedUseful: { fontSize: 11, color: COLORS.textMuted, lineHeight: 1.5, marginTop: 3 },
  relatedWhyLabel: { color: COLORS.textDim, fontWeight: 600 },
  kindRow: { display: "flex", flexWrap: "wrap", gap: 4, marginTop: 6, alignItems: "center" },
  kindChip: {
    fontSize: 9,
    color: COLORS.textDim,
    background: COLORS.bgActive,
    border: `1px solid ${COLORS.border}`,
    borderRadius: 999,
    padding: "1px 6px",
  },
  kindStrength: { fontSize: 9, color: COLORS.textFaint },
  evidenceList: { marginTop: 6, display: "flex", flexDirection: "column", gap: 4 },
  evidenceQuote: {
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
  },
  evidenceId: { color: COLORS.accentCyan, fontWeight: 600, marginRight: 4 },
  loadingIndicator: { display: "flex", gap: 6, alignItems: "center" },
  dot: {
    fontSize: 12,
    color: COLORS.accent,
    animation: "pulse 1.5s ease-in-out infinite",
  },
  error: {
    padding: "10px 12px",
    background: `${COLORS.accentRed}15`,
    border: `1px solid ${COLORS.accentRed}44`,
    borderRadius: 8,
    color: COLORS.accentRed,
    fontSize: 12,
    display: "flex",
    alignItems: "center",
  },
  inputArea: {
    padding: "12px",
    borderTop: `1px solid ${COLORS.border}`,
    display: "flex",
    flexDirection: "column",
    gap: 8,
  },
  input: {
    background: COLORS.bgInput,
    border: `1px solid ${COLORS.border}`,
    borderRadius: 8,
    padding: "10px 12px",
    color: COLORS.text,
    fontSize: 13,
    fontFamily: "inherit",
    resize: "none",
    outline: "none",
    transition: "border-color 0.2s",
  },
  sendBtn: {
    background: COLORS.accent,
    color: COLORS.bg,
    border: "none",
    borderRadius: 6,
    padding: "10px 16px",
    fontSize: 13,
    fontWeight: 600,
    cursor: "pointer",
    transition: "opacity 0.2s, transform 0.1s",
  },
};
