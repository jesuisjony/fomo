import unittest
from dataclasses import replace

from strategies.data import Bar
from strategies.h1 import Profile, fit_h1

HOUR = 3600
KEY = ("base", "sample")


def candle(minute, price):
    return Bar(*KEY, (21 * 60 + minute) * 60, price, price, price, price, 1, 100, 30, 1)


def setup(dip=50, recovery=60):
    return [candle(i, (100, dip, recovery)[i // 60]) for i in range(180)]


def run(strategy, bars):
    return [(bar.time + 60, signal) for bar in bars for signal in strategy((bar,))]


class H1Tests(unittest.TestCase):
    def setUp(self):
        self.profile = Profile(0, {0: 0.3, 25 * HOUR: 0.9})
        self.make = fit_h1({KEY: self.profile})(setup())

    def test_entries(self):
        for dip in (45, 65):
            self.assertEqual(run(self.make(), setup(dip, 70)), [(24 * HOUR, (*KEY, True))])
        for bars in (setup(44), setup(66, 70), setup(50, 50), setup()[1:],
                     [replace(b, volume=0.5) if i >= 120 else b for i, b in enumerate(setup())],
                     [replace(b, volume=0) if i < 15 else b for i, b in enumerate(setup())],
                     [replace(b, liquidity=99) for b in setup()]):
            self.assertEqual(run(self.make(), bars), [])

    def test_age_and_holder_history(self):
        for graduated in (1, -6 * 24 * HOUR - 1):
            profiles = {KEY: Profile(graduated, {0: 0.3}), ("solana", "sample"): self.profile}
            make = fit_h1(profiles)([replace(b, chain="solana") for b in setup()])
            self.assertEqual(run(make(), setup()), [])
        with self.assertRaises(ValueError):
            fit_h1({KEY: Profile(0, {25 * HOUR: 0.2})})(setup())
        later = [replace(b, time=b.time + HOUR) for b in setup()]
        self.assertEqual(run(self.make(), later), [])

    def test_exits(self):
        for hold, high, last in ((15, 60, 48), (720, 75, 60), (4320, 60, 60)):
            prices = [high] * 15 + [last] * (hold - 15)
            prices[-1] = last
            bars = setup() + [candle(180 + i, price) for i, price in enumerate(prices)]
            self.assertEqual(run(self.make(), bars), [
                (24 * HOUR, (*KEY, True)),
                (24 * HOUR + hold * 60, (*KEY, False)),
            ])
