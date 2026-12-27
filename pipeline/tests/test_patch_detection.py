from datetime import datetime, timezone
import unittest
from unittest.mock import patch

from patch_fixture import FIXTURE_SCOPE
from dotagraph_pipeline.config import resolve_patch_scope, resolve_release_scope, scope_from_snapshot
from dotagraph_pipeline.generate_current_bundle import _fetch_pair_rows, read_stratz_history
from dotagraph_pipeline.logging_utils import configure_logging


class PatchDetectionTests(unittest.TestCase):
    now = datetime(2026, 12, 8, tzinfo=timezone.utc)
    old = {"name": "7.42", "date": "2026-11-18T21:28:07.019Z", "id": 61}
    new = {"name": "7.43", "date": "2026-12-07T12:00:00.001Z", "id": 62}

    def resolve(self, rows, previous=FIXTURE_SCOPE):
        return resolve_patch_scope(rows, previous=previous, now=self.now)

    def test_same_patch_preserves_boundary(self):
        self.assertEqual(self.resolve([self.old]), FIXTURE_SCOPE)

    def test_new_patch_uses_ceiling_and_preserves_statistical_rules(self):
        scope = self.resolve([self.new, self.old])
        self.assertEqual(scope.patch, "7.43")
        self.assertEqual(scope.start_iso, "2026-12-07T12:00:01Z")
        self.assertEqual(scope.minimum_sample, 500)
        self.assertEqual(scope.avg_rank_tier_min, 60)
        self.assertEqual(scope, scope_from_snapshot({
            "patch": scope.patch, "scope": {"observationWindowStart": scope.start_iso}
        }))
        with patch("dotagraph_pipeline.generate_current_bundle._fetch_range", return_value=[]) as fetch:
            _fetch_pair_rows(scope.start_epoch + 60, logger=configure_logging(), scope=scope)
            self.assertEqual(fetch.call_args.args, (scope.start_epoch, scope.start_epoch + 60))
        self.assertIsNone(read_stratz_history(
            {"stratzImmortalHistory": {"patch": FIXTURE_SCOPE.patch,
                "start": FIXTURE_SCOPE.start_epoch, "endExclusive": scope.start_epoch}},
            scope.start_epoch + 60, scope=scope,
        ))

    def test_changed_rollout_cannot_reuse_same_patch_history(self):
        official = {"success": True, "patches": [{"patch_number": self.old["name"], "patch_timestamp": 1794988800}]}
        with self.assertRaisesRegex(ValueError, "boundary"):
            resolve_release_scope([dict(self.old, date="2026-11-18T21:40:00Z")],
                                  official, previous=FIXTURE_SCOPE, now=self.now)

    def test_patch_change_during_generation_preserves_previous_file(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from dotagraph_pipeline.generate_current_bundle import main
        mod = "dotagraph_pipeline.generate_current_bundle"
        with TemporaryDirectory() as directory:
            output = Path(directory) / "snapshot.json"
            output.write_text("unchanged")
            with (patch("sys.argv", ["generate", "--output", str(output)]),
                  patch(f"{mod}._request_json"),
                  patch(f"{mod}.resolve_release_scope", side_effect=[FIXTURE_SCOPE, self.resolve([self.new])]),
                  patch(f"{mod}.generate", return_value={}),
                  patch(f"{mod}.configure_logging"),
                  self.assertRaisesRegex(RuntimeError, "Patch changed")):
                main()
            self.assertEqual(output.read_text(), "unchanged")

    def test_insufficient_matches_after_patch_preserve_last_good_file(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from dotagraph_pipeline.generate_current_bundle import main
        mod = "dotagraph_pipeline.generate_current_bundle"
        with TemporaryDirectory() as directory:
            output = Path(directory) / "snapshot.json"
            output.write_text("unchanged")
            with (patch("sys.argv", ["generate", "--output", str(output)]),
                  patch(f"{mod}._request_json"),
                  patch(f"{mod}.resolve_release_scope", return_value=self.resolve([self.new])),
                  patch(f"{mod}.generate", return_value={"relationships": []}),
                  patch(f"{mod}.configure_logging"),
                  self.assertRaisesRegex(RuntimeError, "No reliable matchups")):
                main()
            self.assertEqual(output.read_text(), "unchanged")

    def test_rejects_bad_metadata(self):
        for rows in ([], {}, [self.old, self.old],
                     [dict(self.old, date="2026-11-18T21:28:07")],
                     [dict(self.old, date="2026-11-19T00:00:00Z")],
                     [self.old, dict(self.new, date="2027-01-01T00:00:00Z")],
                     [self.old, dict(self.new, name="7.41")],
                     [self.old, dict(self.new, id=True)]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                self.resolve(rows)

    def test_rejects_registry_rollback(self):
        scope = self.resolve([self.old, self.new])
        with self.assertRaises(ValueError):
            self.resolve([self.old], previous=scope)


    def test_letter_patch_uses_conservative_release_day_boundary(self):
        official = {"success": True, "patches": [
            {"patch_number": "7.42", "patch_timestamp": 1794988800},
            {"patch_number": "7.42a", "patch_timestamp": 1795507200},
        ]}
        scope = resolve_release_scope([self.old], official, previous=FIXTURE_SCOPE, now=self.now)
        self.assertEqual(scope.patch, "7.42a")
        self.assertEqual(scope.start_epoch, 1795593600)
        self.assertEqual(scope, resolve_release_scope(
            [self.old], official, previous=scope, now=self.now))
        self.assertEqual(scope, scope_from_snapshot({
            "patch": scope.patch, "scope": {"observationWindowStart": scope.start_iso}
        }))
        with self.assertRaises(ValueError):
            resolve_release_scope(
                [self.old], {"success": True, "patches": official["patches"][:1]},
                previous=scope, now=self.now,
            )
        with self.assertRaises(ValueError):
            resolve_release_scope(
                [self.old], official, previous=FIXTURE_SCOPE,
                now=datetime.fromtimestamp(1795507201, timezone.utc),
            )

    def test_new_numbered_release_uses_precise_opendota_boundary(self):
        announced = int(datetime(2026, 12, 7, tzinfo=timezone.utc).timestamp())
        scope = resolve_release_scope([self.old, self.new], {"success": True, "patches": [
            {"patch_number": "7.42", "patch_timestamp": 1794988800},
            {"patch_number": "7.43", "patch_timestamp": announced},
        ]}, previous=FIXTURE_SCOPE, now=self.now)
        self.assertEqual(scope.start_iso, "2026-12-07T12:00:01Z")
        with self.assertRaises(ValueError):
            resolve_release_scope([self.old, self.new], {"success": False},
                                  previous=FIXTURE_SCOPE, now=self.now)


if __name__ == "__main__":
    unittest.main()
