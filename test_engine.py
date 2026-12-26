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
        self.assertEqual(slow.coverage["cancelled"], 1)
        self.assertEqual(slow.equity[-1], 1)
        slow = simulate(bars, [BUY, (420, "base", "A", False)], 0, 600, 300)
        self.assertAlmostEqual(slow.equity[-1], 4 / 3)
        self.assertEqual(len(slow.marks), 1)
        self.assertAlmostEqual(slow.drawdown, 0.25)
        bars = bars[:9] + [candle(i, 2) for i in range(9, 13)]
        slow = simulate(bars, [BUY, (420, "base", "A", False)], 0, 780, 300)
        self.assertAlmostEqual(slow.equity[-1], 5 / 6)
        self.assertEqual(len(slow.trades), 1)

    def test_three_equal_slots_across_chains(self):
        keys = [("base", "A"), ("base", "B"), ("solana", "A"), ("solana", "C")]
        bars = [candle(i, token=t, chain=c) for c, t in keys for i in range(3)]
        bars += [candle(3, 2, t, c) for c, t in keys]
        buys = [(60, c, t, True) for c, t in reversed(keys)]
        result = simulate(bars, buys + [BUY], 0, 240, 60)
        self.assertEqual(result.trades, ())
        self.assertEqual([trade[:2] for trade in result.marks], keys[:3])
        for _, _, pnl in result.marks:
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

    def test_only_confirmed_dead_pool_writes_off_position_before_recovery(self):
        for loss in ([], [candle(3, liquidity=0)], [replace(candle(3), close=0, low=0)]):
            bars = [candle(i) for i in range(3)] + loss + [candle(4, 10)]
            result = simulate(bars, [BUY, SELL], 0, 300, 60)
            self.assertEqual(len(result.trades), 1)
            self.assertAlmostEqual(result.trades[0][2], 3)
            self.assertIsNone(result.drawdown)
            self.assertEqual(result.coverage["missing_marks"], 1)
            bars = bars[:3] + [replace(candle(3, liquidity=0), source="dead"), candle(4, 10)]
            result = simulate(bars, [BUY, SELL], 0, 300, 60)
            self.assertEqual(result.coverage["write_offs"], 1)
            self.assertEqual(result.trades, (("base", "A", -1 / 3),))
            self.assertAlmostEqual(result.drawdown, 1 / 3)
            self.assertAlmostEqual(result.equity[-1], 2 / 3)

    def test_no_fills_cross_window_or_use_missing_signal_bars(self):
        bars = [candle(0), candle(2), candle(3)]
        signals = [BUY, (120, "base", "A", True), (180, "base", "A", True)]
        result = simulate(bars, signals, 60, 240, 60)
        self.assertEqual(result.trades, ())
        self.assertEqual(simulate([], [], 0, 86460, 60).equity, (1, 1, 1))


class SparseExecutionTests(unittest.TestCase):
    def test_padded_reproduction_and_exact_delay(self):
        from strategies.data import _volume_rows
        for delay in (60, 300):
            end = delay + 180
            raw = {0: (1, 1, 1, 1, 1000, 0), end - 60: (2, 2, 2, 2, 1000, 0)}
            bars = [Bar("solana", "fixture", *row, 0, 0) for row in _volume_rows(raw, end, 1)]
            for adverse in (False, True):
                result = simulate(bars, [(60, "solana", "fixture", True)], 0, end, delay, adverse=adverse)
                self.assertEqual(result.coverage["unfilled"], 1)
                self.assertEqual(result.equity[-1], 1)
                self.assertFalse(result.trades or result.marks)
            due = 1 + delay // 60
            for source in ("unknown", "padded", "reference", None):
                bars = [candle(i) for i in range(due)] + [candle(due + 1, 2)]
                if source:
                    bars.append(replace(candle(due), source=source))
                result = simulate(bars, [BUY], 0, end, delay, adverse=True)
                self.assertEqual(result.coverage["unsupported_entry"], 1)
                self.assertEqual(result.coverage["absent_minutes"], int(source is None))
                if source:
                    self.assertEqual(result.coverage["bars_" + source], 1)
                self.assertEqual(result.equity[-1], 1)

    def test_exit_gap_has_no_imputed_sale_or_delayed_retry(self):
        from strategies.gate import metrics, promotion
        for delay in (60, 300):
            close = 120 + delay
            due = close + delay
            events = [BUY, (close, "base", "A", False)]
            bars = [candle(i) for i in range(due // 60)]
            result = simulate(bars, events, 0, due + 60, delay, adverse=True)
            self.assertIsNone(result.equity[-1])
            self.assertEqual(result.coverage["unresolved"], 1)
            self.assertEqual(result.coverage["missed_exits"], 1)
            report = metrics(result)
            self.assertFalse(promotion(report, report, report)["passed"])
            bars.append(candle(due // 60 + 1, 2))
            result = simulate(bars, events, 0, due + 120, delay, adverse=True)
            self.assertFalse(result.trades)
            self.assertEqual(result.coverage["terminal_marks"], 1)
            self.assertEqual(result.coverage["unresolved"], 1)
            self.assertFalse(metrics(result)["eligible"])

    def test_cancellation_before_or_at_fill(self):
        for delay in (60, 300):
            for exit_time in (120, 60 + delay):
                events = [(exit_time, "base", "A", False), BUY]
                result = simulate([candle(i) for i in range(14)], events, 0, 840, delay)
                self.assertEqual(result.coverage["cancelled"], 1)
                self.assertEqual(result.coverage["unfilled"], 0)
                self.assertEqual(result.equity[-1], 1)

    def test_missing_terminal_quote_is_unknown(self):
        result = simulate([candle(0), candle(1)], [BUY], 0, 180, 0)
        self.assertEqual(result.coverage["unresolved"], 1)
        self.assertIsNone(result.equity[-1])
        self.assertFalse(result.trades or result.marks)
