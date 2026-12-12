from io import BytesIO
import json
import unittest
import tempfile
from pathlib import Path
from dotagraph_pipeline import stratz_budget


from unittest.mock import patch
from urllib.error import HTTPError

from dotagraph_pipeline.stratz_preview import PairCount, StratzNetworkDenied, aggregate_immortal_pairs, fetch_matches, verified_immortal_pairs, game_version_id


def setUpModule():
    temp = tempfile.TemporaryDirectory()
    unittest.addModuleCleanup(temp.cleanup)
    ledger = patch.object(stratz_budget, "LEDGER", Path(temp.name) / "quota.db")
    ledger.start()
    unittest.addModuleCleanup(ledger.stop)
    mock = patch("dotagraph_pipeline.stratz_preview.reserve")
    mock.start()
    unittest.addModuleCleanup(mock.stop)


def match(match_id=1, patch=190, *, bracket=8, rank=80, radiant_won=True):
    return {
        "id": match_id,
        "gameVersionId": patch,
        "gameMode": "ALL_PICK_RANKED",
        "lobbyType": "RANKED",
        "didRadiantWin": radiant_won,
        "bracket": bracket,
        "rank": rank,
        "players": [{"heroId": hero, "isRadiant": hero <= 5} for hero in range(1, 11)],
    }


class StratzPreviewTests(unittest.TestCase):
    def test_counts_opponents_and_wins_once_per_match_and_patch(self):
        first = match()
        pairs = aggregate_immortal_pairs([
            first, first, match(2, radiant_won=False), match(3, patch=191),
        ])
        self.assertEqual(len(pairs), 50)
        self.assertEqual(pairs[(190, 1, 6)], PairCount(matches=2, first_wins=1))
        self.assertEqual(pairs[(191, 1, 6)], PairCount(matches=1, first_wins=1))
        self.assertNotIn((190, 1, 2), pairs)

    def test_rejects_combined_rank_and_invalid_matches(self):
        incomplete = match(4)
        incomplete["players"].pop()
        self.assertEqual(aggregate_immortal_pairs([
            match(bracket="DIVINE_IMMORTAL"), match(2, bracket=7, rank=75),
            match(3, bracket=None), incomplete, dict(match(5), lobbyType=0),
            match(6, rank=75), match(7, rank=None),
        ]), {})

    def test_credits_dire_when_the_lower_hero_id_is_on_dire(self):
        swapped = match(radiant_won=False)
        for player in swapped["players"]:
            player["isRadiant"] = not player["isRadiant"]
        pairs = aggregate_immortal_pairs([swapped])
        self.assertEqual(pairs[(190, 1, 6)], PairCount(matches=1, first_wins=1))

    @patch("dotagraph_pipeline.stratz_preview.build_opener")
    def test_fetch_requests_only_rank_fields_in_single_match_probe(self, opener):
        opener.return_value.open.return_value = BytesIO(b'{"data":{"match":{"actualRank":80,"averageRank":null,"rank":80,"bracket":8}}}')

        self.assertEqual(fetch_matches([9085800147], "test-token", rank_only=True), [
            {"actualRank": 80, "averageRank": None, "rank": 80, "bracket": 8},
        ])
        request = opener.return_value.open.call_args.args[0]
        self.assertEqual(request.get_header("Authorization"), "Bearer test-token")
        self.assertEqual(
            json.loads(request.data)["query"],
            "{ match(id: 9085800147) { actualRank averageRank rank bracket } }",
        )

    @patch("dotagraph_pipeline.stratz_preview.build_opener")
    def test_http_failure_filters_provider_details(self, opener):
        opener.return_value.open.side_effect = HTTPError(
            "https://api.stratz.com/graphql", 403, "provider response", {}, BytesIO(b'{"message":"Access denied for token sensitiveValue"}'),
        )
        with self.assertRaisesRegex(RuntimeError, r"^STRATZ returned HTTP 403\. Provider hint: access denied token\.$") as error:
            fetch_matches([9085800147], "test-token", rank_only=True)
        self.assertNotIsInstance(error.exception, StratzNetworkDenied)

    @patch("dotagraph_pipeline.stratz_preview.build_opener")
    def test_http_failure_identifies_network_denial(self, opener):
        opener.return_value.open.side_effect = HTTPError(
            "https://api.stratz.com/graphql", 403, "Forbidden", {},
            BytesIO(b'{"message":"Requests from this IP cannot access the API"}'),
        )
        with self.assertRaises(StratzNetworkDenied):
            fetch_matches([9085800147], "test-token", rank_only=True)


class StratzIndividualTests(unittest.TestCase):
    def test_interruption_reuses_completed_classification_only(self):
        calls = []

        def lookup(ids):
            calls.extend(ids)
            if calls == [1, 2]:
                raise RuntimeError("Not indexed")
            return verified_immortal_pairs([match(ids[0])], 190)

        with self.assertRaises(RuntimeError):
            stratz_budget.verified_counts([1, 2], 190, lookup)
        pairs = stratz_budget.verified_counts([1, 2], 190, lookup)
        self.assertEqual(calls, [1, 2, 2])
        self.assertEqual(sum(pair[0] for pair in pairs.values()), 50)
        stratz_budget.verified_counts([1], 191, lookup)
        self.assertEqual(calls[-1], 1)

    def test_reservations_survive_reopening_and_expire(self):
        with patch.object(stratz_budget.time, "time", return_value=100) as clock:
            for _ in range(3):
                stratz_budget.reserve()
            with self.assertRaisesRegex(RuntimeError, "budget"):
                stratz_budget.reserve()
            stratz_budget.reserve(cooldown=90)
            clock.return_value = 120
            with self.assertRaisesRegex(RuntimeError, "cooldown"):
                stratz_budget.reserve()
            clock.return_value = 191
            stratz_budget.reserve()

    @patch("dotagraph_pipeline.stratz_preview.query_stratz")
    def test_only_individual_requests_and_deduplication(self, query):
        query.side_effect = [{"match": match(i)} for i in (1, 2)]
        result = fetch_matches([1, 2, 1], "test-token")
        self.assertEqual([row["id"] for row in result], [1, 2])
        self.assertEqual(query.call_count, 2)
        for i, call in enumerate(query.call_args_list, 1):
            self.assertTrue(call.args[0].startswith(f"match(id: {i})"))

    @patch("dotagraph_pipeline.stratz_preview.query_stratz")
    def test_missing_and_mismatched_results(self, query):
        for row in (None, {}, {"id": 2}, {"id": True}):
            query.return_value = {"match": row}
            with self.assertRaises(RuntimeError):
                fetch_matches([1], "test-token")

    @patch("dotagraph_pipeline.stratz_preview.build_opener")
    def test_admin_permission(self, opener):
        opener.return_value.open.return_value = BytesIO(b'{"errors":[{"message":"User is not an admin."}]}')
        with self.assertRaisesRegex(RuntimeError, "permission restriction"):
            fetch_matches([1], "test-token")

    @patch("dotagraph_pipeline.stratz_preview.time.sleep")
    @patch("dotagraph_pipeline.stratz_preview.build_opener")
    def test_long_provider_retry_never_retries_before_the_allowed_time(self, opener, sleep):
        opener.return_value.open.side_effect = HTTPError(
            "https://api.stratz.com/graphql", 429, "Too Many Requests",
            {"Retry-After": "3600"}, BytesIO(b""),
        )
        with self.assertRaisesRegex(RuntimeError, "later retry"):
            fetch_matches([1], "test-token")
        self.assertEqual(opener.return_value.open.call_count, 1)
        sleep.assert_called_once_with(0.36)

    def test_incomplete_classification_blocks_checkpoint_but_known_exclusions_do_not(self):
        self.assertEqual(verified_immortal_pairs([match(rank=75), match(patch=191)], 190), {})
        for record in (
            dict(match(), rank=None), dict(match(), gameVersionId=None),
            dict(match(), didRadiantWin=None), dict(match(), players=[]),
            dict(match(), gameMode=None),
        ):
            with self.subTest(record=record):
                with self.assertRaisesRegex(RuntimeError, "checkpoint unchanged"):
                    verified_immortal_pairs([record], 190)


class StratzVersionTests(unittest.TestCase):
    @patch("dotagraph_pipeline.stratz_preview.query_stratz")
    def test_conflicting_versions_fail_closed(self, query):
        for other in ({"id": 2, "name": "8.00"}, {"id": 1, "name": "8.00a"}):
            query.return_value = {"constants": {"gameVersions": [{"id": 1, "name": "8.00"}, other]}}
            with self.assertRaisesRegex(RuntimeError, "Ambiguous"):
                game_version_id("8.00", "test-token")

    @patch("dotagraph_pipeline.stratz_preview.build_opener")
    def test_graphql_failure_identifies_stage_without_provider_text(self, opener):
        opener.return_value.open.return_value = BytesIO(
            b'{"errors":[{"message":"cannot query field: privateValue"}]}')
        with self.assertRaisesRegex(RuntimeError, "version lookup .*schema mismatch") as exc:
            game_version_id("8.00", "test-token")
        self.assertNotIn("privateValue", str(exc.exception))


    @patch("dotagraph_pipeline.stratz_preview.query_stratz")
    def test_exact_version_required_and_safe_diagnostic(self, query):
        query.return_value = {"constants": {"gameVersions": [
            {"id": 190, "name": "7.42"}, {"id": 191, "name": "7.42a"},
            {"id": 192, "name": "invalid private response"},
        ]}}
        self.assertEqual(game_version_id("7.42a", "test-token"), 191)
        with self.assertRaises(RuntimeError) as error:
            game_version_id("7.42b", "test-token")
        self.assertIn("7.42a", str(error.exception))
        self.assertNotIn("invalid private response", str(error.exception))
        self.assertNotIn("test-token", str(error.exception))
