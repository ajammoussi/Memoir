/**
 * Adapter between the backend GraphView and react-force-graph-2d.
 * Positions are merged from the previous render so refreshes do not jump.
 */

import type {
  DocumentSummary,
  GraphData,
  GraphHighlight,
  GraphLink,
  GraphNodeView,
  GraphViewResponse,
  NodeKind,
  TreeFolder,
  WorkspaceNode,
} from "../types";
import { getCollectionColor } from "./theme";

const KIND_FALLBACK: Record<NodeKind, string> = {
  document: "#D8A657",
  entity: "#86A8A1",
};

export function getNodeColor(node: Pick<WorkspaceNode, "collectionLabel" | "kind">): string {
  return getCollectionColor(node.collectionLabel) || KIND_FALLBACK[node.kind] || KIND_FALLBACK.document;
}

function extensionOf(fileName?: string | null, modality?: string | null): string {
  if (!fileName) return modality || "file";
  const base = fileName.split(/[\\/]/).pop() || "";
  const dot = base.lastIndexOf(".");
  if (dot <= 0 || dot === base.length - 1) return modality || "file";
  return base.slice(dot + 1).toLowerCase();
}

function toWorkspaceNode(node: GraphNodeView, previous?: WorkspaceNode): WorkspaceNode {
  const isDocument = node.kind === "document";
  const mapped: WorkspaceNode = {
    id: node.id,
    kind: node.kind,
    type: isDocument ? "file" : "entity",
    name: node.label,
    label: node.label,
    docId: node.doc_id ?? null,
    entityId: node.entity_id ?? null,
    entityType: node.entity_type ?? null,
    modality: node.modality ?? null,
    topics: Array.isArray(node.topics) ? node.topics : [],
    summary: node.summary ?? "",
    collectionId: node.collection_id ?? null,
    collectionLabel: node.collection_label ?? null,
    degree: node.degree ?? 0,
    score: node.score ?? 0,
    ext: isDocument ? extensionOf(node.label, node.modality) : "entity",
  };
  if (
    previous &&
    Number.isFinite(previous.x) &&
    Number.isFinite(previous.y) &&
    typeof previous.x === "number" &&
    typeof previous.y === "number"
  ) {
    mapped.x = previous.x;
    mapped.y = previous.y;
    mapped.vx = Number.isFinite(previous.vx) ? previous.vx : 0;
    mapped.vy = Number.isFinite(previous.vy) ? previous.vy : 0;
  }
  return mapped;
}

export function buildGraphData(
  graphView: GraphViewResponse | null | undefined,
  previousNodes: WorkspaceNode[] = []
): GraphData {
  const rawNodes = Array.isArray(graphView?.nodes) ? graphView.nodes : [];
  const rawEdges = Array.isArray(graphView?.edges) ? graphView.edges : [];
  const previous = new Map(
    previousNodes.filter((node) => node.id).map((node) => [node.id, node])
  );

  const nodes = rawNodes.map((node) => toWorkspaceNode(node, previous.get(node.id)));

  const links: GraphLink[] = rawEdges.map((edge) => ({
    source: edge.source,
    target: edge.target,
    kind: edge.kind,
    weight: edge.weight ?? 0,
    value: edge.weight ?? 0,
    label: edge.label ?? "",
  }));

  return { nodes, links };
}

export function linkEndpointId(endpoint: string | WorkspaceNode): string | null {
  if (typeof endpoint === "string") return endpoint;
  return endpoint.id || null;
}

export function buildNeighborMap(links: GraphLink[]): Map<string, Set<string>> {
  const map = new Map<string, Set<string>>();
  for (const link of links) {
    const source = linkEndpointId(link.source);
    const target = linkEndpointId(link.target);
    if (source == null || target == null) continue;
    if (!map.has(source)) map.set(source, new Set());
    if (!map.has(target)) map.set(target, new Set());
    map.get(source)?.add(target);
    map.get(target)?.add(source);
  }
  return map;
}

function decodeFilePath(filePath?: string | null): string {
  let path = String(filePath || "");
  if (path.startsWith("file://")) path = path.slice("file://".length);
  try {
    path = decodeURIComponent(path);
  } catch {
    // keep raw path when it is not valid percent-encoding
  }
  return path;
}

export function documentFolderKey(filePath?: string | null): string {
  const parts = decodeFilePath(filePath).split(/[\\/]+/).filter(Boolean);
  if (parts.length > 0) parts.pop();
  if (parts.length === 0) return "workspace";
  return parts.slice(-2).join("/");
}

/** Sidebar grouping only; graph nodes and links always come from the backend. */
export function buildFileTree(documents: DocumentSummary[]): TreeFolder[] {
  if (!Array.isArray(documents) || documents.length === 0) return [];
  const groups = new Map<string, WorkspaceNode[]>();

  for (const doc of documents) {
    if (!doc?.id) continue;
    const folderKey = documentFolderKey(doc.file_path);
    if (!groups.has(folderKey)) groups.set(folderKey, []);
    groups.get(folderKey)?.push({
      id: `doc:${doc.id}`,
      docId: doc.id,
      kind: "document",
      type: "file",
      name: doc.file_name || doc.title || `Document ${doc.id}`,
      label: doc.title || doc.file_name || `Document ${doc.id}`,
      ext: extensionOf(doc.file_name, doc.modality),
      path: doc.file_path,
      summary: doc.summary ?? "",
      topics: Array.isArray(doc.topics) ? doc.topics : [],
      modality: doc.modality ?? null,
      numChunks: doc.num_chunks ?? 0,
      status: doc.status ?? "ready",
      enriching: Boolean(doc.enriching),
      collectionId: doc.collection_id ?? null,
      collectionLabel: doc.collection_label ?? null,
      entityId: null,
      entityType: null,
      degree: 0,
      score: 0,
    });
  }

  return Array.from(groups.entries())
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([folderKey, children]) => ({
      id: `folder:${folderKey}`,
      name: folderKey.split("/").pop() || folderKey,
      group: folderKey,
      type: "folder" as const,
      ext: "folder",
      children: children.sort((a, b) => a.name.localeCompare(b.name)),
    }));
}

export function findDocumentNode(nodes: WorkspaceNode[], docId?: string | null): WorkspaceNode | null {
  if (!Array.isArray(nodes) || !docId) return null;
  return nodes.find((node) => node.kind === "document" && node.docId === docId) || null;
}

export function highlightNodeIds(highlight?: GraphHighlight | null): Set<string> {
  const ids = new Set<string>();
  const docIds = Array.isArray(highlight?.doc_ids) ? highlight.doc_ids : [];
  const entityIds = Array.isArray(highlight?.entity_ids) ? highlight.entity_ids : [];
  for (const id of docIds) ids.add(`doc:${id}`);
  for (const id of entityIds) ids.add(`entity:${id}`);
  return ids;
}
