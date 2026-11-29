/**
 * API client for the Memoir v2 backend (FastAPI under /api).
 */

import type {
  ActionView,
  ChatHistory,
  ChatResponse,
  CollectionView,
  DocumentDetail,
  DocumentSummary,
  GraphViewResponse,
  HealthStatus,
  JobView,
  SearchResponse,
  SourceCreated,
  WorkspaceStatus,
} from "../types";

const API_BASE = (import.meta.env.VITE_API_BASE || "http://localhost:8000/api").replace(/\/$/, "");

export class ApiError extends Error {
  status: number;
  detail: string;
  code?: string;

  constructor(message: string, status = 0, detail = "", code?: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
    this.code = code;
  }
}

export function errorMessage(error: unknown, fallback: string): string {
  if (error instanceof ApiError) return error.detail || error.message;
  if (error instanceof Error) return error.message;
  return fallback;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function responseDetail(data: unknown): unknown {
  return isRecord(data) && "detail" in data ? data.detail : data;
}

function detailText(detail: unknown): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((item) => (isRecord(item) && "msg" in item ? String(item.msg) : String(item)))
      .join("; ");
  }
  return "";
}

function isChatResponse(value: unknown): value is ChatResponse {
  return (
    isRecord(value) &&
    typeof value.message_id === "string" &&
    typeof value.answer === "string" &&
    Array.isArray(value.citations)
  );
}

interface ApiFetchOptions {
  method?: string;
  body?: unknown;
  signal?: AbortSignal;
}

async function apiFetch<T>(endpoint: string, options: ApiFetchOptions = {}): Promise<T> {
  const { method = "GET", body, signal } = options;
  const url = `${API_BASE}${endpoint}`;
  let response: Response;
  try {
    response = await fetch(url, {
      method,
      headers: body !== undefined ? { "Content-Type": "application/json" } : undefined,
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal,
    });
  } catch (err: unknown) {
    if (err instanceof Error && err.name === "AbortError") throw err;
    throw new ApiError("Cannot reach the Memoir API", 0, String(err));
  }

  const raw = await response.text();
  let data: unknown = null;
  if (raw) {
    try {
      data = JSON.parse(raw) as unknown;
    } catch {
      data = raw;
    }
  }

  if (!response.ok) {
    const detail = responseDetail(data);
    const message = detailText(detail) || `Request failed (${response.status})`;
    throw new ApiError(message, response.status, typeof detail === "string" ? detail : message);
  }

  return data as T;
}

export interface FetchGraphOptions {
  limit?: number;
  focusDocId?: string | null;
  includeEntities?: boolean;
}

export function fetchGraph({
  limit = 300,
  focusDocId = null,
  includeEntities = false,
}: FetchGraphOptions = {}): Promise<GraphViewResponse> {
  const params = new URLSearchParams();
  params.set("limit", String(limit ?? 300));
  if (focusDocId) params.set("focus_doc_id", focusDocId);
  if (includeEntities) params.set("include_entities", "true");
  return apiFetch<GraphViewResponse>(`/graph?${params.toString()}`);
}

export function fetchWorkspaceStatus(): Promise<WorkspaceStatus> {
  return apiFetch<WorkspaceStatus>("/workspace/status");
}

export interface DocumentsResponse {
  items: DocumentSummary[];
  total: number;
}

export function fetchDocuments(limit = 500, offset = 0): Promise<DocumentsResponse> {
  return apiFetch<DocumentsResponse>(`/documents?limit=${limit ?? 500}&offset=${offset ?? 0}`);
}

export function fetchDocument(docId: string, options: { signal?: AbortSignal } = {}): Promise<DocumentDetail> {
  return apiFetch<DocumentDetail>(`/documents/${docId}`, { signal: options.signal });
}

export function documentFileUrl(docId: string): string {
  return `${API_BASE}/documents/${docId}/file`;
}

export function searchDocuments(query: string, topK = 10): Promise<SearchResponse> {
  return apiFetch<SearchResponse>("/search", {
    method: "POST",
    body: { query, top_k: topK ?? 10 },
  });
}

export interface StreamChatOptions {
  sessionId?: string;
  topK?: number;
  signal?: AbortSignal;
  onStage?: (stage: string) => void;
  onToken?: (token: string) => void;
  onReset?: () => void;
}

export async function streamChatMessage(
  query: string,
  {
    sessionId = "default",
    topK = 10,
    signal,
    onStage,
    onToken,
    onReset,
  }: StreamChatOptions = {}
): Promise<ChatResponse> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE}/chat/stream`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query, session_id: sessionId || "default", top_k: topK ?? 10 }),
      signal,
    });
  } catch (err: unknown) {
    if (err instanceof Error && err.name === "AbortError") throw err;
    throw new ApiError("Cannot reach the Memoir API", 0, String(err));
  }

  if (!response.ok) {
    let message = `Request failed (${response.status})`;
    try {
      const payload: unknown = await response.json();
      const detail = responseDetail(payload);
      if (detail !== undefined) {
        message = typeof detail === "string" ? detail : JSON.stringify(detail);
      }
    } catch {
      // keep the status message
    }
    throw new ApiError(message, response.status, message);
  }

  if (!response.body) throw new ApiError("Streaming is not supported by this browser", 0);

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let doneMessage: ChatResponse | null = null;

  const dispatch = (frame: string): boolean => {
    const line = frame
      .split("\n")
      .map((item) => item.trim())
      .find((item) => item.startsWith("data:"));
    if (!line) return false;
    const raw = line.slice(5).trim();
    if (!raw) return false;
    let parsed: unknown;
    try {
      parsed = JSON.parse(raw) as unknown;
    } catch {
      return false;
    }
    if (!isRecord(parsed) || typeof parsed.type !== "string") return false;
    if (parsed.type === "stage" && typeof parsed.stage === "string") onStage?.(parsed.stage);
    else if (parsed.type === "token" && typeof parsed.text === "string") onToken?.(parsed.text);
    else if (parsed.type === "reset") onReset?.();
    else if (parsed.type === "done" && isChatResponse(parsed.message)) {
      doneMessage = parsed.message;
      return true;
    } else if (parsed.type === "error") {
      const message = typeof parsed.message === "string" ? parsed.message : "The answer could not be generated.";
      const code = typeof parsed.code === "string" ? parsed.code : "";
      throw new ApiError(message, 0, code);
    }
    return false;
  };

  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      if (!value) continue;
      buffer += decoder.decode(value, { stream: true });
      let boundary = buffer.indexOf("\n\n");
      while (boundary >= 0) {
        const frame = buffer.slice(0, boundary);
        buffer = buffer.slice(boundary + 2);
        if (dispatch(frame)) {
          if (!doneMessage) throw new ApiError("The answer stream ended unexpectedly.", 0);
          return doneMessage;
        }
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

export function fetchChatHistory(sessionId = "default", lastN = 20): Promise<ChatHistory> {
  return apiFetch<ChatHistory>(`/chat/sessions/${encodeURIComponent(sessionId)}?last_n=${lastN ?? 20}`);
}

export function clearChat(sessionId = "default"): Promise<{ status: string }> {
  return apiFetch<{ status: string }>(`/chat/sessions/${encodeURIComponent(sessionId)}`, {
    method: "DELETE",
  });
}

export function fetchCollections(): Promise<{ items: CollectionView[] }> {
  return apiFetch<{ items: CollectionView[] }>("/collections");
}

export interface FetchActionsOptions {
  status?: string | null;
  limit?: number;
}

export function fetchActions({ status = "open", limit = 200 }: FetchActionsOptions = {}): Promise<{
  items: ActionView[];
}> {
  const params = new URLSearchParams();
  if (status) params.set("status", status);
  params.set("limit", String(limit ?? 200));
  return apiFetch<{ items: ActionView[] }>(`/actions?${params.toString()}`);
}

export type SourceKind = "local" | "gdrive" | "onedrive" | "upload";

export interface CreateSourceOptions {
  kind?: SourceKind;
  uri: string;
  displayName?: string | null;
  recursive?: boolean;
}

export function createSource({
  kind = "local",
  uri,
  displayName = null,
  recursive = true,
}: CreateSourceOptions): Promise<SourceCreated> {
  return apiFetch<SourceCreated>("/sources", {
    method: "POST",
    body: {
      kind,
      uri,
      display_name: displayName ?? undefined,
      recursive: recursive ?? true,
    },
  });
}

export function ingestPath({
  path,
  recursive = true,
}: {
  path: string;
  recursive?: boolean;
}): Promise<{ job_id: string; source_id: string }> {
  return apiFetch<{ job_id: string; source_id: string }>("/ingest", {
    method: "POST",
    body: { path, recursive: recursive ?? true },
  });
}

export function fetchJobs({ status = null, limit = 50 }: { status?: string | null; limit?: number } = {}): Promise<{
  items: JobView[];
}> {
  const params = new URLSearchParams();
  if (status) params.set("status", status);
  params.set("limit", String(limit ?? 50));
  return apiFetch<{ items: JobView[] }>(`/jobs?${params.toString()}`);
}

export function fetchJob(jobId: string): Promise<JobView> {
  return apiFetch<JobView>(`/jobs/${jobId}`);
}

export function getHealthStatus(): Promise<HealthStatus> {
  return apiFetch<HealthStatus>("/health");
}
