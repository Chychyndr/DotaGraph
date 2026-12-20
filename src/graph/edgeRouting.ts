export interface EdgeRoutePoint {
  x: number;
  y: number;
}

export interface EdgeRouteObstacle extends EdgeRoutePoint {
  id: string;
  radius: number;
}

export interface EdgeRoute {
  points: EdgeRoutePoint[];
  detoured: boolean;
  blockers: string[];
}

export interface EdgeRouteSegment {
  x1: number;
  y1: number;
  x2: number;
  y2: number;
}

const DEFAULT_CLEARANCE = 5;

const clamp = (value: number, min: number, max: number) => Math.min(max, Math.max(min, value));

const distance = (left: EdgeRoutePoint, right: EdgeRoutePoint) =>
  Math.hypot(right.x - left.x, right.y - left.y);

const projectionT = (point: EdgeRoutePoint, start: EdgeRoutePoint, end: EdgeRoutePoint) => {
  const dx = end.x - start.x;
  const dy = end.y - start.y;
  const lengthSquared = dx * dx + dy * dy;
  if (!lengthSquared) return 0;

  return ((point.x - start.x) * dx + (point.y - start.y) * dy) / lengthSquared;
};

export const distanceToSegment = (point: EdgeRoutePoint, start: EdgeRoutePoint, end: EdgeRoutePoint) => {
  const t = clamp(projectionT(point, start, end), 0, 1);
  const x = start.x + (end.x - start.x) * t;
  const y = start.y + (end.y - start.y) * t;
  return Math.sqrt((point.x - x) ** 2 + (point.y - y) ** 2);
};

const segmentIsClear = (
  start: EdgeRoutePoint,
  end: EdgeRoutePoint,
  obstacles: EdgeRouteObstacle[],
  clearance: number
) => obstacles.every((obstacle) => distanceToSegment(obstacle, start, end) >= obstacle.radius + clearance);

export const routeSegments = (route: EdgeRoute): EdgeRouteSegment[] =>
  route.points.slice(1).map((point, index) => ({
    x1: route.points[index].x,
    y1: route.points[index].y,
    x2: point.x,
    y2: point.y
  }));

// The shortest path around disjoint padded circles only needs waypoints
// near blocked segments. Add obstacles lazily so distant portraits cost one
// distance check and never generate hundreds of visibility vertices.
export function routeEdgeAroundObstacles(
  start: EdgeRoutePoint,
  end: EdgeRoutePoint,
  obstacles: EdgeRouteObstacle[],
  clearance = DEFAULT_CLEARANCE,
  lanes: EdgeRouteObstacle[] = []
): EdgeRoute {
  const barriers = lanes.length ? [...obstacles, ...lanes] : obstacles;
  const blockers = barriers.filter((o) => distanceToSegment(o, start, end) < o.radius + clearance);
  if (!blockers.length) return { points: [start, end], detoured: false, blockers: [] };
  const nearby = barriers.filter((o) => distanceToSegment(o, start, end) < o.radius + clearance + 85);
  const expanded = new Set<EdgeRouteObstacle>();
  const vertices = [start, end];
  const costs = [0, Infinity];
  const parents = [-1, -1];
  const visited = new Set<number>();

  function addVertices(circle: EdgeRouteObstacle) {
    if (expanded.has(circle)) return;
    expanded.add(circle);
    const r = (circle.radius + clearance + 0.25) / Math.cos(Math.PI / 10);
    for (let k = 0; k < 10; k++) {
      const angle = (k * Math.PI) / 5;
      const point = { x: circle.x + r * Math.cos(angle), y: circle.y + r * Math.sin(angle) };
      if (!segmentIsClear(point, point, nearby, clearance)) continue;
      vertices.push(point);
      costs.push(Infinity);
      parents.push(-1);
    }
  }

  blockers.forEach(addVertices);
  while (true) {
    let next = -1;
    let best = Infinity;
    for (let i = 0; i < vertices.length; i++) {
      if (visited.has(i)) continue;
      const estimate = costs[i] + distance(vertices[i], end);
      if (estimate < best) {
        best = estimate;
        next = i;
      }
    }
    if (next < 0) {
      // Lane spacing is optional. Preserve portrait clearance first.
      if (lanes.length) return routeEdgeAroundObstacles(start, end, obstacles, clearance);
      // Tight zoom can close the clearance corridor. Retry with stroke
      // clearance only, never send a line on a viewport-sized excursion.
      if (clearance > 1) return routeEdgeAroundObstacles(start, end, obstacles, 1);
      throw new Error("Overlapping graph obstacles leave no route");
    }
    if (next === 1) break;
    visited.add(next);
    const from = vertices[next];
    for (const o of nearby) {
      if (distanceToSegment(o, from, end) < o.radius + clearance) addVertices(o);
    }
    for (let i = 1; i < vertices.length; i++) {
      if (visited.has(i)) continue;
      const cost = costs[next] + distance(from, vertices[i]) + (i === 1 ? 0 : 1.5);
      if (cost < costs[i] && segmentIsClear(from, vertices[i], nearby, clearance)) {
        costs[i] = cost;
        parents[i] = next;
      }
    }
  }
  const points = [];
  for (let i = 1; i >= 0; i = parents[i]) points.unshift(vertices[i]);
  return { points, detoured: true, blockers: blockers.map((o) => o.id) };
}

export const HEAD = 8;
export const GAP = 4;

export function toward(a: EdgeRoutePoint, b: EdgeRoutePoint, length: number) {
  const t = length / (distance(a, b) || 1);
  return { x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t };
}

// Distribute shared endpoints in angular order, retaining the original
// bearings where there is room. Relax across the 0/2π seam, too.
export function fanPorts(center: EdgeRouteObstacle, neighbors: EdgeRouteObstacle[]) {
  const turn = 2 * Math.PI;
  const fan = neighbors
    .map((n) => ({
      id: n.id,
      angle: Math.atan2(n.y - center.y, n.x - center.x)
    }))
    .sort((a, b) => a.angle - b.angle);
  const separation = Math.min(turn / fan.length, 13 / (center.radius + GAP));
  for (let pass = 0; pass < 24 && fan.length > 1; pass++) {
    fan.forEach((a, i) => {
      const b = fan[(i + 1) % fan.length];
      const delta = b.angle - a.angle + (i === fan.length - 1 ? turn : 0);
      if (delta < separation) {
        a.angle -= (separation - delta) / 2;
        b.angle += (separation - delta) / 2;
      }
    });
  }
  return new Map(
    fan.map(({ id, angle }) => [
      id,
      {
        x: center.x + Math.cos(angle) * (center.radius + GAP),
        y: center.y + Math.sin(angle) * (center.radius + GAP)
      }
    ])
  );
}

export function routeFromPort(
  center: EdgeRouteObstacle,
  port: EdgeRoutePoint,
  neighbor: EdgeRouteObstacle,
  obstacles: EdgeRouteObstacle[],
  incoming: boolean,
  previous: EdgeRoute[]
) {
  const lead = toward(center, port, center.radius + GAP + HEAD);
  // Reserve a few points along earlier shafts so nearly parallel links
  // take separate passages through the same group of portraits.
  const lanes: EdgeRouteObstacle[] = [];
  for (const { points } of previous) {
    for (let i = 1; i < points.length; i++) {
      const a = points[i - 1],
        b = points[i];
      const length = distance(a, b);
      const alignment = Math.abs((b.x - a.x) * (neighbor.x - lead.x) + (b.y - a.y) * (neighbor.y - lead.y));
      if (alignment < 0.97 * length * distance(lead, neighbor)) continue;
      for (let d = 15; d < length; d += 32) {
        const p = toward(a, b, d);
        if (
          distance(p, lead) > 18 &&
          distance(p, neighbor) > 40 &&
          distanceToSegment(p, lead, neighbor) < 20
        )
          lanes.push({ ...p, radius: 3, id: "lane" });
      }
    }
  }
  const route = routeEdgeAroundObstacles(lead, neighbor, obstacles, 4, lanes);
  const points = route.points;
  points[points.length - 1] = toward(neighbor, points[points.length - 2], neighbor.radius + GAP);
  points.unshift(port);
  if (incoming) points.reverse();
  return { ...route, points };
}
