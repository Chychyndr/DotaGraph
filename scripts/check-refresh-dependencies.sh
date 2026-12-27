#!/usr/bin/env bash
# Run before provider calls. No package scripts or forced upgrades in this job.
set -euo pipefail
report="$(mktemp)"
trap 'rm -f "$report"' EXIT
npm audit --package-lock-only --audit-level=high --json > "$report" || true
node -e 'const report = JSON.parse(require("node:fs").readFileSync(process.argv[1])); if (!report.metadata?.vulnerabilities || report.error) process.exit(2)' "$report"
if node scripts/report-npm-audit.mjs "$report" --fail-on=high >> "$GITHUB_STEP_SUMMARY"; then
  exit 0
else
  status=$?
  # An invalid registry response is not a request to change dependencies.
  if [ "$status" != 1 ]; then exit "$status"; fi
fi

if ! npm audit fix --package-lock-only --ignore-scripts --audit-level=high; then
  echo "::error::A compatible lockfile repair was insufficient. Review the audit before updating package.json."
  exit 1
fi
git diff --exit-code -- package.json
npm audit --package-lock-only --audit-level=high
if git diff --quiet -- package-lock.json; then exit 0; fi

# Require the original manifest and npm registry integrity for all changed entries.
node --input-type=module <<'JS'
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
const before = JSON.parse(execFileSync("git", ["show", "HEAD:package-lock.json"]));
const after = JSON.parse(readFileSync("package-lock.json"));
assert.equal(after.lockfileVersion, before.lockfileVersion);
assert.deepEqual(after.packages[""], before.packages[""]);
for (const [path, entry] of Object.entries(after.packages)) {
  if (!path || JSON.stringify(before.packages[path]) === JSON.stringify(entry)) continue;
  const url = new URL(entry.resolved);
  assert.equal(url.origin, "https://registry.npmjs.org");
  assert.ok(!url.username && !url.password && !entry.link);
  assert.match(entry.integrity, /^sha512-[A-Za-z0-9+/]+={0,2}$/);
}
JS
npm ci --dry-run --ignore-scripts --no-audit
echo "Compatible lockfile repair requires full branch CI before merge." >> "$GITHUB_STEP_SUMMARY"
