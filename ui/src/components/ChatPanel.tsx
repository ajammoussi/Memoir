import { useCallback, useEffect, useRef, useState } from "react";
import type { KeyboardEvent as ReactKeyboardEvent } from "react";
import type {
  ChatMessage,
  ChatMessageLike,
  ChatResponse,
  Citation,
  Confidence,
  GraphHighlightPayload,
  PendingMessage,
  RelatedDocument,
} from "../types";
import { clearChat, errorMessage, fetchChatHistory, streamChatMessage } from "../data/api";
import { IconClose, IconFile, IconSend, IconStop, IconTrash } from "./icons";

const CITATION_RE = /(\[S\d+\]|\*\*[^*]+\*\*|`[^`]+`)/g;

const PROMPTS = [
  "What changed after the pricing increase?",
  "Summarize the vendor agreement.",
  "Which open actions touch revenue?",
];

const WARNING_COPY: Record<string, string> = {
  weak_support: "Some sentences have limited support.",
  no_citations: "No citations were attached.",
  unknown_citations: "Some citations could not be resolved.",
  incomplete_answer: "The answer was cut short.",
  empty_workspace: "No documents are indexed yet.",
};

interface InlineTextProps {
  text: string;
  citations?: Citation[];
  onOpen?: (docId: string, chunkId: string | null) => void;
}

function InlineText({ text, citations, onOpen }: InlineTextProps) {
  const parts = String(text ?? "")
    .split(CITATION_RE)
    .filter((part) => part !== "");
  return (
    <>
      {parts.map((part, index) => {
        if (/^\[S\d+\]$/.test(part)) {
          const id = part.slice(1, -1);
          const citation = citations?.find((item) => item.id === id);
          return (
            <button
              key={`${id}-${index}`}
              type="button"
              className="citation-chip"
              title={
                citation
                  ? `${citation.title || citation.file_name}${citation.section ? ` › ${citation.section}` : ""}`
                  : id
              }
              onClick={(event) => {
                event.stopPropagation();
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
          return <code key={index}>{part.slice(1, -1)}</code>;
        }
        return <span key={index}>{part}</span>;
      })}
    </>
  );
}

interface AnswerBodyProps {
  content: string;
  citations?: Citation[];
  onOpen?: (docId: string, chunkId: string | null) => void;
}

function AnswerBody({ content, citations, onOpen }: AnswerBodyProps) {
  const lines = String(content ?? "").split("\n");
  return (
    <div className="answer-body">
      {lines.map((line, index) => {
        if (!line.trim()) return <div key={index} style={{ height: 7 }} />;
        if (/^\s*[-*_]{3,}\s*$/.test(line)) return <hr key={index} className="answer-rule" />;
        const heading = line.match(/^(#{1,6})\s+(.*)$/);
        if (heading) {
          return (
            <p key={index}>
              <strong>
                <InlineText text={heading[2] ?? ""} citations={citations} onOpen={onOpen} />
              </strong>
            </p>
          );
        }
        const bullet = line.match(/^\s*[-*•]\s+(.*)$/);
        if (bullet) {
          return (
            <div key={index} style={{ display: "flex", gap: 7, marginBottom: 3 }}>
              <span style={{ color: "var(--brass-2)" }}>–</span>
              <span>
                <InlineText text={bullet[1] ?? ""} citations={citations} onOpen={onOpen} />
              </span>
            </div>
          );
        }
        const numbered = line.match(/^\s*(\d+\.)\s+(.*)$/);
        if (numbered) {
          return (
            <div key={index} style={{ display: "flex", gap: 7, marginBottom: 3 }}>
              <span className="mono" style={{ color: "var(--brass-2)", fontSize: 11 }}>
                {numbered[1]}
              </span>
              <span>
                <InlineText text={numbered[2] ?? ""} citations={citations} onOpen={onOpen} />
              </span>
            </div>
          );
        }
        return (
          <p key={index}>
            <InlineText text={line} citations={citations} onOpen={onOpen} />
          </p>
        );
      })}
    </div>
  );
}

function warningLines(warnings?: string[]): string[] {
  const lines: string[] = [];
  for (const warning of warnings ?? []) {
    if (warning.startsWith("weak:")) continue;
    const copy = WARNING_COPY[warning];
    if (copy && !lines.includes(copy)) lines.push(copy);
  }
  return lines;
}

function confidenceColor(label: Confidence["label"]): string {
  if (label === "high") return "var(--success)";
  if (label === "medium") return "var(--brass)";
  return "var(--danger)";
}

function normalizeMessage(message: ChatMessageLike): ChatMessage {
  return {
    id:
      message.id ||
      message.message_id ||
      `msg-${Date.now()}-${Math.random().toString(16).slice(2)}`,
    role: message.role || "assistant",
    content: message.content ?? message.answer ?? "",
    citations: Array.isArray(message.citations) ? message.citations : [],
    related: Array.isArray(message.related)
      ? message.related
      : Array.isArray(message.related_documents)
        ? message.related_documents
        : [],
    confidence: message.confidence || null,
    warnings: Array.isArray(message.warnings) ? message.warnings : [],
    graph: message.graph || null,
  };
}

function StageLine({ stage }: { stage: string }) {
  const text = stage === "writing" ? "Writing" : "Searching the archive";
  return (
    <div className="stream-stage">
      {text}
      <span className="ellipsis">
        <span>.</span>
        <span>.</span>
        <span>.</span>
      </span>
    </div>
  );
}

interface ChatPanelProps {
  sessionId?: string;
  onSelectDocument?: (docId: string, chunkId: string | null) => void;
  onHighlightGraph?: (payload: GraphHighlightPayload) => void;
  onClose?: () => void;
}

export default function ChatPanel({
  sessionId = "default",
  onSelectDocument,
  onHighlightGraph,
  onClose,
}: ChatPanelProps) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [pending, setPending] = useState<PendingMessage | null>(null);
  const [historyLoading, setHistoryLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [clearArmed, setClearArmed] = useState(false);
  const pendingRef = useRef<PendingMessage | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const stickRef = useRef(true);
  const lastQueryRef = useRef("");
  const inputRef = useRef<HTMLTextAreaElement | null>(null);
  const clearTimerRef = useRef<number | undefined>(undefined);

  const pendingText = useCallback(() => pendingRef.current?.content ?? "", []);

  const updatePending = useCallback(
    (updater: PendingMessage | null | ((previous: PendingMessage | null) => PendingMessage | null)) => {
      const previous = pendingRef.current;
      const next = typeof updater === "function" ? updater(previous) : updater;
      pendingRef.current = next;
      setPending(next);
    },
    []
  );

  useEffect(() => {
    let cancelled = false;
    setHistoryLoading(true);
    fetchChatHistory(sessionId, 20)
      .then((response) => {
        if (cancelled) return;
        setMessages((response.messages ?? []).map(normalizeMessage));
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
    if (!stickRef.current) return;
    const element = scrollRef.current;
    if (element) element.scrollTop = element.scrollHeight;
  }, [messages, pending]);

  useEffect(() => {
    const element = inputRef.current;
    if (!element) return;
    element.style.height = "auto";
    element.style.height = `${Math.min(element.scrollHeight, 120)}px`;
  }, [input]);

  useEffect(
    () => () => {
      abortRef.current?.abort();
      clearTimeout(clearTimerRef.current);
    },
    []
  );

  const openCitation = useCallback(
    (docId: string, chunkId: string | null) => {
      onSelectDocument?.(docId, chunkId);
    },
    [onSelectDocument]
  );

  const send = async (rawQuery?: string) => {
    const query = String(rawQuery ?? input).trim();
    if (!query || pendingRef.current) return;
    const userMessage: ChatMessage = {
      id: `local-${Date.now()}`,
      role: "user",
      content: query,
      citations: [],
      related: [],
      confidence: null,
      warnings: [],
      graph: null,
    };
    setMessages((previous) => [...previous, userMessage]);
    setInput("");
    setError(null);
    lastQueryRef.current = query;
    stickRef.current = true;
    updatePending({ content: "", stage: "searching" });

    const controller = new AbortController();
    abortRef.current = controller;

    try {
      const response: ChatResponse = await streamChatMessage(query, {
        sessionId,
        topK: 10,
        signal: controller.signal,
        onStage: (stage) =>
          updatePending((previous) => (previous ? { ...previous, stage } : previous)),
        onToken: (text) =>
          updatePending((previous) =>
            previous ? { ...previous, content: previous.content + text } : previous
          ),
        onReset: () =>
          updatePending((previous) => (previous ? { ...previous, content: "" } : previous)),
      });
      const assistantMessage = normalizeMessage(response);
      setMessages((previous) => [...previous, assistantMessage]);
      updatePending(null);
      if (assistantMessage.graph) onHighlightGraph?.(assistantMessage.graph);
    } catch (err: unknown) {
      if (err instanceof Error && err.name === "AbortError") {
        const partial = pendingText();
        if (partial.trim()) {
          setMessages((previous) => [
            ...previous,
            {
              id: `stopped-${Date.now()}`,
              role: "assistant",
              content: partial,
              citations: [],
              related: [],
              confidence: null,
              warnings: [],
              graph: null,
              stopped: true,
            },
          ]);
        }
        updatePending(null);
      } else {
        const partial = pendingText();
        if (partial.trim()) {
          setMessages((previous) => [
            ...previous,
            {
              id: `partial-${Date.now()}`,
              role: "assistant",
              content: partial,
              citations: [],
              related: [],
              confidence: null,
              warnings: [],
              graph: null,
            },
          ]);
        }
        updatePending(null);
        setError(errorMessage(err, "Couldn't answer that. Try again."));
      }
    } finally {
      abortRef.current = null;
      inputRef.current?.focus();
    }
  };

  const stop = () => {
    abortRef.current?.abort();
  };

  const handleKeyDown = (event: ReactKeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      void send();
    }
  };

  const armClear = () => {
    if (!clearArmed) {
      setClearArmed(true);
      clearTimeout(clearTimerRef.current);
      clearTimerRef.current = window.setTimeout(() => setClearArmed(false), 3000);
      return;
    }
    clearTimeout(clearTimerRef.current);
    setClearArmed(false);
    abortRef.current?.abort();
    clearChat(sessionId)
      .then(() => {
        setMessages([]);
        updatePending(null);
        setError(null);
        onHighlightGraph?.({ highlight: { doc_ids: [], entity_ids: [] } });
      })
      .catch((err: unknown) =>
        setError(errorMessage(err, "Failed to clear conversation."))
      );
  };

  const loading = Boolean(pending);
  const showEmpty = !historyLoading && messages.length === 0 && !pending;

  return (
    <section className="chat" aria-label="Chat">
      <div className="panel-head">
        <span className="panel-title">Memoir</span>
        <span className="panel-sub">Grounded in this workspace</span>
        <div className="panel-actions">
          <button
            type="button"
            className="panel-icon-btn"
            title={clearArmed ? "Click again to clear" : "Clear conversation"}
            aria-label="Clear conversation"
            onClick={armClear}
          >
            {clearArmed ? (
              <span className="mono" style={{ fontSize: 9, color: "var(--danger)" }}>
                Clear?
              </span>
            ) : (
              <IconTrash size={13} />
            )}
          </button>
          {onClose && (
            <button
              type="button"
              className="panel-icon-btn"
              title="Close chat"
              aria-label="Close chat"
              onClick={onClose}
            >
              <IconClose size={14} />
            </button>
          )}
        </div>
      </div>

      <div
        className="chat-messages"
        ref={scrollRef}
        aria-live="polite"
        onScroll={(event) => {
          const element = event.currentTarget;
          stickRef.current = element.scrollHeight - element.scrollTop - element.clientHeight < 80;
        }}
      >
        {historyLoading && messages.length === 0 && <div className="chat-loading">Reading history…</div>}

        {showEmpty && (
          <div className="chat-empty">
            <h3>Ask anything about this workspace.</h3>
            <p>Every answer stays tied to the documents behind it.</p>
            <div className="prompt-list">
              {PROMPTS.map((prompt) => (
                <button key={prompt} type="button" className="prompt-btn" onClick={() => void send(prompt)}>
                  {prompt}
                </button>
              ))}
            </div>
          </div>
        )}

        {messages.map((message) => {
          if (message.role === "user") {
            return (
              <div key={message.id} className="msg-user">
                {message.content}
              </div>
            );
          }
          const citations = Array.isArray(message.citations) ? message.citations : [];
          const related: RelatedDocument[] = Array.isArray(message.related) ? message.related : [];
          const notes = warningLines(message.warnings);
          const confidence = message.confidence;
          return (
            <div key={message.id} className="msg-assistant">
              <div className="msg-role">MEMOIR</div>
              <AnswerBody content={message.content} citations={citations} onOpen={openCitation} />
              {confidence?.label && (
                <div className="confidence-line">
                  <span
                    className="confidence-dot"
                    style={{ background: confidenceColor(confidence.label) }}
                  />
                  <span style={{ textTransform: "capitalize" }}>{confidence.label} confidence</span>
                  {typeof confidence.score === "number" && (
                    <span>· {Math.round(confidence.score * 100)}%</span>
                  )}
                </div>
              )}
              {notes.length > 0 && (
                <details className="notes">
                  <summary>Notes</summary>
                  <ul>
                    {notes.map((note) => (
                      <li key={note}>{note}</li>
                    ))}
                  </ul>
                </details>
              )}
              {related.length > 0 && (
                <div className="also-relevant">
                  <span>Also relevant</span>
                  {related.slice(0, 3).map((item) => (
                    <button
                      key={item.doc_id || item.file_name}
                      type="button"
                      className="also-link"
                      onClick={() => openCitation(item.doc_id, null)}
                    >
                      <IconFile size={11} />
                      {item.file_name || item.title}
                    </button>
                  ))}
                </div>
              )}
              {message.stopped && <span className="stopped-tag">Stopped</span>}
            </div>
          );
        })}

        {pending && (
          <div className="msg-assistant">
            <div className="msg-role">MEMOIR</div>
            {pending.content ? (
              <>
                <AnswerBody content={pending.content} citations={[]} onOpen={openCitation} />
                <span className="caret" />
              </>
            ) : (
              <StageLine stage={pending.stage} />
            )}
          </div>
        )}

        {error && (
          <div className="chat-error">
            {error}
            {lastQueryRef.current && (
              <button type="button" onClick={() => void send(lastQueryRef.current)}>
                Retry
              </button>
            )}
          </div>
        )}
      </div>

      <div className="composer">
        <div className="composer-box">
          <textarea
            ref={inputRef}
            rows={1}
            value={input}
            onChange={(event) => setInput(event.target.value)}
            onKeyDown={handleKeyDown}
            placeholder="Ask your workspace…"
            aria-label="Ask your workspace"
          />
          {loading ? (
            <button type="button" className="stop-btn" onClick={stop} title="Stop" aria-label="Stop">
              <IconStop size={13} />
            </button>
          ) : (
            <button
              type="button"
              className="send-btn"
              onClick={() => void send()}
              disabled={!input.trim()}
              title="Send"
              aria-label="Send"
            >
              <IconSend size={14} />
            </button>
          )}
        </div>
        {pending && (
          <div className="mono" style={{ marginTop: 5, fontSize: 9, color: "var(--faint)" }}>
            {pending.stage === "writing" ? "Writing from evidence" : "Searching your workspace"}
          </div>
        )}
      </div>
    </section>
  );
}
