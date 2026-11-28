/**
 * Adapter between the backend GraphView and react-force-graph-2d.
 * The backend is the only source of graph nodes and edges; nothing here
 * invents links. buildFileTree is sidebar grouping only.
 */

const COLLECTION_PALETTE = [
  "#4a9eff",
  "#78d2aa",
  "#dc8c5a",
  "#af82f5",
  "#f573a0",
  "#5acde6",
  "#ebc35a",
  "#8caf6e",
];

const KIND_FALLBACK = {
  document: "#4a9eff",
  entity: "#4ae8ff",
};

export function hexToRgb(hex) {
  const value = hex.replace("#", "");
  return {
    r: parseInt(value.slice(0, 2), 16),
    g: parseInt(value.slice(2, 4), 16),
    b: parseInt(value.slice(4, 6), 16),
  };
}

function hashString(value) {
  let hash = 0;
  const text = String(value ?? "");
  for (let i = 0; i < text.length; i += 1) {
    hash = (hash * 31 + text.charCodeAt(i)) | 0;
  }
  return Math.abs(hash);
}

export function getCollectionColor(label) {
  if (!label) return null;
  return COLLECTION_PALETTE[hashString(label) % COLLECTION_PALETTE.length];
}

export function getNodeColor(node) {
  return getCollectionColor(node.collectionLabel) || KIND_FALLBACK[node.kind] || KIND_FALLBACK.document;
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

/**
 * Map GraphView -> { nodes, links } for force-graph.
 * Node ids are preserved exactly, so rendered links reference backend ids.
 */
export function buildGraphData(graphView) {
  const rawNodes = Array.isArray(graphView?.nodes) ? graphView.nodes : [];
  const rawEdges = Array.isArray(graphView?.edges) ? graphView.edges : [];

  const nodes = rawNodes.map((node) => {
    const isDocument = node.kind === "document";
    return {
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

/**
 * Sidebar grouping only. Never creates graph nodes or links.
 * @param {Array} documents DocumentSummary[] from GET /api/documents
 */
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
      ext: extensionOf(doc.file_name, doc.modality),
      group: folderKey,
      path: doc.file_path,
      summary: doc.summary ?? "",
      topics: Array.isArray(doc.topics) ? doc.topics : [],
      modality: doc.modality ?? null,
      numChunks: doc.num_chunks ?? 0,
      status: doc.status ?? "ready",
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
