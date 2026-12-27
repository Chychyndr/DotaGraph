# Changelog

## [Unreleased]

- Attempt compatible security fixes within declared npm ranges before collection. Require full CI before merging any lockfile repair.

- Check for data updates every six hours, reuse settled OpenDota intervals and verify more recent STRATZ candidates.
- Compare both OpenDota rosters, retry missing portraits and validate generated branches before opening data PRs.

- Restore audited builds and publish the verified December 27 matchup snapshot.

- Start hero search by typing outside the search field.

- Continue Immortal discovery past unresolved whole-second cohorts, retry them separately, report progress, and retain only correctly scoped evidence.

- Detect numbered and lettered releases, synchronize the hero catalog and preserve existing hero links across display name changes.
- Retry temporary OpenDota failures and keep verified Immortal intervals separate from Ancient+ results.
- Validate the roster, patch and main revision before merging data. Verify the graph and its snapshot in Chromium before and after deployment.
- Update the frontend build and testing tools. Check that the Python build backend remains exactly pinned when its version changes.
