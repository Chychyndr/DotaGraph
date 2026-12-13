import { HEAD, distanceToSegment } from "./edgeRouting";
export interface EdgeSegment {
  x1: number;
  y1: number;
  x2: number;
  y2: number;
}

export interface EdgeLabelInput {
  id: string;
  segment: EdgeSegment;
  segments?: EdgeSegment[];
  preferredT?: number;
  source?: EdgeLabelObstacle;
}

export interface EdgeLabelObstacle {
  x: number;
  y: number;
  radius: number;
}

export interface EdgeLabelRectObstacle {
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface EdgeLabelPlacement {
  x: number;
  y: number;
  t: number;
  offset: number;
  scale: number;
  leader?: EdgeSegment;
  crowded?: boolean;
}

export interface EdgeLabelBounds {
  left: number;
  right: number;
  top: number;
  bottom: number;
}

export interface EdgeLabelLayoutOptions {
  sizeScale?: number;
  fixedSize?: boolean;
  markers?: EdgeLabelObstacle[];
  bounds?: EdgeLabelBounds;
}

export const EDGE_LABEL_WIDTH = 46;
export const EDGE_LABEL_HEIGHT = 18;

const LABEL_GAP = 2;
const MIN_T = 0.12;
const MAX_T = 0.88;
const PREFERRED_T = 0.34;
const MIN_LABEL_SCALE = 0.8;

const safeEndMargin = (scale: number) =>
  Math.hypot((EDGE_LABEL_WIDTH * scale) / 2 + LABEL_GAP, (EDGE_LABEL_HEIGHT * scale) / 2 + LABEL_GAP);

const scaleForLength = (length: number, sizeScale: number) => {
  const minimumScale = MIN_LABEL_SCALE * sizeScale;
  for (let scale = sizeScale; scale >= minimumScale; scale -= 0.05 * sizeScale) {
    if (safeEndMargin(scale) * 2 <= length) return scale;
  }
  return minimumScale;
};

const segmentsFor = (input: EdgeLabelInput) => (input.segments?.length ? input.segments : [input.segment]);

const pathLength = (segments: EdgeSegment[]) =>
  segments.reduce(
    (total, segment) => total + Math.hypot(segment.x2 - segment.x1, segment.y2 - segment.y1),
    0
  );

interface Rect {
  left: number;
  right: number;
  top: number;
  bottom: number;
}

const clamp = (value: number, min: number, max: number) => Math.min(max, Math.max(min, value));

const rectFor = (x: number, y: number, scale = 1, gap = 0): Rect => ({
  left: x - (EDGE_LABEL_WIDTH * scale) / 2 - gap,
  right: x + (EDGE_LABEL_WIDTH * scale) / 2 + gap,
  top: y - (EDGE_LABEL_HEIGHT * scale) / 2 - gap,
  bottom: y + (EDGE_LABEL_HEIGHT * scale) / 2 + gap
});

const rectanglesOverlap = (a: Rect, b: Rect) =>
  a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top;

const rectWithinBounds = (rect: Rect, bounds: EdgeLabelBounds) =>
  rect.left >= bounds.left &&
  rect.right <= bounds.right &&
  rect.top >= bounds.top &&
  rect.bottom <= bounds.bottom;

const circleTouchesRect = (obstacle: EdgeLabelObstacle, rect: Rect) => {
  if (
    obstacle.x < rect.left - obstacle.radius ||
    obstacle.x > rect.right + obstacle.radius ||
    obstacle.y < rect.top - obstacle.radius ||
    obstacle.y > rect.bottom + obstacle.radius
  )
    return false;
  const closestX = clamp(obstacle.x, rect.left, rect.right);
  const closestY = clamp(obstacle.y, rect.top, rect.bottom);
  return Math.hypot(obstacle.x - closestX, obstacle.y - closestY) < obstacle.radius;
};

const rectObstacleFor = (obstacle: EdgeLabelRectObstacle): Rect => ({
  left: obstacle.x - obstacle.width / 2,
  right: obstacle.x + obstacle.width / 2,
  top: obstacle.y - obstacle.height / 2,
  bottom: obstacle.y + obstacle.height / 2
});

const candidateFor = (
  segment: EdgeSegment,
  t: number,
  normalOffset: number,
  scale: number
): EdgeLabelPlacement => {
  const dx = segment.x2 - segment.x1;
  const dy = segment.y2 - segment.y1;
  const length = Math.hypot(dx, dy) || 1;
  const nx = -dy / length;
  const ny = dx / length;

  return {
    x: segment.x1 + dx * t + nx * normalOffset,
    y: segment.y1 + dy * t + ny * normalOffset,
    t,
    offset: normalOffset,
    scale
  };
};

const candidateForPath = (segments: EdgeSegment[], t: number, scale: number): EdgeLabelPlacement => {
  const totalLength = pathLength(segments) || 1;
  let remaining = clamp(t, 0, 1) * totalLength;

  for (let index = 0; index < segments.length; index += 1) {
    const segment = segments[index];
    const length = Math.hypot(segment.x2 - segment.x1, segment.y2 - segment.y1);

    if (remaining <= length || index === segments.length - 1) {
      const localT = length > 0 ? clamp(remaining / length, 0, 1) : 0;
      return {
        ...candidateFor(segment, localT, 0, scale),
        t
      };
    }

    remaining -= length;
  }

  return {
    ...candidateFor(segments[segments.length - 1], 1, 0, scale),
    t
  };
};

export function intersects(rect: Rect, s: EdgeSegment) {
  if (
    Math.max(s.x1, s.x2) < rect.left ||
    Math.min(s.x1, s.x2) > rect.right ||
    Math.max(s.y1, s.y2) < rect.top ||
    Math.min(s.y1, s.y2) > rect.bottom
  )
    return false;
  let lo = 0,
    hi = 1;
  for (const [a, b, min, max] of [
    [s.x1, s.x2, rect.left, rect.right],
    [s.y1, s.y2, rect.top, rect.bottom]
  ]) {
    if (a === b) {
      if (a < min || a > max) return false;
    } else {
      const t = (min - a) / (b - a),
        u = (max - a) / (b - a);
      lo = Math.max(lo, Math.min(t, u));
      hi = Math.min(hi, Math.max(t, u));
    }
  }
  return lo <= hi;
}

export function layoutSourceAnchoredEdgeLabels(
  inputs: EdgeLabelInput[],
  obstacles: EdgeLabelObstacle[],
  rectObstacles: EdgeLabelRectObstacle[] = [],
  options: EdgeLabelLayoutOptions = {}
) {
  const scale = options.sizeScale ?? 1;
  const bounds = options.bounds;
  const portraits = rectObstacles.map(rectObstacleFor);
  const taken: Rect[] = [];
  const leaders: EdgeSegment[] = [];
  const placements = new Map<string, EdgeLabelPlacement>();
  const edges = inputs.map((input) => {
    const path = segmentsFor(input);
    return { input, path, length: pathLength(path) || 1 };
  });
  // Place short visible spans first. Distant endpoints can lie outside the
  // frame, so sample along the full polyline including both ends.
  const inside = (x: number, y: number) =>
    !bounds || (x >= bounds.left && x <= bounds.right && y >= bounds.top && y <= bounds.bottom);
  const spans = edges
    .map(({ input, path, length }) => {
      const preferred = input.preferredT ?? PREFERRED_T;
      const steps = Math.ceil(length / 5);
      const anchors = [preferred, ...Array.from({ length: steps + 1 }, (_, i) => i / steps)]
        .map((t) => candidateForPath(path, t, scale))
        .filter((p) => inside(p.x, p.y))
        .sort((a, b) => Math.abs(a.t - preferred) - Math.abs(b.t - preferred));
      return { input, path, length, anchors };
    })
    .sort((a, b) => a.anchors.length - b.anchors.length || a.length - b.length);

  for (const { input, path, length, anchors } of spans) {
    const foreign = edges.filter((e) => e.input !== input).flatMap((e) => e.path);
    const valid = (rect: Rect) =>
      (!bounds || rectWithinBounds(rect, bounds)) &&
      !taken.some((r) => rectanglesOverlap(rect, r)) &&
      !portraits.some((r) => rectanglesOverlap(rect, r)) &&
      !options.markers?.some((o) => circleTouchesRect(o, rect)) &&
      !obstacles.some((o) => circleTouchesRect(o, rect)) &&
      !leaders.some((s) => intersects(rect, s));
    let choice: EdgeLabelPlacement | undefined;
    let fallback: EdgeLabelPlacement | undefined;
    const sizes = options.fixedSize ? [scale] : [scaleForLength(length, scale), 0.8, 0.7];
    for (const size of sizes) {
      for (const point of anchors) {
        if (point.t < MIN_T || point.t > MAX_T) continue;
        const rect = rectFor(point.x, point.y, size, LABEL_GAP);
        if (!valid(rect)) continue;
        const placement = { ...point, scale: size };
        if (foreign.some((s) => intersects(rect, s))) fallback ??= placement;
        else {
          choice = placement;
          break;
        }
      }
      if (choice) break;
    }
    // A leader starts on this edge and ends under the badge. Reject the
    // whole segment if it would pass through a ring or an earlier badge.
    if (!choice && input.source) {
      const tryLeader = (p: EdgeLabelPlacement, x: number, y: number) => {
        const rect = rectFor(x, y, scale, LABEL_GAP);
        if (!valid(rect) || path.some((s) => intersects(rect, s))) return;
        const leader = { x1: p.x, y1: p.y, x2: x, y2: y };
        if (
          obstacles.some((o) => distanceToSegment(o, p, { x, y }) < o.radius + 1) ||
          taken.some((r) => intersects(r, leader))
        )
          return;
        const candidate = { ...p, x, y, leader };
        if (foreign.some((s) => intersects(rect, s))) fallback ??= candidate;
        else choice = candidate;
      };
      // A collinear extension may start outside a terminal portrait. Never
      // draw its hidden portion through the portrait.
      if (!options.fixedSize) {
        for (const reverse of [true, false]) {
          const s = reverse ? path[0] : path[path.length - 1];
          const x = reverse ? s.x1 : s.x2,
            y = reverse ? s.y1 : s.y2;
          const norm = Math.hypot(s.x2 - s.x1, s.y2 - s.y1) || 1;
          const ux = ((s.x2 - s.x1) / norm) * (reverse ? -1 : 1),
            uy = ((s.y2 - s.y1) / norm) * (reverse ? -1 : 1);
          for (let d = 28; d <= 156 && !choice; d += 4) {
            const px = x + d * ux,
              py = y + d * uy;
            const rect = rectFor(px, py, scale, LABEL_GAP);
            if (!valid(rect)) continue;
            const anchor = {
              x: px - ux * 26,
              y: py - uy * 26,
              t: reverse ? -d / length : 1 + d / length,
              offset: 0,
              scale
            };
            if (!obstacles.some((o) => distanceToSegment(o, anchor, { x: px, y: py }) < o.radius))
              choice = { ...anchor, x: px, y: py, leader: { x1: anchor.x, y1: anchor.y, x2: px, y2: py } };
          }
        }
      }
      const samples = anchors.filter((p) => p.t * length <= length - HEAD && p.t * length >= 0.5);
      for (let gap = 4; gap <= 112 && !choice; gap += 7) {
        for (const p of samples) {
          for (let i = 0; i < 16 && !choice; i++) {
            const a = (i * Math.PI) / 8;
            tryLeader(
              p,
              p.x + Math.cos(a) * ((EDGE_LABEL_WIDTH * scale) / 2 + gap),
              p.y + Math.sin(a) * ((EDGE_LABEL_HEIGHT * scale) / 2 + gap)
            );
          }
          if (choice) break;
        }
        if (gap > 74 && fallback && samples.length > 12) break;
      }
    }
    if (!choice && input.source && anchors.length) {
      // Search tighter increments around the short free span at a fan port.
      for (let d = 14; d <= 154 && !choice; d += 4) {
        for (const p of anchors) {
          if (p.t * length > length - HEAD) continue;
          for (let k = 0; k < 32; k++) {
            const x = p.x + Math.cos((k * Math.PI) / 16) * d,
              y = p.y + Math.sin((k * Math.PI) / 16) * d;
            const rect = rectFor(x, y, scale, 1.5);
            if (!valid(rect) || obstacles.some((o) => distanceToSegment(o, p, { x, y }) < o.radius + 0.7))
              continue;
            const candidate = { ...p, x, y, leader: { x1: p.x, y1: p.y, x2: x, y2: y } };
            if (taken.some((r) => intersects(r, candidate.leader))) continue;
            if (foreign.some((s) => intersects(rect, s))) {
              fallback ??= candidate;
              continue;
            }
            choice = candidate;
            break;
          }
          if (choice) break;
        }
      }
    }
    if (!choice) {
      choice = {
        ...(fallback ?? anchors[0] ?? candidateForPath(path, 0.5, scale)),
        crowded: anchors.length > 0
      };
    }
    placements.set(input.id, choice);
    taken.push(rectFor(choice.x, choice.y, choice.scale, LABEL_GAP));
    if (choice.leader) leaders.push(choice.leader);
  }
  return placements;
}

export function edgeLabelRectsOverlap(a: EdgeLabelPlacement, b: EdgeLabelPlacement) {
  return rectanglesOverlap(rectFor(a.x, a.y, a.scale, LABEL_GAP), rectFor(b.x, b.y, b.scale, LABEL_GAP));
}
