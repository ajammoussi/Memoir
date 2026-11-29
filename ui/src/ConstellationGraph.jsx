import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import ForceGraph2D from "react-force-graph-2d";
import { forceCollide, forceManyBody, forceRadial } from "d3-force";
import { getCollectionColor, getNodeColor, highlightNodeIds } from "./data/graphAdapter";
import { COLLECTION_COLORS } from "./data/theme";
import { IconFit, IconZoomIn, IconZoomOut } from "./components/icons";

function seededRandom(seed) {
  let s = seed;
  return () => {
    s = (s * 16807) % 2147483647;
    return (s - 1) / 2147483646;
  };
}

const STAR_COUNT = 120;
const starSeed = seededRandom(113);
const STARS = Array.from({ length: STAR_COUNT }, () => ({
  x: (starSeed() - 0.5) * 3600,
  y: (starSeed() - 0.5) * 3600,
  r: starSeed() * 0.5 + 0.4,
  alpha: starSeed() * 0.17 + 0.18,
  phase: starSeed() * Math.PI * 2,
}));

function nodeHalfSize(node) {
  const degree = Math.max(0, node.degree || 0);
  if (node.kind === "entity") return 3 + Math.min(3, Math.sqrt(degree) * 1.2);
  const score = Math.min(1, Math.max(0, node.score || 0));
  return 4 + Math.min(6, Math.sqrt(degree) * 1.8) + score * 3;
}

function nodeRadius(node) {
  return node.kind === "entity" ? nodeHalfSize(node) * 1.414 : nodeHalfSize(node);
}

export default function ConstellationGraph({
  graphData,
  neighborMap,
  selectedNodeId,
  highlight,
  onClickNode,
  locateSignal,
  width,
  height,
}) {
  const graphRef = useRef(null);
  const graphDataRef = useRef(graphData);
  const frameRef = useRef(0);
  const nodeBirthRef = useRef({});
  const labelBoxesRef = useRef([]);
  const hoveredRef = useRef(null);
  const selectedRef = useRef(selectedNodeId);
  const activeNeighborsRef = useRef(new Set());
  const highlightRef = useRef(new Set());
  const labelThresholdRef = useRef({ document: 5, entity: 5 });
  const zoomTimerRef = useRef(null);
  const stopFitsRef = useRef(0);
  const stopFitTimerRef = useRef(null);
  const [zoomLabel, setZoomLabel] = useState(100);
  const [hovered, setHoveredState] = useState(null);

  const highlightIds = useMemo(() => highlightNodeIds(highlight), [highlight]);

  const activeNeighbors = useMemo(() => {
    const ids = new Set();
    const focus = [hovered?.id, selectedNodeId].filter(Boolean);
    for (const id of focus) {
      ids.add(id);
      const neighbors = neighborMap?.get(id);
      if (neighbors) neighbors.forEach((item) => ids.add(item));
    }
    return ids;
  }, [hovered, selectedNodeId, neighborMap]);

  useEffect(() => {
    graphDataRef.current = graphData;
    selectedRef.current = selectedNodeId;
    activeNeighborsRef.current = activeNeighbors;
    highlightRef.current = highlightIds;
    const nodes = graphData?.nodes || [];
    const maxDoc = nodes.filter((node) => node.kind === "document").reduce((max, node) => Math.max(max, node.degree || 0), 0);
    const maxEntity = nodes.filter((node) => node.kind === "entity").reduce((max, node) => Math.max(max, node.degree || 0), 0);
    labelThresholdRef.current = {
      document: Math.max(5, maxDoc * 0.8),
      entity: Math.max(2, maxEntity * 0.7),
    };
  }, [graphData, selectedNodeId, activeNeighbors, highlightIds]);

  useEffect(
    () => () => {
      clearTimeout(zoomTimerRef.current);
      clearTimeout(stopFitTimerRef.current);
    },
    []
  );

  // Physics
  useEffect(() => {
    const fg = graphRef.current;
    if (!fg) return;
    fg.d3Force(
      "radial",
      forceRadial(
        (node) => {
          if (node.kind === "entity") return 90;
          const groupIndex = Math.max(0, COLLECTION_COLORS.indexOf(getCollectionColor(node.collectionLabel)));
          return 190 + (groupIndex % 3) * 55;
        },
        0,
        0
      ).strength(0.25)
    );
    fg.d3Force(
      "collide",
      forceCollide()
        .radius((node) => nodeRadius(node) + 10)
        .iterations(2)
    );
    fg.d3Force("charge", forceManyBody().strength(-140).distanceMax(600));
    const link = fg.d3Force("link");
    if (link) {
      link.distance((edge) => 90 + 40 * (1 - (edge.weight ?? 0))).strength(0.12);
    }
    fg.d3Force("center", null);
    fg.d3ReheatSimulation();
  }, []);

  // Frame the graph after the initial layout has settled. Re-runs when the
  // visible node count changes (for example Documents -> Knowledge).
  useEffect(() => {
    if (!graphData?.nodes?.length) return undefined;
    const timers = [1200, 3200].map((delay) =>
      setTimeout(() => graphRef.current?.zoomToFit?.(500, 190), delay)
    );
    return () => timers.forEach((timer) => clearTimeout(timer));
  }, [graphData?.nodes?.length]);

  useEffect(() => {
    if (!locateSignal || !selectedNodeId) return;
    const node = graphData?.nodes?.find((item) => item.id === selectedNodeId);
    if (node && Number.isFinite(node.x) && Number.isFinite(node.y)) {
      graphRef.current?.centerAt?.(node.x, node.y, 450);
    }
  }, [locateSignal, selectedNodeId, graphData]);

  const setHovered = useCallback((node) => {
    hoveredRef.current = node || null;
    setHoveredState(node || null);
  }, []);

  const paintBackground = useCallback((ctx) => {
    frameRef.current += 1;
    labelBoxesRef.current = [];
    const t = frameRef.current;
    for (const star of STARS) {
      const alpha = star.alpha * (0.82 + Math.sin(t * 0.02 + star.phase) * 0.18);
      ctx.beginPath();
      ctx.arc(star.x, star.y, star.r, 0, Math.PI * 2);
      ctx.fillStyle = `rgba(233,229,218,${alpha.toFixed(3)})`;
      ctx.fill();
    }
  }, []);

  const paintNode = useCallback((node, ctx, globalScale) => {
    if (!Number.isFinite(node.x) || !Number.isFinite(node.y)) return;
    const hovered = hoveredRef.current;
    const activeNeighbors = activeNeighborsRef.current;
    const highlighted = highlightRef.current;
    const selected = selectedRef.current === node.id;
    const isHovered = hovered?.id === node.id;
    const dimmed =
      (hovered && !activeNeighbors.has(node.id)) ||
      (highlighted.size > 0 && !highlighted.has(node.id));
    const color = getNodeColor(node);
    const half = nodeHalfSize(node);
    const r = nodeRadius(node);

    if (!nodeBirthRef.current[node.id]) nodeBirthRef.current[node.id] = frameRef.current;
    const age = frameRef.current - nodeBirthRef.current[node.id];
    const entrance = Math.min(1, age / 12);
    const scale = 0.75 + 0.25 * (1 - Math.pow(1 - entrance, 3));
    const alpha = (dimmed ? 0.18 : 1) * (0.4 + 0.6 * entrance);
    if (alpha < 0.02) return;

    ctx.save();
    ctx.globalAlpha = alpha;

    if (node.kind === "entity") {
      const size = half * scale;
      ctx.beginPath();
      ctx.moveTo(node.x, node.y - size);
      ctx.lineTo(node.x + size, node.y);
      ctx.lineTo(node.x, node.y + size);
      ctx.lineTo(node.x - size, node.y);
      ctx.closePath();
      ctx.fillStyle = color;
      ctx.fill();
    } else {
      ctx.beginPath();
      ctx.arc(node.x, node.y, r * scale, 0, Math.PI * 2);
      ctx.fillStyle = color;
      ctx.fill();
    }

    if (selected) {
      ctx.beginPath();
      ctx.arc(node.x, node.y, r + 3, 0, Math.PI * 2);
      ctx.strokeStyle = "#D8A657";
      ctx.lineWidth = 1.5;
      ctx.stroke();
    } else if (isHovered) {
      ctx.beginPath();
      ctx.arc(node.x, node.y, r + 2, 0, Math.PI * 2);
      ctx.strokeStyle = "rgba(233,229,218,0.55)";
      ctx.lineWidth = 1;
      ctx.stroke();
    }

    const showLabel =
      selected ||
      isHovered ||
      (hovered && activeNeighbors.has(node.id)) ||
      (node.degree || 0) >= labelThresholdRef.current[node.kind === "entity" ? "entity" : "document"];
    if (showLabel) {
      const screenPx = globalScale >= 0.9 ? 11 : 10;
      const raw = String(node.label || node.name || "");
      const label = raw.length > 26 ? `${raw.slice(0, 25)}…` : raw;
      ctx.font = `${screenPx / globalScale}px 'Public Sans Variable', 'Segoe UI', sans-serif`;
      const width = ctx.measureText(label).width;
      const left = node.x - width / 2 - 2;
      const right = node.x + width / 2 + 2;
      const top = node.y + r + 3 / globalScale;
      const bottom = top + (screenPx + 3) / globalScale;
      const collision = labelBoxesRef.current.some(
        (box) => left < box.right && right > box.left && top < box.bottom && bottom > box.top
      );
      if (collision && !selected && !isHovered) {
        ctx.restore();
        return;
      }
      labelBoxesRef.current.push({ left, right, top, bottom });
      ctx.textAlign = "center";
      ctx.textBaseline = "top";
      const x = node.x;
      const y = top;
      ctx.lineWidth = 3 / globalScale;
      ctx.strokeStyle = "rgba(7,8,11,0.85)";
      ctx.strokeText(label, x, y);
      ctx.fillStyle = node.kind === "entity" ? "rgba(134,168,161,0.95)" : "rgba(233,229,218,0.92)";
      ctx.fillText(label, x, y);
    }

    ctx.restore();
  }, []);

  const paintPointerArea = useCallback((node, color, ctx) => {
    if (!Number.isFinite(node.x) || !Number.isFinite(node.y)) return;
    const r = nodeRadius(node) + 5;
    ctx.beginPath();
    if (node.kind === "entity") {
      ctx.moveTo(node.x, node.y - r);
      ctx.lineTo(node.x + r, node.y);
      ctx.lineTo(node.x, node.y + r);
      ctx.lineTo(node.x - r, node.y);
      ctx.closePath();
    } else {
      ctx.arc(node.x, node.y, r, 0, Math.PI * 2);
    }
    ctx.fillStyle = color;
    ctx.fill();
  }, []);

  const paintLink = useCallback((link, ctx) => {
    const source = typeof link.source === "object" ? link.source : null;
    const target = typeof link.target === "object" ? link.target : null;
    if (!source || !target || !Number.isFinite(source.x) || !Number.isFinite(target.x)) return;

    const hovered = hoveredRef.current;
    const selected = selectedRef.current;
    const active = hovered?.id || selected;
    const incident = active && (source.id === active || target.id === active);
    const dimmed = active && !incident;
    const mention = link.kind === "mentions";
    const weight = Math.max(0, Math.min(1, link.weight ?? 0));

    ctx.save();
    if (dimmed) {
      ctx.globalAlpha = 0.04;
      ctx.strokeStyle = "rgba(233,229,218,0.5)";
    } else if (incident) {
      ctx.globalAlpha = 1;
      ctx.strokeStyle = "rgba(216,166,87,0.55)";
      ctx.lineWidth = 1.2;
    } else if (mention) {
      ctx.globalAlpha = 1;
      ctx.strokeStyle = "rgba(134,168,161,0.22)";
      ctx.lineWidth = 1;
    } else {
      ctx.globalAlpha = 1;
      ctx.strokeStyle = `rgba(233,229,218,${(0.1 + weight * 0.18).toFixed(3)})`;
      ctx.lineWidth = 1;
    }
    if (mention) ctx.setLineDash([2, 4]);
    ctx.beginPath();
    ctx.moveTo(source.x, source.y);
    ctx.lineTo(target.x, target.y);
    ctx.stroke();
    ctx.setLineDash([]);

    if (incident) {
      const p = 0.35 + 0.3 * Math.sin(frameRef.current * 0.03);
      ctx.beginPath();
      ctx.arc(source.x + (target.x - source.x) * p, source.y + (target.y - source.y) * p, 1.6, 0, Math.PI * 2);
      ctx.fillStyle = "rgba(216,166,87,0.9)";
      ctx.fill();
    }
    ctx.restore();
  }, []);

  const handleZoom = useCallback((transform) => {
    clearTimeout(zoomTimerRef.current);
    zoomTimerRef.current = setTimeout(() => {
      setZoomLabel(Math.round((transform?.k ?? 1) * 100));
    }, 80);
  }, []);

  const zoomBy = (factor) => {
    const fg = graphRef.current;
    if (!fg) return;
    const current = typeof fg.zoom === "function" ? fg.zoom() : 1;
    fg.zoom(current * factor, 250);
  };

  return (
    <div className="graph-canvas">
      <ForceGraph2D
        ref={graphRef}
        graphData={graphData}
        nodeId="id"
        width={width}
        height={height}
        backgroundColor="rgba(0,0,0,0)"
        nodeCanvasObject={paintNode}
        nodeCanvasObjectMode={() => "replace"}
        nodePointerAreaPaint={paintPointerArea}
        linkCanvasObject={paintLink}
        linkCanvasObjectMode={() => "replace"}
        onRenderFramePre={paintBackground}
        onNodeHover={(node) => queueMicrotask(() => setHovered(node))}
        onNodeClick={(node) => {
          if (node) onClickNode?.(node);
        }}
        onBackgroundClick={() => graphRef.current?.zoomToFit?.(400, 180)}
        onEngineStop={() => {
          if (stopFitsRef.current >= 2) return;
          stopFitsRef.current += 1;
          stopFitTimerRef.current = setTimeout(() => graphRef.current?.zoomToFit?.(500, 190), 500);
        }}
        autoPauseRedraw={false}
        onZoom={handleZoom}
        warmupTicks={40}
        cooldownTicks={220}
        d3AlphaDecay={0.03}
        d3VelocityDecay={0.28}
        enableNodeDrag
        minZoom={0.3}
        maxZoom={8}
      />

      <div className="graph-controls">
        <button type="button" className="icon-btn" title="Zoom in" onClick={() => zoomBy(1.3)}>
          <IconZoomIn size={15} />
        </button>
        <button type="button" className="icon-btn" title="Zoom out" onClick={() => zoomBy(0.77)}>
          <IconZoomOut size={15} />
        </button>
        <button type="button" className="icon-btn" title="Fit graph" onClick={() => graphRef.current?.zoomToFit?.(400, 180)}>
          <IconFit size={14} />
        </button>
        <span className="zoom-readout">{zoomLabel}%</span>
      </div>

      <div className="graph-legend">
        <div className="legend-row">
          <span className="legend-dot" style={{ background: "var(--brass)" }} />
          Documents
        </div>
        <div className="legend-row">
          <span className="legend-entity" />
          Entities
        </div>
        <div className="legend-row">
          <span style={{ width: 6 }} />
          Sizes reflect connections
        </div>
      </div>

      <div className="graph-hint">Drag to pan · Scroll to zoom · Click a node to inspect</div>
    </div>
  );
}
