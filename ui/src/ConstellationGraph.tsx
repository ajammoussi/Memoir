import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import ForceGraph2D from "react-force-graph-2d";
import type {
  ForceGraphMethods,
  LinkObject,
  NodeObject,
} from "react-force-graph-2d";
import { forceCollide, forceManyBody, forceRadial } from "d3-force";
import type { ForceLink } from "d3-force";
import type { GraphData, GraphHighlight, GraphLink, WorkspaceNode } from "./types";
import { getNodeColor, highlightNodeIds } from "./data/graphAdapter";
import { COLLECTION_COLORS, getCollectionColor } from "./data/theme";
import { IconFit, IconZoomIn, IconZoomOut } from "./components/icons";

type PositionedNode = WorkspaceNode & { x: number; y: number };

function isPositionedNode(node: NodeObject | null | undefined): node is PositionedNode {
  return Boolean(node) && typeof node?.x === "number" && typeof node?.y === "number";
}

function seededRandom(seed: number): () => number {
  let value = seed;
  return () => {
    value = (value * 16807) % 2147483647;
    return (value - 1) / 2147483646;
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

function nodeHalfSize(node: WorkspaceNode): number {
  const degree = Math.max(0, node.degree || 0);
  if (node.kind === "entity") return 3 + Math.min(3, Math.sqrt(degree) * 1.2);
  const score = Math.min(1, Math.max(0, node.score || 0));
  return 4 + Math.min(6, Math.sqrt(degree) * 1.8) + score * 3;
}

function nodeRadius(node: WorkspaceNode): number {
  return node.kind === "entity" ? nodeHalfSize(node) * 1.414 : nodeHalfSize(node);
}

interface LabelBox {
  left: number;
  right: number;
  top: number;
  bottom: number;
}

interface ConstellationGraphProps {
  graphData: GraphData;
  neighborMap: Map<string, Set<string>>;
  selectedNodeId?: string | null;
  highlight: GraphHighlight;
  onClickNode?: (node: WorkspaceNode) => void;
  locateSignal: number;
  width: number;
  height: number;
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
}: ConstellationGraphProps) {
  const graphRef = useRef<ForceGraphMethods | undefined>(undefined);
  const graphDataRef = useRef(graphData);
  const frameRef = useRef(0);
  const nodeBirthRef = useRef<Record<string, number>>({});
  const labelBoxesRef = useRef<LabelBox[]>([]);
  const hoveredRef = useRef<WorkspaceNode | null>(null);
  const selectedRef = useRef<string | null | undefined>(selectedNodeId);
  const activeNeighborsRef = useRef<Set<string>>(new Set());
  const highlightRef = useRef<Set<string>>(new Set());
  const labelThresholdRef = useRef<{ document: number; entity: number }>({ document: 5, entity: 5 });
  const zoomTimerRef = useRef<number | undefined>(undefined);
  const stopFitsRef = useRef(0);
  const stopFitTimerRef = useRef<number | undefined>(undefined);
  const [zoomLabel, setZoomLabel] = useState(100);
  const [hovered, setHoveredState] = useState<WorkspaceNode | null>(null);

  const highlightIds = useMemo(() => highlightNodeIds(highlight), [highlight]);

  const activeNeighbors = useMemo(() => {
    const ids = new Set<string>();
    const focus = [hovered?.id, selectedNodeId].filter((id): id is string => Boolean(id));
    for (const id of focus) {
      ids.add(id);
      const neighbors = neighborMap.get(id);
      if (neighbors) neighbors.forEach((item) => ids.add(item));
    }
    return ids;
  }, [hovered, selectedNodeId, neighborMap]);

  useEffect(() => {
    graphDataRef.current = graphData;
    selectedRef.current = selectedNodeId;
    activeNeighborsRef.current = activeNeighbors;
    highlightRef.current = highlightIds;
    const nodes = graphData.nodes;
    const maxDoc = nodes
      .filter((node) => node.kind === "document")
      .reduce((max, node) => Math.max(max, node.degree || 0), 0);
    const maxEntity = nodes
      .filter((node) => node.kind === "entity")
      .reduce((max, node) => Math.max(max, node.degree || 0), 0);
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
    const forceGraph = graphRef.current;
    if (!forceGraph) return;
    const radial = forceRadial<WorkspaceNode>((node) => {
      if (node.kind === "entity") return 90;
      const groupIndex = Math.max(0, COLLECTION_COLORS.indexOf(getCollectionColor(node.collectionLabel) ?? ""));
      return 190 + (groupIndex % 3) * 55;
    }, 0, 0).strength(0.25);
    forceGraph.d3Force("radial", radial as never);
    forceGraph.d3Force(
      "collide",
      forceCollide<WorkspaceNode>().radius((node) => nodeRadius(node) + 10).iterations(2) as never
    );
    forceGraph.d3Force("charge", forceManyBody<WorkspaceNode>().strength(-140).distanceMax(600) as never);
    const link = forceGraph.d3Force("link") as unknown as ForceLink<WorkspaceNode, GraphLink> | undefined;
    if (link) {
      link.distance((edge) => 90 + 40 * (1 - (edge.weight ?? 0))).strength(0.12);
    }
    forceGraph.d3Force("center", null);
    forceGraph.d3ReheatSimulation();
  }, []);

  // Frame the graph after the initial layout has settled. Re-runs when the
  // visible node count changes (for example Documents -> Knowledge).
  useEffect(() => {
    if (!graphData.nodes.length) return undefined;
    const timers = [1200, 3200].map((delay) =>
      window.setTimeout(() => graphRef.current?.zoomToFit(500, 190), delay)
    );
    return () => timers.forEach((timer) => clearTimeout(timer));
  }, [graphData.nodes.length]);

  useEffect(() => {
    if (!locateSignal || !selectedNodeId) return;
    const node = graphData.nodes.find((item) => item.id === selectedNodeId);
    if (node && typeof node.x === "number" && typeof node.y === "number") {
      graphRef.current?.centerAt(node.x, node.y, 450);
    }
  }, [locateSignal, selectedNodeId, graphData]);

  const setHovered = useCallback((node: WorkspaceNode | null) => {
    hoveredRef.current = node;
    setHoveredState(node);
  }, []);

  const paintBackground = useCallback((ctx: CanvasRenderingContext2D) => {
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

  const paintNode = useCallback(
    (node: NodeObject, ctx: CanvasRenderingContext2D, globalScale: number) => {
      if (!isPositionedNode(node)) return;
      const hoveredNode = hoveredRef.current;
      const activeNeighbors = activeNeighborsRef.current;
      const highlighted = highlightRef.current;
      const selected = selectedRef.current === node.id;
      const isHovered = hoveredNode?.id === node.id;
      const dimmed =
        Boolean(hoveredNode) && !activeNeighbors.has(node.id) ||
        (highlighted.size > 0 && !highlighted.has(node.id));
      const color = getNodeColor(node);
      const half = nodeHalfSize(node);
      const radius = nodeRadius(node);

      if (!nodeBirthRef.current[node.id]) nodeBirthRef.current[node.id] = frameRef.current;
      const age = frameRef.current - (nodeBirthRef.current[node.id] ?? 0);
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
        ctx.arc(node.x, node.y, radius * scale, 0, Math.PI * 2);
        ctx.fillStyle = color;
        ctx.fill();
      }

      if (selected) {
        ctx.beginPath();
        ctx.arc(node.x, node.y, radius + 3, 0, Math.PI * 2);
        ctx.strokeStyle = "#D8A657";
        ctx.lineWidth = 1.5;
        ctx.stroke();
      } else if (isHovered) {
        ctx.beginPath();
        ctx.arc(node.x, node.y, radius + 2, 0, Math.PI * 2);
        ctx.strokeStyle = "rgba(233,229,218,0.55)";
        ctx.lineWidth = 1;
        ctx.stroke();
      }

      const showLabel =
        selected ||
        isHovered ||
        (Boolean(hoveredNode) && activeNeighbors.has(node.id)) ||
        (node.degree || 0) >= labelThresholdRef.current[node.kind === "entity" ? "entity" : "document"];
      if (showLabel) {
        const screenPx = globalScale >= 0.9 ? 11 : 10;
        const raw = String(node.label || node.name || "");
        const label = raw.length > 26 ? `${raw.slice(0, 25)}…` : raw;
        ctx.font = `${screenPx / globalScale}px 'Public Sans Variable', 'Segoe UI', sans-serif`;
        const textWidth = ctx.measureText(label).width;
        const left = node.x - textWidth / 2 - 2;
        const right = node.x + textWidth / 2 + 2;
        const top = node.y + radius + 3 / globalScale;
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
        ctx.lineWidth = 3 / globalScale;
        ctx.strokeStyle = "rgba(7,8,11,0.85)";
        ctx.strokeText(label, node.x, top);
        ctx.fillStyle = node.kind === "entity" ? "rgba(134,168,161,0.95)" : "rgba(233,229,218,0.92)";
        ctx.fillText(label, node.x, top);
      }

      ctx.restore();
    },
    []
  );

  const paintPointerArea = useCallback(
    (node: NodeObject, color: string, ctx: CanvasRenderingContext2D) => {
      if (!isPositionedNode(node)) return;
      const radius = nodeRadius(node) + 5;
      ctx.beginPath();
      if (node.kind === "entity") {
        ctx.moveTo(node.x, node.y - radius);
        ctx.lineTo(node.x + radius, node.y);
        ctx.lineTo(node.x, node.y + radius);
        ctx.lineTo(node.x - radius, node.y);
        ctx.closePath();
      } else {
        ctx.arc(node.x, node.y, radius, 0, Math.PI * 2);
      }
      ctx.fillStyle = color;
      ctx.fill();
    },
    []
  );

  const paintLink = useCallback((link: LinkObject, ctx: CanvasRenderingContext2D) => {
    const graphLink = link as LinkObject & GraphLink;
    const source = typeof graphLink.source === "object" ? graphLink.source : null;
    const target = typeof graphLink.target === "object" ? graphLink.target : null;
    if (!isPositionedNode(source) || !isPositionedNode(target)) return;

    const hoveredNode = hoveredRef.current;
    const selected = selectedRef.current;
    const active = hoveredNode?.id || selected;
    const incident = Boolean(active) && (source.id === active || target.id === active);
    const dimmed = Boolean(active) && !incident;
    const mention = graphLink.kind === "mentions";
    const weight = Math.max(0, Math.min(1, graphLink.weight ?? 0));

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
      const progress = 0.35 + 0.3 * Math.sin(frameRef.current * 0.03);
      ctx.beginPath();
      ctx.arc(
        source.x + (target.x - source.x) * progress,
        source.y + (target.y - source.y) * progress,
        1.6,
        0,
        Math.PI * 2
      );
      ctx.fillStyle = "rgba(216,166,87,0.9)";
      ctx.fill();
    }
    ctx.restore();
  }, []);

  const handleZoom = useCallback((transform: { k: number }) => {
    clearTimeout(zoomTimerRef.current);
    zoomTimerRef.current = window.setTimeout(() => {
      setZoomLabel(Math.round((transform.k ?? 1) * 100));
    }, 80);
  }, []);

  const zoomBy = (factor: number) => {
    const forceGraph = graphRef.current;
    if (!forceGraph) return;
    forceGraph.zoom(forceGraph.zoom() * factor, 250);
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
        onNodeHover={(node) => queueMicrotask(() => setHovered(isPositionedNode(node) ? node : null))}
        onNodeClick={(node) => {
          if (isPositionedNode(node)) onClickNode?.(node);
        }}
        onBackgroundClick={() => graphRef.current?.zoomToFit(400, 180)}
        onEngineStop={() => {
          if (stopFitsRef.current >= 2) return;
          stopFitsRef.current += 1;
          stopFitTimerRef.current = window.setTimeout(
            () => graphRef.current?.zoomToFit(500, 190),
            500
          );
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
        <button
          type="button"
          className="icon-btn"
          title="Fit graph"
          onClick={() => graphRef.current?.zoomToFit(400, 180)}
        >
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
