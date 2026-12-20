export interface HeroLabelSegment {
  x1: number;
  y1: number;
  x2: number;
  y2: number;
}

export interface HeroLabelObstacle {
  id: string;
  x: number;
  y: number;
  radius: number;
}

export interface HeroLabelInput {
  id: string;
  x: number;
  y: number;
  radius: number;
  width: number;
  height: number;
  preferredAngle: number;
  wrapped?: { width: number; height: number; lines: string[] };
}

export interface HeroLabelPlacement {
  x: number;
  y: number;
  angle: number;
  gap: number;
  crowded?: boolean;
  wrapped?: HeroLabelInput["wrapped"];
}

export interface HeroLabelBounds {
  minX?: number;
  maxX?: number;
  minY?: number;
  maxY?: number;
}

interface Rect {
  left: number;
  right: number;
  top: number;
  bottom: number;
}

function intersects(rect: Rect, s: HeroLabelSegment) {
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

const TWO_PI = Math.PI * 2;
const LABEL_GAP = 5;
const EDGE_GAP = 2;
const clampAxis = (unit: number) => Math.min(1, Math.max(-1, unit * 1.6));

const normalizeAngle = (angle: number) => {
  const normalized = angle % TWO_PI;
  return normalized < 0 ? normalized + TWO_PI : normalized;
};

const angularDistance = (left: number, right: number) => {
  const delta = Math.abs(normalizeAngle(left) - normalizeAngle(right));
  return Math.min(delta, TWO_PI - delta);
};

const rectFor = (x: number, y: number, width: number, height: number, gap = 0): Rect => ({
  left: x - width / 2 - gap,
  right: x + width / 2 + gap,
  top: y - height / 2 - gap,
  bottom: y + height / 2 + gap
});

const rectsOverlap = (left: Rect, right: Rect) =>
  left.left < right.right &&
  left.right > right.left &&
  left.top < right.bottom &&
  left.bottom > right.top;

const circleTouchesRect = (circle: HeroLabelObstacle, rect: Rect) => {
  if (
    circle.x < rect.left - circle.radius ||
    circle.x > rect.right + circle.radius ||
    circle.y < rect.top - circle.radius ||
    circle.y > rect.bottom + circle.radius
  )
    return false;
  const closestX = Math.min(rect.right, Math.max(rect.left, circle.x));
  const closestY = Math.min(rect.bottom, Math.max(rect.top, circle.y));
  return Math.hypot(circle.x - closestX, circle.y - closestY) < circle.radius;
};

const candidateAngles = (preferredAngle: number) =>
  Array.from({ length: 32 }, (_, index) => (index * TWO_PI) / 32).sort(
    (left, right) =>
      angularDistance(left, preferredAngle) - angularDistance(right, preferredAngle) || left - right
  );

const outsideBounds = (rect: Rect, bounds?: HeroLabelBounds) =>
  Boolean(
    bounds &&
    ((bounds.minX !== undefined && rect.left < bounds.minX) ||
      (bounds.maxX !== undefined && rect.right > bounds.maxX) ||
      (bounds.minY !== undefined && rect.top < bounds.minY) ||
      (bounds.maxY !== undefined && rect.bottom > bounds.maxY))
  );

export function layoutHeroLabels(
  inputs: HeroLabelInput[],
  segments: HeroLabelSegment[],
  obstacles: HeroLabelObstacle[],
  bounds?: HeroLabelBounds,
  focus = false
) {
  const placements = new Map<string, HeroLabelPlacement>();
  const placedRects: Rect[] = [];

  for (const input of inputs) {
    let best:
      | {
          placement: Omit<HeroLabelPlacement, "gap">;
          rect: Rect;
          score: number;
        }
      | undefined;

    const angles = candidateAngles(input.preferredAngle);
    for (const wrapped of [undefined, input.wrapped]) {
      const { width, height } = wrapped ?? input;
      const penalty = wrapped ? 6 : 0;
      const halfWidth = width / 2;
      const halfHeight = height / 2;

      const nearby = obstacles.filter(
        (o) => Math.abs(o.x - input.x) < 250 + width && Math.abs(o.y - input.y) < 250 + height
      );

      for (const extraDistance of [0, 5, 11, 18, 28, 40, 56, 74, 96, 124, 152, 180]) {
        if (best && best.score <= extraDistance) break;
        for (const angle of angles) {
          const ux = Math.cos(angle),
            uy = Math.sin(angle);
          // Follow the boundary of the portrait expanded by the label box.
          // Slide along its straight sections before searching farther away.
          const radius = input.radius + LABEL_GAP + extraDistance;
          const x = input.x + ux * radius + halfWidth * clampAxis(ux);
          const y = input.y + uy * radius + halfHeight * clampAxis(uy);
          const rect = rectFor(x, y, width, height, EDGE_GAP);
          if (outsideBounds(rect, bounds)) continue;
          const score =
            extraDistance +
            penalty +
            angularDistance(angle, input.preferredAngle) * (focus ? 4 : 100) +
            (placedRects.some((r) => rectsOverlap(r, rect)) ? 1e6 : 0) +
            (nearby.some((o) => circleTouchesRect(o, rect)) ? 1e5 : 0) +
            (segments.some((s) => intersects(rect, s)) ? 1e4 : 0);
          if (!best || score < best.score) best = { placement: { x, y, angle, wrapped }, rect, score };
        }
      }
      // A long name can slide along the top or bottom of a portrait.
      // Probe these slots more finely before letting it drift to another node.
      if (best && best.score > 28 && focus) {
        for (let dy = -56; dy <= 56; dy += 4) {
          for (let dx = -halfWidth - 40; dx <= halfWidth + 40; dx += 4) {
            const gap =
              Math.hypot(Math.max(0, Math.abs(dx) - halfWidth), Math.max(0, Math.abs(dy) - halfHeight)) -
              input.radius;
            if (gap < 2) continue;
            const score = gap + penalty + Math.hypot(dx, dy) * 0.12;
            if (score >= best.score) continue;
            const x = input.x + dx,
              y = input.y + dy;
            const rect = rectFor(x, y, width, height, 1.5);
            if (
              outsideBounds(rect, bounds) ||
              placedRects.some((r) => rectsOverlap(r, rect)) ||
              nearby.some((o) => circleTouchesRect(o, rect)) ||
              segments.some((s) => intersects(rect, s))
            )
              continue;
            best = { placement: { x, y, angle: Math.atan2(dy, dx), wrapped }, rect, score };
          }
        }
      }

      if (!input.wrapped || (best && best.score <= 28)) break;
    }
    if (!best) continue;
    if (best.score >= 1e4) best.placement.crowded = true;
    const { width, height } = best.placement.wrapped ?? input;
    const gap =
      Math.hypot(
        Math.max(0, Math.abs(best.placement.x - input.x) - width / 2),
        Math.max(0, Math.abs(best.placement.y - input.y) - height / 2)
      ) - input.radius;
    placements.set(input.id, { ...best.placement, gap });
    placedRects.push(best.rect);
  }

  return placements;
}
