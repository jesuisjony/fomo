import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from strategies.data import Bar, Pool, fetch, fetch_manifest, load, snapshot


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

    def test_manifest_resume_preserves_raw_gaps_and_digest(self, request, sleep):
        manifest = Path(self.cache) / "manifest.json"
        pools = [dict(chain=p.chain, token=p.token, address=p.address, fee_bps=p.fee_bps,
                      gas_bps=p.gas_bps, volume_unit=1) for p in (self.first, self.second)]
        manifest.write_text(json.dumps(dict(start=60, end=360, pools=pools)))
        digest = hashlib.sha256(manifest.read_bytes()).hexdigest()
        with self.assertRaises(ValueError):
            fetch_manifest(manifest, "0" * 64, self.cache)
        request.assert_not_called()
        request.side_effect = [page(240, 120, 0), page(240), OSError("offline")]
        partial = fetch_manifest(manifest, digest, self.cache)
        with self.assertRaises(ValueError):
            load(partial)
        request.reset_mock()
        request.side_effect = [page(60)]
        path = fetch_manifest(manifest, digest, self.cache)
        request.assert_called_once()
        self.assertIn("poolB", request.call_args.args[0])
        self.assertIn("before_timestamp=239", request.call_args.args[0])
        records = json.loads(path.read_bytes())["pools"]
        self.assertEqual([r["missing_minutes"] for r in records], [3, 3])
        self.assertEqual(len(load(path)), 9)
        request.reset_mock()
        with patch("strategies.data.time.time", return_value=400):
            self.assertEqual(fetch_manifest(manifest, digest, self.cache), path)
        request.assert_not_called()

    def test_repeated_throttling_backs_off_then_stops(self, request, sleep):
        throttle = HTTPError("test", 429, "busy", {"Retry-After": "75"}, None)
        request.side_effect = [throttle, throttle, page(120)]
        self.assertEqual(len(load(fetch([self.first], 120, 180, self.cache))), 1)
        delays = [call.args[0] for call in sleep.call_args_list]
        self.assertGreaterEqual(delays[-2], 75)
        self.assertGreater(delays[-1], delays[-2])
        request.side_effect = [throttle] * 4
        with self.assertRaises(ValueError):
            load(fetch([self.second], 120, 180, self.cache))

    def test_timeout_retries_only_the_interrupted_page(self, request, sleep):
        request.side_effect = [page(180), TimeoutError(), page(120)]
        self.assertEqual(len(load(fetch([self.first], 120, 240, self.cache))), 2)
        self.assertEqual(request.call_args_list[1], request.call_args_list[2])
        self.assertIn("before_timestamp=179", request.call_args.args[0])
