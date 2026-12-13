import { expect, test } from "@playwright/test";

test.use({ reducedMotion: "reduce", hasTouch: true, deviceScaleFactor: 2 });

test("touch, resize and selection preserve the same world and every rate", async ({
  page,
  browserName
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/?hero=viper");
  const camera = page.locator(".graph-camera");
  const badge = page.locator(".edge-label");
  await expect(page.locator(".hero-selected")).toHaveId("graph-hero-viper");
  await expect(page.locator("#hero-atlas-image")).toHaveCount(1);
  const positions = () =>
    page
      .locator(".hero-node")
      .evaluateAll((nodes) => nodes.map((n) => [n.id, n.getAttribute("transform")]));
  await page.evaluate(() => document.fonts.ready);
  const original = await positions();
  const frame = await camera.getAttribute("transform");
  const graph = page.locator(".graph");
  const closed = (await graph.boundingBox())!.height;
  await page.getByRole("button", { name: "Show matchups" }).tap();
  await expect(page.locator(".relation-row").first()).toBeVisible();
  expect((await graph.boundingBox())!.height).toBeLessThan(closed - 100);
  await page.locator(".relation-row").first().tap();
  await expect(page.locator(".matchup-card")).toBeVisible();
  await page.locator(".card-back").tap();
  await expect(camera).toHaveAttribute("transform", frame!);

  if (browserName === "chromium") {
    const session = await page.context().newCDPSession(page);
    const touch = (type: "touchStart" | "touchMove" | "touchEnd", xs: number[]) =>
      session.send("Input.dispatchTouchEvent", {
        type,
        touchPoints: xs.map((x, id) => ({ x, y: 350, id }))
      });
    await touch("touchStart", [140, 240]);
    await touch("touchMove", [95, 285]);
    await touch("touchEnd", []);
    await expect(camera).not.toHaveAttribute("transform", frame!);
    const zoomed = await camera.getAttribute("transform");
    const scale = (s: string) => Number(s.match(/scale\(([^)]+)/)![1]);
    expect(scale(zoomed!)).toBeGreaterThan(scale(frame!));
    await touch("touchStart", [40]);
    await touch("touchMove", [110]);
    await touch("touchEnd", []);
    await expect(camera).not.toHaveAttribute("transform", zoomed!);
    await expect(graph).not.toHaveClass(/graph-panning/);
    await session.detach();
  }
  for (const [width, height] of [
    [844, 390],
    [640, 900],
    [641, 900],
    [390, 844]
  ]) {
    await page.setViewportSize({ width, height });
    await expect
      .poll(async () =>
        graph.evaluate((svg: SVGSVGElement) => {
          const box = svg.getBoundingClientRect();
          const view = svg.viewBox.baseVal;
          return (
            view.width === box.width && view.height === box.height && box.width <= window.innerWidth
          );
        })
      )
      .toBe(true);
    await expect(page.locator(".hero-selected")).toHaveId("graph-hero-viper");
    expect(await positions()).toEqual(original);
    await expect(badge).toHaveCount(await page.locator(".edge-active").count());
    expect(await badge.count()).toBeGreaterThan(0);
    await page.screenshot({ path: `artifacts/screenshots/touch-${browserName}-${width}x${height}.png` });
  }
  await expect(camera).toHaveAttribute("transform", frame!);
  await page.getByRole("button", { name: "Reset" }).tap();
  await expect(page.locator(".hero-selected")).toHaveCount(0);
  await page.locator("#graph-hero-axe").tap();
  await expect(page).toHaveURL(/hero=axe/);
  await page.getByRole("combobox").fill("viper");
  await page.keyboard.press("Enter");
  await expect(camera).toHaveAttribute("transform", frame!);
  await expect(page.locator("#graph-hero-viper")).toBeFocused();
  await page.keyboard.press("ArrowRight");
  await expect(page.locator("#graph-hero-viper")).not.toBeFocused();
  await page.keyboard.press("Escape");
  await expect(page.locator(".context-card")).toHaveCount(0);
});
