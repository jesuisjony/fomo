import io
import json
import tempfile
import unittest
from unittest.mock import patch

from strategies import data


def page(rows):
    return io.BytesIO(json.dumps({"data": {"attributes": {"ohlcv_list": rows}}}).encode())


class ProxyTests(unittest.TestCase):
    def fetch(self, rows, end, reference=False):
        pool = data.Pool("base", "sample", "poolA", 30, 5, data.VolumeProxy(2, reference))
        with tempfile.TemporaryDirectory() as folder, patch("strategies.data.time.sleep"), \
                patch("strategies.data.urlopen", return_value=page(rows)) as request:
            bars = data.load(data.fetch([pool], 0, end, folder))
            self.assertIn("/hour?" if reference else "/minute?", request.call_args.args[0])
            return bars

    def test_open_impact_excludes_current_volume_and_expires_after_a_day(self):
        bars = self.fetch([[86460, 4, 5, 3, 3, 200], [0, 1, 2, 1, 2, 7]], 86580)
        self.assertEqual(bars[0].liquidity, 0)
        self.assertEqual((bars[1].open, bars[1].volume), (2, 0))
        self.assertEqual(bars[1440].liquidity, 3.5)
        self.assertEqual(bars[1441].liquidity, 0)
        self.assertEqual(bars[1442].liquidity, 100)

    def test_observed_zero_volume_is_distinct_from_padding(self):
        bars = self.fetch([[0, 1, 1, 1, 1, 0]], 120)
        self.assertFalse(bars[0].padded)
        self.assertTrue(bars[1].padded)

    def test_hourly_regime_price_first_visible_at_hour_close(self):
        bars = self.fetch([[0, 1, 2, 1, 2, 7]], 3600, True)
        self.assertEqual([b.time + 60 for b in bars], [3600])

    def test_invalid_proxy_unit(self):
        for value in (0, -1, float("nan")):
            with self.assertRaises(ValueError):
                data.VolumeProxy(value)
