/** Design tokens and small display helpers shared by the workspace UI. */

export const COLLECTION_COLORS = [
  "#D8A657",
  "#86A8A1",
  "#8C93C9",
  "#C58B7A",
  "#9BB07A",
  "#B58BC0",
];

export function hexToRgb(hex) {
  const value = String(hex || "").replace("#", "");
  return {
    r: parseInt(value.slice(0, 2), 16) || 0,
    g: parseInt(value.slice(2, 4), 16) || 0,
    b: parseInt(value.slice(4, 6), 16) || 0,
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
  return COLLECTION_COLORS[hashString(label) % COLLECTION_COLORS.length];
}

const EXT_COLORS = {
  image: "#C58B7A",
  table: "#9BB07A",
  audio: "#B58BC0",
  pdf: "#CF7A68",
  doc: "#8C93C9",
  code: "#86A8A1",
  text: "#BDB8AC",
  file: "#8D897E",
  folder: "#D8A657",
  entity: "#86A8A1",
};

export function getExtColor(ext) {
  return EXT_COLORS[extKind(ext)] || EXT_COLORS.file;
}

const EXT_KINDS = {
  pdf: "pdf",
  png: "image",
  jpg: "image",
  jpeg: "image",
  webp: "image",
  gif: "image",
  svg: "image",
  csv: "table",
  xlsx: "table",
  xls: "table",
  mp3: "audio",
  wav: "audio",
  ogg: "audio",
  m4a: "audio",
  md: "text",
  txt: "text",
  rtf: "text",
  doc: "doc",
  docx: "doc",
  py: "code",
  js: "code",
  jsx: "code",
  ts: "code",
  tsx: "code",
  json: "code",
  sh: "code",
  sql: "code",
};

export function extKind(ext) {
  if (!ext) return "file";
  return EXT_KINDS[String(ext).toLowerCase()] || "file";
}

export function relativeTime(iso) {
  if (!iso) return "—";
  const time = new Date(iso).getTime();
  if (!Number.isFinite(time)) return "—";
  const seconds = Math.max(0, Math.floor((Date.now() - time) / 1000));
  if (seconds < 45) return "just now";
  if (seconds < 3600) return `${Math.floor(seconds / 60) ? `${Math.floor(seconds / 60)}m` : `${seconds}s`} ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)}h ago`;
  return `${Math.floor(seconds / 86400)}d ago`;
}
