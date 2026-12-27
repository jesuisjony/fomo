import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from strategies.solana_bars import candles, minute_candles


POOL = dict(address="pool", mint="mint", created_at=901)


def page(*times):
    rows = [[t, 1, 2, 0, 1, 0] for t in times]
    return {"data": {"attributes": {"ohlcv_list": rows}}}


@patch("strategies.archive.get")
class CandleTests(unittest.TestCase):
    def test_pages_by_oldest_timestamp_and_keeps_only_complete_bars(self, get):
        get.side_effect = [page(6300, 3600, 3600), page(900, 1800), page(3600)]
        bars = candles(POOL, 0, 7600)
        self.assertEqual([row[0] for row in bars["15m"]], [1800, 3600, 6300])
        self.assertEqual([row[0] for row in bars["1h"]], [3600])
        first, second, third = [call.args[0] for call in get.call_args_list]
        self.assertIn("/minute?aggregate=15", first)
        self.assertIn("token=mint&before_timestamp=7199", first)
        self.assertIn("before_timestamp=3599", second)
        self.assertIn("/hour?aggregate=1&", third)

    def test_unlisted_pool_keeps_both_empty_series(self, get):
        get.side_effect = HTTPError("", 404, "", {}, None)
        self.assertEqual(candles(POOL, 0, 7200), {"15m": [], "1h": []})

    def test_provider_failure_is_not_an_empty_pool(self, get):
        get.side_effect = HTTPError("", 503, "", {}, None)
        with self.assertRaises(HTTPError):
            candles(POOL, 0, 7200)

    def test_stale_page_fails(self, get):
        get.return_value = page(3600)
        with self.assertRaisesRegex(ValueError, "candle time"):
            candles(POOL, 0, 7200)

    def test_only_full_minutes_since_graduation(self, get):
        get.return_value = page(900, 960, 1020)
        rows = minute_candles(POOL, 0, 1100)
        self.assertEqual([r[0] for r in rows], [960, 1020])
        self.assertIn("/minute?aggregate=1&", get.call_args.args[0])
