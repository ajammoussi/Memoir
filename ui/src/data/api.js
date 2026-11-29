/**
 * API client for the Memoir v2 backend (FastAPI under /api).
 */

const API_BASE = (import.meta.env.VITE_API_BASE || "http://localhost:8000/api").replace(/\/$/, "");

export class ApiError extends Error {
  constructor(message, status = 0, detail = "") {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

async function apiFetch(endpoint, options = {}) {
  const { method = "GET", body, signal } = options;
  const url = `${API_BASE}${endpoint}`;
  let response;
  try {
    response = await fetch(url, {
      method,
      headers: body !== undefined ? { "Content-Type": "application/json" } : undefined,
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal,
    });
  } catch (err) {
    if (err?.name === "AbortError") throw err;
    throw new ApiError("Cannot reach the Memoir API", 0, String(err?.message || err));
  }

  const raw = await response.text();
  let data = null;
  if (raw) {
    try {
      data = JSON.parse(raw);
    } catch {
      data = raw;
    }
  }

  if (!response.ok) {
    const detail = typeof data === "object" && data !== null ? data.detail : data;
    const message =
      (typeof detail === "string" && detail) ||
      (Array.isArray(detail) && detail.map((d) => d?.msg || d).join("; ")) ||
      `Request failed (${response.status})`;
    throw new ApiError(message, response.status, typeof detail === "string" ? detail : message);
  }

  return data;
}

export function fetchGraph({ limit = 300, focusDocId = null, includeEntities = false } = {}) {
  const params = new URLSearchParams();
  params.set("limit", String(limit ?? 300));
  if (focusDocId) params.set("focus_doc_id", focusDocId);
  if (includeEntities) params.set("include_entities", "true");
  return apiFetch(`/graph?${params.toString()}`);
}

export function fetchWorkspaceStatus() {
  return apiFetch("/workspace/status");
}

export function fetchDocuments(limit = 500, offset = 0) {
  return apiFetch(`/documents?limit=${limit ?? 500}&offset=${offset ?? 0}`);
}

export function fetchDocument(docId, { signal } = {}) {
  return apiFetch(`/documents/${docId}`, { signal });
}

export function searchDocuments(query, topK = 10) {
  return apiFetch("/search", {
    method: "POST",
    body: { query, top_k: topK ?? 10 },
  });
}

export async function streamChatMessage(
  query,
  { sessionId = "default", topK = 10, signal, onStage, onToken, onReset } = {}
) {
  let response;
  try {
    response = await fetch(`${API_BASE}/chat/stream`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query, session_id: sessionId || "default", top_k: topK ?? 10 }),
      signal,
    });
  } catch (err) {
    if (err?.name === "AbortError") throw err;
    throw new ApiError("Cannot reach the Memoir API", 0, String(err?.message || err));
  }

  if (!response.ok) {
    let message = `Request failed (${response.status})`;
    try {
      const payload = await response.json();
      if (typeof payload?.detail === "string") message = payload.detail;
      else if (payload?.detail) message = JSON.stringify(payload.detail);
    } catch {
      // keep the status message
    }
    throw new ApiError(message, response.status, message);
  }

  if (!response.body) throw new ApiError("Streaming is not supported by this browser", 0);

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let doneMessage = null;

  const dispatch = (frame) => {
    const line = frame
      .split("\n")
      .map((item) => item.trim())
      .find((item) => item.startsWith("data:"));
    if (!line) return false;
    const raw = line.slice(5).trim();
    if (!raw) return false;
    let event;
    try {
      event = JSON.parse(raw);
    } catch {
      return false;
    }
    if (event.type === "stage") onStage?.(event.stage);
    else if (event.type === "token") onToken?.(event.text || "");
    else if (event.type === "reset") onReset?.();
    else if (event.type === "done") {
      doneMessage = event.message;
      return true;
    } else if (event.type === "error") {
      throw new ApiError(event.message || "The answer could not be generated.", 0, event.code || "");
    }
    return false;
  };

  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let boundary = buffer.indexOf("\n\n");
      while (boundary >= 0) {
        const frame = buffer.slice(0, boundary);
        buffer = buffer.slice(boundary + 2);
        if (dispatch(frame)) return doneMessage;
        boundary = buffer.indexOf("\n\n");
      }
    }
    buffer += decoder.decode();
    if (buffer.trim()) dispatch(buffer);
  } finally {
    try {
      reader.releaseLock();
    } catch {
      // stream already closed
    }
  }

  if (!doneMessage) throw new ApiError("The answer stream ended unexpectedly.", 0);
  return doneMessage;
}

export function fetchChatHistory(sessionId = "default", lastN = 20) {
  return apiFetch(`/chat/sessions/${encodeURIComponent(sessionId)}?last_n=${lastN ?? 20}`);
}

export function clearChat(sessionId = "default") {
  return apiFetch(`/chat/sessions/${encodeURIComponent(sessionId)}`, { method: "DELETE" });
}

export function fetchCollections() {
  return apiFetch("/collections");
}

export function fetchActions({ status = "open", limit = 200 } = {}) {
  const params = new URLSearchParams();
  if (status) params.set("status", status);
  params.set("limit", String(limit ?? 200));
  return apiFetch(`/actions?${params.toString()}`);
}

export function createSource({ kind = "local", uri, displayName = null, recursive = true } = {}) {
  return apiFetch("/sources", {
    method: "POST",
    body: {
      kind,
      uri,
      display_name: displayName ?? undefined,
      recursive: recursive ?? true,
    },
  });
}

export function ingestPath({ path, recursive = true } = {}) {
  return apiFetch("/ingest", {
    method: "POST",
    body: { path, recursive: recursive ?? true },
  });
}

export function fetchJobs({ status = null, limit = 50 } = {}) {
  const params = new URLSearchParams();
  if (status) params.set("status", status);
  params.set("limit", String(limit ?? 50));
  return apiFetch(`/jobs?${params.toString()}`);
}

export function fetchJob(jobId) {
  return apiFetch(`/jobs/${jobId}`);
}

export function getHealthStatus() {
  return apiFetch("/health");
}
