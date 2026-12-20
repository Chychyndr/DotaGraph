import { describe, expect, it } from "vitest";
import {
  distanceToSegment,
  fanPorts,
  routeFromPort,
  HEAD,
  GAP,
  routeEdgeAroundObstacles,
  routeSegments
} from "./edgeRouting";

describe("routeEdgeAroundObstacles", () => {
  it("keeps a clear relationship straight", () => {
    const route = routeEdgeAroundObstacles({ x: 0, y: 0 }, { x: 200, y: 0 }, [
      { id: "far", x: 100, y: 80, radius: 20 }
    ]);

    expect(route.detoured).toBe(false);
    expect(route.points).toEqual([
      { x: 0, y: 0 },
      { x: 200, y: 0 }
    ]);
  });

  it("detours around a blocking portrait", () => {
    const obstacle = { id: "blocked", x: 100, y: 0, radius: 20 };
    const route = routeEdgeAroundObstacles({ x: 0, y: 0 }, { x: 200, y: 0 }, [obstacle]);

    expect(route.detoured).toBe(true);
    expect(route.blockers).toEqual(["blocked"]);
    expect(route.points.length).toBeGreaterThan(2);

    for (const segment of routeSegments(route)) {
      expect(
        distanceToSegment(obstacle, { x: segment.x1, y: segment.y1 }, { x: segment.x2, y: segment.y2 })
      ).toBeGreaterThanOrEqual(25);
    }
  });

  it("clears multiple portraits on one relationship", () => {
    const obstacles = [
      { id: "first", x: 80, y: 0, radius: 20 },
      { id: "second", x: 140, y: 0, radius: 20 }
    ];
    const route = routeEdgeAroundObstacles({ x: 0, y: 0 }, { x: 220, y: 0 }, obstacles);

    expect(route.detoured).toBe(true);
    for (const segment of routeSegments(route)) {
      for (const obstacle of obstacles) {
        expect(
          distanceToSegment(obstacle, { x: segment.x1, y: segment.y1 }, { x: segment.x2, y: segment.y2 })
        ).toBeGreaterThanOrEqual(25);
      }
    }
  });

  it("finds a safe outer detour through a dense obstacle corridor", () => {
    const obstacles = [
      { id: "near-start", x: 45, y: 0, radius: 24 },
      { id: "middle", x: 100, y: 0, radius: 24 },
      { id: "near-end", x: 155, y: 0, radius: 24 },
      { id: "upper", x: 100, y: 38, radius: 24 }
    ];
    const route = routeEdgeAroundObstacles({ x: 0, y: 0 }, { x: 200, y: 0 }, obstacles);

    expect(route.detoured).toBe(true);
    for (const segment of routeSegments(route)) {
      for (const obstacle of obstacles) {
        expect(
          distanceToSegment(obstacle, { x: segment.x1, y: segment.y1 }, { x: segment.x2, y: segment.y2 })
        ).toBeGreaterThanOrEqual(29);
      }
    }
  });

  it("is deterministic", () => {
    const obstacles = [
      { id: "first", x: 80, y: 0, radius: 20 },
      { id: "second", x: 140, y: 0, radius: 20 }
    ];

    expect(routeEdgeAroundObstacles({ x: 0, y: 0 }, { x: 220, y: 0 }, obstacles)).toEqual(
      routeEdgeAroundObstacles({ x: 0, y: 0 }, { x: 220, y: 0 }, obstacles)
    );
  });
});

it("keeps converging tips apart and trims both ends on their final tangents", () => {
  const center = { id: "hub", x: 0, y: 0, radius: 31 };
  const neighbors = [0, 1, 2].map((i) => ({ id: String(i), x: 200 + i * 90, y: i, radius: 17 }));
  const ports = fanPorts(center, neighbors);
  for (const n of neighbors) {
    const port = ports.get(n.id)!;
    for (const other of neighbors.filter((o) => o !== n)) {
      expect(Math.hypot(port.x - ports.get(other.id)!.x, port.y - ports.get(other.id)!.y)).toBeGreaterThan(
        HEAD
      );
    }
    const obstacle = { id: "block", x: 120, y: 0, radius: 20 };
    const route = routeFromPort(center, port, n, [obstacle], true, []);
    const first = route.points[0],
      last = route.points.at(-1)!;
    expect(Math.hypot(first.x - n.x, first.y - n.y)).toBeCloseTo(n.radius + GAP);
    expect(Math.hypot(last.x, last.y)).toBeCloseTo(center.radius + GAP);
    for (const s of routeSegments(route)) {
      expect(
        distanceToSegment(obstacle, { x: s.x1, y: s.y1 }, { x: s.x2, y: s.y2 })
      ).toBeGreaterThanOrEqual(24);
    }
  }
});

it("drops a blocked lane reservation before reducing portrait clearance", () => {
  const obstacle = { id: "portrait", x: 70, y: 0, radius: 16 };
  const route = routeEdgeAroundObstacles(
    { x: 0, y: 0 }, { x: 140, y: 0 }, [obstacle], 4,
    [{ id: "lane", x: 1, y: 0, radius: 3 }]
  );
  for (const { x1, y1, x2, y2 } of routeSegments(route)) {
    expect(distanceToSegment(obstacle, { x: x1, y: y1 }, { x: x2, y: y2 })).toBeGreaterThanOrEqual(20);
  }
});
