import logging
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from dotagraph_pipeline.generate_current_bundle import _fetch_pair_rows
from dotagraph_pipeline.interval_cache import DAY, FIELDS, compact, settled_rows
from patch_fixture import FIXTURE_SCOPE


class IntervalCacheTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.rows = [dict(zip(FIELDS, (i, j, 2, 1, 1, 0, 1, 1)))
                     for i in range(1, 6) for j in range(6, 11)]
        self.fetch = Mock(return_value=self.rows)

    def read(self, query="day one", version="7.42", now=100):
        return settled_rows(self.directory, patch=version, query=query, now=now,
                            fetch=self.fetch, logger=logging.getLogger("test"))

    def test_patch_query_and_expiry_isolate_intervals(self):
        self.assertEqual(self.read(), self.read(now=101))
        self.fetch.assert_called_once()
        self.read(version="7.42a")
        self.read(query="day two")
        self.read(now=100 + 7 * DAY)
        self.assertEqual(self.fetch.call_count, 4)

    def test_corruption_and_incomplete_counts_cannot_poison_cache(self):
        self.read()
        next(self.directory.glob("*.gz")).write_bytes(b"truncated")
        self.assertEqual(self.read(), self.rows)
        self.assertEqual(self.fetch.call_count, 2)
        for rows in ([], self.rows[:-1], [dict(self.rows[0], immortal_matches=2)] * 25):
            with self.assertRaises(ValueError):
                compact(rows)

    def test_requery_last_two_days_without_gaps_or_duplicate_matches(self):
        start = FIXTURE_SCOPE.start_epoch
        end = start + 4 * DAY
        with (patch.dict(os.environ, DOTAGRAPH_INTERVAL_CACHE=str(self.directory)),
              patch("dotagraph_pipeline.generate_current_bundle._fetch_range", self.fetch),
              patch("dotagraph_pipeline.generate_current_bundle.time.sleep")):
            for _ in range(2):
                result = _fetch_pair_rows(end, logger=logging.getLogger("test"), scope=FIXTURE_SCOPE)
                self.assertEqual(result, self.rows * 4)
            self.assertEqual([call.args for call in self.fetch.call_args_list],
                             [(start + i * DAY, start + (i + 1) * DAY) for i in (0, 1, 2, 3, 2, 3)])
