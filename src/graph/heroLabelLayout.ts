import { intersects } from "./edgeLabelLayout";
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
}

export interface HeroLabelPlacement {
  x: number;
  y: number;
  angle: number;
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
  left.left < right.right && left.right > right.left && left.top < right.bottom && left.bottom > right.top;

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
  reserved: Rect[] = []
) {
  const placements = new Map<string, HeroLabelPlacement>();
  const placedRects: Rect[] = [...reserved];

  for (const input of inputs) {
    let best:
      | {
          placement: HeroLabelPlacement;
          rect: Rect;
          score: number;
        }
      | undefined;

    const halfWidth = input.width / 2;
    const halfHeight = input.height / 2;

    const nearby = obstacles.filter((o) => Math.abs(o.x - input.x) < 280 && Math.abs(o.y - input.y) < 250);
    const angles = candidateAngles(input.preferredAngle);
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
        const rect = rectFor(x, y, input.width, input.height, EDGE_GAP);
        if (outsideBounds(rect, bounds)) continue;
        const score =
          extraDistance +
          angularDistance(angle, input.preferredAngle) * (reserved.length ? 4 : 100) +
          (placedRects.some((r) => rectsOverlap(r, rect)) ? 1e6 : 0) +
          (nearby.some((o) => circleTouchesRect(o, rect)) ? 1e5 : 0) +
          (segments.some((s) => intersects(rect, s)) ? 1e4 : 0);
        if (!best || score < best.score) best = { placement: { x, y, angle }, rect, score };
      }
    }
    // A dense fan can fill every preferred slot. Search the remaining
    // space before accepting a collision in a physically exhausted frame.
    if (
      best &&
      best.score >= 1e4 &&
      bounds?.minX != null &&
      bounds.maxX != null &&
      bounds.minY != null &&
      bounds.maxY != null
    ) {
      for (let y = bounds.minY + halfHeight + EDGE_GAP; y <= bounds.maxY - halfHeight - EDGE_GAP; y += 5) {
        for (let x = bounds.minX + halfWidth + EDGE_GAP; x <= bounds.maxX - halfWidth - EDGE_GAP; x += 5) {
          const score = Math.hypot(x - input.x, y - input.y);
          if (score >= best.score) continue;
          const rect = rectFor(x, y, input.width, input.height, EDGE_GAP);
          if (
            placedRects.some((r) => rectsOverlap(r, rect)) ||
            obstacles.some((o) => circleTouchesRect(o, rect)) ||
            segments.some((s) => intersects(rect, s))
          )
            continue;
          best = { placement: { x, y, angle: Math.atan2(y - input.y, x - input.x) }, rect, score };
        }
      }
    }
    if (!best) continue;
    placements.set(input.id, best.placement);
    placedRects.push(best.rect);
  }

  return placements;
}
