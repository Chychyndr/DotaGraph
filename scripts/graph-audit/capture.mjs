import { mkdir, writeFile } from "node:fs/promises";
import { preview } from "vite";
import { chromium } from "playwright";

const [name, dir = "dist", base = "/"] = process.argv.slice(2);
const sizes =
  "390x844 1366x768 320x568 360x800 430x932 640x900 641x900 768x1024 820x1180 844x390 1024x768 1440x900 1920x1080 2560x1440".split(
    " "
  );
const server = await preview({
  configFile: false,
  base,
  build: { outDir: dir },
  preview: { host: "127.0.0.1", port: 4180 }
});
const url = server.resolvedUrls.local[0];
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const root = "artifacts/geometry/" + name;

// Collect painted geometry independently of the application's layout functions.
function inspect() {
  const all = (selector) => [...document.querySelectorAll(selector)];
  const rect = (el) => {
    const { left, top, right, bottom } = el.getBoundingClientRect();
    return { left, top, right, bottom };
  };
  const scale = (el) => Math.hypot(el.getScreenCTM().a, el.getScreenCTM().b);
  const stroke = (el) =>
    parseFloat(getComputedStyle(el).strokeWidth) *
    (getComputedStyle(el).vectorEffect === "non-scaling-stroke" ? 1 : scale(el));
  const pair = (el) => el.dataset.sourceHero + ">" + el.dataset.targetHero;
  const points = (el) =>
    (el.points
      ? [...el.points]
      : [
          new DOMPoint(el.x1.baseVal.value, el.y1.baseVal.value),
          new DOMPoint(el.x2.baseVal.value, el.y2.baseVal.value)
        ]
    ).map((p) => {
      const { x, y } = p.matrixTransform(el.getScreenCTM());
      return { x, y };
    });
  return {
    rates: all(".relation-row").map((row) => ({
      id: row.id.slice("relation-row-".length).replace("--", ">"),
      text: row.querySelector("strong").textContent
    })),
    stage: rect(document.querySelector(".graph")),
    card: rect(document.querySelector(".context-card")),
    nodes: all(".hero-node").map((n) => {
      const ring = n.querySelector(".node-ring"),
        box = rect(ring);
      return {
        id: n.id.slice(11),
        active: !n.matches(".hero-dimmed"),
        selected: n.matches(".hero-selected"),
        x: (box.left + box.right) / 2,
        y: (box.top + box.bottom) / 2,
        r: (box.right - box.left + stroke(ring)) / 2,
        diameter: n.querySelector(".hero-portrait-node").getBoundingClientRect().width
      };
    }),
    labels: all(".hero-label-group,.edge-label").map((el) => {
      const text = el.querySelector("text"),
        leader = el.parentNode.querySelector(".edge-label-leader");
      return {
        id: el.dataset.heroLabel || pair(el),
        ...rect(el),
        text: text.textContent,
        font: parseFloat(getComputedStyle(text).fontSize) * scale(text),
        leader: leader && { points: points(leader), stroke: stroke(leader) }
      };
    }),
    edges: all(".edge-active").map((el) => {
      const marker = document.querySelector(el.getAttribute("marker-end").slice(4, -1));
      const unit = marker.markerUnits.baseVal === 1 ? scale(el) : stroke(el);
      return {
        id: pair(el),
        points: points(el),
        stroke: stroke(el),
        length: marker.markerWidth.baseVal.value * unit,
        width: marker.markerHeight.baseVal.value * unit,
        tip:
          (1 - marker.refX.baseVal.value / marker.viewBox.baseVal.width) *
          marker.markerWidth.baseVal.value *
          unit
      };
    })
  };
}

try {
  const probe = await browser.newPage();
  await probe.goto(url);
  await probe.waitForSelector("#hero-atlas-image", { state: "attached" });
  const ids = await probe.locator(".hero-node").evaluateAll((nodes) => nodes.map((n) => n.id.slice(11)));
  await probe.close();
  console.log(url, browser.version(), ids.length, ids.slice(0, 4));
  await mkdir(root, { recursive: true });
  await writeFile(root + "/matrix.json", JSON.stringify({ ids, sizes, version: browser.version() }));
  const queue = [...ids];
  await Promise.all(
    Array.from({ length: Number(process.env.WORKERS || 4) }, async () => {
      const page = await browser.newPage({ reducedMotion: "reduce", deviceScaleFactor: 1 });
      page.on("pageerror", (error) => console.error(error));
      let last;
      while (queue.length) {
        const id = queue.shift();
        for (const size of sizes) {
          if (last !== size) {
            const [width, height] = size.split("x").map(Number);
            await page.setViewportSize({ width, height });
            await mkdir(root + "/" + size, { recursive: true });
            last = size;
          }
          const path = root + "/" + size + "/" + id;
          if (size === sizes[0]) {
            await page.goto(url + "?hero=" + id);
          }
          await page.waitForFunction(
            (id) =>
              document.querySelector("#hero-atlas-image") &&
              document.querySelector(".hero-selected")?.id === "graph-hero-" + id,
            id
          );
          await page.evaluate(async () => {
            await document.fonts.ready;
            await new Promise((r) =>
              requestAnimationFrame(() => requestAnimationFrame(() => requestAnimationFrame(r)))
            );
          });
          const data = await page.evaluate(inspect);
          await writeFile(path + ".json", JSON.stringify(data));
          await page.screenshot({ path: path + ".jpg", quality: 90, animations: "disabled" });
        }
        if (queue.length % 8 === 0) console.log(new Date(), queue.length);
      }
    })
  );
} finally {
  await browser.close();
  await server.close();
}
