import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts.collect_immortal import main
from patch_fixture import FIXTURE_SCOPE


class ImmortalCommandTests(unittest.TestCase):
    def test_persists_completed_interval_before_later_failure_and_resumes(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'public/data/current-matchups.json'
            source.parent.mkdir(parents=True)
            source.write_text(json.dumps({
                'patch': FIXTURE_SCOPE.patch,
                'scope': {'observationWindowStart': FIXTURE_SCOPE.start_iso,
                          'observationWindowEndExclusive': '2026-11-20T12:00:00Z'},
            }))
            output = root / 'artifacts/immortal/current-matchups.json'

            def collect(payload, *args, **kwargs):
                payload['stratzImmortalHistory'] = {
                    'matchCount': 1000, 'candidateCount': 2000, 'backlogSeconds': 100,
                }
                return 100

            with (
                patch('scripts.collect_immortal.Path.cwd', return_value=root),
                patch('scripts.collect_immortal._load_catalog', return_value=set()),
                patch('scripts.collect_immortal._load_opendota_hero_map', return_value={}),
                patch.dict('os.environ', {'STRATZ_API_TOKEN': 'test-token'}),
                patch('sys.argv', ['collect_immortal.py']),
                patch('scripts.collect_immortal.add_stratz_evidence') as enrich,
            ):
                calls = 0
                def fail_after_first(payload, *args, **kwargs):
                    nonlocal calls
                    calls += 1
                    if calls == 2:
                        raise RuntimeError('provider unavailable')
                    return collect(payload)
                enrich.side_effect = fail_after_first
                with self.assertRaisesRegex(RuntimeError, 'provider unavailable'):
                    main()
                self.assertEqual(json.loads(output.read_text())['stratzImmortalHistory']['matchCount'], 1000)

                def resume(payload, *args, **kwargs):
                    self.assertEqual(payload['stratzImmortalHistory']['matchCount'], 1000)
                    payload['stratzImmortalHistory'].update(matchCount=2000, backlogSeconds=0)
                    return 200
                enrich.side_effect = resume
                with patch('sys.argv', ['collect_immortal.py', '--input', str(output)]):
                    main()
                self.assertEqual(json.loads(output.read_text())['stratzImmortalHistory']['matchCount'], 2000)

    def test_saves_historical_progress_when_recent_sample_fails_in_same_iteration(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "public/data/current-matchups.json"
            source.parent.mkdir(parents=True)
            source.write_text(json.dumps({
                "patch": FIXTURE_SCOPE.patch,
                "scope": {"observationWindowStart": FIXTURE_SCOPE.start_iso,
                          "observationWindowEndExclusive": "2026-11-20T12:00:00Z"},
            }))
            def fail(payload, *args, **kwargs):
                payload["stratzImmortalHistory"] = {"matchCount": 308, "pendingCount": 2}
                raise RuntimeError("recent sample unavailable")
            with (
                patch("scripts.collect_immortal.Path.cwd", return_value=root),
                patch("scripts.collect_immortal._load_catalog", return_value=set()),
                patch("scripts.collect_immortal._load_opendota_hero_map", return_value={}),
                patch.dict("os.environ", {"STRATZ_API_TOKEN": "test-token"}),
                patch("sys.argv", ["collect_immortal.py", "--intervals", "1"]),
                patch("scripts.collect_immortal.add_stratz_evidence", side_effect=fail),
                self.assertRaisesRegex(RuntimeError, "recent sample unavailable"),
            ):
                main()
            output = root / "artifacts/immortal/current-matchups.json"
            self.assertEqual(json.loads(output.read_text())["stratzImmortalHistory"],
                             {"matchCount": 308, "pendingCount": 2})
