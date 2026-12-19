import type { HealthStatus, JobCounts, WorkspaceNode } from "../types";
import { relativeTime } from "../data/theme";

interface StatusBarProps {
  documentCount?: number;
  edgeCount?: number;
  jobCounts?: JobCounts | null;
  selectedNode?: WorkspaceNode | null;
  health?: HealthStatus | null;
}

export default function StatusBar({
  documentCount = 0,
  edgeCount = 0,
  jobCounts = null,
  selectedNode = null,
  health = null,
}: StatusBarProps) {
  const activeJobs = (jobCounts?.queued ?? 0) + (jobCounts?.running ?? 0);
  const degraded = health ? health.postgres === false || health.qdrant === false || health.ollama === false : false;
  const ollamaDown = health?.ollama === false;
  const level = ollamaDown ? "Degraded: ollama" : degraded ? "Degraded" : "All systems normal";

  return (
    <footer className="statusbar">
      <div>
        <span>
          {documentCount} document{documentCount === 1 ? "" : "s"}
        </span>
        <span className="status-sep">·</span>
        <span>{edgeCount} relations</span>
        {activeJobs > 0 && (
          <>
            <span className="status-sep">·</span>
            <span>{activeJobs} indexing</span>
          </>
        )}
        {(jobCounts?.failed ?? 0) > 0 && (
          <>
            <span className="status-sep">·</span>
            <span style={{ color: "var(--danger)" }}>{jobCounts?.failed} failed</span>
          </>
        )}
      </div>
      <div className="status-center">
        {selectedNode ? selectedNode.path || selectedNode.label || selectedNode.name : "No selection"}
      </div>
      <div className="right">
        {health?.worker_last_seen && <span>worker {relativeTime(health.worker_last_seen)}</span>}
        <span className={`status-dot ${degraded ? "bad" : ""}`} />
        <span>{level}</span>
      </div>
    </footer>
  );
}
