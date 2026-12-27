# Deployment

DotaGraph is a Vite application deployed at:

https://chychyndr.github.io/DotaGraph/

## GitHub Pages configuration

The repository should use:

**Settings → Pages → Build and deployment → Source → GitHub Actions**

The custom workflow is `.github/workflows/pages.yml`.

## Scheduled data refresh

`.github/workflows/update-current-data.yml` targets a six-hour cadence at 03:17, 09:17, 15:17 and 21:17 UTC and can also be started manually. GitHub's scheduler is best-effort, so an individual run may begin a little later than the cron time.

It:
1. runs all Python/uv pipeline tests;
2. queries the current-patch OpenDota scope with bounded retries, honors provider retry hints up to 120 seconds, and uses timeout splitting;
3. writes `public/data/current-matchups.json`;
4. uploads pipeline test/generation logs as a 14-day debug artifact;
5. publishes the JSON on an automation branch only when the generated snapshot changed;
6. dispatches full CI for that exact branch revision, then rechecks the release boundary, roster and main before opening a PR;
7. merges the validated pull request and explicitly dispatches `CI` on `main` so Pages deployment still runs even though the merge was performed with `GITHUB_TOKEN`.

Before merging, the updater checks the latest main revision, patch boundary and roster against the validated data branch. A change aborts publication. The scheduled job retries from the published snapshot. Only the updater dispatches Pages after automated main CI. Ordinary pushes to main use the automatic Pages trigger, which defers changes to data-sensitive code until regeneration succeeds.

Failed validation leaves the last deployment intact. A failed merge closes only the PR created for that attempt. If a patch is too recent for a safe observation window, or no pair qualifies, the next scheduled run checks again. The existing snapshot carries its original patch and timestamp.

The catalog, numeric mapping and snapshot travel together. The updater preserves catalog order and former names for search and stable links. An ID removal, reassignment, conflicting name or unsupported portrait path stops publication for review. The atlas cache depends on the patch, catalog, geometry and generator. Heroes without observations receive positions and no invented edges. Missing or corrupt artwork gets temporary initials. A partial atlas is retried at the next build. More than 5% missing portraits (rounded up) blocks publication.

A provider cooldown beyond the retry budget defers the refresh. Explorer queries cover disjoint daily ranges with ten seconds between days. Timeouts split ranges and rate limits or database saturation trigger at least a minute of cooldown. Every run queries the latest 48 hours including any partial day. Complete earlier daily intervals can be reused for up to seven days before rechecking corrections. The Actions cache stores only validated aggregate counts, keyed by patch and complete SQL including exact bounds. An unreadable or expired entry triggers a fresh query. Local generation bypasses this cache unless DOTAGRAPH_INTERVAL_CACHE is set. STRATZ checks version compatibility before candidate discovery. Its last completed aggregate remains resumable. Evidence over 36 hours behind the headline window stays hidden.

Before making provider calls, the updater audits the lockfile. A blocking finding triggers a lockfile-only repair with install scripts disabled. A clean second audit, unchanged root declarations, npm registry integrity checks and a dry-run install allow the repaired lockfile to join the generated data PR. The updater merges only after full CI passes for that exact revision. Incompatible upgrades require manual review. Invalid audit responses stop the run without modifying dependencies.

Dependabot opens monthly maintenance PRs for compatible npm and uv versions and for GitHub Actions. Evaluate major library migrations separately. Review the pinned action revisions and security reports before merging. Dependency PRs never qualify for the data updater's automatic merge.

## Deployment sequence

1. A commit reaches `main`.
2. The normal `CI` workflow runs type checking, unit tests, build checks, Impeccable, Playwright E2E tests, and a Pages-specific artifact verification.
3. `Deploy GitHub Pages` starts only after that main CI run succeeds.
4. The workflow checks out the exact tested SHA.
5. Vite builds with `base=/DotaGraph/`.
6. The compiled artifact is tagged with the exact Git commit SHA.
7. Chromium checks the compiled site under the production base path before upload. A mismatch stops the deployment and leaves the previous site in place.
8. A fresh Chromium browser opens the public canonical URL.
9. Chromium checks the exact build SHA, patch, generation timestamp and rendered hero count. A failed live check reports a deployment failure. It does not roll back an already published Pages artifact.

CI and both browser checks run Playwright on GitHub's Ubuntu 26.04 image. The jobs use the image's system libraries and download the Chromium build selected by the locked Playwright version.

## Why the build marker matters

A successful HTTP request is insufficient for a single-page application.

A CDN can temporarily serve an older HTML document, and a JavaScript file can return HTTP 200 while still failing at runtime.

DotaGraph writes the deployment SHA to:

`document.documentElement.dataset.dotagraphBuild`

The post-deployment browser test compares that value with the exact SHA that passed CI. It also fails on:

- a blank `#root`;
- a missing visible DotaGraph heading;
- uncaught JavaScript errors;
- browser console errors;
- failed same-origin requests;
- stale deployment content.

The browser check retries for up to one minute because GitHub Pages/CDN propagation is not always instantaneous.

## Blank page diagnosis

The source repository `index.html` contains the Vite development entry:

```html
<script type="module" src="/src/main.tsx"></script>
```

A correct production deployment never serves that source entry. Vite replaces it with hashed files under:

`/DotaGraph/assets/`

If a browser still shows an older blank page immediately after a successful deployment, use a hard refresh. GitHub Pages and the browser may still have the previously published HTML cached for a short period.

On Windows browsers:

- **Firefox:** `Ctrl+Shift+R`
- **Chrome/Edge:** `Ctrl+Shift+R`

You can also test a cache-busting URL such as:

`https://chychyndr.github.io/DotaGraph/?refresh=1`

If the cache-busting URL works while the bare URL does not, the deployed application itself is healthy and the remaining issue is cached HTML.

## Local Immortal collection

With STRATZ_API_TOKEN already configured in the PowerShell environment, run
the following from the repository root. No paid OpenDota key is required.

```powershell
uv run --locked --project pipeline python scripts/collect_immortal.py --intervals 1
uv run --locked --project pipeline python scripts/collect_immortal.py --intervals 1 --input artifacts/immortal/current-matchups.json
```

The second command resumes the first. Start again from main when the patch
changes. Avoid running simultaneous collectors on the same token. The local
request ledger under artifacts/stratz is separate from the hosted cache.
