# Focus geometry and verification

[Issue #222](https://github.com/Chychyndr/DotaGraph/issues/222) supersedes the old desktop pan-only rule. The historical offline layout comparison below used patch 7.42a, generated on 2026-12-12 at 20:23 UTC.

## Offline layout

The original force-directed pass still supplies the affinity seed, including geometry-only evidence for rare heroes. A final relaxation increases room around dense nodes. In sorted slug order, try swapping two connected heroes. Accept only if the weighted sum of `distance + distance² / 500` drops by more than 0.1. Stop after a stable pass or 16 passes. The distance penalty discourages long edges without optimizing for a particular screen. Heroes without a ranked edge keep their relaxed slot.

The pinned input has 1,065 distinct links selected from either end. Straight crossings count unordered pairs with a proper intersection, before routing. The three rows use the same headline links and ignore the direction only when measuring distance.

| Geometry | Minimum gap | Median link | 95th percentile | Longest link | Crossings |
| --- | ---: | ---: | ---: | ---: | ---: |
| Original | 67.89 | 317.56 | 697.72 | 1097.87 | 88,883 |
| Spacing only | 74.00 | 335.08 | 723.79 | 1103.84 | 89,129 |
| Spacing and swaps | 74.00 | 289.31 | 637.07 | 877.20 | 72,210 |

Only the coordinates and layout metrics changed in the generated snapshot. To reproduce this migration, run the following from the repository root with the original snapshot as input. Each normal refresh starts from a fresh seed.

```sh
mkdir -p artifacts
git show f737d2b3043727f004aa51324ebead05e3decb75:public/data/current-matchups.json > artifacts/seed.json
uv run --locked --project pipeline python scripts/graph-audit/layout.py artifacts/seed.json artifacts/refined.json
```

## Runtime geometry

The SVG uses CSS pixels. A resize observer measures the graph, card and notices. Focus tries asymmetric offsets and several scales, including scales below one. It rewards fully visible neighbors, prioritizes the Matchup partner and penalizes clipped rings. The closest portraits limit zooming out so that the selected ring, arrowhead and related portrait remain distinct. If a name conflicts with the geometry, the camera tries wider spacing. Long names may wrap.

Arrows leave angularly spaced ports and follow short paths around the rings. When a reserved lane blocks every path, retry without lane reservations before reducing obstacle clearance. The last segment determines the target trim and the marker reference is its tip. Source rates stay in the summary and matchup cards.

## Browser audit

Use Node 22.18 or newer. Build each renderer with the same catalog, portraits and current snapshot. The workflow copies the candidate data to the comparison checkout before building. To include a third renderer, capture it under `pr` and pass `--with-pr` to the report command.

```sh
npm ci
npx playwright install --with-deps chromium firefox webkit
npm run build
git worktree add --detach ../graph-before origin/main
cp public/data/current-matchups.json ../graph-before/public/data/
cp src/data/heroCatalog.json ../graph-before/src/data/
npm --prefix ../graph-before ci
npm --prefix ../graph-before run build
node scripts/graph-audit/capture.mjs before ../graph-before/dist
node scripts/graph-audit/capture.mjs after dist
node scripts/graph-audit/report.mjs
npm test
npm run test:e2e
npx playwright test responsive-graph --browser=all
uv run --locked --project pipeline python -m unittest discover -s pipeline/tests -v
python .manifest/scripts/manifest.py check .
python .manifest/scripts/manifest.py doctor .
npm run design:detect
```

Open `artifacts/geometry/index.html` after extraction. The gallery embeds the filters and loads unannotated screenshots locally. Each screenshot has an adjacent JSON record. `metrics.json` contains both revisions, state-level findings and viewport summaries. The capture enumerates the DOM roster and uses reduced motion at DPR 1. The interaction test uses DPR 2 and Chromium touch input. Browser emulation cannot establish physical-device behavior.

The audit checks complete screenshot coverage, identical directed edges, card rates against the snapshot, ring and marker clearance, names, clipping and panel overlap. It writes the gallery, JSON and CSV before returning a failing status for visual defects. Remote endpoints remain in the relationship list. Only a fully offstage portrait qualifies as remote.

Crossings count pairs of paths with a proper intersection. Utilization is the fraction of the available graph area spanned by the bounding box of fully visible active rings, excluding card overlap. The report also counts fully visible marker triangles and lists visible related portrait diameters. Review flags include a selected diameter below 48 px, related diameter below 26 px, type below 12 px, names farther than 30 px from their ring, long links and substantial detours. These thresholds guide visual inspection.
