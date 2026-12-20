import { describe, expect, it } from "vitest";
import {
  calculateFocusScale,
  calculateOverviewCamera,
  frameFocus,
  visibleViewBoxForViewport
} from "./focusCamera";

describe("calculateOverviewCamera", () => {
  it("centers the overview on the actual hero bounds", () => {
    const camera = calculateOverviewCamera(
      [
        { x: 200, y: 120 },
        { x: 900, y: 640 },
        { x: 600, y: 400 }
      ],
      { width: 1200, height: 760 }
    );

    expect(camera.anchorX).toBe(550);
    expect(camera.anchorY).toBe(380);
  });

  it("zooms out only as much as needed to fit the graph bounds", () => {
    const camera = calculateOverviewCamera(
      [
        { x: 20, y: 20 },
        { x: 1180, y: 740 }
      ],
      { width: 1200, height: 760 }
    );

    expect(camera.scale).toBeLessThan(1);
    expect(camera.scale).toBeGreaterThanOrEqual(0.7);
  });
});

describe("calculateFocusScale", () => {
  it("keeps close relationships at the normal focus scale", () => {
    expect(calculateFocusScale(
      { x: 600, y: 380 },
      [{ x: 720, y: 430 }, { x: 510, y: 300 }],
      { width: 1200, height: 760 }
    )).toBe(1.04);
  });

  it("zooms out enough for a distant relationship while keeping the selected hero centered", () => {
    const scale = calculateFocusScale(
      { x: 520, y: 620 },
      [{ x: 515, y: 160 }, { x: 600, y: 380 }],
      { width: 1200, height: 760 }
    );

    expect(scale).toBeCloseTo(312 / 460, 3);
    expect(scale).toBeLessThan(0.7);
  });

  it("respects the compact upward focus offset", () => {
    const scale = calculateFocusScale(
      { x: 500, y: 500 },
      [{ x: 500, y: 100 }],
      {
        width: 420,
        height: 760,
        offsetY: -120,
        paddingX: 60,
        paddingY: 54
      }
    );

    expect(scale).toBe(0.55);
  });

  it("never zooms farther than the configured minimum", () => {
    expect(calculateFocusScale(
      { x: 0, y: 0 },
      [{ x: 5000, y: 5000 }],
      { width: 1200, height: 760 }
    )).toBe(0.55);
  });
});

describe("visibleViewBoxForViewport", () => {
  it("keeps the complete viewBox in meet mode", () => {
    expect(visibleViewBoxForViewport(1920, 900, 1200, 760, "meet")).toEqual({
      width: 1200,
      height: 760
    });
  });

  it("returns the cropped graph span in compact slice mode", () => {
    const visible = visibleViewBoxForViewport(390, 750, 1200, 760, "slice");

    expect(visible.height).toBeCloseTo(760);
    expect(visible.width).toBeCloseTo(395.2, 1);
  });
});

it("keeps a distant left neighbor clear of an overlay or completely off stage", () => {
  const panel = { left: 354, top: 0, right: 1366, bottom: 700 };
  const origin = { x: 0, y: 0 };
  const peers = [{ x: -821, y: -65 }, { x: -631, y: -232 }, { x: -490, y: 90 }];
  const camera = frameFocus(origin, peers, panel);
  for (const p of peers) {
    const x = camera.x + p.x * camera.scale;
    const y = camera.y + p.y * camera.scale;
    expect(x < -25 || x > panel.left + 25 || y < -25 || y > panel.bottom + 25).toBe(true);
  }
});

it("fits a distant pair above the card by shifting the camera and zooming out", () => {
  const partner = { x: 260, y: 0 };
  const frame = { left: 0, top: 0, right: 320, bottom: 230 };
  const focus = frameFocus({ x: 0, y: 0 }, [partner], frame, partner);
  expect(focus.scale).toBeLessThan(1);
  expect(focus.x).toBeGreaterThanOrEqual(48);
  expect(focus.x + partner.x * focus.scale).toBeLessThanOrEqual(frame.right - 20);
});
