import { useRef, useCallback, useEffect, useMemo } from "react";
import ForceGraph2D from "react-force-graph-2d";
import { forceRadial, forceCollide, forceManyBody } from "d3-force";
import { getNodeColor, getNodeRgb, getCollectionColor, hexToRgb, highlightNodeIds } from "./data/graphAdapter";

const MAX_HULL_NODES = 120;
const HULL_FRAME_INTERVAL = 3;
const PARTICLES_PER_LINK = 1;
const PARTICLE_SPEED = 0.004;
const PARTICLE_RADIUS = 1.4;

// ── Deterministic pseudo-random (seeded) ──
function seededRandom(seed) {
  let s = seed;
  return () => {
    s = (s * 16807 + 0) % 2147483647;
    return (s - 1) / 2147483646;
  };
}

// ── Pre-generate star field data (positions are static) ──
const STAR_COUNT = 300;
const starSeed = seededRandom(42);
const STARS = Array.from({ length: STAR_COUNT }, () => ({
  x: (starSeed() - 0.5) * 4000,
  y: (starSeed() - 0.5) * 4000,
  r: starSeed() * 1.2 + 0.3,
  opacity: starSeed() * 0.6 + 0.15,
  twinkleSpeed: starSeed() * 0.003 + 0.001,
  twinklePhase: starSeed() * Math.PI * 2,
}));

const NEBULAE = [
  { x: -200, y: -150, radius: 500, color: [100, 40, 200], opacity: 0.35 },
  { x: 220, y: 80, radius: 450, color: [30, 90, 200], opacity: 0.3 },
  { x: -60, y: 250, radius: 400, color: [20, 160, 180], opacity: 0.25 },
  { x: 350, y: -220, radius: 360, color: [180, 30, 120], opacity: 0.22 },
  { x: -350, y: 60, radius: 420, color: [50, 60, 200], opacity: 0.2 },
  { x: 50, y: -50, radius: 550, color: [60, 30, 140], opacity: 0.18 },
];

const BACKGROUND_SIZE = 2400;

/**
 * Nebula clouds and the star field never change, so render them once into an
 * offscreen canvas and blit that image each frame instead of rebuilding a
 * dozen radial gradients per frame.
 */
function createBackgroundCanvas() {
  if (typeof document === "undefined") return null;
  const canvas = document.createElement("canvas");
  canvas.width = BACKGROUND_SIZE;
  canvas.height = BACKGROUND_SIZE;
  const ctx = canvas.getContext("2d");
  if (!ctx) return null;
  const cx = BACKGROUND_SIZE / 2;
  const cy = BACKGROUND_SIZE / 2;

  ctx.save();
  ctx.globalCompositeOperation = "screen";
  for (const neb of NEBULAE) {
    const grad = ctx.createRadialGradient(cx + neb.x, cy + neb.y, 0, cx + neb.x, cy + neb.y, neb.radius);
    const [r, g, b] = neb.color;
    grad.addColorStop(0, `rgba(${r},${g},${b},${neb.opacity})`);
    grad.addColorStop(0.2, `rgba(${r},${g},${b},${neb.opacity * 0.7})`);
    grad.addColorStop(0.5, `rgba(${r},${g},${b},${neb.opacity * 0.3})`);
    grad.addColorStop(0.8, `rgba(${r},${g},${b},${neb.opacity * 0.08})`);
    grad.addColorStop(1, `rgba(${r},${g},${b},0)`);
    ctx.beginPath();
    ctx.arc(cx + neb.x, cy + neb.y, neb.radius, 0, Math.PI * 2);
    ctx.fillStyle = grad;
    ctx.fill();
  }
  ctx.restore();

  for (const star of STARS) {
    ctx.beginPath();
    ctx.arc(cx + star.x, cy + star.y, star.r, 0, Math.PI * 2);
    ctx.fillStyle = `rgba(220,230,255,${star.opacity.toFixed(3)})`;
    ctx.fill();
  }

  return canvas;
}

// ── Convex hull (monotone chain) ──
function convexHull(points) {
  if (points.length <= 2) return [...points];
  const sorted = [...points].sort((a, b) => a.x - b.x || a.y - b.y);
  const cross = (O, A, B) => (A.x - O.x) * (B.y - O.y) - (A.y - O.y) * (B.x - O.x);
  const lower = [];
  for (const p of sorted) {
    while (lower.length >= 2 && cross(lower[lower.length - 2], lower[lower.length - 1], p) <= 0) lower.pop();
    lower.push(p);
  }
  const upper = [];
  for (let i = sorted.length - 1; i >= 0; i -= 1) {
    while (upper.length >= 2 && cross(upper[upper.length - 2], upper[upper.length - 1], sorted[i]) <= 0) upper.pop();
    upper.push(sorted[i]);
  }
  lower.pop();
  upper.pop();
  return lower.concat(upper);
}

function expandHull(hull, padding) {
  if (hull.length === 0) return hull;
  const cx = hull.reduce((s, p) => s + p.x, 0) / hull.length;
  const cy = hull.reduce((s, p) => s + p.y, 0) / hull.length;
  return hull.map((p) => {
    const dx = p.x - cx;
    const dy = p.y - cy;
    const dist = Math.sqrt(dx * dx + dy * dy) || 1;
    return { x: p.x + (dx / dist) * padding, y: p.y + (dy / dist) * padding };
  });
}

function drawSmoothHull(ctx, hull) {
  if (hull.length < 3) return;
  const mid = (a, b) => ({ x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 });
  const start = mid(hull[hull.length - 1], hull[0]);
  ctx.beginPath();
  ctx.moveTo(start.x, start.y);
  for (let i = 0; i < hull.length; i += 1) {
    const curr = hull[i];
    const next = hull[(i + 1) % hull.length];
    const m = mid(curr, next);
    ctx.quadraticCurveTo(curr.x, curr.y, m.x, m.y);
  }
  ctx.closePath();
}

function groupKeyFor(node) {
  if (node.collectionLabel) return `collection:${node.collectionLabel}`;
  return `kind:${node.kind}`;
}

function groupColor(key, nodes) {
  if (key.startsWith("collection:")) return hexToRgb(getCollectionColor(key.slice("collection:".length)));
  const sample = nodes[0];
  return sample ? getNodeRgb(sample) : null;
}

export default function ConstellationGraph({
  graphData,
  neighborMap,
  hoveredNode,
  selectedNodeId,
  highlight,
  onHoverNode,
  onClickNode,
  onZoomChange,
  width,
  height,
}) {
  const graphRef = useRef(null);
  const graphDataRef = useRef(graphData);
  const frameRef = useRef(0);
  const nodeBirthRef = useRef({});
  const groupCentroidsRef = useRef({});
  const backgroundRef = useRef(null);

  const highlightIds = useMemo(() => highlightNodeIds(highlight), [highlight]);
  const hasHighlight = (highlight?.doc_ids?.length ?? 0) > 0;

  // ForceGraph2D fires these callbacks from its own render/setup path, so the
  // parent setState calls must be deferred out of that render pass.
  const zoomTimerRef = useRef(null);
  const handleZoomChange = useCallback(
    (transform) => {
      const k = transform?.k ?? 1;
      clearTimeout(zoomTimerRef.current);
      zoomTimerRef.current = setTimeout(() => onZoomChange?.(k), 80);
    },
    [onZoomChange]
  );
  const handleHoverNode = useCallback(
    (node) => {
      const id = node?.id ?? null;
      queueMicrotask(() => onHoverNode?.(id));
    },
    [onHoverNode]
  );

  useEffect(
    () => () => {
      clearTimeout(zoomTimerRef.current);
    },
    []
  );

  const maxDegree = useMemo(() => {
    const nodes = graphData?.nodes || [];
    return nodes.reduce((max, node) => Math.max(max, node.degree || 0), 0);
  }, [graphData]);

  // Refs for paint callbacks — avoids recreating callbacks on every hover
  const hoverRef = useRef(null);
  const selectedRef = useRef(null);
  const neighborSetRef = useRef(new Set());
  const highlightRef = useRef(highlightIds);
  const hasHighlightRef = useRef(hasHighlight);
  const maxDegreeRef = useRef(maxDegree);

  const neighborSet = useMemo(() => {
    if (hoveredNode == null) return new Set();
    const s = new Set([hoveredNode]);
    const nbs = neighborMap?.get(hoveredNode);
    if (nbs) nbs.forEach((n) => s.add(n));
    return s;
  }, [hoveredNode, neighborMap]);

  // Paint callbacks read latest props through refs; sync after render.
  useEffect(() => {
    graphDataRef.current = graphData;
    hoverRef.current = hoveredNode;
    selectedRef.current = selectedNodeId;
    neighborSetRef.current = neighborSet;
    highlightRef.current = highlightIds;
    hasHighlightRef.current = hasHighlight;
    maxDegreeRef.current = maxDegree;
  }, [graphData, hoveredNode, selectedNodeId, neighborSet, highlightIds, hasHighlight, maxDegree]);

  // ── Configure d3 forces ──
  useEffect(() => {
    const fg = graphRef.current;
    if (!fg) return;

    fg.d3Force(
      "radial",
      forceRadial(
        (node) => {
          const degree = Math.min(node.degree || 0, 12);
          if (node.kind === "entity") return 40 + (12 - degree) * 6;
          return 110 + (12 - degree) * 18;
        },
        0,
        0
      ).strength((node) => (node.kind === "entity" ? 0.5 : 0.35))
    );

    fg.d3Force(
      "collide",
      forceCollide()
        .radius((node) => nodeRadius(node, maxDegreeRef.current) + 6)
        .strength(0.9)
        .iterations(2)
    );

    fg.d3Force("charge", forceManyBody().strength(-45).distanceMax(350));

    const lf = fg.d3Force("link");
    if (lf) lf.distance(80).strength(0.12);

    fg.d3Force("center", null);
    fg.d3ReheatSimulation();
  }, []);

  // Center on selected node when it changes
  useEffect(() => {
    const fg = graphRef.current;
    if (!fg || !selectedNodeId) return;
    const node = graphData?.nodes?.find((n) => n.id === selectedNodeId);
    if (node && node.x != null) {
      fg.centerAt(node.x, node.y, 500);
      fg.zoom(2.2, 500);
    }
  }, [selectedNodeId, graphData]);

  // ── Node painter ──
  const paintNode = useCallback((node, ctx, globalScale) => {
    if (node.x == null || node.y == null) return;

    const r = nodeRadius(node, maxDegreeRef.current);
    const color = getNodeColor(node);
    const isEntity = node.kind === "entity";
    const hovered = hoverRef.current;
    const nSet = neighborSetRef.current;
    const selId = selectedRef.current;
    const highlighted = highlightRef.current;
    const dimForHighlight = hasHighlightRef.current && highlighted.size > 0 && !highlighted.has(node.id);
    const t = frameRef.current;

    const dimmedByHover = hovered != null && hovered !== node.id && !nSet.has(node.id);
    const isSelected = selId === node.id;

    // ── Entrance animation ──
    if (!nodeBirthRef.current[node.id]) {
      nodeBirthRef.current[node.id] = t;
    }
    const age = t - nodeBirthRef.current[node.id];
    const entranceT = Math.min(age / 12, 1);
    const easeOut = 1 - Math.pow(1 - entranceT, 3);
    const entranceScale = 0.75 + 0.25 * easeOut;
    const entranceAlpha = 0.35 + 0.65 * easeOut;
    const vr = r * entranceScale;

    const alpha = Math.min(dimForHighlight ? 0.15 : 1, dimmedByHover ? 0.12 : 1) * entranceAlpha;
    if (alpha < 0.01) return;

    ctx.save();
    ctx.globalAlpha = alpha;

    // ── Pulsing glow (selected: breathing, otherwise: static) ──
    const pulse = isSelected ? Math.sin(t * 0.06) * 0.35 + 1 : 1;
    const glowR = vr * (isEntity ? 2.2 : 2.6) * pulse;
    const grad = ctx.createRadialGradient(node.x, node.y, vr * 0.3, node.x, node.y, glowR);
    const glowIntensity = isSelected ? "88" : "66";
    grad.addColorStop(0, color + glowIntensity);
    grad.addColorStop(0.5, color + "22");
    grad.addColorStop(1, color + "00");
    ctx.beginPath();
    ctx.arc(node.x, node.y, glowR, 0, 2 * Math.PI);
    ctx.fillStyle = grad;
    ctx.fill();

    // Core
    ctx.beginPath();
    ctx.arc(node.x, node.y, vr, 0, 2 * Math.PI);
    ctx.fillStyle = color;
    ctx.shadowColor = color;
    ctx.shadowBlur = (isEntity ? 8 : 10) * (isSelected ? pulse : 1);
    ctx.fill();
    ctx.shadowBlur = 0;

    // Specular
    const inner = ctx.createRadialGradient(node.x - vr * 0.25, node.y - vr * 0.25, 0, node.x, node.y, vr);
    inner.addColorStop(0, "#ffffff88");
    inner.addColorStop(0.4, "#ffffff22");
    inner.addColorStop(1, "#ffffff00");
    ctx.beginPath();
    ctx.arc(node.x, node.y, vr, 0, 2 * Math.PI);
    ctx.fillStyle = inner;
    ctx.fill();

    // Selection ring
    if (isSelected) {
      const ringR = vr + 3 + Math.sin(t * 0.06) * 1.5;
      ctx.beginPath();
      ctx.arc(node.x, node.y, ringR, 0, 2 * Math.PI);
      ctx.strokeStyle = `rgba(255,255,255,${0.4 + Math.sin(t * 0.04) * 0.15})`;
      ctx.lineWidth = 1.5;
      ctx.setLineDash([3, 3]);
      ctx.lineDashOffset = -t * 0.5;
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.lineDashOffset = 0;
    }

    // Label
    const labelAlpha = globalScale < 0.6 ? 0 : globalScale < 1.2 ? (globalScale - 0.6) / 0.6 : 1;
    const showLabel = labelAlpha > 0.01 && (!dimmedByHover || isSelected || isEntity || node.kind === "document");
    if (showLabel) {
      const fontSize = Math.max(10 / globalScale, vr * 0.7);
      ctx.font = `${fontSize}px 'Inter', 'SF Pro', sans-serif`;
      ctx.textAlign = "center";
      ctx.textBaseline = "top";
      const baseAlpha = dimmedByHover || dimForHighlight ? 0.3 : 0.82;
      ctx.fillStyle = `rgba(255,255,255,${(baseAlpha * labelAlpha).toFixed(2)})`;
      ctx.fillText(node.label, node.x, node.y + vr + 3);
    }

    ctx.restore();
  }, []);

  // ── Link painter (edge-bundled Bezier curves) ──
  const paintLink = useCallback((link, ctx) => {
    const source = typeof link.source === "object" ? link.source : null;
    const target = typeof link.target === "object" ? link.target : null;
    if (!source || !target || source.x == null || target.x == null) return;

    const hovered = hoverRef.current;
    const nSet = neighborSetRef.current;
    const highlighted = highlightRef.current;
    const hasHighlightNow = hasHighlightRef.current;

    const hoverDimmed = hovered != null && !nSet.has(source.id) && !nSet.has(target.id);
    const highlightDimmed =
      hasHighlightNow && highlighted.size > 0 && !highlighted.has(source.id) && !highlighted.has(target.id);
    const dimmed = hoverDimmed || highlightDimmed;

    const centroids = groupCentroidsRef.current;
    const mx = (source.x + target.x) / 2;
    const my = (source.y + target.y) / 2;
    const sourceGroup = groupKeyFor(source);
    const targetGroup = groupKeyFor(target);
    let cpx;
    let cpy;
    if (sourceGroup === targetGroup && centroids[sourceGroup]) {
      const c = centroids[sourceGroup];
      cpx = mx + (c.x - mx) * 0.4;
      cpy = my + (c.y - my) * 0.4;
    } else {
      const dx = target.x - source.x;
      const dy = target.y - source.y;
      const len = Math.sqrt(dx * dx + dy * dy) || 1;
      cpx = mx + (-dy / len) * 25;
      cpy = my + (dx / len) * 25;
    }

    ctx.save();
    ctx.globalAlpha = dimmed ? 0.04 : 0.3;
    ctx.strokeStyle = "#4488ff";
    ctx.lineWidth = dimmed ? 0.3 : 0.8;
    ctx.shadowColor = "#4488ff";
    ctx.shadowBlur = dimmed ? 0 : 6;
    ctx.beginPath();
    ctx.moveTo(source.x, source.y);
    ctx.quadraticCurveTo(cpx, cpy, target.x, target.y);
    ctx.stroke();
    ctx.shadowBlur = 0;

    if (!dimmed) {
      const t = frameRef.current;
      for (let i = 0; i < PARTICLES_PER_LINK; i += 1) {
        const phase = i / PARTICLES_PER_LINK;
        const p = (t * PARTICLE_SPEED + phase) % 1;
        const omp = 1 - p;
        const px = omp * omp * source.x + 2 * omp * p * cpx + p * p * target.x;
        const py = omp * omp * source.y + 2 * omp * p * cpy + p * p * target.y;
        ctx.beginPath();
        ctx.arc(px, py, PARTICLE_RADIUS, 0, Math.PI * 2);
        ctx.fillStyle = `rgba(140,200,255,${(0.5 + p * 0.4).toFixed(2)})`;
        ctx.fill();
      }
    }
    ctx.restore();
  }, []);

  const paintPointerArea = useCallback((node, color, ctx) => {
    if (node.x == null || node.y == null) return;
    const r = nodeRadius(node, maxDegreeRef.current);
    ctx.beginPath();
    ctx.arc(node.x, node.y, r + 4, 0, 2 * Math.PI);
    ctx.fillStyle = color;
    ctx.fill();
  }, []);

  // ── Background: pre-rendered nebula/star field + collection hulls ──
  const paintBackground = useCallback((ctx) => {
    if (!backgroundRef.current) backgroundRef.current = createBackgroundCanvas();
    if (backgroundRef.current) {
      const half = BACKGROUND_SIZE / 2;
      ctx.drawImage(backgroundRef.current, -half, -half, BACKGROUND_SIZE, BACKGROUND_SIZE);
    }

    frameRef.current += 1;
    const frame = frameRef.current;

    const nodes = graphDataRef.current?.nodes;
    if (!nodes || nodes.length === 0) return;

    // Centroids for edge bundling (cheap, every frame).
    const groups = {};
    for (const node of nodes) {
      if (node.x == null || node.y == null) continue;
      const key = groupKeyFor(node);
      if (!groups[key]) groups[key] = [];
      groups[key].push(node);
    }

    const centroids = {};
    for (const [key, groupNodes] of Object.entries(groups)) {
      centroids[key] = {
        x: groupNodes.reduce((s, n) => s + n.x, 0) / groupNodes.length,
        y: groupNodes.reduce((s, n) => s + n.y, 0) / groupNodes.length,
      };
    }
    groupCentroidsRef.current = centroids;

    if (nodes.length > MAX_HULL_NODES) return;
    if (frame % HULL_FRAME_INTERVAL !== 0) return;

    ctx.save();
    for (const [key, groupNodes] of Object.entries(groups)) {
      if (groupNodes.length < 3) continue;
      const points = groupNodes.map((n) => ({ x: n.x, y: n.y }));
      const hull = convexHull(points);
      if (hull.length < 3) continue;
      const expanded = expandHull(hull, 35);
      const rgb = groupColor(key, groupNodes);
      if (!rgb) continue;
      const { r, g, b } = rgb;

      drawSmoothHull(ctx, expanded);
      ctx.fillStyle = `rgba(${r},${g},${b},0.07)`;
      ctx.fill();

      drawSmoothHull(ctx, expanded);
      ctx.strokeStyle = `rgba(${r},${g},${b},0.2)`;
      ctx.lineWidth = 1;
      ctx.shadowColor = `rgba(${r},${g},${b},0.35)`;
      ctx.shadowBlur = 12;
      ctx.stroke();
      ctx.shadowBlur = 0;
    }
    ctx.restore();
  }, []);

  return (
    <ForceGraph2D
      ref={graphRef}
      graphData={graphData}
      nodeId="id"
      width={width}
      height={height}
      backgroundColor="#05050a"
      nodeCanvasObject={paintNode}
      nodeCanvasObjectMode={() => "replace"}
      nodePointerAreaPaint={paintPointerArea}
      linkCanvasObject={paintLink}
      linkCanvasObjectMode={() => "replace"}
      onRenderFramePre={paintBackground}
      onNodeHover={handleHoverNode}
      onNodeClick={(node) => {
        if (node) onClickNode?.(node);
      }}
      onBackgroundClick={() => {
        const fg = graphRef.current;
        if (fg) {
          fg.centerAt(0, 0, 500);
          fg.zoom(1, 500);
        }
      }}
      onZoom={handleZoomChange}
      cooldownTicks={180}
      warmupTicks={60}
      d3AlphaDecay={0.02}
      d3AlphaMin={0.01}
      d3VelocityDecay={0.3}
      enableNodeDrag
      minZoom={0.3}
      maxZoom={8}
    />
  );
}

function nodeRadius(node, maxDegree) {
  const degree = Math.max(0, node.degree || 0);
  const score = Math.min(1, Math.max(0, node.score || 0));
  if (node.kind === "entity") {
    return 3 + Math.min(4, Math.sqrt(degree) * 1.6 + score * 2);
  }
  const degreeNorm = maxDegree > 0 ? Math.min(1, degree / maxDegree) : 0;
  return 5 + degreeNorm * 7 + score * 5;
}
