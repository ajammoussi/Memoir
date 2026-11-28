import { useEffect, useRef, useState } from "react";
import { COLORS } from "../data/theme";
import { createSource, ingestPath, fetchJob } from "../data/api";

const TERMINAL = new Set(["succeeded", "failed", "cancelled"]);
const POLL_MS = 1500;

const STATUS_COLORS = {
  queued: COLORS.textMuted,
  running: COLORS.accent,
  succeeded: COLORS.accentGreen,
  failed: COLORS.accentRed,
  cancelled: COLORS.accentOrange,
};

export default function IngestPanel({ onClose, onIngestComplete, width = 400 }) {
  const [mode, setMode] = useState("source"); // "source" | "ingest"
  const [kind, setKind] = useState("local"); // "local" | "gdrive" | "onedrive"
  const [uri, setUri] = useState("");
  const [recursive, setRecursive] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [jobId, setJobId] = useState(null);
  const [job, setJob] = useState(null);
  const [error, setError] = useState(null);
  const [pollError, setPollError] = useState(null);
  const notifiedRef = useRef(null);

  useEffect(() => {
    if (!jobId) return undefined;
    let cancelled = false;
    let timer = null;

    const tick = async () => {
      try {
        const nextJob = await fetchJob(jobId);
        if (cancelled) return;
        setJob(nextJob);
        setPollError(null);
        if (TERMINAL.has(nextJob.status)) {
          if (notifiedRef.current !== jobId) {
            notifiedRef.current = jobId;
            onIngestComplete?.();
          }
          return;
        }
      } catch (err) {
        if (!cancelled) setPollError(err?.detail || err?.message || "Failed to poll job");
      }
      if (!cancelled) timer = setTimeout(tick, POLL_MS);
    };

    tick();
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [jobId, onIngestComplete]);

  const handleSubmit = async () => {
    if (submitting) return;
    const value = uri.trim();
    if (!value) {
      setError("Enter a folder path or a shared cloud link first.");
      return;
    }
    setSubmitting(true);
    setError(null);
    setPollError(null);
    setJob(null);
    setJobId(null);
    notifiedRef.current = null;

    try {
      let response;
      if (mode === "ingest") {
        response = await ingestPath({ path: value, recursive });
      } else {
        response = await createSource({ kind, uri: value, recursive });
      }
      setJobId(response.job_id);
    } catch (err) {
      setError(err?.detail || err?.message || "Failed to start ingestion");
    } finally {
      setSubmitting(false);
    }
  };

  const handleReset = () => {
    setJobId(null);
    setJob(null);
    setError(null);
    setPollError(null);
    notifiedRef.current = null;
  };

  const jobStatus = job?.status || (jobId ? "queued" : null);
  const isRunning = jobId && !TERMINAL.has(jobStatus || "");

  return (
    <div style={{ ...styles.panel, width }}>
      <div style={styles.header}>
        <span style={styles.headerIcon}>📥</span>
        <span style={styles.headerTitle}>Ingest</span>
        <button type="button" style={styles.closeBtn} onClick={onClose} aria-label="Close ingest panel">
          ✕
        </button>
      </div>

      <div style={styles.content}>
        <div style={styles.section}>
          <div style={styles.segmented} role="tablist">
            <button
              type="button"
              role="tab"
              aria-selected={mode === "source"}
              style={{ ...styles.segment, ...(mode === "source" ? styles.segmentActive : {}) }}
              onClick={() => setMode("source")}
              disabled={isRunning}
            >
              Add source
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={mode === "ingest"}
              style={{ ...styles.segment, ...(mode === "ingest" ? styles.segmentActive : {}) }}
              onClick={() => setMode("ingest")}
              disabled={isRunning}
            >
              Ingest path once
            </button>
          </div>
        </div>

        {mode === "source" && (
          <div style={styles.section}>
            <label style={styles.label} htmlFor="source-kind">
              Source kind
            </label>
            <select
              id="source-kind"
              value={kind}
              onChange={(e) => setKind(e.target.value)}
              style={styles.select}
              disabled={isRunning}
            >
              <option value="local">Local folder (watched)</option>
              <option value="gdrive">Google Drive share link</option>
              <option value="onedrive">OneDrive share link</option>
            </select>
          </div>
        )}

        <div style={styles.section}>
          <label style={styles.label} htmlFor="source-uri">
            {mode === "ingest"
              ? "Path to a file or folder"
              : kind === "local"
                ? "Local folder path"
                : "Shared link"}
          </label>
          <input
            id="source-uri"
            type="text"
            value={uri}
            onChange={(e) => setUri(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") handleSubmit();
            }}
            placeholder={
              mode === "ingest"
                ? "C:/Users/User/Documents/report.pdf"
                : kind === "local"
                  ? "C:/Users/User/Documents"
                  : "https://drive.google.com/drive/folders/…"
            }
            style={styles.input}
            disabled={isRunning}
          />
          <div style={styles.hint}>
            Local paths must resolve under the backend's allowed watch roots.
          </div>
        </div>

        <div style={styles.section}>
          <label style={styles.checkboxLabel}>
            <input
              type="checkbox"
              checked={recursive}
              onChange={(e) => setRecursive(e.target.checked)}
              disabled={isRunning}
              style={styles.checkbox}
            />
            <span>Recurse into subfolders</span>
          </label>
        </div>

        <button
          type="button"
          onClick={handleSubmit}
          disabled={submitting || isRunning}
          style={{
            ...styles.ingestBtn,
            opacity: submitting || isRunning ? 0.6 : 1,
            cursor: submitting || isRunning ? "not-allowed" : "pointer",
          }}
        >
          {submitting ? "Starting…" : mode === "ingest" ? "Ingest path" : "Add source"}
        </button>

        {jobId && (
          <div style={styles.jobCard}>
            <div style={styles.jobHead}>
              <span style={styles.jobLabel}>Job</span>
              <span style={styles.jobId}>{jobId}</span>
            </div>
            <div style={styles.jobRow}>
              <span style={styles.jobKey}>Status</span>
              <span style={{ ...styles.jobValue, color: STATUS_COLORS[jobStatus] || COLORS.text }}>
                {jobStatus}
              </span>
            </div>
            {job?.kind && (
              <div style={styles.jobRow}>
                <span style={styles.jobKey}>Kind</span>
                <span style={styles.jobValue}>{job.kind}</span>
              </div>
            )}
            {job && (
              <div style={styles.jobRow}>
                <span style={styles.jobKey}>Attempts</span>
                <span style={styles.jobValue}>
                  {job.attempts ?? 0} / {job.max_attempts ?? 3}
                </span>
              </div>
            )}
            {job?.last_error && (
              <div style={styles.jobError}>{job.last_error}</div>
            )}
            {job?.status === "succeeded" && (
              <div style={styles.jobDone}>Ingestion finished. Workspace status will refresh automatically.</div>
            )}
            {pollError && <div style={styles.jobError}>{pollError}</div>}
            {TERMINAL.has(jobStatus || "") && (
              <button type="button" style={styles.secondaryBtn} onClick={handleReset}>
                Start another
              </button>
            )}
          </div>
        )}

        {error && (
          <div style={styles.error}>
            <span style={{ marginRight: 6 }}>⚠️</span>
            {error}
          </div>
        )}

        <div style={styles.info}>
          <div style={styles.infoTitle}>How ingestion works</div>
          <ul style={styles.infoList}>
            <li>Adding a source registers it with the worker watcher.</li>
            <li>Reconcile jobs scan the folder and enqueue file ingest jobs.</li>
            <li>This panel polls the job until it is queued → running → terminal.</li>
            <li>The graph and document list refresh from workspace status.</li>
          </ul>
        </div>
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
  closeBtn: {
    background: "none",
    border: "none",
    color: COLORS.textMuted,
    fontSize: 14,
    cursor: "pointer",
    padding: "2px 6px",
    borderRadius: 4,
  },
  content: {
    flex: 1,
    overflowY: "auto",
    padding: "16px",
    display: "flex",
    flexDirection: "column",
    gap: 14,
  },
  section: { display: "flex", flexDirection: "column", gap: 8 },
  segmented: {
    display: "flex",
    background: COLORS.bgInput,
    border: `1px solid ${COLORS.border}`,
    borderRadius: 8,
    padding: 3,
    gap: 3,
  },
  segment: {
    flex: 1,
    background: "transparent",
    border: "none",
    color: COLORS.textMuted,
    fontSize: 12,
    padding: "7px 10px",
    borderRadius: 6,
    cursor: "pointer",
  },
  segmentActive: { background: COLORS.bgActive, color: COLORS.text },
  label: { fontSize: 12, fontWeight: 600, color: COLORS.text },
  select: {
    background: COLORS.bgInput,
    border: `1px solid ${COLORS.border}`,
    borderRadius: 6,
    padding: "9px 10px",
    color: COLORS.text,
    fontSize: 13,
    outline: "none",
  },
  input: {
    background: COLORS.bgInput,
    border: `1px solid ${COLORS.border}`,
    borderRadius: 6,
    padding: "10px 12px",
    color: COLORS.text,
    fontSize: 13,
    fontFamily: "'Fira Code', 'Cascadia Code', monospace",
    outline: "none",
    transition: "border-color 0.2s",
  },
  hint: { fontSize: 11, color: COLORS.textMuted, lineHeight: 1.5 },
  checkboxLabel: {
    display: "flex",
    alignItems: "center",
    gap: 8,
    fontSize: 13,
    color: COLORS.text,
    cursor: "pointer",
  },
  checkbox: { cursor: "pointer" },
  ingestBtn: {
    background: COLORS.accentGreen,
    color: COLORS.bg,
    border: "none",
    borderRadius: 8,
    padding: "12px 20px",
    fontSize: 14,
    fontWeight: 600,
    cursor: "pointer",
    transition: "opacity 0.2s, transform 0.1s",
    marginTop: 2,
  },
  secondaryBtn: {
    marginTop: 10,
    background: "transparent",
    border: `1px solid ${COLORS.border}`,
    borderRadius: 6,
    color: COLORS.textDim,
    fontSize: 11,
    padding: "6px 10px",
    cursor: "pointer",
  },
  jobCard: {
    background: `${COLORS.accent}0a`,
    border: `1px solid ${COLORS.border}`,
    borderRadius: 8,
    padding: "12px",
    display: "flex",
    flexDirection: "column",
    gap: 6,
  },
  jobHead: { display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 },
  jobLabel: {
    fontSize: 10,
    fontWeight: 600,
    color: COLORS.textMuted,
    textTransform: "uppercase",
    letterSpacing: "0.06em",
  },
  jobId: { fontSize: 10, color: COLORS.textDim, fontFamily: "Consolas, monospace", wordBreak: "break-all" },
  jobRow: { display: "flex", alignItems: "center", justifyContent: "space-between", fontSize: 12 },
  jobKey: { color: COLORS.textMuted },
  jobValue: { color: COLORS.text, fontWeight: 500 },
  jobError: {
    fontSize: 11,
    color: COLORS.accentRed,
    background: `${COLORS.accentRed}12`,
    border: `1px solid ${COLORS.accentRed}33`,
    borderRadius: 5,
    padding: "6px 8px",
    lineHeight: 1.4,
    wordBreak: "break-word",
  },
  jobDone: { fontSize: 11, color: COLORS.accentGreen, lineHeight: 1.4 },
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
  info: {
    background: `${COLORS.accent}08`,
    border: `1px solid ${COLORS.border}`,
    borderRadius: 8,
    padding: "12px",
    marginTop: "auto",
  },
  infoTitle: { fontSize: 11, fontWeight: 600, color: COLORS.textDim, marginBottom: 8 },
  infoList: { margin: 0, paddingLeft: 20, fontSize: 11, color: COLORS.textMuted, lineHeight: 1.6 },
};
