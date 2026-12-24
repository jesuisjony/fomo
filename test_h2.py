import unittest
from dataclasses import replace

from strategies.data import Bar
from strategies.h2 import fit_h2


HOUR = 3600
BREAKOUT = (7 * 24 + 4) * HOUR


def candle(time, price, volume=1, chain="base", token="sample"):
    return Bar(chain, token, time - 60, price, price, price, price, volume, 100, 30, 1)


def replay(make, bars, benchmark=94, exits=()):
    strategy = make()
    signals = []
    for bar in bars:
        time = bar.time + 60
        minute = [bar]
        if time in (BREAKOUT - 24 * HOUR, BREAKOUT) and benchmark is not None:
            price = 100 if time < BREAKOUT else benchmark
            token = "ETH" if bar.chain == "base" else "SOL"
            minute.append(candle(time, price, chain=bar.chain, token=token))
        signals.extend((time, *signal) for signal in strategy(minute))
    time = BREAKOUT
    for price in exits:
        for _ in range(60):
            time += 60
            signals.extend((time, *signal) for signal in strategy((candle(time, price),)))
    return signals


class H2Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bars = [candle(t, 10, 3 if t > BREAKOUT - 4 * HOUR else 1)
                    for t in range(60, BREAKOUT, 60)] + [candle(BREAKOUT, 11, 3)]
        cls.entry = (BREAKOUT, "base", "sample", True)

    def setUp(self):
        self.make = fit_h2(self.bars)

    def test_breakout_at_exact_volume_and_regime_thresholds(self):
        self.assertEqual(replay(self.make, self.bars), [self.entry])
        for benchmark in (93.99, None):
            self.assertEqual(replay(self.make, self.bars, benchmark), [])
        for bars in (self.bars[1:], self.bars[:500] + self.bars[501:],
                     self.bars[:-1] + [candle(BREAKOUT, 11, 2.99)],
                     self.bars[:-1] + [candle(BREAKOUT, 10, 3)],
                     self.bars[:-1] + [replace(self.bars[-1], liquidity=99)]):
            self.assertEqual(replay(self.make, bars), [])

    def test_high_window_excludes_the_breakout_and_older_wicks(self):
        for hours, expected in ((52, [self.entry]), (51, [])):
            bars = self.bars.copy()
            bars[-1 - hours * 60] = replace(bars[-1 - hours * 60], high=11)
            self.assertEqual(replay(self.make, bars), expected)

    def test_training_floors_are_chain_specific_and_fixed(self):
        solana = [replace(b, chain="solana") for b in self.bars]
        make = fit_h2([replace(b, volume=4) for b in self.bars] + solana)
        self.assertEqual(replay(make, self.bars), [])
        self.assertEqual(replay(make, solana), [(BREAKOUT, "solana", "sample", True)])
        self.assertEqual(replay(make, solana, 93), [])

    def test_trailing_peak_minimum_hold_and_time_stop(self):
        for prices in ([15] + [12] * 7, [11] * 8 + [15, 12], [11] * 48):
            self.assertEqual(replay(self.make, self.bars, exits=prices), [
                self.entry, (BREAKOUT + len(prices) * HOUR, "base", "sample", False)
            ])
