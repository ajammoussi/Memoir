/**
 * Adapter between the backend GraphView and react-force-graph-2d.
 * Positions are merged from the previous render so refreshes do not jump.
 */

import { COLLECTION_COLORS, getCollectionColor, hexToRgb } from "./theme";

const KIND_FALLBACK = {
  document: "#D8A657",
  entity: "#86A8A1",
};

export { COLLECTION_COLORS, getCollectionColor, hexToRgb };

export function getNodeColor(node) {
  return getCollectionColor(node?.collectionLabel) || KIND_FALLBACK[node?.kind] || KIND_FALLBACK.document;
}

export function getNodeRgb(node) {
  return hexToRgb(getNodeColor(node));
}

function extensionOf(fileName, modality) {
  if (!fileName) return modality || "file";
  const base = String(fileName).split(/[\\/]/).pop() || "";
  const dot = base.lastIndexOf(".");
  if (dot <= 0 || dot === base.length - 1) return modality || "file";
  return base.slice(dot + 1).toLowerCase();
}

export function buildGraphData(graphView, previousNodes = []) {
  const rawNodes = Array.isArray(graphView?.nodes) ? graphView.nodes : [];
  const rawEdges = Array.isArray(graphView?.edges) ? graphView.edges : [];
  const previous = new Map(
    (Array.isArray(previousNodes) ? previousNodes : [])
      .filter((node) => node?.id)
      .map((node) => [node.id, node])
  );

  const nodes = rawNodes.map((node) => {
    const isDocument = node.kind === "document";
    const mapped = {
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
    const old = previous.get(mapped.id);
    if (old && Number.isFinite(old.x) && Number.isFinite(old.y)) {
      mapped.x = old.x;
      mapped.y = old.y;
      mapped.vx = Number.isFinite(old.vx) ? old.vx : 0;
      mapped.vy = Number.isFinite(old.vy) ? old.vy : 0;
    }
    return mapped;
  });

  const links = rawEdges.map((edge) => ({
    source: edge.source,
    target: edge.target,
    kind: edge.kind,
    weight: edge.weight ?? 0,
    value: edge.weight ?? 0,
    label: edge.label ?? "",
  }));

  return { nodes, links };
}

export function buildNeighborMap(links) {
  const map = new Map();
  if (!Array.isArray(links)) return map;
  for (const link of links) {
    const source = typeof link?.source === "object" ? link.source.id : link?.source;
    const target = typeof link?.target === "object" ? link.target.id : link?.target;
    if (source == null || target == null) continue;
    if (!map.has(source)) map.set(source, new Set());
    if (!map.has(target)) map.set(target, new Set());
    map.get(source).add(target);
    map.get(target).add(source);
  }
  return map;
}

function decodeFilePath(filePath) {
  let path = String(filePath || "");
  if (path.startsWith("file://")) path = path.slice("file://".length);
  try {
    path = decodeURIComponent(path);
  } catch {
    // keep raw path when it is not valid percent-encoding
  }
  return path;
}

export function documentFolderKey(filePath) {
  const parts = decodeFilePath(filePath).split(/[\\/]+/).filter(Boolean);
  if (parts.length > 0) parts.pop();
  if (parts.length === 0) return "workspace";
  return parts.slice(-2).join("/");
}

/** Sidebar grouping only; graph nodes and links always come from the backend. */
export function buildFileTree(documents) {
  if (!Array.isArray(documents) || documents.length === 0) return [];
  const groups = new Map();

  for (const doc of documents) {
    if (!doc?.id) continue;
    const folderKey = documentFolderKey(doc.file_path);
    if (!groups.has(folderKey)) groups.set(folderKey, []);
    groups.get(folderKey).push({
      id: `doc:${doc.id}`,
      docId: doc.id,
      kind: "document",
      type: "file",
      name: doc.file_name || doc.title || `Document ${doc.id}`,
      label: doc.title || doc.file_name || `Document ${doc.id}`,
      ext: extensionOf(doc.file_name, doc.modality),
      group: folderKey,
      path: doc.file_path,
      summary: doc.summary ?? "",
      topics: Array.isArray(doc.topics) ? doc.topics : [],
      modality: doc.modality ?? null,
      numChunks: doc.num_chunks ?? 0,
      status: doc.status ?? "ready",
      enriching: Boolean(doc.enriching),
      collectionId: doc.collection_id ?? null,
      collectionLabel: doc.collection_label ?? null,
    });
  }

  return Array.from(groups.entries())
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([folderKey, children]) => ({
      id: `folder:${folderKey}`,
      name: folderKey.split("/").pop() || folderKey,
      group: folderKey,
      type: "folder",
      ext: "folder",
      children: children.sort((a, b) => a.name.localeCompare(b.name)),
    }));
}

export function findDocumentNode(nodes, docId) {
  if (!Array.isArray(nodes) || !docId) return null;
  return nodes.find((node) => node.kind === "document" && node.docId === docId) || null;
}

export function highlightNodeIds(highlight) {
  const ids = new Set();
  const docIds = Array.isArray(highlight?.doc_ids) ? highlight.doc_ids : [];
  const entityIds = Array.isArray(highlight?.entity_ids) ? highlight.entity_ids : [];
  for (const id of docIds) ids.add(`doc:${id}`);
  for (const id of entityIds) ids.add(`entity:${id}`);
  return ids;
}
