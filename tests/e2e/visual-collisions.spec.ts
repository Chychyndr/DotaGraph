import { expect, test } from "@playwright/test";

interface VisualCollisionAudit {
  activeEdgeForeignPortrait: string[];
}

const scanVisualCollisions = async (page: import("@playwright/test").Page) =>
  page.evaluate<VisualCollisionAudit>(() => {
    const distanceToSegment = (
      px: number,
      py: number,
      x1: number,
      y1: number,
      x2: number,
      y2: number
    ) => {
      const dx = x2 - x1;
      const dy = y2 - y1;
      const lengthSquared = dx * dx + dy * dy;
      if (!lengthSquared) return Math.hypot(px - x1, py - y1);

      const t = Math.max(
        0,
        Math.min(1, ((px - x1) * dx + (py - y1) * dy) / lengthSquared)
      );
      const x = x1 + dx * t;
      const y = y1 + dy * t;
      return Math.hypot(px - x, py - y);
    };

    const activeEdgeForeignPortrait: string[] = [];
    const activeNodes = Array.from(
      document.querySelectorAll<SVGGElement>(
        ".hero-node.hero-active, .hero-node.hero-selected"
      )
    ).flatMap((node) => {
      const portrait = node.querySelector<SVGCircleElement>(".hero-portrait-node");
      if (!portrait) return [];

      const rect = portrait.getBoundingClientRect();
      return [{
        hero: node.id.replace("graph-hero-", ""),
        x: rect.left + rect.width / 2,
        y: rect.top + rect.height / 2,
        radius: Math.min(rect.width, rect.height) / 2
      }];
    });

    const activeEdges = Array.from(
      document.querySelectorAll<SVGElement>(".edge.edge-active")
    );

    for (const edge of activeEdges) {
      const ctm = edge.getScreenCTM();
      if (!ctm) continue;

      const localPoints: DOMPoint[] = [];
      if (edge instanceof SVGLineElement) {
        localPoints.push(
          new DOMPoint(
            Number(edge.getAttribute("x1") ?? 0),
            Number(edge.getAttribute("y1") ?? 0)
          ),
          new DOMPoint(
            Number(edge.getAttribute("x2") ?? 0),
            Number(edge.getAttribute("y2") ?? 0)
          )
        );
      } else if (edge instanceof SVGPolylineElement) {
        for (let index = 0; index < edge.points.numberOfItems; index += 1) {
          const point = edge.points.getItem(index);
          localPoints.push(new DOMPoint(point.x, point.y));
        }
      }

      if (localPoints.length < 2) continue;

      const screenPoints = localPoints.map((point) =>
        point.matrixTransform(ctm)
      );
      const source = edge.dataset.sourceHero ?? "unknown";
      const target = edge.dataset.targetHero ?? "unknown";

      for (const node of activeNodes) {
        if (node.hero === source || node.hero === target) continue;

        const crosses = screenPoints
          .slice(1)
          .some(
            (point, index) =>
              distanceToSegment(
                node.x,
                node.y,
                screenPoints[index].x,
                screenPoints[index].y,
                point.x,
                point.y
              ) < node.radius - 1
          );
        if (!crosses) continue;

        activeEdgeForeignPortrait.push(
          `${source}->${target} crosses portrait:${node.hero}`
        );
      }
    }

    const uniqueSorted = (values: string[]) => [...new Set(values)].sort();

    return {
      activeEdgeForeignPortrait: uniqueSorted(activeEdgeForeignPortrait),
    };
  });

const knownCollisionBaseline: Record<string, VisualCollisionAudit> = {
  viper: {
    activeEdgeForeignPortrait: [],
  },
  spectre: {
    activeEdgeForeignPortrait: [],
  },
  rubick: {
    activeEdgeForeignPortrait: [],
  },
  "dark-willow": {
    activeEdgeForeignPortrait: [],
  }
};

for (const [hero, baseline] of Object.entries(knownCollisionBaseline)) {
  test(`visual collision baseline stays stable for ${hero}`, async ({ page }) => {
    await page.setViewportSize({ width: 1366, height: 768 });
    await page.goto(`/?hero=${hero}`, { waitUntil: "networkidle" });
    await page.waitForTimeout(520);

    expect(await scanVisualCollisions(page)).toEqual(baseline);
  });
}
