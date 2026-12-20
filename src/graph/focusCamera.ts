export interface GraphPoint {
  x: number;
  y: number;
}

export interface VisibleViewBox {
  width: number;
  height: number;
}

export interface OverviewCamera {
  anchorX: number;
  anchorY: number;
  scale: number;
}

export interface OverviewCameraOptions extends VisibleViewBox {
  paddingX?: number;
  paddingY?: number;
  minScale?: number;
  maxScale?: number;
}

export interface FocusScaleOptions extends VisibleViewBox {
  offsetX?: number;
  offsetY?: number;
  paddingX?: number;
  paddingY?: number;
  minScale?: number;
  maxScale?: number;
}

const clamp = (value: number, min: number, max: number) => Math.min(max, Math.max(min, value));

export function visibleViewBoxForViewport(
  viewportWidth: number,
  viewportHeight: number,
  viewBoxWidth: number,
  viewBoxHeight: number,
  mode: "meet" | "slice"
): VisibleViewBox {
  if (viewportWidth <= 0 || viewportHeight <= 0 || viewBoxWidth <= 0 || viewBoxHeight <= 0) {
    return { width: viewBoxWidth, height: viewBoxHeight };
  }

  if (mode === "meet") {
    return { width: viewBoxWidth, height: viewBoxHeight };
  }

  const outerScale = Math.max(viewportWidth / viewBoxWidth, viewportHeight / viewBoxHeight);

  return {
    width: viewportWidth / outerScale,
    height: viewportHeight / outerScale
  };
}

export function calculateOverviewCamera(
  points: GraphPoint[],
  { width, height, paddingX = 24, paddingY = 28, minScale = 0.7, maxScale = 1 }: OverviewCameraOptions
): OverviewCamera {
  if (points.length === 0) {
    return {
      anchorX: width / 2,
      anchorY: height / 2,
      scale: 1
    };
  }

  const xs = points.map((point) => point.x);
  const ys = points.map((point) => point.y);
  const minX = Math.min(...xs);
  const maxX = Math.max(...xs);
  const minY = Math.min(...ys);
  const maxY = Math.max(...ys);
  const spanX = Math.max(1, maxX - minX);
  const spanY = Math.max(1, maxY - minY);
  const usableWidth = Math.max(1, width - paddingX * 2);
  const usableHeight = Math.max(1, height - paddingY * 2);

  return {
    anchorX: (minX + maxX) / 2,
    anchorY: (minY + maxY) / 2,
    scale: clamp(Math.min(usableWidth / spanX, usableHeight / spanY, maxScale), minScale, maxScale)
  };
}

export function calculateFocusScale(
  selected: GraphPoint,
  related: GraphPoint[],
  {
    width,
    height,
    offsetX = 0,
    offsetY = 0,
    paddingX = 84,
    paddingY = 68,
    minScale = 0.55,
    maxScale = 1.04
  }: FocusScaleOptions
): number {
  if (related.length === 0) return maxScale;

  const leftSpace = Math.max(1, width / 2 + offsetX - paddingX);
  const rightSpace = Math.max(1, width / 2 - offsetX - paddingX);
  const topSpace = Math.max(1, height / 2 + offsetY - paddingY);
  const bottomSpace = Math.max(1, height / 2 - offsetY - paddingY);

  let scale = maxScale;

  for (const point of related) {
    const dx = point.x - selected.x;
    const dy = point.y - selected.y;

    if (dx < 0) scale = Math.min(scale, leftSpace / Math.abs(dx));
    if (dx > 0) scale = Math.min(scale, rightSpace / dx);
    if (dy < 0) scale = Math.min(scale, topSpace / Math.abs(dy));
    if (dy > 0) scale = Math.min(scale, bottomSpace / dy);
  }

  return clamp(scale, minScale, maxScale);
}

export interface Frame {
  left: number;
  top: number;
  right: number;
  bottom: number;
}

// Search a small set of camera translations at each scale. A cut ring costs
// more than gaining a neighbor. Keep enough room on each side for the fan.
export function frameFocus(
  selected: GraphPoint,
  related: GraphPoint[],
  frame: Frame,
  matchup?: GraphPoint,
  min = 0.8
) {
  const width = frame.right - frame.left;
  const height = frame.bottom - frame.top;
  const cx = (frame.left + frame.right) / 2;
  const cy = (frame.top + frame.bottom) / 2;
  const max = clamp(Math.min(width, height) / 360, Math.max(1.45, min + 0.36), 2.45);

  let best = { x: cx, y: cy, scale: max, score: -Infinity };
  const extentX = Math.max(0, Math.min(width * 0.4, width / 2 - 52));
  const extentY = Math.max(0, Math.min(height * 0.4, height / 2 - 52));
  for (let step = 0; step <= 32; step++) {
    if (step > 16 && best.score >= 0) break;
    const scale = step <= 16 ? min + (step / 16) * (max - min) : max + (step - 16) * 0.05;
    const offsets = related.map((p) => ({
      dx: (p.x - selected.x) * scale,
      dy: (p.y - selected.y) * scale,
      weight: p === matchup ? 20 : 1
    }));
    for (let i = -6; i <= 6; i++) {
      const x = cx + (extentX * i) / 6;
      for (let j = -6; j <= 6; j++) {
        const y = cy + (extentY * j) / 6;
        let score = (0.85 * scale) / max - 0.007 * (i * i + j * j);
        for (const { dx, dy, weight } of offsets) {
          const margin = Math.min(
            x + dx - frame.left,
            frame.right - x - dx,
            y + dy - frame.top,
            frame.bottom - y - dy
          );
          if (margin >= Math.max(21, Math.min(26, scale * 14 + 4))) score += 2 * weight + Math.min(0.09, (margin - 21) / 400);
          // A desktop panel occupies part of the SVG. A neighbor to the
          // left of this frame can still be on screen under the panel.
          else if (
            frame.left &&
            margin < 0 &&
            x + dx < frame.left &&
            x + dx > -35 &&
            y + dy > frame.top - 35 &&
            y + dy < frame.bottom + 35
          )
            score -= 100;
          else if (margin > -38) score -= margin > -30 ? 100 : 1;
        }
        if (score > best.score) best = { x, y, scale, score };
      }
    }
  }
  return best;
}

// Reserve a radial marker lane between the selected ring and the closest
// portrait. Active neighbors also need a full-size ring and a visible shaft.
export function focusFloor(selected: GraphPoint, related: GraphPoint[], heroes: GraphPoint[]) {
  const scaleFor = (p: GraphPoint, clearance: number) =>
    clearance / (Math.hypot(p.x - selected.x, p.y - selected.y) || Infinity);
  return Math.max(
    0.8,
    ...heroes.map((p) => scaleFor(p, 55)),
    ...related.map((p) => scaleFor(p, 67))
  );
}
