import { useEffect, useRef, useState } from "react";
import type { JobView } from "../types";
import { errorMessage, createSource, fetchJob, type SourceKind } from "../data/api";
import { IconClose } from "./icons";

const TERMINAL: Record<string, true> = { succeeded: true, failed: true, cancelled: true };
const isTerminal = (status?: string | null) => Boolean(status && TERMINAL[status]);
const POLL_MS = 1500;

type IngestMode = "local" | "cloud";
type CloudProvider = Extract<SourceKind, "gdrive" | "onedrive">;

interface IngestDialogProps {
  onClose: () => void;
  onIngestComplete?: (job: JobView) => void;
}

export default function IngestDialog({ onClose, onIngestComplete }: IngestDialogProps) {
  const [mode, setMode] = useState<IngestMode>("local");
  const [provider, setProvider] = useState<CloudProvider>("gdrive");
  const [uri, setUri] = useState("");
  const [recursive, setRecursive] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [jobId, setJobId] = useState<string | null>(null);
  const [job, setJob] = useState<JobView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [elapsed, setElapsed] = useState(0);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const startedAtRef = useRef<number | null>(null);
  const notifiedRef = useRef<string | null>(null);

  useEffect(() => {
    inputRef.current?.focus();
  }, []);

  useEffect(() => {
    const onKey = (event: globalThis.KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  useEffect(() => {
    if (!jobId) return undefined;
    let cancelled = false;
    let timer: number | undefined;

    const tick = async () => {
      try {
        const nextJob = await fetchJob(jobId);
        if (cancelled) return;
        setJob(nextJob);
        if (isTerminal(nextJob.status)) {
          if (notifiedRef.current !== jobId) {
            notifiedRef.current = jobId;
            onIngestComplete?.(nextJob);
          }
          return;
        }
      } catch (err: unknown) {
        if (!cancelled) setError(errorMessage(err, "Failed to poll the job"));
      }
      if (!cancelled) timer = window.setTimeout(tick, POLL_MS);
    };

    void tick();
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [jobId, onIngestComplete]);

  useEffect(() => {
    if (!jobId || isTerminal(job?.status)) return undefined;
    const interval = setInterval(() => {
      if (startedAtRef.current) {
        setElapsed(Math.floor((Date.now() - startedAtRef.current) / 1000));
      }
    }, 1000);
    return () => clearInterval(interval);
  }, [jobId, job?.status]);

  const submit = async () => {
    if (submitting) return;
    const value = uri.trim();
    if (!value) {
      setError(mode === "local" ? "Enter a folder path." : "Paste a shared folder link.");
      return;
    }
    setSubmitting(true);
    setError(null);
    setJob(null);
    setJobId(null);
    notifiedRef.current = null;
    startedAtRef.current = Date.now();
    setElapsed(0);
    try {
      const response = await createSource({
        kind: mode === "local" ? "local" : provider,
        uri: value,
        recursive,
      });
      setJobId(response.job_id);
    } catch (err: unknown) {
      setError(errorMessage(err, "Failed to start ingestion"));
    } finally {
      setSubmitting(false);
    }
  };

  const reset = () => {
    setJobId(null);
    setJob(null);
    setError(null);
    setElapsed(0);
    notifiedRef.current = null;
    inputRef.current?.focus();
  };

  const status = job?.status || (jobId ? "queued" : null);
  const terminal = isTerminal(status);
  const succeeded = status === "succeeded";
  const failed = status === "failed" || status === "cancelled";

  return (
    <div
      className="dialog-backdrop"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div className="dialog" role="dialog" aria-modal="true" aria-label="Add a source">
        <div style={{ display: "flex", alignItems: "flex-start", gap: 10 }}>
          <div style={{ flex: 1 }}>
            <h2>Add a source</h2>
            <p className="dialog-sub">Index a folder on this machine or a connected cloud folder.</p>
          </div>
          <button type="button" className="panel-icon-btn" onClick={onClose} aria-label="Close">
            <IconClose size={14} />
          </button>
        </div>

        {!jobId ? (
          <>
            <div className="dialog-seg" role="tablist">
              <button
                type="button"
                role="tab"
                aria-selected={mode === "local"}
                className={mode === "local" ? "active" : ""}
                onClick={() => setMode("local")}
              >
                Local folder
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={mode === "cloud"}
                className={mode === "cloud" ? "active" : ""}
                onClick={() => setMode("cloud")}
              >
                Cloud folder
              </button>
            </div>

            {mode === "cloud" && (
              <label className="field">
                <span className="field-label">Provider</span>
                <select
                  value={provider}
                  onChange={(event) => {
                    const value = event.target.value;
                    if (value === "gdrive" || value === "onedrive") setProvider(value);
                  }}
                >
                  <option value="gdrive">Google Drive</option>
                  <option value="onedrive">OneDrive</option>
                </select>
              </label>
            )}

            <label className="field">
              <span className="field-label">{mode === "local" ? "Folder path" : "Shared folder link"}</span>
              <input
                ref={inputRef}
                type="text"
                value={uri}
                onChange={(event) => setUri(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Enter") void submit();
                }}
                placeholder={mode === "local" ? "C:\\path\\to\\folder" : "Paste a shared folder link"}
              />
            </label>

            <label className="check-row">
              <input type="checkbox" checked={recursive} onChange={(event) => setRecursive(event.target.checked)} />
              Include subfolders
            </label>

            <button type="button" className="primary-btn" onClick={() => void submit()} disabled={submitting}>
              {submitting ? "Starting…" : "Run ingestion"}
            </button>

            {error && <div className="dialog-error">{error}</div>}
          </>
        ) : (
          <div className="job-panel">
            <div className="job-status-line">
              <span className="job-status">
                {status === "queued"
                  ? "Queued"
                  : status === "running"
                    ? "Running"
                    : status === "succeeded"
                      ? "Succeeded"
                      : status === "cancelled"
                        ? "Cancelled"
                        : "Failed"}
              </span>
              <span className="job-elapsed">{elapsed}s</span>
            </div>

            {!terminal && (
              <div className="job-bar">
                <span />
              </div>
            )}

            {succeeded && (
              <div className="job-detail">Workspace updated. New and changed files are searchable now.</div>
            )}
            {failed && (
              <div className="dialog-error">
                {job?.last_error || "Ingestion did not finish. Check the path and try again."}
              </div>
            )}
            {!terminal && (
              <div className="job-detail">
                {status === "queued" ? "Waiting for the worker…" : "Scanning and indexing files…"}
              </div>
            )}

            <div className="job-note">Ingestion continues in the background if you close this dialog.</div>

            <div className="dialog-foot">
              {terminal ? (
                <button type="button" className="dialog-reset" onClick={reset}>
                  Add another source
                </button>
              ) : (
                <span />
              )}
              <button type="button" className="ghost-btn" onClick={onClose}>
                {terminal ? "Done" : "Close"}
              </button>
            </div>
          </div>
        )}

        {!jobId && (
          <div className="dialog-foot">
            <span className="job-note">Local paths must resolve under the backend's allowed roots.</span>
            <button type="button" className="ghost-btn" onClick={onClose}>
              Cancel
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
