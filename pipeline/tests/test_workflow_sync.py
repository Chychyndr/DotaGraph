from pathlib import Path
import unittest


REPO_ROOT = Path(__file__).resolve().parents[2]
UPDATE_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "update-current-data.yml"
PAGES_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "pages.yml"

DATA_SENSITIVE_PATHS = (
    "pipeline/**",
    "src/data/productionSnapshot.ts",
    "src/data/dataset.ts",
    "src/data/heroCatalog.json",
    "src/domain/types.ts",
    ".github/workflows/update-current-data.yml",
)


class WorkflowSynchronizationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.update = UPDATE_WORKFLOW.read_text(encoding="utf-8")
        cls.pages = PAGES_WORKFLOW.read_text(encoding="utf-8")

    def test_data_sensitive_paths_trigger_refresh_and_defer_automatic_pages(self) -> None:
        for path in DATA_SENSITIVE_PATHS:
            with self.subTest(path=path):
                self.assertIn(f"- {path}", self.update)

        page_guard_patterns = (
            "pipeline/*",
            "src/data/productionSnapshot.ts",
            "src/data/dataset.ts",
            "src/data/heroCatalog.json",
            "src/domain/types.ts",
            ".github/workflows/update-current-data.yml",
        )
        for pattern in page_guard_patterns:
            with self.subTest(pattern=pattern):
                self.assertIn(pattern, self.pages)

        self.assertIn("Pages deployment deferred", self.pages)
        self.assertIn("deploy=false", self.pages)

    def test_pages_concurrency_is_scoped_to_target_sha(self) -> None:
        self.assertIn(
            "group: pages-${{ github.event.inputs.target_sha || github.event.workflow_run.head_sha || github.sha }}",
            self.pages,
        )
        self.assertNotIn("group: pages\n", self.pages)

    def test_pages_manual_dispatch_accepts_and_verifies_exact_sha(self) -> None:
        self.assertIn("target_sha:", self.pages)
        self.assertIn("TARGET_SHA:", self.pages)
        self.assertIn("VITE_BUILD_SHA: ${{ env.TARGET_SHA }}", self.pages)
        self.assertIn("EXPECTED_BUILD_SHA: ${{ env.TARGET_SHA }}", self.pages)
        self.assertIn("ref: ${{ env.TARGET_SHA }}", self.pages)

    def test_refresh_validates_new_snapshot_before_publishing(self) -> None:
        before, generation = self.update.split("name: Generate current matchup bundle", 1)
        validation, _ = generation.split("name: Publish generated data branch", 1)

        self.assertIn('DOTAGRAPH_SKIP_SNAPSHOT_TEST: "1"', before)
        self.assertIn("Validate generated bundle with all pipeline tests", validation)
        self.assertIn("python -m unittest discover -s pipeline/tests -v", validation)
        self.assertNotIn("DOTAGRAPH_SKIP_SNAPSHOT_TEST", validation)

    def test_lockfile_repair_is_bounded_and_uses_the_same_ci_gate(self):
        repair = (REPO_ROOT / "scripts/check-refresh-dependencies.sh").read_text()
        self.assertIn("npm audit fix --package-lock-only --ignore-scripts", repair)
        self.assertNotIn("--force", repair)
        self.assertIn("git diff --exit-code -- package.json", repair)
        self.assertIn("npm ci --dry-run --ignore-scripts", repair)
        self.assertIn("https://registry.npmjs.org", repair)
        self.assertLess(self.update.index("check-refresh-dependencies.sh"), self.update.index("Generate current matchup"))
        self.assertLess(self.update.index("git add package-lock.json"), self.update.index("gh run watch"))
        self.assertNotIn("git add package.json", self.update)

    def test_only_validated_refreshes_can_open_a_pr(self):
        self.assertLess(self.update.index('gh run watch "$RUN_ID"'), self.update.index("gh pr create"))
        self.assertLess(self.update.index("--check-scope"), self.update.index("gh pr create"))
        self.assertIn("steps.merge.outputs.pr_url", self.update)
        self.assertIn('gh pr close "$PR_URL"', self.update)
        self.assertIn("DOTAGRAPH_INTERVAL_CACHE: artifacts/opendota", self.update)

    def test_refresh_ci_and_merge_are_pinned_to_the_published_sha(self) -> None:
        self.assertIn('echo "sha=$(git rev-parse HEAD)"', self.update)
        self.assertIn("REFRESH_SHA: ${{ steps.publish.outputs.sha }}", self.update)
        self.assertIn(r'select(.headSha == \"$REFRESH_SHA\")', self.update)
        self.assertIn('--match-head-commit "$REFRESH_SHA"', self.update)

    def test_refresh_waits_for_main_ci_and_pages_live_verification(self) -> None:
        self.assertIn("Validate merged main revision with CI", self.update)
        self.assertIn("select(.headSha ==", self.update)
        self.assertIn("Deploy validated main revision to Pages", self.update)
        self.assertIn('-f target_sha="$TARGET_SHA"', self.update)
        self.assertIn('EXPECTED_TITLE="Deploy GitHub Pages $TARGET_SHA"', self.update)
        self.assertIn('gh run watch "$RUN_ID"', self.update)
        self.assertIn("Pages + live Chromium verification: passed", self.update)

    def test_recheck_before_merge_and_prevent_duplicate_deployments(self) -> None:
        before_merge = self.update.split('gh pr merge "$PR_URL"', 1)[0]
        self.assertIn("main moved during data CI", before_merge)
        self.assertIn("--check-scope", before_merge)
        self.assertIn("sync_hero_roster --check", before_merge)
        self.assertIn("github.event.workflow_run.event == 'push'", self.pages)
        self.assertIn('test "$result" = success', self.pages)
        self.assertEqual(self.pages.count("commits/main"), 2)
        self.assertIn("group: dotagraph-production-publication", self.pages)
        self.assertLess(self.pages.index("Refuse superseded builds"), self.pages.index("uses: actions/deploy-pages"))

    def test_pages_browser_checks_gate_upload_and_verify_publication(self) -> None:
        build, deploy = self.pages.split("  deploy:\n", 1)
        self.assertIn("http://127.0.0.1:4173/DotaGraph/", build)
        self.assertLess(build.index("node scripts/verify-live-browser.mjs"), build.index("uses: actions/upload-pages-artifact"))
        self.assertIn("needs: build", deploy)
        self.assertIn("needs.deploy.outputs.page_url", deploy)
        self.assertIn("node scripts/verify-live-browser.mjs", deploy)

    def test_refresh_refuses_to_deploy_when_main_moves(self) -> None:
        self.assertIn("Ensure deployment target is current main", self.update)
        self.assertIn("refusing to deploy a stale revision", self.update)


if __name__ == "__main__":
    unittest.main()
