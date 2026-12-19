import type { HealthStatus, WorkspaceNode } from "../types";
import SearchBar from "./SearchBar";
import { IconChat, IconPlus, MemoirMark } from "./icons";
import { relativeTime } from "../data/theme";

interface HealthPillProps {
  health: HealthStatus | null;
}

function HealthPill({ health }: HealthPillProps) {
  const up = (value: boolean | undefined) => value === true;
  const worker = health?.worker_last_seen ? relativeTime(health.worker_last_seen) : "worker —";
  return (
    <span
      className="health-pill"
      title={
        health
          ? `postgres ${up(health.postgres) ? "up" : "down"} · qdrant ${up(health.qdrant) ? "up" : "down"} · ollama ${up(health.ollama) ? "up" : "down"}`
          : "Backend unreachable"
      }
    >
      <span className="health-dots">
        <span className={`health-dot ${up(health?.postgres) ? "ok" : "bad"}`} />
        <span className={`health-dot ${up(health?.qdrant) ? "ok" : "bad"}`} />
        <span className={`health-dot ${up(health?.ollama) ? "ok" : "bad"}`} />
      </span>
      {worker}
    </span>
  );
}

interface TopBarProps {
  onSearch: (query: string) => void;
  onSelectNode: (node: WorkspaceNode, chunkId?: string | null) => void;
  graphNodes?: WorkspaceNode[];
  onAddSource: () => void;
  onToggleChat: () => void;
  chatOpen: boolean;
  health?: HealthStatus | null;
}

export default function TopBar({
  onSearch,
  onSelectNode,
  graphNodes = [],
  onAddSource,
  onToggleChat,
  chatOpen,
  health = null,
}: TopBarProps) {
  return (
    <header className="topbar">
      <div className="brand">
        <MemoirMark size={20} />
        <span className="brand-word">Memoir</span>
      </div>
      <span className="topbar-divider" />
      <span className="crumbs">
        Workspace <span aria-hidden="true">/</span> <b>Personal</b>
      </span>
      <div className="topbar-search">
        <SearchBar onSearch={onSearch} onSelectNode={onSelectNode} graphNodes={graphNodes} />
      </div>
      <button type="button" className="ghost-btn" onClick={onAddSource}>
        <IconPlus size={13} />
        Add source
      </button>
      <button
        type="button"
        className={`ghost-btn chat-btn ${chatOpen ? "active" : ""}`}
        onClick={onToggleChat}
        aria-pressed={chatOpen}
        title={chatOpen ? "Hide chat" : "Open chat"}
      >
        <IconChat size={14} />
        Chat
      </button>
      <HealthPill health={health} />
    </header>
  );
}
