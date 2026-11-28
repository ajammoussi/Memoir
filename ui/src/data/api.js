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

export function fetchGraph({ limit = 300, focusDocId = null } = {}) {
  const params = new URLSearchParams();
  params.set("limit", String(limit ?? 300));
  if (focusDocId) params.set("focus_doc_id", focusDocId);
  return apiFetch(`/graph?${params.toString()}`);
}

export function fetchWorkspaceStatus() {
  return apiFetch("/workspace/status");
}

export function fetchDocuments(limit = 500, offset = 0) {
  return apiFetch(`/documents?limit=${limit ?? 500}&offset=${offset ?? 0}`);
}

export function fetchDocument(docId, chunkId = null) {
  const params = new URLSearchParams();
  if (chunkId) params.set("chunk_id", chunkId);
  const suffix = params.toString() ? `?${params.toString()}` : "";
  return apiFetch(`/documents/${docId}${suffix}`);
}

export function searchDocuments(query, topK = 10) {
  return apiFetch("/search", {
    method: "POST",
    body: { query, top_k: topK ?? 10 },
  });
}

export function sendChatMessage(query, { sessionId = "default", topK = 10 } = {}) {
  return apiFetch("/chat", {
    method: "POST",
    body: { query, session_id: sessionId || "default", top_k: topK ?? 10 },
  });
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
