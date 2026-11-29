import { useEffect, useMemo, useRef, useState } from "react";
import { IconArrowUpRight, IconClose, IconSearch } from "./icons";
import FileIcon from "./FileIcon";
import { getExtColor } from "../data/theme";

export default function SearchBar({ onSelectNode, onSearch, graphNodes = [] }) {
  const [query, setQuery] = useState("");
  const [isFocused, setIsFocused] = useState(false);
  const [selectedIdx, setSelectedIdx] = useState(0);
  const inputRef = useRef(null);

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

  const close = () => {
    setIsFocused(false);
    inputRef.current?.blur();
  };

  const commitSelection = (node) => {
    onSelectNode?.(node);
    setQuery("");
    close();
  };

  const runSearch = () => {
    if (!query.trim()) return;
    onSearch?.(query.trim());
    close();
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
      if (suggestions.length > 0 && suggestions[selectedIdx]) commitSelection(suggestions[selectedIdx]);
      else if (query.trim()) runSearch();
    } else if (e.key === "Escape") {
      e.preventDefault();
      setQuery("");
      close();
    }
  };

  const showDropdown = isFocused && query.trim().length > 0;

  return (
    <div className="search">
      <div className="search-bar">
        <IconSearch size={14} />
        <input
          ref={inputRef}
          type="text"
          placeholder="Search or ask…"
          value={query}
          onChange={(e) => {
            setQuery(e.target.value);
            setSelectedIdx(0);
          }}
          onFocus={() => setIsFocused(true)}
          onBlur={() => setTimeout(() => setIsFocused(false), 160)}
          onKeyDown={handleKeyDown}
          aria-label="Search documents"
        />
        {query ? (
          <button
            type="button"
            className="search-clear"
            onClick={() => {
              setQuery("");
              inputRef.current?.focus();
            }}
            aria-label="Clear search"
          >
            <IconClose size={12} />
          </button>
        ) : (
          <span className="search-shortcut">Ctrl K</span>
        )}
      </div>

      {showDropdown && (
        <div className="search-dropdown" role="listbox">
          {suggestions.map((node, i) => (
            <button
              key={node.id}
              type="button"
              role="option"
              aria-selected={i === selectedIdx}
              className={`search-row ${i === selectedIdx ? "active" : ""}`}
              onMouseEnter={() => setSelectedIdx(i)}
              onMouseDown={(e) => {
                e.preventDefault();
                commitSelection(node);
              }}
            >
              <span style={{ color: getExtColor(node.ext), display: "inline-flex" }}>
                <FileIcon ext={node.ext} kind={node.kind} />
              </span>
              <span className="tree-name" style={{ color: "inherit" }}>
                {node.label || node.name}
              </span>
              <span className="search-row-meta">
                {node.kind === "entity" ? node.entityType || "entity" : node.collectionLabel || node.modality || "document"}
              </span>
            </button>
          ))}

          <button
            type="button"
            className="search-row ask"
            onMouseDown={(e) => {
              e.preventDefault();
              runSearch();
            }}
          >
            <IconArrowUpRight size={13} />
            Ask “{query.trim()}”
            <span className="search-row-meta">Enter</span>
          </button>
        </div>
      )}
    </div>
  );
}
