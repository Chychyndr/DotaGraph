from __future__ import annotations

from datetime import datetime, timezone
from io import BytesIO
import json
import logging
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError

from dotagraph_pipeline.generate_current_bundle import (
    _ensure_layout_neighbors,
    _fetch_range,
    _normalize_immortal_pairs,
    _normalize_pairs,
    _normalize_rank_pairs,
    _pair_query,
    _request_json,
    _retry_after_seconds,
    _select_layout_relationships,
    add_stratz_evidence,
    collect_stratz_history,
    project_stratz_history,
    read_stratz_history,
    generate,
    previous_stratz_evidence,
)
from patch_fixture import FIXTURE_SCOPE
from dotagraph_pipeline.config import scope_from_snapshot
from dotagraph_pipeline.layout import layout_metrics
from dotagraph_pipeline.logging_utils import configure_logging
from dotagraph_pipeline.ranking import RankedRelationship


class CurrentBundleTests(unittest.TestCase):
    def test_current_patch_query_uses_consistent_post_release_boundary(self) -> None:
        self.assertEqual(
            int(datetime.fromisoformat(FIXTURE_SCOPE.start_iso).timestamp()),
            FIXTURE_SCOPE.start_epoch,
        )
        self.assertEqual(FIXTURE_SCOPE.start_epoch, 1795037288)
        query = _pair_query(FIXTURE_SCOPE.start_epoch, FIXTURE_SCOPE.start_epoch + 86400, FIXTURE_SCOPE)
        self.assertIn("start_time >= 1795037288", query)
        self.assertIn("start_time < 1795123688", query)

    def test_bad_interval_never_silently_disappears(self):
        for payload in [{"rows": []}, {"rows": [None]}, {"rowCount": 2, "rows": [{}]}]:
            with patch("dotagraph_pipeline.generate_current_bundle._request_json", return_value=payload):
                with self.assertRaisesRegex(RuntimeError, "Incomplete"):
                    _fetch_range(0, 3600, scope=FIXTURE_SCOPE, logger=configure_logging())

    def test_http_date_retry_after_and_long_service_unavailability(self):
        with patch("time.time", return_value=0):
            self.assertEqual(_retry_after_seconds("{}", {"Retry-After": "Thu, 01 Jan 1970 00:01:30 GMT"}), 90)
        error = HTTPError("https://example.test", 503, "failed", {"Retry-After": "500"}, BytesIO(b"private"))
        with patch("dotagraph_pipeline.generate_current_bundle.urlopen", side_effect=error) as request:
            with self.assertRaisesRegex(RuntimeError, "later retry") as exc:
                _request_json("https://example.test", logger=configure_logging())
            self.assertNotIn("private", str(exc.exception))
            request.assert_called_once()

    def test_retry_after_seconds_reads_provider_hint(self) -> None:
        self.assertEqual(
            _retry_after_seconds(
                '{"retry_after": 60}',
                {"Retry-After": "120"},
            ),
            120.0,
        )

    def test_transient_invalid_json_retries_without_logging_response(self):
        response = MagicMock()
        response.__enter__.return_value = response
        response.status = 200
        response.read.side_effect = [b"<html>transient gateway page", b'{"ok": true}']
        with (patch("dotagraph_pipeline.generate_current_bundle.urlopen", return_value=response),
              patch("dotagraph_pipeline.generate_current_bundle.time.sleep") as sleep):
            self.assertEqual(_request_json("https://example.test", logger=logging.getLogger("test"),
                                           attempts=2), {"ok": True})
        sleep.assert_called_once()

    def test_request_json_waits_for_provider_retry_hint(self) -> None:
        url = "https://api.opendota.com/api/explorer"
        error = HTTPError(
            url,
            522,
            "Connection timed out",
            {},
            BytesIO(b'{"retry_after": 120}'),
        )
        response = MagicMock()
        response.__enter__.return_value = response
        response.__exit__.return_value = False
        response.status = 200
        response.read.return_value = b'{"ok": true}'

        with (
            patch(
                "dotagraph_pipeline.generate_current_bundle.urlopen",
                side_effect=[error, response],
            ),
            patch(
                "dotagraph_pipeline.generate_current_bundle.time.sleep"
            ) as sleep,
        ):
            payload = _request_json(
                url,
                logger=logging.getLogger("test.opendota.retry"),
                attempts=2,
            )

        self.assertEqual(payload, {"ok": True})
        sleep.assert_called_once_with(120.0)

    def test_rate_limit_without_retry_hint_waits_a_minute(self) -> None:
        url = "https://api.opendota.com/api/explorer"
        error = HTTPError(url, 429, "Too Many Requests", {}, BytesIO(b'{}'))
        response = MagicMock()
        response.__enter__.return_value = response
        response.status = 200
        response.read.return_value = b'{"ok": true}'
        with (
            patch("dotagraph_pipeline.generate_current_bundle.urlopen", side_effect=[error, response]),
            patch("dotagraph_pipeline.generate_current_bundle.time.sleep") as sleep,
        ):
            self.assertEqual(_request_json(url, logger=logging.getLogger("test"), attempts=2), {"ok": True})
        sleep.assert_called_once_with(60.0)

    def test_explorer_database_busy_retries_with_cooldown(self) -> None:
        url = "https://api.opendota.com/api/explorer"
        error = HTTPError(url, 400, "Bad Request", {},
                          BytesIO(b'{"err":"error: sorry, too many clients already","rows":[]}'))
        response = MagicMock()
        response.__enter__.return_value = response
        response.status = 200
        response.read.return_value = b'{"rows":[]}'
        with (
            patch("dotagraph_pipeline.generate_current_bundle.urlopen", side_effect=[error, response]),
            patch("dotagraph_pipeline.generate_current_bundle.time.sleep") as sleep,
        ):
            self.assertEqual(_request_json(url, logger=logging.getLogger("test"), attempts=2), {"rows": []})
        sleep.assert_called_once_with(60.0)

    def test_explorer_bad_query_is_not_retried(self) -> None:
        url = "https://api.opendota.com/api/explorer"
        error = HTTPError(url, 400, "Bad Request", {}, BytesIO(b'{"err":"invalid SQL"}'))
        with (
            patch("dotagraph_pipeline.generate_current_bundle.urlopen", side_effect=error) as request,
            patch("dotagraph_pipeline.generate_current_bundle.time.sleep") as sleep,
            self.assertRaisesRegex(RuntimeError, "invalid SQL"),
        ):
            _request_json(url, logger=logging.getLogger("test"), attempts=2)
        request.assert_called_once()
        sleep.assert_not_called()

    def test_timeout_splits_two_hour_window(self) -> None:
        with patch("dotagraph_pipeline.generate_current_bundle._request_json",
                   side_effect=[RuntimeError("Query read timeout"), {"rows": [{"part": 1}]}, {"rows": [{"part": 2}]}]) as request:
            self.assertEqual(_fetch_range(0, 7200, scope=FIXTURE_SCOPE, logger=configure_logging()),
                             [{"part": 1}, {"part": 2}])
        self.assertEqual(request.call_count, 3)

    def test_unknown_hero_fails_before_aggregation(self) -> None:
        repo_root = Path(__file__).resolve().parents[2]
        rows = [dict(self.production_pair_rows()[0], dire_hero_id=999999)]
        with patch("dotagraph_pipeline.generate_current_bundle._fetch_pair_rows", return_value=rows):
            with self.assertRaisesRegex(RuntimeError, "unregistered hero IDs.*999999"):
                generate(repo_root, scope=FIXTURE_SCOPE, now=datetime(2026, 11, 20, tzinfo=timezone.utc), logger=configure_logging())

    def test_normalize_pairs_merges_radiant_and_dire(self) -> None:
        rows = [
            {
                "radiant_hero_id": 1,
                "dire_hero_id": 2,
                "matches": 600,
                "radiant_wins": 360,
            },
            {
                "radiant_hero_id": 2,
                "dire_hero_id": 1,
                "matches": 400,
                "radiant_wins": 180,
            },
        ]
        pairs = _normalize_pairs(rows, {1: "axe", 2: "viper"})
        self.assertEqual(len(pairs), 1)
        self.assertEqual(pairs[0].matches, 1000)
        self.assertEqual(pairs[0].first_wins, 580)

    def test_pair_query_collects_immortal_subset_without_second_request(self) -> None:
        query = _pair_query(1, 2, FIXTURE_SCOPE)

        self.assertIn("avg_rank_tier >= 60", query)
        self.assertIn("avg_rank_tier >= 80", query)
        self.assertIn("immortal_matches", query)
        self.assertIn("immortal_radiant_wins", query)

    def test_normalize_immortal_pairs_merges_radiant_and_dire(self) -> None:
        rows = [
            {
                "radiant_hero_id": 1,
                "dire_hero_id": 2,
                "matches": 600,
                "radiant_wins": 360,
                "immortal_matches": 120,
                "immortal_radiant_wins": 78,
            },
            {
                "radiant_hero_id": 2,
                "dire_hero_id": 1,
                "matches": 400,
                "radiant_wins": 180,
                "immortal_matches": 80,
                "immortal_radiant_wins": 28,
            },
        ]

        pairs = _normalize_immortal_pairs(rows, {1: "axe", 2: "viper"})

        self.assertEqual(len(pairs), 1)
        self.assertEqual(pairs[0].matches, 200)
        self.assertEqual(pairs[0].first_wins, 130)

    def test_layout_selection_covers_every_hero_with_affinity_evidence(self) -> None:
        def relationship(source: str, target: str, delta: float) -> RankedRelationship:
            return RankedRelationship(
                source=source,
                target=target,
                source_win_rate=0.55,
                sample_size=1000,
                source_baseline=0.5,
                target_baseline=0.5,
                expected_win_rate=0.5,
                baseline_adjusted_delta=delta,
                standard_error=0.01,
                ranking_score=delta,
            )

        ranked = [
            relationship("chen", "axe", 0.08),
            relationship("chen", "viper", 0.06),
            relationship("naga_siren", "viper", 0.07),
            relationship("naga_siren", "huskar", 0.05),
            relationship("axe", "huskar", 0.04),
        ]

        selected = _select_layout_relationships(ranked, neighbors_per_hero=1)
        covered = {
            hero
            for item in selected
            for hero in (item.source, item.target)
        }

        self.assertEqual(
            covered,
            {"chen", "axe", "viper", "naga_siren", "huskar"},
        )
        self.assertLessEqual(len(selected), len(covered))

    def test_layout_fallback_anchors_rare_hero(self) -> None:
        def relationship(source: str, target: str, delta: float) -> RankedRelationship:
            return RankedRelationship(
                source=source,
                target=target,
                source_win_rate=0.55,
                sample_size=180,
                source_baseline=0.5,
                target_baseline=0.5,
                expected_win_rate=0.5,
                baseline_adjusted_delta=delta,
                standard_error=0.02,
                ranking_score=delta,
            )

        primary = [
            relationship("axe", "viper", 0.08),
            relationship("viper", "huskar", 0.07),
        ]
        fallback = [
            relationship("chen", "axe", 0.06),
            relationship("chen", "viper", 0.05),
            relationship("chen", "huskar", 0.04),
        ]

        selected = _ensure_layout_neighbors(
            primary,
            fallback,
            {"chen", "axe", "viper", "huskar"},
            minimum_neighbors=2,
        )

        chen_neighbors = [
            item
            for item in selected
            if item.source == "chen" or item.target == "chen"
        ]
        self.assertGreaterEqual(len(chen_neighbors), 2)

    @unittest.skipIf(
        os.environ.get("DOTAGRAPH_SKIP_SNAPSHOT_TEST") == "1",
        "The refresh workflow validates the new snapshot after generation",
    )
    def test_committed_snapshot_layout_quality(self) -> None:
        repo_root = Path(__file__).resolve().parents[2]
        payload = __import__("json").loads(
            (repo_root / "public" / "data" / "current-matchups.json").read_text(
                encoding="utf-8"
            )
        )
        snapshot_scope = scope_from_snapshot(payload)
        self.assertGreaterEqual(snapshot_scope.start_epoch, FIXTURE_SCOPE.start_epoch)
        if snapshot_scope.patch == FIXTURE_SCOPE.patch:
            self.assertEqual(snapshot_scope.start_epoch, FIXTURE_SCOPE.start_epoch)
        for observation in payload.get("evidenceObservations", []):
            self.assertEqual(observation["scope"]["patch"], snapshot_scope.patch)
        if "stratzImmortalHistory" in payload:
            self.assertEqual(payload["stratzImmortalHistory"]["patch"], snapshot_scope.patch)
        for relationship in payload["relationships"]:
            samples = [sample for sample in relationship["rankWinRates"].values() if sample]
            count = sum(sample["sampleSize"] for sample in samples)
            wins = sum(sample["sampleSize"] * sample["sourceWinRate"] for sample in samples)
            self.assertEqual(count, relationship["sampleSize"])
            self.assertAlmostEqual(wins / count, relationship["sourceWinRate"])
        metrics = payload["layoutMetrics"]
        positions = {
            slug: (point["x"], point["y"])
            for slug, point in payload["positions"].items()
        }
        measured = layout_metrics(positions, [])
        for key in (
            "minimumNodeDistance",
            "medianNearestNodeDistance",
            "maxNearestNodeDistance",
        ):
            self.assertEqual(metrics[key], measured[key])

        catalog = json.loads((repo_root / "src/data/heroCatalog.json").read_text(encoding="utf-8"))
        self.assertEqual(set(positions), {hero["slug"] for hero in catalog})
        missing = metrics.get("heroesWithoutLayoutEvidence", [])
        self.assertTrue(set(missing) <= set(positions))
        self.assertTrue(set(missing).isdisjoint(
            row[key] for row in payload["relationships"] for key in ("sourceSlug", "targetSlug")
        ))
        self.assertEqual(metrics["coveredNodeCount"], len(catalog) - len(set(missing)))
        self.assertEqual(metrics["isolatedNodeCount"], len(set(missing)))
        self.assertTrue(payload["relationships"])
        self.assertEqual(set(payload["heroStats"]), set(positions))
        self.assertGreaterEqual(metrics["minimumNodeDistance"], 67.0)
        self.assertGreaterEqual(metrics["medianNearestNodeDistance"], 67.0)
        self.assertLessEqual(metrics["maxNearestNodeDistance"], 96.0)

    @staticmethod
    def production_pair_rows() -> list[dict[str, int]]:
        return [
            {
                "radiant_hero_id": 2,
                "dire_hero_id": 47,
                "matches": 1000,
                "radiant_wins": 620,
                "ancient_matches": 600,
                "ancient_radiant_wins": 360,
                "immortal_matches": 240,
                "immortal_radiant_wins": 156,
            },
            {
                "radiant_hero_id": 2,
                "dire_hero_id": 59,
                "matches": 5000,
                "radiant_wins": 2500,
                "ancient_matches": 3000,
                "ancient_radiant_wins": 1500,
                "immortal_matches": 900,
                "immortal_radiant_wins": 450,
            },
            {
                "radiant_hero_id": 47,
                "dire_hero_id": 59,
                "matches": 5000,
                "radiant_wins": 2500,
                "ancient_matches": 3000,
                "ancient_radiant_wins": 1500,
                "immortal_matches": 850,
                "immortal_radiant_wins": 425,
            },
        ]

    def test_new_patch_and_new_hero_without_any_matches(self):
        from dataclasses import replace
        from shutil import copytree
        root = Path(__file__).resolve().parents[2]
        new_scope = replace(FIXTURE_SCOPE, patch="7.43", start_iso="2026-12-25T00:00:00Z",
                            start_epoch=1798156800)
        with TemporaryDirectory() as temp:
            repo = Path(temp)
            catalog = repo / "src/data/heroCatalog.json"
            catalog.parent.mkdir(parents=True)
            heroes = json.loads((root / "src/data/heroCatalog.json").read_text())
            catalog.write_text(json.dumps(heroes + [{"name": "New Hero", "slug": "new_hero"}]))
            copytree(root / "pipeline/data", repo / "pipeline/data")
            path = repo / "pipeline/data/opendota_hero_ids.json"
            mapping = json.loads(path.read_text())
            mapping["heroes"]["999999"] = "new_hero"
            path.write_text(json.dumps(mapping))
            prior = {"patch": "7.42a", "stratzImmortalHistory": {"patch": "7.42a"}}
            with (patch("dotagraph_pipeline.generate_current_bundle.read_previous_bundle", return_value=prior),
                  patch("dotagraph_pipeline.generate_current_bundle._fetch_pair_rows",
                        return_value=self.production_pair_rows())):
                payload = generate(repo, now=datetime(2026, 12, 26, tzinfo=timezone.utc),
                                   scope=new_scope, logger=configure_logging())
        self.assertEqual(payload["patch"], "7.43")
        self.assertEqual(len(payload["positions"]), len(heroes) + 1)
        self.assertIsNone(payload["heroStats"]["new_hero"])
        self.assertNotIn("stratzImmortalHistory", payload)
        self.assertIn("new_hero", payload["layoutMetrics"]["heroesWithoutLayoutEvidence"])
        self.assertGreaterEqual(payload["layoutMetrics"]["minimumNodeDistance"], 67)
        self.assertLessEqual(payload["layoutMetrics"]["maxNearestNodeDistance"], 96)

    def test_generate_emits_production_contract(self) -> None:
        repo_root = Path(__file__).resolve().parents[2]
        now = datetime(2026, 11, 20, 8, 0, tzinfo=timezone.utc)
        rows = self.production_pair_rows()

        with patch(
            "dotagraph_pipeline.generate_current_bundle._fetch_pair_rows",
            return_value=rows,
        ):
            payload = generate(
                repo_root,
                scope=FIXTURE_SCOPE, now=now,
                logger=configure_logging(),
            )

        self.assertEqual(payload["schemaVersion"], 2)
        self.assertEqual(payload["kind"], "current-production-matchups")
        self.assertEqual(payload["patch"], FIXTURE_SCOPE.patch)
        self.assertIsNone(payload["heroStats"]["abaddon"])
        self.assertIn("abaddon", payload["layoutMetrics"]["heroesWithoutLayoutEvidence"])
        self.assertEqual(
            payload["scope"]["observationWindowStart"],
            "2026-11-18T21:28:08Z",
        )
        self.assertEqual(payload["scope"]["minimumSample"], 500)
        comparison = payload["relationships"][0]["rankWinRates"]
        self.assertEqual(comparison["ancient"]["sampleSize"], 600)
        self.assertAlmostEqual(comparison["ancient"]["sourceWinRate"], 0.6)
        self.assertEqual(comparison["divinePlus"]["sampleSize"], 400)
        self.assertAlmostEqual(comparison["divinePlus"]["sourceWinRate"], 0.65)
        self.assertEqual(payload["provenance"]["headlineSource"], "OpenDota")
        catalog = json.loads((repo_root / "src/data/heroCatalog.json").read_text(encoding="utf-8"))
        self.assertEqual(payload["coverage"]["catalogHeroCount"], len(catalog))
        self.assertEqual(set(payload["positions"]), {hero["slug"] for hero in catalog})

        relationships = payload["relationships"]
        relationship = next(
            item
            for item in relationships
            if item["sourceSlug"] == "axe" and item["targetSlug"] == "viper"
        )
        self.assertAlmostEqual(relationship["sourceWinRate"], 0.62)
        self.assertGreater(relationship["rankingScore"], 0)
        self.assertIn("baselineAdjustedDelta", relationship)
        self.assertIn("standardError", relationship)

        evidence = next(
            item
            for item in payload["evidenceObservations"]
            if item["sourceSlug"] == "axe" and item["targetSlug"] == "viper"
        )
        self.assertEqual(evidence["provider"], "OpenDota")
        self.assertEqual(evidence["scope"]["rankScope"], "immortal")
        self.assertEqual(evidence["sampleSize"], 240)
        self.assertAlmostEqual(evidence["sourceWinRate"], 0.65)
        self.assertIn("avg_rank_tier>=80", evidence["provenance"]["queryScope"])
        self.assertEqual(
            payload["coverage"]["immortalEvidenceCount"],
            len(payload["evidenceObservations"]),
        )

    def test_stratz_enrichment_replaces_its_own_evidence_only(self) -> None:
        payload = {
            "relationships": [],
            "evidenceObservations": [{"provider": "OpenDota"}, {"provider": "STRATZ", "old": True}],
            "coverage": {"immortalEvidenceCount": 2},
        }
        payload["relationships"] = [{"sourceSlug": "axe", "targetSlug": "viper"}]
        history = {
            "patch": FIXTURE_SCOPE.patch, "gameVersionId": 190,
            "start": FIXTURE_SCOPE.start_epoch, "endExclusive": FIXTURE_SCOPE.start_epoch + 1,
            "collectedAt": "2026-11-18T21:29:08Z", "matchCount": 1,
            "pairs": [[2, 47, 1, 1]],
        }
        with patch(
            "dotagraph_pipeline.generate_current_bundle.collect_stratz_history",
            return_value=history,
        ):
            count = add_stratz_evidence(
                payload, {2: "axe", 47: "viper"}, end_epoch=FIXTURE_SCOPE.start_epoch + 7201,
                collected_at="2026-11-18T23:28:09Z", token="test-token",
                scope=FIXTURE_SCOPE, logger=configure_logging(),
            )
        self.assertEqual(count, 1)
        self.assertEqual(payload["evidenceObservations"][0], {"provider": "OpenDota"})
        self.assertEqual(payload["evidenceObservations"][1]["sampleSize"], 1)
        self.assertEqual(payload["coverage"]["immortalEvidenceCount"], 2)

    def test_stratz_outage_retains_only_fresh_current_patch_visible_evidence(self) -> None:
        end = int(datetime(2026, 11, 20, tzinfo=timezone.utc).timestamp())
        relationships = [{"sourceSlug": "axe", "targetSlug": "viper"}]
        fresh = {
            **relationships[0], "provider": "STRATZ",
            "scope": {
                "patch": FIXTURE_SCOPE.patch, "rankScope": "immortal",
                "observationWindowEndExclusive": "2026-11-19T12:00:00Z",
            },
        }
        stale = dict(fresh, scope={
            **fresh["scope"], "observationWindowEndExclusive": "2026-11-18T10:00:00Z",
        })
        old_patch = dict(fresh, scope={**fresh["scope"], "patch": "7.41f"})
        with TemporaryDirectory() as directory:
            root = Path(directory)
            snapshot = root / "public/data/current-matchups.json"
            snapshot.parent.mkdir(parents=True)
            snapshot.write_text(json.dumps({
                "patch": FIXTURE_SCOPE.patch,
                "evidenceObservations": [fresh, stale, old_patch, dict(fresh, targetSlug="lion")],
            }), encoding="utf-8")
            self.assertEqual(previous_stratz_evidence(
                root, {"patch": FIXTURE_SCOPE.patch, "relationships": relationships}, end, scope=FIXTURE_SCOPE,
            ), [fresh])

    def test_stratz_evidence_confirms_patch_and_keeps_headline_direction(self) -> None:
        module = "dotagraph_pipeline.generate_current_bundle"
        start = FIXTURE_SCOPE.start_epoch
        end = start + 60
        players = [
            {"heroId": hero, "isRadiant": hero <= 5} for hero in range(1, 11)
        ]
        match = {
            "id": 100, "gameVersionId": 190, "rank": 80, "bracket": 8,
            "gameMode": 22, "lobbyType": 7, "didRadiantWin": True,
            "players": players,
        }
        rows = [
            {"match_id": 100, "start_time": start},
            {"match_id": 101, "start_time": start + 1},
            {"match_id": 102, "start_time": end},
        ]
        relationships = [{"sourceSlug": "dire-hero", "targetSlug": "radiant-hero"}]
        with (
            patch(f"{module}._request_json", return_value={"rows": rows}) as discovery,
            patch(f"{module}.game_version_id", return_value=190),
            patch(f"{module}.time.sleep"),
            patch(f"{module}.fetch_matches", side_effect=[
                [match], [dict(match, id=101, gameVersionId=191)],
            ]) as fetch,
        ):
            history = collect_stratz_history(
                None, end_epoch=end, collected_at="2026-11-18T21:29:08Z",
                token="test-token", scope=FIXTURE_SCOPE, logger=configure_logging(),
            )
            self.assertIsNotNone(history)
            self.assertIn("avg_rank_tier%20%3D%2075", discovery.call_args.args[0].replace("+", "%20"))
            self.assertEqual([call.args[0] for call in fetch.call_args_list], [[100], [101]])
            self.assertEqual(history["matchCount"], 1)

            # A replay of the same endpoint cannot re-fetch or double count.
            self.assertIs(collect_stratz_history(
                history, end_epoch=end, collected_at="2026-11-18T21:29:08Z",
                token="test-token", scope=FIXTURE_SCOPE, logger=configure_logging(),
            ), history)
            self.assertEqual(fetch.call_count, 2)

            # The old rows are outside the new window. The boundary match
            # belongs to this interval and contributes exactly once.
            fetch.side_effect = None
            fetch.return_value = [dict(match, id=102, didRadiantWin=False)]
            combined = collect_stratz_history(
                history, end_epoch=end + 60, collected_at="2026-11-18T21:30:08Z",
                token="test-token", scope=FIXTURE_SCOPE, logger=configure_logging(),
            )
            fetch.assert_called_with([102], "test-token")

        self.assertEqual(combined["matchCount"], 2)
        self.assertEqual(combined["start"], start)
        self.assertEqual(combined["endExclusive"], end + 60)
        payload = {"relationships": relationships, "coverage": {}}
        project_stratz_history(payload, {6: "dire-hero", 1: "radiant-hero"}, combined)
        evidence = payload["evidenceObservations"]
        self.assertEqual(len(evidence), 1)
        self.assertEqual(evidence[0]["provider"], "STRATZ")
        self.assertEqual(evidence[0]["sampleSize"], 2)
        self.assertEqual(evidence[0]["sourceWinRate"], 0.5)
        self.assertEqual(evidence[0]["scope"]["patch"], FIXTURE_SCOPE.patch)
        self.assertIsNone(read_stratz_history({
            "stratzImmortalHistory": dict(combined, patch="7.41f"),
        }, end + 60, scope=FIXTURE_SCOPE))

    def test_generate_warns_when_immortal_evidence_is_empty(self) -> None:
        repo_root = Path(__file__).resolve().parents[2]
        now = datetime(2026, 11, 20, 8, 0, tzinfo=timezone.utc)
        rows = [
            dict(row, immortal_matches=0, immortal_radiant_wins=0)
            for row in self.production_pair_rows()
        ]

        logger = configure_logging()
        with patch(
            "dotagraph_pipeline.generate_current_bundle._fetch_pair_rows",
            return_value=rows,
        ), self.assertLogs(logger, level="WARNING") as logs:
            payload = generate(repo_root, scope=FIXTURE_SCOPE, now=now, logger=logger)

        self.assertTrue(payload["relationships"])
        self.assertEqual(payload["evidenceObservations"], [])
        self.assertEqual(payload["coverage"]["immortalEvidenceCount"], 0)
        self.assertIn('"event": "immortal_evidence_empty"', logs.output[0])
        self.assertIn('"reason": "no_immortal_pairs"', logs.output[0])


if __name__ == "__main__":
    unittest.main()


class RankComparisonTests(unittest.TestCase):
    def test_partition_preserves_source_direction_across_sides_and_chunks(self):
        rows = [
            {"radiant_hero_id": 1, "dire_hero_id": 2, "matches": 600, "radiant_wins": 360,
             "ancient_matches": 400, "ancient_radiant_wins": 260},
            {"radiant_hero_id": 2, "dire_hero_id": 1, "matches": 400, "radiant_wins": 180,
             "ancient_matches": 100, "ancient_radiant_wins": 30},
        ]
        groups = _normalize_rank_pairs(rows, {1: "axe", 2: "viper"})
        ancient, divine = groups["ancient"][("axe", "viper")], groups["divinePlus"][("axe", "viper")]
        self.assertEqual((ancient.matches, ancient.first_wins), (500, 330))
        self.assertEqual((divine.matches, divine.first_wins), (500, 250))
        self.assertEqual(ancient.first_wins + divine.first_wins, 580)

    def test_no_matches_is_an_absent_population_and_invalid_counts_fail(self):
        row = {"radiant_hero_id": 1, "dire_hero_id": 2, "matches": 600, "radiant_wins": 360,
               "ancient_matches": 0, "ancient_radiant_wins": 0}
        self.assertEqual(_normalize_rank_pairs([row], {1: "axe", 2: "viper"})["ancient"], {})
        for overrides in ({"ancient_matches": 700}, {"ancient_radiant_wins": 1},
                          {"ancient_matches": 500, "ancient_radiant_wins": 100}):
            with self.subTest(overrides=overrides), self.assertRaises(RuntimeError):
                _normalize_rank_pairs([dict(row, **overrides)], {1: "axe", 2: "viper"})


class ImmortalIntervalTests(unittest.TestCase):
    def setUp(self):
        self.module = "dotagraph_pipeline.generate_current_bundle"
        self.start = FIXTURE_SCOPE.start_epoch
        self.end = self.start + 100
        self.match = {
            "id": 1, "gameVersionId": 190, "rank": 80, "bracket": 8,
            "gameMode": 22, "lobbyType": 7, "didRadiantWin": True,
            "players": [{"heroId": i, "isRadiant": i <= 5} for i in range(1, 11)],
        }

    def collect(self, rows, records, previous=None, limit=2):
        with (
            patch(f"{self.module}._request_json", return_value={"rows": rows}) as discovery,
            patch(f"{self.module}.game_version_id", return_value=190),
            patch(f"{self.module}.fetch_matches", return_value=records) as fetch,
            patch(f"{self.module}.time.sleep"),
            patch(f"{self.module}.STRATZ_CANDIDATE_LIMIT", limit),
        ):
            result = collect_stratz_history(
                previous, end_epoch=self.end, collected_at=FIXTURE_SCOPE.start_iso,
                token="test-token", scope=FIXTURE_SCOPE, logger=configure_logging(),
            )
            return result, discovery.call_args.args[0], fetch

    def test_recent_window_does_not_replace_backfill(self):
        end = self.start + 4 * 86400
        full = {"patch": FIXTURE_SCOPE.patch, "gameVersionId": 190,
                "start": self.start, "endExclusive": self.start + 60,
                "collectedAt": FIXTURE_SCOPE.start_iso, "matchCount": 1,
                "pairs": [[1, 2, 1, 1]]}
        recent = dict(full, start=end - 12000, endExclusive=end - 7200,
                      collectionMode="recent-interval", candidateCount=1)
        data = {"relationships": [{"sourceSlug": "axe", "targetSlug": "viper"}],
                "coverage": {}, "scope": {"observationWindowEndExclusive":
                datetime.fromtimestamp(end, timezone.utc).isoformat()}}
        with patch(f"{self.module}.collect_stratz_history", side_effect=[full, recent]):
            add_stratz_evidence(data, {1: "axe", 2: "viper"}, end_epoch=end,
                                collected_at=FIXTURE_SCOPE.start_iso, token="test-token",
                                logger=configure_logging(), scope=FIXTURE_SCOPE)
        self.assertEqual(data["stratzImmortalHistory"], full)
        self.assertEqual(data["stratzRecentInterval"], recent)
        self.assertEqual(len(data["evidenceObservations"]), 1)
        self.assertEqual(data["evidenceObservations"][0]["sampleSize"], 1)

    def test_missing_version_avoids_expensive_discovery(self):
        with (patch(f"{self.module}.game_version_id", side_effect=RuntimeError("provider behind")),
              patch(f"{self.module}._request_json") as discovery,
              self.assertRaisesRegex(RuntimeError, "provider behind")):
            collect_stratz_history(None, end_epoch=self.end, collected_at=FIXTURE_SCOPE.start_iso,
                                   token="test-token", logger=configure_logging(), scope=FIXTURE_SCOPE)
        discovery.assert_not_called()

    def test_cap_keeps_whole_second_and_resumes_without_loss_or_double_count(self):
        rows = [{"match_id": i, "start_time": self.start + second} for i, second in [(1, 0), (2, 1), (3, 1)]]
        history, query, fetch = self.collect(rows, [self.match])
        fetch.assert_called_once_with([1], "test-token")
        self.assertEqual(history["endExclusive"], self.start + 1)
        self.assertEqual(history["backlogSeconds"], 99)
        self.assertNotIn("md5", query)
        history2, _, fetch2 = self.collect(rows[1:], [dict(self.match, id=2), dict(self.match, id=3)], history)
        fetch2.assert_called_once_with([2, 3], "test-token")
        self.assertEqual(history2["endExclusive"], self.end)
        self.assertEqual(history2["backlogSeconds"], 0)
        self.assertEqual(history2["candidateCount"], 3)
        self.assertEqual(history2["matchCount"], 3)
        self.assertTrue(all(pair[2] == 3 for pair in history2["pairs"]))

    def test_rebuilds_old_sample_from_patch_start(self):
        old = {"endExclusive": self.end - 1, "matchCount": 1000, "pairs": []}
        history, query, _ = self.collect([{"match_id": 1, "start_time": self.start}], [self.match], old)
        self.assertEqual(history["start"], self.start)
        self.assertEqual(history["matchCount"], 1)
        self.assertIn(str(self.start), query)

    def test_later_outage_preserves_only_complete_groups(self):
        rows = [{"match_id": i, "start_time": self.start if i <= 1000 else self.start + 1}
                for i in range(1, 1002)]
        with (patch(f"{self.module}._request_json", return_value={"rows": rows}),
              patch(f"{self.module}.game_version_id", return_value=190),
              patch(f"{self.module}.time.sleep"),
              patch(f"{self.module}.STRATZ_CANDIDATE_LIMIT", 2000),
              patch(f"{self.module}.fetch_matches", side_effect=[
                  [dict(self.match, id=i) for i in range(1, 1001)], RuntimeError("temporary outage")
              ])):
            result = collect_stratz_history(
                None, end_epoch=self.end, collected_at=FIXTURE_SCOPE.start_iso,
                token="test-token", scope=FIXTURE_SCOPE, logger=configure_logging())
        self.assertEqual(result["endExclusive"], self.start + 1)
        self.assertEqual(result["candidateCount"], 1000)
        self.assertEqual(result["matchCount"], 1000)
        payload = {"stratzImmortalHistory": result}
        self.assertEqual(read_stratz_history(payload, self.end, scope=FIXTURE_SCOPE), result)
        result["pairs"].pop()
        self.assertIsNone(read_stratz_history(payload, self.end, scope=FIXTURE_SCOPE))

    def test_discovery_bounds_the_scan_without_skipping_backlog(self):
        self.end = self.start + 5 * 86400
        history, query, _ = self.collect([{"match_id": 1, "start_time": self.start}], [self.match])
        self.assertIn(str(self.start + 10800), query)
        self.assertEqual(history["endExclusive"], self.start + 10800)
        self.assertEqual(history["backlogSeconds"], self.end - self.start - 10800)

    def test_recent_missing_match_never_counts_or_advances_history(self):
        from dotagraph_pipeline.stratz_preview import IncompleteMatch
        rows = [{"match_id": i, "start_time": self.start} for i in (1, 2)]
        with (patch(f"{self.module}._request_json", return_value={"rows": rows}),
              patch(f"{self.module}.game_version_id", return_value=190),
              patch(f"{self.module}.fetch_matches", side_effect=[
                  IncompleteMatch("pending"), [dict(self.match, id=2)]])):
            sample = collect_stratz_history(None, end_epoch=self.end, recent=True,
                    collected_at=FIXTURE_SCOPE.start_iso, token="test-token",
                    logger=configure_logging(), scope=FIXTURE_SCOPE)
        self.assertEqual(sample["pendingCount"], 1)
        self.assertEqual(sample["candidateCount"], 2)
        self.assertEqual(sample["matchCount"], 1)
        self.assertEqual(len(sample["pairs"]), 25)
        payload = {"relationships": [], "coverage": {}}
        project_stratz_history(payload, {}, sample)
        self.assertNotIn("stratzImmortalHistory", payload)

    def test_unindexed_match_queues_whole_second_and_resumes_without_double_count(self):
        from dotagraph_pipeline.stratz_preview import IncompleteMatch
        previous = {"collectionMode": "complete-intervals-bulk", "start": self.start,
                    "endExclusive": self.start + 1, "gameVersionId": 190,
                    "matchCount": 1, "candidateCount": 1, "pairs": [
                        [a, b, 1, 1] for a in range(1, 6) for b in range(6, 11)]}
        rows = [{"match_id": 2, "start_time": self.start + 1},
                {"match_id": 3, "start_time": self.start + 2}]
        with (patch(f"{self.module}._request_json", return_value={"rows": rows}),
              patch(f"{self.module}.game_version_id", return_value=190),
              patch(f"{self.module}.fetch_matches", side_effect=[
                  IncompleteMatch("pending"), [dict(self.match, id=3)]])):
            result = collect_stratz_history(previous, end_epoch=self.end,
                    collected_at=FIXTURE_SCOPE.start_iso, token="test-token",
                    logger=configure_logging(), scope=FIXTURE_SCOPE)
        self.assertTrue(result["indexing"])
        self.assertEqual(result["endExclusive"], self.end)
        self.assertEqual(result["matchCount"], 2)
        self.assertEqual(result["candidateCount"], 2)
        self.assertEqual(result["pendingCount"], 1)
        self.assertEqual(result["backlogSeconds"], 99)
        payload = {"relationships": [{"sourceSlug": "axe", "targetSlug": "viper"}],
                   "coverage": {}}
        self.assertEqual(project_stratz_history(payload, {1: "axe", 6: "viper"}, result), 0)
        self.assertEqual(read_stratz_history(payload, self.end, scope=FIXTURE_SCOPE), result)
        with (patch(f"{self.module}._request_json", return_value={"rows": rows[:1]}),
              patch(f"{self.module}.game_version_id", return_value=190),
              patch(f"{self.module}.fetch_matches", return_value=[dict(self.match, id=2)]) as fetch):
            resumed = collect_stratz_history(result, end_epoch=self.end,
                    collected_at=FIXTURE_SCOPE.start_iso, token="test-token",
                    logger=configure_logging(), scope=FIXTURE_SCOPE)
        fetch.assert_called_once_with([2], "test-token")
        self.assertEqual(resumed["pendingCount"], 0)
        self.assertEqual(resumed["backlogSeconds"], 0)
        self.assertEqual(resumed["matchCount"], 3)
        self.assertEqual(resumed["candidateCount"], 3)
        self.assertTrue(all(pair[2] == 3 for pair in resumed["pairs"]))
        self.assertEqual(project_stratz_history(payload, {1: "axe", 6: "viper"}, resumed), 1)

    def test_pending_cohort_change_is_not_silently_counted(self):
        from dotagraph_pipeline.stratz_preview import IncompleteMatch
        rows = [{"match_id": 1, "start_time": self.start}]
        with (patch(f"{self.module}._request_json", return_value={"rows": rows}),
              patch(f"{self.module}.game_version_id", return_value=190),
              patch(f"{self.module}.fetch_matches", side_effect=IncompleteMatch("pending"))):
            result = collect_stratz_history(None, end_epoch=self.end,
                    collected_at=FIXTURE_SCOPE.start_iso, token="test-token",
                    logger=configure_logging(), scope=FIXTURE_SCOPE)
        with (patch(f"{self.module}._request_json", return_value={"rows": [
                {"match_id": 2, "start_time": self.start}]}),
              patch(f"{self.module}.game_version_id", return_value=190),
              patch(f"{self.module}.fetch_matches") as fetch):
            resumed = collect_stratz_history(result, end_epoch=self.end,
                    collected_at=FIXTURE_SCOPE.start_iso, token="test-token",
                    logger=configure_logging(), scope=FIXTURE_SCOPE)
        fetch.assert_not_called()
        self.assertEqual(resumed["pendingSeconds"], result["pendingSeconds"])
        self.assertEqual(resumed["matchCount"], 0)
        self.assertEqual(resumed["candidateCount"], 0)

    def test_incomplete_interval_cannot_advance_checkpoint(self):
        previous = {"collectionMode": "complete-intervals-bulk", "start": self.start,
                    "endExclusive": self.start + 1, "gameVersionId": 190, "matchCount": 1,
                    "pairs": [[1, 6, 1, 1]]}
        original = json.loads(json.dumps(previous))
        with self.assertRaises(RuntimeError):
            self.collect([{"match_id": 2, "start_time": self.start + 2}], [], previous)
        self.assertEqual(previous, original)

    def test_same_second_overflow_refuses_to_skip_records(self):
        rows = [{"match_id": i, "start_time": self.start} for i in (1, 2, 3)]
        with self.assertRaisesRegex(RuntimeError, "one second"):
            self.collect(rows, [])

    def test_empty_processed_interval_advances_without_recounting(self):
        previous = {"collectionMode": "complete-intervals-bulk", "start": self.start,
                    "endExclusive": self.start + 1, "gameVersionId": 190, "matchCount": 1,
                    "candidateCount": 1, "pairs": [[1, 6, 1, 1]], "backlogSeconds": 99}
        history, _, fetch = self.collect([], [], previous)
        fetch.assert_not_called()
        self.assertEqual(history["endExclusive"], self.end)
        self.assertEqual(history["matchCount"], 1)
        self.assertEqual(history["backlogSeconds"], 0)
        self.assertEqual(previous["endExclusive"], self.start + 1)
