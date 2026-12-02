export type NodeKind = "document" | "entity";
export type GraphScope = "documents" | "knowledge";
export type FileKind =
  | "pdf"
  | "image"
  | "table"
  | "audio"
  | "text"
  | "doc"
  | "code"
  | "file";

export interface HealthStatus {
  status: string;
  postgres: boolean;
  qdrant: boolean;
  ollama: boolean;
  worker_last_seen?: string | null;
  chat_model?: string | null;
  version?: string;
}

export interface JobCounts {
  queued: number;
  running: number;
  failed: number;
  succeeded: number;
}

export interface WorkspaceStatus {
  revision: string;
  documents: number;
  chunks: number;
  jobs: JobCounts;
  last_indexed_at?: string | null;
}

export interface DocumentSummary {
  id: string;
  file_name: string;
  title: string;
  file_path: string;
  modality: string;
  summary: string;
  topics: string[];
  num_chunks: number;
  status: string;
  collection_id: string | null;
  collection_label: string | null;
  updated_at: string;
  enriching: boolean;
  version: number;
}

export interface ChunkView {
  id: string;
  chunk_index: number;
  text: string;
  page_start: number | null;
  page_end: number | null;
  section_path: string[];
  char_start: number;
  char_end: number;
}

export interface SharedEntity {
  name?: string;
  type?: string;
  doc_count?: number;
  [key: string]: unknown;
}

export interface WhyRelated {
  kinds: string[];
  strength: number;
  shared_entities: SharedEntity[];
  shared_topics: string[];
  explanation: string;
  usefulness: string;
}

export interface RelatedEvidence {
  id: string;
  chunk_id: string;
  quote: string;
}

export interface RelatedDocument {
  doc_id: string;
  title: string;
  file_name: string;
  summary: string;
  topics: string[];
  why_related?: WhyRelated;
  evidence: RelatedEvidence[];
}

export interface Citation {
  id: string;
  doc_id: string;
  chunk_id: string;
  file_name: string;
  title: string;
  section: string;
  page: number | null;
  quote: string;
  char_start: number;
  char_end: number;
}

export interface Confidence {
  score: number;
  label: "low" | "medium" | "high";
  components: Record<string, number>;
}

export interface GraphNodeView {
  id: string;
  kind: NodeKind;
  label: string;
  doc_id: string | null;
  entity_id: string | null;
  entity_type: string | null;
  modality: string | null;
  topics: string[];
  summary: string;
  collection_id: string | null;
  collection_label: string | null;
  degree: number;
  score: number;
}

export interface GraphEdgeView {
  source: string;
  target: string;
  kind: string;
  weight: number;
  label: string;
}

export interface GraphHighlight {
  doc_ids: string[];
  entity_ids: string[];
}

export interface GraphHighlightPayload {
  highlight?: GraphHighlight;
}

export interface GraphViewResponse {
  nodes: GraphNodeView[];
  edges: GraphEdgeView[];
  highlight: GraphHighlight;
  revision: string;
  truncated: boolean;
}

export interface SearchHit {
  doc_id: string;
  chunk_id: string;
  file_name: string;
  title: string;
  modality: string;
  section: string;
  page: number | null;
  chunk_text: string;
  score: number;
  dense_score: number;
  sparse_score: number;
  rerank_score: number | null;
}

export interface SearchResponse {
  query: string;
  results: SearchHit[];
  related_documents: RelatedDocument[];
  graph: GraphViewResponse;
}

export interface ChatResponse {
  message_id: string;
  session_id: string;
  answer: string;
  citations: Citation[];
  related_documents: RelatedDocument[];
  graph: GraphViewResponse;
  confidence: Confidence;
  warnings: string[];
  missing: string[];
}

export interface ChatHistoryMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  citations: Citation[];
  related: RelatedDocument[];
  graph: GraphViewResponse;
  confidence: Confidence;
  warnings: string[];
  created_at: string;
}

export interface ChatHistory {
  session_id: string;
  messages: ChatHistoryMessage[];
}

export interface ChatMessageLike {
  id?: string;
  message_id?: string;
  role?: "user" | "assistant";
  content?: string;
  answer?: string;
  citations?: Citation[];
  related?: RelatedDocument[];
  related_documents?: RelatedDocument[];
  confidence?: Confidence | null;
  warnings?: string[];
  graph?: GraphViewResponse | null;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  citations: Citation[];
  related: RelatedDocument[];
  confidence: Confidence | null;
  warnings: string[];
  graph: GraphViewResponse | null;
  stopped?: boolean;
}

export interface PendingMessage {
  content: string;
  stage: string;
}

export interface ActionView {
  id: string;
  doc_id: string;
  file_name: string;
  text: string;
  kind: string;
  due_date: string | null;
  owner: string | null;
  evidence_quote: string;
  chunk_id: string | null;
  status: string;
  citation_id: string | null;
}

export interface CollectionView {
  id: string;
  label: string;
  summary: string;
  doc_count: number;
  top_topics: string[];
  top_entities: SharedEntity[];
}

export interface DocumentDetail {
  document: DocumentSummary;
  topics: string[];
  entities: SharedEntity[];
  related: RelatedDocument[];
  action_items: ActionView[];
  chunks: ChunkView[];
  enriching: boolean;
}

export interface JobView {
  id: string;
  kind: string;
  status: string;
  attempts: number;
  max_attempts: number;
  payload: Record<string, unknown>;
  last_error: string | null;
  run_after: string;
  created_at: string;
  updated_at: string;
}

export interface SourceCreated {
  source: {
    id: string;
    kind: string;
    uri: string;
    display_name: string;
    recursive: boolean;
    include_globs: string[];
    exclude_globs: string[];
    enabled: boolean;
    last_scan_at: string | null;
    last_error: string | null;
  };
  job_id: string | null;
}

/** UI node shared by graph views and the library tree. */
export interface WorkspaceNode {
  id: string;
  kind: NodeKind;
  type: "file" | "entity";
  name: string;
  label: string;
  docId: string | null;
  entityId: string | null;
  entityType: string | null;
  modality: string | null;
  topics: string[];
  summary: string;
  collectionId: string | null;
  collectionLabel: string | null;
  degree: number;
  score: number;
  ext: string;
  path?: string;
  numChunks?: number;
  status?: string;
  enriching?: boolean;
  x?: number;
  y?: number;
  vx?: number;
  vy?: number;
}

export interface GraphLink {
  source: string | WorkspaceNode;
  target: string | WorkspaceNode;
  kind: string;
  weight: number;
  value: number;
  label: string;
}

export interface GraphData {
  nodes: WorkspaceNode[];
  links: GraphLink[];
}

export interface TreeFolder {
  id: string;
  name: string;
  group: string;
  type: "folder";
  ext: string;
  children: WorkspaceNode[];
}

export type TreeEntry = TreeFolder | WorkspaceNode;

export interface InspectorStats {
  documents: number;
  themes: number;
  actions: number;
  collectionLabels: string[];
}

export interface ToastState {
  message: string;
}

export interface SearchInfo {
  query: string;
  count: number;
}
