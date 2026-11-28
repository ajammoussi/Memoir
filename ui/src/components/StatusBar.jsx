import { COLORS } from "../data/theme";

function HealthDot({ ok, label }) {
  return (
    <span style={styles.healthItem} title={`${label}: ${ok ? "up" : "down"}`}>
      <span
        style={{
          ...styles.dot,
          background: ok ? COLORS.accentGreen : COLORS.accentRed,
          boxShadow: `0 0 4px ${ok ? COLORS.accentGreen : COLORS.accentRed}`,
        }}
      />
      {label}
    </span>
  );
}

export default function StatusBar({
  documentCount = 0,
  nodeCount = 0,
  edgeCount = 0,
  jobCounts = null,
  selectedNode = null,
  health = null,
  zoom = 1,
}) {
  const activeJobs = (jobCounts?.queued ?? 0) + (jobCounts?.running ?? 0);

  return (
    <div style={styles.bar}>
      <div style={styles.left}>
        <span style={styles.item}>{documentCount} documents</span>
        <span style={styles.sep}>·</span>
        <span style={styles.item}>
          {nodeCount} nodes / {edgeCount} edges
        </span>
        <span style={styles.sep}>·</span>
        <span style={styles.item}>
          {activeJobs} active job{activeJobs === 1 ? "" : "s"}
          {jobCounts?.failed ? (
            <span style={{ color: COLORS.accentRed }}> · {jobCounts.failed} failed</span>
          ) : null}
        </span>
      </div>

      <div style={styles.center}>
        {selectedNode && (
          <span style={{ ...styles.item, color: COLORS.accentCyan }}>
            ◆ {selectedNode.label || selectedNode.name}
          </span>
        )}
      </div>

      <div style={styles.right}>
        {health ? (
          <>
            <HealthDot ok={health.postgres} label="postgres" />
            <HealthDot ok={health.qdrant} label="qdrant" />
            <HealthDot ok={health.ollama} label="ollama" />
            {health.worker_last_seen && (
              <span style={styles.item}>worker {new Date(health.worker_last_seen).toLocaleTimeString()}</span>
            )}
          </>
        ) : (
          <span style={styles.item}>backend unknown</span>
        )}
        <span style={styles.item}>Zoom: {(zoom * 100).toFixed(0)}%</span>
      </div>
    </div>
  );
}

const styles = {
  bar: {
    height: 24,
    minHeight: 24,
    background: COLORS.bgPanel,
    borderTop: `1px solid ${COLORS.border}`,
    display: "flex",
    alignItems: "center",
    padding: "0 12px",
    fontSize: 11,
    color: COLORS.textMuted,
    fontFamily: "'Inter', 'SF Pro', sans-serif",
    zIndex: 20,
  },
  left: { display: "flex", alignItems: "center", gap: 6, flex: "1 1 0", minWidth: 0, overflow: "hidden" },
  center: { display: "flex", alignItems: "center", justifyContent: "center", flex: "1 1 0", minWidth: 0 },
  right: { display: "flex", alignItems: "center", justifyContent: "flex-end", flex: "1 1 0", gap: 12, minWidth: 0 },
  item: { display: "flex", alignItems: "center", gap: 4, whiteSpace: "nowrap" },
  sep: { color: COLORS.textFaint },
  dot: { width: 6, height: 6, borderRadius: "50%" },
  healthItem: { display: "flex", alignItems: "center", gap: 4 },
};
