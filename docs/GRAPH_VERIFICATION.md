# Focus geometry and verification

[Issue #222](https://github.com/Chychyndr/DotaGraph/issues/222) supersedes the old desktop pan-only rule. The current snapshot and the reported baseline share patch 7.42a, generated on 2026-12-12 at 20:23 UTC.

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

The SVG uses CSS pixels. A resize observer measures the graph rectangle after the header, safe-area padding and any in-flow card. It also accounts for overlay cards and warnings. Overview fits the roster. Focus searches a bounded grid of offsets and scales, rewards full neighbors and central framing, penalizes cut rings and gives the Matchup partner extra weight. When the winning frame crowds a name or percentage, try larger minimum scales. For a name more than 42 px from its ring, compare wider spacing. Each extra 32 px beyond the 30 px review threshold costs about one visible neighbor in the fit score. Pan and zoom interrupt the eased camera transition. Switching between focused heroes commits the new camera and labels together. Browsers with View Transitions blend the two complete frames. Reduced motion and other browsers switch directly.

The selected portrait has a separate size floor. Shared endpoints are separated in angular order. Paths leave those ports radially and follow short visibility routes around padded circles. Nearby parallel shafts reserve additional space. The last segment determines the target trim. The SVG marker reference is its tip. The badge solver uses the resulting polyline, ring bounds and marker clearance. Short visible segments get first choice. When an inline slot is unavailable, test connectors from the route to a free rectangle. Name placement then respects those rectangles and lines. Long names can use two lines when the single-line box would cross another element or sit far from its portrait.

## Browser audit

Use Node 22.18 or newer, the locked dependencies and a Chromium installation. The baseline checkout and candidate must have identical roster and matchup observations. The workflow builds both from source. For the historic Pages artifact, extract its tarball under `artifacts/base/DotaGraph` and use `node scripts/graph-audit/capture.mjs before artifacts/base/DotaGraph /DotaGraph/` for the first capture instead.

```sh
npm ci
npx playwright install --with-deps chromium firefox webkit
npm run build
git worktree add --detach ../graph-before f737d2b3043727f004aa51324ebead05e3decb75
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

The original 1,548 flagged states used a different detector. The new comparison runs one detector on both revisions. It checks transformed stroke widths, circular rings, triangular markers, label bounds, connector clearance, card overlap and clipping. A completely off-stage neighbor is counted separately. A partially visible ring or occluded label still counts as a defect. The report checks identical active edge sets, every previously rendered percentage, source rates from the current snapshot and full screenshot coverage.

Visual review uses 48 px for the selected portrait, 26 px for related portraits and 12 px for type. In the 390×844 Viper comparison the old 15 px portrait and scaled text lost facial and numeral detail. The 52 px portrait, 28 px neighbors and full-size 46×18 badges remain distinct at native size. The collapsed card measures 90 px against the previous 360 px. Length above 85% of the shorter graph dimension, detours above 1.5× with over 25 px excess, leaders above 80 px and names more than 30 px beyond a ring invite inspection. Those distances alone do not prove a collision.
