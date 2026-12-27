#!/usr/bin/env bash
# Run before provider calls. No package scripts or forced upgrades in this job.
set -euo pipefail
report="$(mktemp)"
trap 'rm -f "$report"' EXIT
npm audit --package-lock-only --audit-level=high --json > "$report" || true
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

existing="$(gh pr list --base main --state open --json headRefName,url \
  --jq '[.[] | select(.headRefName | startswith("automation/audit-repair-"))][0].url // empty')"
if [ -z "$existing" ]; then
  branch="automation/audit-repair-${GITHUB_RUN_ID}-${GITHUB_RUN_ATTEMPT}"
  git checkout -b "$branch"
  git add package-lock.json
  git -c user.name='github-actions[bot]' -c user.email='41898282+github-actions[bot]@users.noreply.github.com' \
    commit -m 'fix: repair blocking npm advisories within the declared ranges'
  git push origin "HEAD:$branch"
  existing="$(gh pr create --base main --head "$branch" \
    --title 'fix: repair blocking npm advisories' \
    --body 'A blocking dependency audit paused data publication. This compatible lockfile repair passed a second audit and requires full CI and review.')"
  gh workflow run ci.yml --ref "$branch"
fi
echo "::error::Review the compatible lockfile repair before refreshing data: $existing"
exit 1
