import { createHash } from "node:crypto";
import { mkdir, readFile, stat, writeFile } from "node:fs/promises";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import sharp from "sharp";
import geometry from "../src/data/heroAtlasGeometry.json" with { type: "json" };

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const catalogPath = join(root, "src", "data", "heroCatalog.json");
const outputDir = join(root, "public", "assets");
const atlasPath = join(outputDir, "heroes-atlas.webp");
const manifestPath = join(outputDir, "heroes-atlas.manifest.json");

const { columns: COLUMNS, cellSize: CELL_SIZE } = geometry;
const QUALITY = 76;
const MAX_BYTES = 1_500_000;
const SOURCE_ROOT =
  "https://cdn.cloudflare.steamstatic.com/apps/dota2/images/dota_react/heroes";

const catalogBytes = await readFile(catalogPath);
const heroes = JSON.parse(catalogBytes.toString("utf8"));
const { patch } = JSON.parse(await readFile(join(root, "public/data/current-matchups.json"), "utf8"));
const rows = Math.ceil(heroes.length / COLUMNS);
const signature = createHash("sha256")
  .update(catalogBytes)
  .update(JSON.stringify({ patch, columns: COLUMNS, cellSize: CELL_SIZE, quality: QUALITY, source: SOURCE_ROOT }))
  .digest("hex");

async function canReuseAtlas() {
  try {
    const manifest = JSON.parse(await readFile(manifestPath, "utf8"));
    const atlas = await stat(atlasPath);
    return (
      manifest.signature === signature &&
      manifest.missing?.length === 0 &&
      manifest.heroCount === heroes.length &&
      atlas.size === manifest.bytes &&
      atlas.size > 0
    );
  } catch {
    return false;
  }
}

if (await canReuseAtlas()) {
  const atlas = await stat(atlasPath);
  console.log(
    `Hero atlas is current: ${heroes.length} heroes, ${Math.round(atlas.size / 1024)} KiB.`
  );
  process.exit(0);
}

await mkdir(outputDir, { recursive: true });

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

async function fetchPortrait(slug) {
  const url = `${SOURCE_ROOT}/${slug}.png`;
  let lastError;

  for (let attempt = 1; attempt <= 4; attempt += 1) {
    try {
      const response = await fetch(url, {
        signal: AbortSignal.timeout(20000),
        headers: {
          "user-agent": "DotaGraph asset builder (https://github.com/Chychyndr/DotaGraph)"
        }
      });

      if (!response.ok) {
        throw new Error(`HTTP ${response.status} ${response.statusText}`);
      }

      return await sharp(Buffer.from(await response.arrayBuffer()), { limitInputPixels: 4096 ** 2 })
        .resize(CELL_SIZE, CELL_SIZE, {
          fit: "cover",
          position: "centre",
          kernel: sharp.kernel.lanczos3
        })
        .png()
        .toBuffer();
    } catch (error) {
      lastError = error;
      if (attempt < 4) await sleep(350 * attempt);
    }
  }

  throw new Error(
    `Unable to download ${slug}: ${lastError instanceof Error ? lastError.message : String(lastError)}`
  );
}

async function mapWithConcurrency(items, limit, worker) {
  const output = new Array(items.length);
  let cursor = 0;

  async function run() {
    while (cursor < items.length) {
      const index = cursor++;
      output[index] = await worker(items[index], index);
    }
  }

  await Promise.all(Array.from({ length: Math.min(limit, items.length) }, run));
  return output;
}

console.log(`Building one local hero atlas from ${heroes.length} source portraits…`);

const missing = [];
const layers = await mapWithConcurrency(heroes, 12, async (hero, index) => {
  const slug = hero.portrait ?? hero.slug;
  if (!/^[a-z0-9_]+$/.test(slug)) throw new Error("Invalid portrait identifier");
  let square;
  try {
    square = await fetchPortrait(slug);
  } catch {
    // A newly released hero can precede its artwork on the CDN.
    missing.push(hero.slug);
    const label = hero.name.replace(/[^a-z0-9]/gi, "").slice(0, 2).toUpperCase() || "?";
    square = Buffer.from(
      `<svg xmlns="http://www.w3.org/2000/svg" width="${CELL_SIZE}" height="${CELL_SIZE}">
        <rect width="100%" height="100%" fill="#243342"/>
        <text x="50%" y="62%" fill="#e1e8ef" text-anchor="middle" font-family="sans-serif" font-size="34">${label}</text>
      </svg>`
    );
  }
  return {
    input: square,
    left: (index % COLUMNS) * CELL_SIZE,
    top: Math.floor(index / COLUMNS) * CELL_SIZE
  };
});

if (missing.length > Math.ceil(heroes.length * 0.05)) {
  throw new Error("Portrait service unavailable for too many heroes. Retain the previous deployment.");
}
if (missing.length) {
  console.warn("Temporary portrait initials, retry on next build:", missing.sort().join(", "));
}

await sharp({
  create: {
    width: COLUMNS * CELL_SIZE,
    height: rows * CELL_SIZE,
    channels: 4,
    background: { r: 0, g: 0, b: 0, alpha: 0 }
  }
})
  .composite(layers)
  .webp({
    quality: QUALITY,
    alphaQuality: 100,
    smartSubsample: true,
    effort: 6
  })
  .toFile(atlasPath);

const atlas = await stat(atlasPath);

if (atlas.size > MAX_BYTES) {
  throw new Error(
    `Hero atlas is unexpectedly large: ${Math.round(atlas.size / 1024)} KiB (limit ${Math.round(MAX_BYTES / 1024)} KiB).`
  );
}

const manifest = {
  signature,
  missing,
  heroCount: heroes.length,
  columns: COLUMNS,
  rows,
  cellSize: CELL_SIZE,
  quality: QUALITY,
  bytes: atlas.size,
  source: SOURCE_ROOT
};

await writeFile(manifestPath, JSON.stringify(manifest, null, 2) + "\n", "utf8");

console.log(
  `Hero atlas built: ${COLUMNS * CELL_SIZE}x${rows * CELL_SIZE}, ${Math.round(atlas.size / 1024)} KiB, one browser request.`
);
