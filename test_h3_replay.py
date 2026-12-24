import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from research.sprint.h3 import run
from strategies.engine import DAY, simulate
from test_engine import BUY, SELL, candle


class H3ReplayTests(unittest.TestCase):
    def test_adverse_prices_at_delayed_fills(self):
        bars = [candle(i, 2) for i in range(5)]
        bars[2] = replace(bars[2], high=4)
        bars[4] = replace(bars[4], low=1)
        result = simulate(bars, [BUY, SELL], 0, 300, 60, adverse=True)
        self.assertAlmostEqual(result.equity[-1], 0.75)

    def test_age_at_window_start(self):
        pool = dict(chain="base", token="BRETT", address="sample", fee_bps=30, gas_bps=5)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "manifest"
            for age in (None, 14 * DAY - 1, 14 * DAY):
                if age:
                    pool["created_at"] = 20 * DAY - age
                path.write_text(json.dumps(dict(start=20 * DAY, end=80 * DAY, unit=1, pools=[pool])))
                expected = "complete cohort" if age == 14 * DAY else "pool age"
                with self.assertRaisesRegex(ValueError, expected):
                    run(path)

    def test_pending_buy_cannot_outlive_lost_liquidity(self):
        bars = [candle(i) for i in range(5)]
        for gap in ([], [candle(1, liquidity=0)]):
            result = simulate(bars[:1] + gap + bars[2:], [BUY], 0, 300, 60, adverse=True)
            self.assertEqual(result.trades, ())

    def test_forced_exit_also_uses_low(self):
        bars = [candle(i) for i in range(4)]
        bars[-1] = replace(bars[-1], low=0.25)
        result = simulate(bars, [BUY], 0, 240, 60, adverse=True)
        self.assertAlmostEqual(result.equity[-1], 0.75)
