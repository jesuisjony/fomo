import unittest

from strategies.data import Bar
from strategies.h5 import fit_h5


PERIOD = 4 * 3600


def candle(chain, token, time, price, volume=1, liquidity=10):
    return Bar(chain, token, time - 60, price, price, price, price, volume, liquidity, 0, 0)


def replay(make, pools, regimes=(11, 12), gap=None):
    on_close = make()
    signals = []
    for window in range(6 + len(regimes)):
        for offset in range(60, PERIOD + 1, 60):
            time = window * PERIOD + offset
            if time == gap:
                continue
            minute = [
                candle(chain, token, time, prices[window],
                       volumes[window - 6] if window >= 6 else 1, liquidity)
                for chain, token, prices, volumes, liquidity in pools
            ]
            if offset == PERIOD:
                price = 10 if window < 6 else regimes[window - 6]
                if price is not None:
                    minute.extend([candle("base", "ETH", time, price),
                                   candle("solana", "SOL", time, price)])
            signals.extend((time, *signal) for signal in on_close(minute))
    return signals, on_close


class H5Tests(unittest.TestCase):
    def setUp(self):
        self.make = fit_h5([
            candle("base", "a", PERIOD, 1, liquidity=8),
            candle("base", "b", PERIOD, 1, liquidity=12),
            candle("solana", "a", PERIOD, 1, liquidity=5),
        ])
        self.rising = list(range(10, 18))
        self.pool = ("base", "a", self.rising, [2, 2], 10)
        self.entry = (7 * PERIOD, "base", "a", True)

    def test_global_rank_rewards_smooth_returns_and_expanding_volume(self):
        pools = [
            self.pool,
            ("solana", "b", self.rising, [3, 3], 5),
            ("base", "c", self.rising, [4, 4], 10),
            ("base", "d", self.rising, [1.5, 6], 10),
            ("base", "e", [10, 15, 10, 15, 10, 15, 17, 18], [3, 3], 10),
        ]
        expected = [
            self.entry,
            (7 * PERIOD, "base", "c", True),
            (7 * PERIOD, "solana", "b", True),
            (8 * PERIOD, "base", "a", False),
            (8 * PERIOD, "base", "d", True),
        ]
        for order in (pools, pools[::-1]):
            self.assertEqual(replay(self.make, order)[0], expected)

    def test_requires_complete_windows_positive_momentum_expansion_and_training_floor(self):
        for prices, volumes, liquidity in [
            (self.rising, [2], 9),
            (self.rising, [1], 10),
            (self.rising[::-1], [2], 10),
        ]:
            pool = ("base", "a", prices, volumes, liquidity)
            self.assertEqual(replay(self.make, [pool], (11,))[0], [])
        self.assertEqual(replay(self.make, [self.pool], (11,), gap=120)[0], [])
        self.assertEqual(replay(self.make, [self.pool], (11,))[0], [self.entry])

    def test_missing_or_flat_benchmark_closes_position(self):
        for price in (None, 10):
            self.assertEqual(replay(self.make, [self.pool], (11, price))[0], [
                self.entry, (8 * PERIOD, "base", "a", False)
            ])

    def test_stop_tracks_minute_highest_close_and_fires_once(self):
        signals, on_close = replay(self.make, [self.pool], (11,))
        self.assertEqual(signals, [self.entry])
        for i, price in enumerate([20, 17.01, 17, 16], 1):
            minute = [candle("base", "a", 7 * PERIOD + i * 60, price)]
            self.assertEqual(list(on_close(minute)), [("base", "a", False)] if i == 3 else [])
