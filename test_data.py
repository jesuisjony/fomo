import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from strategies.data import Bar, Pool, fetch, load, snapshot


def response(**attributes):
    return io.BytesIO(json.dumps({"data": {"attributes": attributes}}).encode())


def page(*times):
    return response(ohlcv_list=[[t, 2, 4, 1, 3, 7] for t in times])


@patch("strategies.data.time.sleep", return_value=None)
@patch("strategies.data.urlopen")
class DataTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.cache = folder.name
        self.first = Pool("base", "alpha", "poolA", 20, 2, {0: 100, 179: 0})
        self.second = Pool("solana", "beta", "poolB", 30, 3, {120: 400})

    def test_cache_retains_dead_pool_and_uses_only_prior_observations(self, request, sleep):
        request.side_effect = [page(180), page(120, 60), page(240, 120)]
        path = fetch([self.first, self.second], 120, 300, self.cache)
        self.assertIn("before_timestamp=179", request.call_args_list[1].args[0])
        self.assertEqual(load(path), (
            Bar("base", "alpha", 120, 2, 4, 1, 3, 7, 100, 20, 2),
            Bar("solana", "beta", 120, 2, 4, 1, 3, 7, 400, 30, 3),
            Bar("base", "alpha", 180, 2, 4, 1, 3, 7, 0, 20, 2),
            Bar("solana", "beta", 240, 2, 4, 1, 3, 7, 400, 30, 3),
        ))
        data = json.loads(path.read_bytes())
        self.assertIn("geckoterminal", data["source"])
        self.assertGreater(data["fetched_at"], 0)
        path.write_bytes(path.read_bytes() + b" ")
        with self.assertRaises(ValueError):
            load(path)

    def test_source_failures_are_cached_and_block_partial_results(self, request, sleep):
        for failure in (OSError("offline"), page(), page(60), page(180, 180)):
            request.side_effect = [page(60), failure]
            path = fetch([self.first, self.second], 60, 240, self.cache)
            self.assertIn("unavailable", json.loads(path.read_bytes())["pools"][1])
            with self.assertRaises(ValueError):
                load(path)

    def test_reject_local_cache_and_unsupported_network(self, request, sleep):
        with self.assertRaises(ValueError):
            fetch([self.first], 120, 300, Path(__file__).parent)
        with self.assertRaises(ValueError):
            snapshot("other", "pool", 1)
        request.assert_not_called()

    def test_snapshot_records_ratio_at_observation_time(self, request, sleep):
        request.return_value = response(reserve_in_usd="300")
        with patch("strategies.data.time.time", return_value=122.5):
            self.assertEqual(snapshot("base", "pool", 3), (123, 100))
