import unittest
from dataclasses import replace

from strategies.data import Bar
from strategies.h3 import fit_h3


HOUR = 3600
ENTRY = 26 * HOUR


def candle(time, price, volume=1, token="sample"):
    return Bar("base", token, time - 60, price, price, price, price, volume, 100, 30, 1)


def history(bottom=80, bounce=81):
    return [candle(t, 100) for t in range(60, 24 * HOUR + 60, 60)] + [
        candle(t, bottom, 2) for t in range(24 * HOUR + 60, 25 * HOUR + 60, 60)
    ] + [candle(t, bounce) for t in range(25 * HOUR + 60, ENTRY + 60, 60)]


def replay(make, bars, benchmark=100):
    strategy = make()
    signals = []
    for bar in bars:
        time = bar.time + 60
        minute = [bar]
        if time in (ENTRY - HOUR, ENTRY) and benchmark is not None:
            token = "ETH" if bar.chain == "base" else "SOL"
            reference = candle(time, 100 if time < ENTRY else benchmark, token=token)
            minute.append(replace(reference, chain=bar.chain))
        signals.extend((time, *signal) for signal in strategy(minute))
    return signals


class H3Tests(unittest.TestCase):
    def setUp(self):
        self.bars = history()
        self.make = fit_h3(self.bars)
        self.entry = (ENTRY, "base", "sample", True)

    def test_drop_volume_and_confirmation_thresholds(self):
        for bottom in (70, 82):
            self.assertEqual(replay(self.make, history(bottom, bottom + 1)), [self.entry])
        for bars in (history(69), history(83, 84), history(bounce=80), history(bounce=90),
                     self.bars[1:], self.bars[:250] + self.bars[251:]):
            self.assertEqual(replay(self.make, bars), [])
        for benchmark in (99, None):
            self.assertEqual(replay(self.make, self.bars, benchmark), [])

    def test_crash_during_flush_or_confirmation_and_missing_climax(self):
        for index, change in ((-61, dict(volume=1)), (-61, dict(liquidity=99)),
                              (-1, dict(liquidity=99)), (-90, dict(liquidity=49)),
                              (-20, dict(liquidity=49)), (-20, dict(low=79))):
            bars = self.bars.copy()
            bars[index] = replace(bars[index], **change)
            self.assertEqual(replay(self.make, bars), [])

    def test_training_floor_frozen_by_chain_after_warmup(self):
        solana = [replace(b, chain="solana") for b in self.bars]
        training = [replace(b, liquidity=101) if b.time >= 24 * HOUR else b for b in self.bars]
        make = fit_h3(training + solana)
        self.assertEqual(replay(make, self.bars), [])
        self.assertEqual(replay(make, solana), [(ENTRY, "solana", "sample", True)])
        self.assertEqual(replay(make, solana, 99), [])

    def test_stop_target_and_timeout(self):
        for price, duration in ((79, 60), (90, 6 * HOUR), (80, 24 * HOUR)):
            bars = self.bars + [candle(ENTRY + t, price) for t in range(60, duration + 60, 60)]
            self.assertEqual(replay(self.make, bars), [
                self.entry, (ENTRY + duration, "base", "sample", False)
            ])

    def test_drop_uses_close_exactly_six_hours_before_climax(self):
        bars = self.bars.copy()
        bars[19 * 60 - 1] = candle(19 * HOUR, 90)
        self.assertEqual(replay(self.make, bars), [])
        bars[19 * 60 - 1] = candle(19 * HOUR, 100)
        bars[18 * 60 - 1] = candle(18 * HOUR, 90)
        self.assertEqual(replay(self.make, bars), [self.entry])
