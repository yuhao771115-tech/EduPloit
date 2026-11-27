import { useEffect, useMemo, useRef } from "react";
import type { CSSProperties } from "react";

export type RelationKind = "prerequisite" | "contains" | "compare";
type Connection = { source: string; target: string; kind: RelationKind };
type NodeLabel = { id: string; name: string };
type Point = { x: number; y: number; size: number };

function radialLayout(nodes: NodeLabel[], relations: Connection[], center: string) {
  const children = new Map<string, string[]>();
  const levels = new Map<string, number>();
  const hierarchy = new Map(nodes.map(({ id }) => [id, [] as string[]]));
  for (const edge of relations) {
    if (edge.kind !== "contains") continue;
    hierarchy.get(edge.source)?.push(edge.target);
    hierarchy.get(edge.target)?.push(edge.source);
  }

  function addBranch(id: string, parent?: string) {
    levels.set(id, parent ? (levels.get(parent) ?? 0) + 1 : 0);
    children.set(id, []);
    if (parent) children.get(parent)?.push(id);
    for (const neighbor of hierarchy.get(id) ?? []) {
      if (!levels.has(neighbor)) addBranch(neighbor, id);
    }
  }

  addBranch(center);
  for (const node of nodes) {
    if (levels.has(node.id)) continue;
    const bridge = relations.find((edge) => (edge.source === node.id && levels.has(edge.target))
      || (edge.target === node.id && levels.has(edge.source)));
    addBranch(node.id, bridge ? (bridge.source === node.id ? bridge.target : bridge.source) : center);
  }

  const weights = new Map<string, number>();
  function leafCount(id: string): number {
    const total = (children.get(id) ?? []).reduce((count, item) => count + leafCount(item), 0);
    const weight = Math.max(1, total);
    weights.set(id, weight);
    return weight;
  }
  leafCount(center);
  const maxLevel = Math.max(1, ...levels.values());
  const startRadius = Math.min(.68, .44 * 3 / maxLevel);
  const positions = new Map<string, Point>([[center, { x: 50, y: 48, size: 56 }]]);

  function place(parent: string, start: number, span: number) {
    const branches = children.get(parent) ?? [];
    const total = branches.reduce((sum, id) => sum + (weights.get(id) ?? 1), 0);
    let angle = start;
    for (const id of branches) {
      const slice = span * (weights.get(id) ?? 1) / total;
      const mid = angle + slice / 2;
      const level = levels.get(id) ?? 1;
      const radius = startRadius + (1 - startRadius) * (level - 1) / Math.max(1, maxLevel - 1);
      positions.set(id, { x: 50 + 41 * radius * Math.cos(mid), y: 48 + 39 * radius * Math.sin(mid), size: level === 1 ? 38 : 28 });
      place(id, angle, slice);
      angle += slice;
    }
  }

  const first = children.get(center)?.[0];
  const firstHalf = first ? Math.PI * (weights.get(first) ?? 1) / (weights.get(center) ?? 1) : 0;
  place(center, -Math.PI * .67 - firstHalf, 2 * Math.PI);
  return positions;
}

const colors: Record<RelationKind, string> = { contains: "#b0c4ce", prerequisite: "#6681bb", compare: "#9b79c4" };

type Bounds = { left: number; right: number; top: number; bottom: number };

function overlap(a: Bounds, b: Bounds) {
  return Math.max(0, Math.min(a.right, b.right) - Math.max(a.left, b.left))
    * Math.max(0, Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top));
}

function placeLabels(stage: HTMLElement) {
  const stageBounds = stage.getBoundingClientRect();
  const items = Array.from(stage.querySelectorAll<HTMLButtonElement>(".kg-point")).map((button) => ({
    button,
    dot: button.querySelector(".kg-point-dot")!.getBoundingClientRect(),
    label: button.querySelector(".kg-point-label")!.getBoundingClientRect(),
  }));
  const occupied: Bounds[] = items.map(({ dot }) => dot);

  for (const { button, dot, label } of items) {
    const centeredX = dot.left + (dot.width - label.width) / 2;
    const centeredY = dot.top + (dot.height - label.height) / 2;
    const candidates = [
      { side: "bottom", x: centeredX, y: dot.bottom + 4 },
      { side: "top", x: centeredX, y: dot.top - label.height - 4 },
      { side: "left", x: dot.left - label.width - 4, y: centeredY },
      { side: "right", x: dot.right + 4, y: centeredY },
    ].map(({ side, x, y }) => {
      const bounds = { left: x, right: x + label.width, top: y, bottom: y + label.height };
      const obstruction = occupied.reduce((total, other) => total + overlap(bounds, other), 0);
      const outside = label.width * label.height - overlap(bounds, stageBounds);
      return { side, bounds, penalty: obstruction + outside * 2 };
    });
    const best = candidates.reduce((preferred, option) => option.penalty < preferred.penalty ? option : preferred);
    button.dataset.labelSide = best.side;
    occupied.push(best.bounds);
  }
}

function drawConnections(canvas: HTMLCanvasElement, positions: Map<string, Point>, relations: Connection[], selected: string, kind: RelationKind | "all") {
  const width = canvas.clientWidth;
  const height = canvas.clientHeight;
  const ratio = window.devicePixelRatio || 1;
  canvas.width = Math.round(width * ratio);
  canvas.height = Math.round(height * ratio);
  const context = canvas.getContext("2d");
  if (!context) return;
  context.scale(ratio, ratio);
  context.lineCap = "round";

  for (const { source, target, kind: relation } of relations) {
    if (kind !== "all" && kind !== relation) continue;
    const from = positions.get(source);
    const to = positions.get(target);
    if (!from || !to) continue;
    const startX = from.x * width / 100;
    const startY = from.y * height / 100;
    const dx = (to.x - from.x) * width / 100;
    const dy = (to.y - from.y) * height / 100;
    const distance = Math.hypot(dx, dy);
    if (distance <= (from.size + to.size) / 2) continue;

    const ux = dx / distance;
    const uy = dy / distance;
    const endX = startX + dx - ux * to.size / 2;
    const endY = startY + dy - uy * to.size / 2;
    const active = source === selected || target === selected;
    context.strokeStyle = colors[relation];
    context.lineWidth = active ? 2.4 : 1.3;
    context.globalAlpha = active ? 1 : .72;
    context.setLineDash(relation === "compare" ? [4, 5] : []);
    context.beginPath();
    context.moveTo(startX + ux * from.size / 2, startY + uy * from.size / 2);
    context.lineTo(endX, endY);
    context.stroke();
    if (relation !== "compare") {
      context.setLineDash([]);
      context.beginPath();
      context.moveTo(endX - ux * 7 - uy * 3, endY - uy * 7 + ux * 3);
      context.lineTo(endX, endY);
      context.lineTo(endX - ux * 7 + uy * 3, endY - uy * 7 - ux * 3);
      context.stroke();
    }
  }
}

export function KnowledgeGraphCanvas({ nodes, relations, center, selected, select, kind, focus }: {
  nodes: NodeLabel[];
  relations: Connection[];
  center: string;
  selected: string;
  select: (id: string) => void;
  kind: RelationKind | "all";
  focus: string[];
}) {
  const viewport = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const positions = useMemo(() => radialLayout(nodes, relations, center), [nodes, relations, center]);

  useEffect(() => {
    const element = canvas.current;
    if (!element) return;
    const paint = () => {
      drawConnections(element, positions, relations, selected, kind);
      if (element.parentElement) placeLabels(element.parentElement);
    };
    paint();
    const observer = new ResizeObserver(paint);
    observer.observe(element);
    return () => observer.disconnect();
  }, [positions, relations, selected, kind]);

  useEffect(() => {
    const element = viewport.current;
    if (element) element.scrollLeft = (element.scrollWidth - element.clientWidth) / 2;
  }, [center, nodes]);

  return <div id="kg-course-map" className="kg-canvas" ref={viewport} role="group" aria-label="知识图谱，选择圆形节点查看内容">
    <div className="kg-stage">
      <canvas ref={canvas} aria-hidden="true" />
      {nodes.map(({ id, name }) => {
        const point = positions.get(id);
        if (!point) return null;
        const style = { left: `${point.x}%`, top: `${point.y}%`, "--point-size": `${point.size}px` } as CSSProperties;
        return <button key={id} type="button" className={`kg-point${id === center ? " kg-point-center" : ""}`}
          style={style} aria-label={name} aria-pressed={id === selected} aria-controls="kg-point-detail" onClick={(event) => {
            select(id);
            if (event.detail && window.matchMedia("(max-width: 680px)").matches) {
              requestAnimationFrame(() => document.getElementById("kg-point-detail")?.scrollIntoView({ block: "start" }));
            }
          }}>
          <span className="kg-point-dot" aria-hidden="true" />
          <span className="kg-point-label">{name}{focus.includes(id) && <span className="kg-point-target" aria-hidden="true">目标</span>}</span>
        </button>;
      })}
    </div>
  </div>;
}
