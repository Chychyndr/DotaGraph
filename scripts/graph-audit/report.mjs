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
assert.deepEqual([...matrix.ids].sort(), [...ids.values()].sort());
const phases = process.argv.includes("--with-pr") ? ["before", "pr", "after"] : ["before", "after"];
for (const phase of phases.slice(1)) assert.deepEqual(read(phase + "/matrix"), matrix);
const rows = [];
for (const size of matrix.sizes)
  for (const hero of matrix.ids) {
    const key = size + "/" + hero;
    const captures = phases.map((version) => {
      assert(statSync(root + "/" + version + "/" + key + ".jpg").size > 0);
      const geometry = read(version + "/" + key);
      assert.equal(geometry.nodes.length, matrix.ids.length);
      assert.equal(geometry.nodes.find((n) => n.selected).id, hero);
      return geometry;
    });
    const after = captures.at(-1);
    const expected = after.edges.map((e) => e.id).sort();
    const row = { size, hero };
    for (const [i, geometry] of captures.entries()) {
      assert.deepEqual(geometry.edges.map((e) => e.id).sort(), expected);
      row[phases[i]] = measure(geometry, geometry.labels.some((l) => l.id.includes(">")));
    }
    const rates = new Map(after.rates.map((r) => [r.id, r.text]));
    if (after.rates.length !== expected.length) row.after.defects.push({ kind: "card-count", id: hero });
    if (row.after.badges) row.after.defects.push({ kind: "graph-percentage", id: hero });
    for (const id of expected) {
      if (!sourceRates.has(id) || rates.get(id) !== sourceRates.get(id))
        row.after.defects.push({ kind: "wrong-source-rate", id });
    }
    rows.push(row);
  }
const summary = {};
for (const phase of phases) {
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
        crossings: states.reduce((sum, r) => sum + r.crossings, 0),
        visibleHeads: states.reduce((sum, r) => sum + r.visibleHeads, 0),
        meanUtilization: states.reduce((sum, r) => sum + r.utilization, 0) / states.length,
        edges: states.reduce((sum, r) => sum + r.edges, 0)
      };
    })
  };
}
console.log(JSON.stringify(summary, null, 2));
const report = JSON.stringify({ matrix, summary, rows, patch: snapshot.patch, generatedAt: snapshot.generatedAt });
writeFileSync(root + "/metrics.json", report);
const template = readFileSync(new URL("./gallery.html", import.meta.url), "utf8");
writeFileSync(
  root + "/index.html",
  template.replace("/*DATA*/", () =>
    report.replaceAll("<", "\\u003c")
  )
);

const fields = ["diameter", "visibleNeighbors", "edges", "visibleHeads", "crossings", "utilization"];
writeFileSync(root + "/metrics.csv", [
  ["phase", "size", "hero", ...fields, "defects"].join(","),
  ...rows.flatMap((row) => phases.map((phase) =>
    [phase, row.size, row.hero, ...fields.map((f) => row[phase][f]), row[phase].defects.length].join(",")
  ))
].join("\n") + "\n");
if (summary.after.flagged) process.exitCode = 1;
