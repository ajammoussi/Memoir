import { useState, useEffect, useRef, useMemo } from "react";
import { COLORS, getExtColor, getExtIcon } from "../data/theme";

function nodeIcon(node) {
  return node.kind === "entity" ? "✦" : getExtIcon(node.ext);
}

function nodeColor(node) {
  return node.kind === "entity" ? COLORS.accentCyan : getExtColor(node.ext);
}

export default function SearchBar({ onSelectNode, onSearch, graphNodes = [] }) {
  const [query, setQuery] = useState("");
  const [isFocused, setIsFocused] = useState(false);
  const [selectedIdx, setSelectedIdx] = useState(0);
  const inputRef = useRef(null);

  // Ctrl/Cmd+K focuses search; Escape clears and closes.
  useEffect(() => {
    const onKey = (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        inputRef.current?.focus();
        inputRef.current?.select();
      }
      if (e.key === "Escape") {
        setQuery("");
        setIsFocused(false);
        inputRef.current?.blur();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  // Suggestions come from backend node labels only.
  const suggestions = useMemo(() => {
    const needle = query.trim().toLowerCase();
    if (!needle) return [];
    return graphNodes
      .filter((node) => {
        const label = (node.label || node.name || "").toLowerCase();
        const topics = Array.isArray(node.topics) ? node.topics.join(" ").toLowerCase() : "";
        const collection = (node.collectionLabel || "").toLowerCase();
        return label.includes(needle) || topics.includes(needle) || collection.includes(needle);
      })
      .slice(0, 8);
  }, [query, graphNodes]);

  const commitSelection = (node) => {
    onSelectNode?.(node);
    setQuery("");
    setIsFocused(false);
    inputRef.current?.blur();
  };

  const runSearch = () => {
    if (!query.trim()) return;
    onSearch?.(query.trim());
    setIsFocused(false);
    inputRef.current?.blur();
  };

  const handleKeyDown = (e) => {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setSelectedIdx((i) => Math.min(i + 1, Math.max(0, suggestions.length - 1)));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setSelectedIdx((i) => Math.max(i - 1, 0));
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (suggestions.length > 0 && suggestions[selectedIdx]) {
        commitSelection(suggestions[selectedIdx]);
      } else if (query.trim()) {
        runSearch();
      }
    } else if (e.key === "Escape") {
      e.preventDefault();
      setQuery("");
      setIsFocused(false);
      inputRef.current?.blur();
    }
  };

  const showDropdown = isFocused && query.trim().length > 0;

  return (
    <div style={styles.wrapper}>
      <div
        style={{
          ...styles.bar,
          borderColor: isFocused ? COLORS.borderFocus : COLORS.border,
          boxShadow: isFocused ? `0 0 20px ${COLORS.accent}22, 0 4px 24px #00000066` : "0 4px 24px #00000044",
        }}
      >
        <span style={styles.icon}>🔍</span>
        <input
          ref={inputRef}
          type="text"
          placeholder='Search documents or ask a question…   (Ctrl+K)'
          value={query}
          onChange={(e) => {
            setQuery(e.target.value);
            setSelectedIdx(0);
          }}
          onFocus={() => setIsFocused(true)}
          onBlur={() => setTimeout(() => setIsFocused(false), 180)}
          onKeyDown={handleKeyDown}
          style={styles.input}
          aria-label="Search documents"
        />
        {query && (
          <button
            type="button"
            style={styles.clearBtn}
            onClick={() => {
              setQuery("");
              inputRef.current?.focus();
            }}
            aria-label="Clear search"
          >
            ✕
          </button>
        )}
      </div>

      {showDropdown && (
        <div style={styles.dropdown} role="listbox">
          {suggestions.map((node, i) => (
            <button
              key={node.id}
              type="button"
              role="option"
              aria-selected={i === selectedIdx}
              style={{
                ...styles.suggestion,
                background: i === selectedIdx ? COLORS.bgActive : "transparent",
              }}
              onMouseEnter={() => setSelectedIdx(i)}
              onMouseDown={(e) => {
                e.preventDefault();
                commitSelection(node);
              }}
            >
              <span style={{ marginRight: 6, fontSize: 13 }}>{nodeIcon(node)}</span>
              <span style={{ color: nodeColor(node), fontWeight: 500, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                {node.label || node.name}
              </span>
              <span style={styles.suggestionMeta}>
                {node.collectionLabel || node.modality || node.kind}
              </span>
            </button>
          ))}

          {query.trim().length > 1 && (
            <button
              type="button"
              style={{
                ...styles.suggestion,
                borderTop: `1px solid ${COLORS.border}`,
                color: COLORS.accent,
              }}
              onMouseDown={(e) => {
                e.preventDefault();
                runSearch();
              }}
            >
              <span style={{ marginRight: 6 }}>🧠</span>
              Semantic search: “{query.trim()}”
              <span style={styles.suggestionMeta}>Enter ↵</span>
            </button>
          )}
        </div>
      )}
    </div>
  );
}

const styles = {
  wrapper: {
    position: "absolute",
    bottom: 24,
    left: "50%",
    transform: "translateX(-50%)",
    width: "min(700px, 85%)",
    zIndex: 15,
  },
  bar: {
    display: "flex",
    alignItems: "center",
    gap: 12,
    background: `${COLORS.bgPanel}ee`,
    border: `1px solid ${COLORS.border}`,
    borderRadius: 14,
    padding: "14px 20px",
    backdropFilter: "blur(16px)",
    transition: "border-color 0.2s, box-shadow 0.2s",
  },
  icon: { fontSize: 18, flexShrink: 0, opacity: 0.6 },
  input: {
    flex: 1,
    background: "none",
    border: "none",
    outline: "none",
    color: COLORS.text,
    fontSize: 15,
    fontFamily: "'Inter', 'SF Pro', sans-serif",
  },
  clearBtn: {
    background: "none",
    border: "none",
    color: COLORS.textMuted,
    cursor: "pointer",
    fontSize: 14,
    padding: "4px 6px",
    borderRadius: 4,
    flexShrink: 0,
  },
  dropdown: {
    marginTop: 4,
    background: `${COLORS.bgPanel}f5`,
    border: `1px solid ${COLORS.border}`,
    borderRadius: 10,
    overflow: "hidden",
    backdropFilter: "blur(16px)",
    boxShadow: "0 8px 32px #00000066",
  },
  suggestion: {
    display: "flex",
    alignItems: "center",
    width: "100%",
    padding: "10px 20px",
    border: "none",
    background: "transparent",
    cursor: "pointer",
    fontSize: 14,
    color: COLORS.text,
    transition: "background 0.1s",
    textAlign: "left",
  },
  suggestionMeta: {
    marginLeft: "auto",
    fontSize: 11,
    color: COLORS.textMuted,
    paddingLeft: 12,
    flexShrink: 0,
  },
};
