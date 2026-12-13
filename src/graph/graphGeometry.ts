import type { Hero, MatchupRelationship } from "../domain/types";
import type { Frame } from "./focusCamera";
import { layoutHeroLabels } from "./heroLabelLayout";
import { layoutSourceAnchoredEdgeLabels } from "./edgeLabelLayout";
import { fanPorts, routeFromPort, toward, HEAD, type EdgeRoute, routeSegments } from "./edgeRouting";

const clamp = (x: number, lo: number, hi: number) => Math.max(lo, Math.min(x, hi));

const widths = new Map<string, number>();
let context: CanvasRenderingContext2D | null;
function labelWidthFor(hero: Hero) {
  return textWidth(hero.name);
}
function textWidth(name: string) {
  if (typeof document === "undefined" || !document.fonts?.check('600 12px "Mona Sans"'))
    return Math.max(38, name.length * 7 + 10);
  if (!widths.has(name)) {
    context ??= document.createElement("canvas").getContext("2d");
    if (!context) return name.length * 8 + 10;
    context.font = '600 12px "Mona Sans", sans-serif';
    widths.set(name, Math.ceil(context.measureText(name).width) + 8);
  }
  return widths.get(name)!;
}

const normalizeAngle = (angle: number) => {
  const fullTurn = Math.PI * 2;
  const normalized = angle % fullTurn;
  return normalized < 0 ? normalized + fullTurn : normalized;
};

const largestAngularGap = (
  center: { x: number; y: number },
  neighbors: Array<{ x: number; y: number }>
) => {
  if (!neighbors.length) {
    return { angle: -Math.PI / 2, halfGap: Math.PI };
  }

  const angles = neighbors
    .map((neighbor) => normalizeAngle(Math.atan2(neighbor.y - center.y, neighbor.x - center.x)))
    .sort((a, b) => a - b);

  if (angles.length === 1) {
    return {
      angle: normalizeAngle(angles[0] + Math.PI),
      halfGap: Math.PI
    };
  }

  let bestStart = angles[0];
  let bestGap = -1;

  for (let index = 0; index < angles.length; index += 1) {
    const start = angles[index];
    const end = index === angles.length - 1 ? angles[0] + Math.PI * 2 : angles[index + 1];
    const gap = end - start;

    if (gap > bestGap) {
      bestGap = gap;
      bestStart = start;
    }
  }

  return {
    angle: normalizeAngle(bestStart + bestGap / 2),
    halfGap: bestGap / 2
  };
};

export function graphGeometry(
  heroes: Hero[],
  activeRelationships: MatchupRelationship[],
  selectedHero: Hero | undefined,
  hoveredHeroId: string | null,
  cameraScale: number,
  frame: Frame,
  projectGraphPoint: (x: number, y: number) => { x: number; y: number }
) {
  const selectedHeroId = selectedHero?.id;
  const activeIds = new Set(
    activeRelationships.flatMap((edge) => [edge.sourceHeroId, edge.targetHeroId])
  );
  const sizeScale = Math.min(1, cameraScale);
  const selectedRadius = clamp(cameraScale * 23, 26, 38);
  const radiusFor = (id: string) => {
    if (!selectedHero) return (id === hoveredHeroId ? 18 : 14) * cameraScale;
    if (selectedHeroId === id) return selectedRadius * sizeScale;
    if (activeIds.has(id)) return clamp(cameraScale * 13, 14, 21) * sizeScale;
    return clamp(cameraScale * 10, 9, 17) * sizeScale;
  };
  const nodes = heroes.map((hero) => {
    const r = radiusFor(hero.id);
    const ring = r + (hero.id === selectedHeroId ? 4 : 2) * sizeScale;
    return { id: hero.id, ...projectGraphPoint(hero.x, hero.y), r, ring, radius: ring + 1.3 };
  });
  const projected = new Map(nodes.map((node) => [node.id, node]));
  const center = selectedHero && projected.get(selectedHero.id);
  const neighbors = nodes.filter((n) => n !== center && activeIds.has(n.id));
  // Normalize the routing problem while zoomed out so a fixed-size
  // marker cannot consume an entire short link during the transition.
  const routingNodes = nodes.map((n) => ({
    ...n,
    x: n.x / sizeScale,
    y: n.y / sizeScale,
    radius: n.ring / sizeScale + 1.3
  }));
  const origin = routingNodes.find((n) => n.id === selectedHeroId);
  const ports =
    origin &&
    fanPorts(
      origin,
      routingNodes.filter((n) => n !== origin && activeIds.has(n.id))
    );
  const routes = new Map<string, EdgeRoute>();
  const arrowheads = [];
  if (origin && ports) {
    const previous: EdgeRoute[] = [];
    for (const edge of activeRelationships) {
      const incoming = edge.targetHeroId === origin.id;
      const neighbor = routingNodes.find(
        (n) => n.id === (incoming ? edge.sourceHeroId : edge.targetHeroId)
      )!;
      const obstacles = routingNodes.filter((n) => n !== origin && n !== neighbor);
      const route = routeFromPort(
        origin,
        ports.get(neighbor.id)!,
        neighbor,
        obstacles,
        incoming,
        previous
      );
      previous.push({ ...route });
      route.points = route.points.map((p) => ({ x: p.x * sizeScale, y: p.y * sizeScale }));
      routes.set(edge.id, route);
      const tip = route.points.at(-1)!;
      const base = toward(tip, route.points.at(-2)!, HEAD);
      arrowheads.push({ id: edge.id, ...base, radius: 5 }, { id: edge.id, ...tip, radius: 4 });
    }
  }
  const edgeLabelPlacements = layoutSourceAnchoredEdgeLabels(
    activeRelationships.map((edge) => {
      const segments = routeSegments(routes.get(edge.id)!);
      return {
        id: edge.id,
        segment: segments[0],
        segments,
        preferredT: edge.sourceHeroId === selectedHeroId ? 0.46 : 0.34,
        source: projected.get(edge.sourceHeroId)
      };
    }),
    nodes,
    nodes.map((n) => ({ ...n, width: n.r * 2, height: n.r * 2 })),
    { bounds: frame, fixedSize: true, markers: arrowheads }
  );
  const badges = [...edgeLabelPlacements.values()];
  const segments = [...routes.values()].flatMap(routeSegments);

  const labelHeroes = heroes
    .filter((h) => h.id === selectedHeroId || activeIds.has(h.id) || h.id === hoveredHeroId)
    .sort((a, b) => Number(b.id === selectedHeroId) - Number(a.id === selectedHeroId));
  const heroLabelPlacements = layoutHeroLabels(
    labelHeroes.flatMap((hero) => {
      const n = projected.get(hero.id)!;
      if (n.x < frame.left || n.x > frame.right || n.y < frame.top || n.y > frame.bottom) return [];
      const preferredAngle =
        center && center === n
          ? largestAngularGap(n, neighbors).angle
          : center
            ? Math.atan2(n.y - center.y, n.x - center.x)
            : -Math.PI / 2;
      const words = hero.name.split(" ");
      const split = Math.ceil(words.length / 2);
      const lines = [words.slice(0, split).join(" "), words.slice(split).join(" ")];
      const wrapped =
        selectedHero && words.length > 1
          ? { lines, width: Math.max(...lines.map(textWidth)), height: 34 }
          : undefined;
      return [{ ...n, width: labelWidthFor(hero), height: 20, preferredAngle, wrapped }];
    }),
    [...segments, ...badges.flatMap((b) => (b.leader ? [b.leader] : []))],
    [...nodes, ...arrowheads],
    { minX: frame.left, maxX: frame.right, minY: frame.top, maxY: frame.bottom },
    badges.map((b) => ({ left: b.x - 24, right: b.x + 24, top: b.y - 10, bottom: b.y + 10 }))
  );

  return { projected, routes, heroLabelPlacements, edgeLabelPlacements, labelWidthFor };
}
