import unittest
from dataclasses import replace

from strategies.data import Bar
from strategies.engine import simulate


def candle(minute, price=1, token="A", chain="base", liquidity=1e20, fee=0, gas=0):
    return Bar(chain, token, minute * 60, price, price, price, price, 1, liquidity, fee, gas)


BUY = (60, "base", "A", True)
SELL = (180, "base", "A", False)


class SimulationTests(unittest.TestCase):
    def test_delay_applies_to_both_fills_after_signal_close(self):
        bars = [candle(i, p) for i, p in enumerate([1, 1, 2, 2, 4, 1, 4, 1, 2, 8])]
        fast = simulate(bars, [BUY, SELL], 0, 600, 60)
        slow = simulate(bars, [BUY, SELL], 0, 600, 300)
        self.assertAlmostEqual(fast.equity[-1], 4 / 3)
        self.assertAlmostEqual(slow.equity[-1], 5 / 6)
        self.assertAlmostEqual(slow.drawdown, 0.25)

    def test_three_equal_slots_across_chains(self):
        keys = [("base", "A"), ("base", "B"), ("solana", "A"), ("solana", "C")]
        bars = [candle(i, token=t, chain=c) for c, t in keys for i in range(3)]
        bars += [candle(3, 2, t, c) for c, t in keys]
        buys = [(60, c, t, True) for c, t in reversed(keys)]
        result = simulate(bars, buys + [BUY], 0, 240, 60)
        self.assertEqual([trade[:2] for trade in result.trades], keys[:3])
        for _, _, pnl in result.trades:
            self.assertAlmostEqual(pnl, 1 / 3)
        self.assertAlmostEqual(result.equity[-1], 2)

    def test_round_trip_costs_and_depth_at_each_fill(self):
        bars = [candle(i) for i in range(5)]
        bars[2] = candle(2, liquidity=6, fee=100, gas=20)
        bars[4] = candle(4, liquidity=3, fee=50, gas=10)
        result = simulate(bars, [BUY, SELL], 0, 300, 60)
        incoming = (1 / 3) * 0.99 * 0.998
        tokens = 3 - 9 / (3 + incoming)
        outgoing = tokens * 0.995 * 0.999
        received = 1.5 - 2.25 / (1.5 + outgoing)
        self.assertAlmostEqual(result.trades[0][2], received - 1 / 3)
        self.assertAlmostEqual(result.equity[-1], 2 / 3 + received)

    def test_observed_dead_pool_writes_off_position_before_recovery(self):
        for loss in (replace(candle(3), open=0), candle(3, liquidity=0),
                     replace(candle(3), close=0, low=0)):
            bars = [candle(i) for i in range(3)] + [loss, candle(4, 10)]
            result = simulate(bars, [BUY, SELL], 0, 300, 60)
            self.assertEqual(result.trades, (("base", "A", -1 / 3),))
            self.assertAlmostEqual(result.drawdown, 1 / 3)
            self.assertAlmostEqual(result.equity[-1], 2 / 3)
            self.assertEqual(result.audit["confirmed_losses"], 1)
            self.assertEqual(result.realized, result.trades)

    def test_quiet_boundary_carries_last_close_and_costs_even_when_stale(self):
        bars = [candle(0), candle(1), replace(candle(2, 2, liquidity=4, fee=100), close=1.5)]
        for quiet in (1, 6):
            padding = [replace(candle(i, 9, liquidity=0), volume=0) for i in range(3, 3 + quiet)]
            for gap in ([], padding):
                result = simulate(bars + gap, [BUY], 0, (3 + quiet) * 60, 0)
                net = 1.5 / 3 * 0.99
                self.assertAlmostEqual(result.equity[-1], 2 / 3 + net / (1 + net / 2))
                self.assertEqual(result.drawdown, 0)
                self.assertEqual(result.audit["marks"], 1)
                self.assertEqual(result.audit["unknown_exits"], 0)
                self.assertEqual(result.realized, ())

    def test_five_quiet_minutes_allow_later_strategy_exit(self):
        bars = [candle(0), candle(1), candle(7, 2), candle(13, 2), candle(14, 3)]
        result = simulate(bars, [BUY, (840, "base", "A", False)], 0, 900, 0)
        self.assertAlmostEqual(result.realized[0][2], 2 / 3)
        self.assertEqual(result.audit["stale_exits"], 0)
        self.assertEqual(result.drawdown, 0)

    def test_six_quiet_minutes_force_sale_on_first_trade_after_costs(self):
        bars = [candle(0), candle(1), replace(candle(8, 2, fee=100, liquidity=4), low=1, close=1.5), candle(9, 9)]
        for gap in ([], [replace(candle(i), volume=0) for i in range(2, 8)]):
            for adverse, price in ((False, 2), (True, 1)):
                result = simulate(bars + gap, [BUY], 0, 600, 0, adverse=adverse)
                net = price / 3 * 0.99
                self.assertEqual(result.audit["stale_exits"], 1)
                self.assertEqual(len(result.realized), 1)
                self.assertAlmostEqual(result.realized[0][2], net / (1 + net / 2) - 1 / 3)

    def test_no_fills_cross_window_or_use_missing_signal_bars(self):
        bars = [candle(0), candle(2), candle(3)]
        signals = [BUY, (120, "base", "A", True), (180, "base", "A", True)]
        result = simulate(bars, signals, 60, 240, 60)
        self.assertEqual(result.trades, ())
        self.assertEqual(simulate([], [], 0, 86460, 60).equity, (1, 1, 1))
