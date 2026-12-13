import { readFileSync, writeFileSync, statSync } from "node:fs";
import { measure } from "./measure.mjs";
import assert from "node:assert/strict";

import { heroIdForSlug } from "../../src/data/heroes.ts";
import catalog from "../../src/data/heroCatalog.json" with { type: "json" };

const ids = new Map(catalog.map((h) => [h.slug, heroIdForSlug(h.slug, h.name)]));
const snapshot = JSON.parse(readFileSync("public/data/current-matchups.json", "utf8"));
const sourceRates = new Map(
  snapshot.relationships.map((r) => [
    ids.get(r.sourceSlug) + ">" + ids.get(r.targetSlug),
    (r.sourceWinRate * 100).toFixed(1) + "%"
  ])
);

const root = "artifacts/geometry";
const read = (path) => JSON.parse(readFileSync(root + "/" + path + ".json", "utf8"));
const matrix = read("before/matrix");
assert.deepEqual(read("after/matrix"), matrix);
assert.deepEqual([...matrix.ids].sort(), [...ids.values()].sort());
const rows = [];
for (const size of matrix.sizes)
  for (const hero of matrix.ids) {
    const key = size + "/" + hero;
    const [before, after] = ["before", "after"].map((version) => {
      assert(statSync(root + "/" + version + "/" + key + ".jpg").size > 0);
      const geometry = read(version + "/" + key);
      assert.equal(geometry.nodes.length, matrix.ids.length);
      assert.equal(geometry.nodes.find((n) => n.selected).id, hero);
      return geometry;
    });
    assert.deepEqual(after.edges.map((e) => e.id).sort(), before.edges.map((e) => e.id).sort());
    const rates = new Map(after.labels.map((l) => [l.id, l.text]));
    const result = measure(after);
    for (const l of before.labels.filter((l) => l.id.includes(">"))) {
      if (rates.get(l.id) !== l.text) result.defects.push({ kind: "changed-rate", id: l.id });
    }
    for (const { id } of after.edges) {
      if (rates.has(id) && rates.get(id) !== sourceRates.get(id))
        result.defects.push({ kind: "wrong-source-rate", id });
    }
    rows.push({ size, hero, before: measure(before), after: result });
  }
const summary = {};
for (const phase of ["before", "after"]) {
  const data = rows.map((row) => row[phase]);
  const count = (group) =>
    Object.fromEntries(
      [...new Set(data.flatMap((r) => r[group].map((f) => f.kind)))]
        .sort()
        .map((kind) => [
          kind,
          data.reduce((sum, r) => sum + r[group].filter((f) => f.kind === kind).length, 0)
        ])
    );
  summary[phase] = {
    states: data.length,
    flagged: data.filter((r) => r.defects.length).length,
    defects: count("defects"),
    review: count("review"),
    bySize: matrix.sizes.map((size) => {
      const states = rows.filter((row) => row.size === size).map((row) => row[phase]);
      const diameters = states.map((r) => r.diameter).sort((a, b) => a - b);
      return {
        size,
        flagged: states.filter((r) => r.defects.length).length,
        medianDiameter:
          (diameters[Math.floor((states.length - 1) / 2)] + diameters[Math.floor(states.length / 2)]) /
          2,
        visibleNeighbors: states.reduce((sum, r) => sum + r.visibleNeighbors, 0),
        remote: states.reduce((sum, r) => sum + r.remote.length, 0),
        rates: states.reduce((sum, r) => sum + r.badges, 0),
        edges: states.reduce((sum, r) => sum + r.edges, 0)
      };
    })
  };
}
console.log(JSON.stringify(summary, null, 2));
writeFileSync(root + "/metrics.json", JSON.stringify({ matrix, summary, rows }));
const template = readFileSync(new URL("./gallery.html", import.meta.url), "utf8");
writeFileSync(
  root + "/index.html",
  template.replace("/*DATA*/", () =>
    JSON.stringify({ matrix, summary, rows }).replaceAll("<", "\\u003c")
  )
);
