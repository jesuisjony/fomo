from dataclasses import replace
from unittest import TestCase

from strategies.data import Bar
from strategies.engine import DAY, MINUTE
from strategies.h4 import Event, HOUR, fit_h4


SPLIT = 30 * DAY


def bar(t):
    return Bar("base", "TOSHI", t, 100, 100, 100, 100, 1, 10, 30, 1)


def buys(t):
    return [Event(t, "base", "TOSHI", str(i), True) for i in range(3)]


def replay(events, *, changes=None, hours=4, training=()):
    history = buys(0) + buys(DAY) + list(training)
    signal = fit_h4(history + events, 0, SPLIT)([bar(0)])()
    result = []
    for t in range(0, hours * HOUR, MINUTE):
        candle = (changes or {}).get(t, bar(SPLIT + t))
        if candle:
            for action in signal((candle,)):
                result.append((t + MINUTE, *action))
    return result


class SlowConsensus(TestCase):
    def test_entry_and_exit(self):
        events = buys(SPLIT)
        events[-1] = replace(events[-1], time=SPLIT + 4 * HOUR - 1)
        self.assertEqual(replay(events, hours=29), [
            (4 * HOUR, "base", "TOSHI", True),
            (28 * HOUR, "base", "TOSHI", False),
        ])

    def test_only_distinct_accumulators_inside_window(self):
        a, b, c = buys(SPLIT)
        for other in (b, replace(c, chain="solana"), replace(c, token="BRETT"),
                      replace(c, time=SPLIT - 1), replace(c, time=SPLIT + 4 * HOUR),
                      replace(c, label="new")):
            with self.subTest(other=other):
                self.assertEqual(replay([a, b, other]), [])
        self.assertEqual(replay([a, b, c, replace(c, time=SPLIT + 1, buy=False)]), [])

    def test_activity_filter_frozen_at_split(self):
        events = buys(SPLIT)
        self.assertEqual(replay(events, training=[replace(events[0], time=1)]), [])
        self.assertTrue(replay(events + buys(SPLIT + 1)))

    def test_transient_spike_gaps_and_liquidity(self):
        middle = bar(SPLIT + HOUR)
        self.assertTrue(replay(buys(SPLIT), changes={HOUR: replace(middle, high=115)}))
        for candle in (None, replace(middle, high=116), replace(middle, low=85),
                       replace(middle, liquidity=0)):
            with self.subTest(candle=candle):
                self.assertEqual(replay(buys(SPLIT), changes={HOUR: candle}), [])
        last = 4 * HOUR - MINUTE
        thin = replace(bar(SPLIT + last), liquidity=9)
        self.assertEqual(replay(buys(SPLIT), changes={last: thin}), [])
