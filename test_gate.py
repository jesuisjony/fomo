import unittest

from strategies.data import Bar
from strategies.gate import DAY, evaluate, promotion


class GateTests(unittest.TestCase):
    def test_thresholds(self):
        good = dict(net_return=0.01, trades=20, top_share=0.499, drawdown=0.25)
        self.assertTrue(promotion(good, good, good)["passed"])
        for index, field, value in (
            (0, "net_return", 0),
            (1, "net_return", 0),
            (2, "net_return", 0),
            (1, "trades", 19),
            (1, "top_share", 0.5),
            (1, "top_share", None),
            (1, "drawdown", 0.251),
        ):
            with self.subTest(index=index, field=field):
                cases = [good] * 3
                cases[index] = dict(good, **{field: value})
                self.assertFalse(promotion(*cases)["passed"])

    def test_window(self):
        for days in (59, 91):
            with self.assertRaisesRegex(ValueError, "60 to 90"):
                evaluate([], 0, days * DAY, None)

    def test_frozen_strategy(self):
        bars = []
        for half in (0, 30 * DAY):
            for minute in range(7 * 16):
                price = 1.05 if minute % 16 >= 8 else 1
                for chain, token in (("solana", "a"), ("base", "a"), ("base", "b")):
                    bars.append(Bar(chain, token, half + minute * 60,
                                    price, price, price, price, 1, 10000, 30, 1))

        fits = []

        def fit(sample):
            fits.append(max(b.time for b in sample))

            def on_close(batch):
                phase = batch[0].time // 60 % 16
                return [(b.chain, b.token, phase == 0) for b in batch if phase in (0, 8)]

            return lambda: on_close

        report = evaluate(reversed(bars), 0, 60 * DAY, fit)
        self.assertEqual(fits, [111 * 60])
        self.assertTrue(report["passed"])
        for delay in (60, 300):
            test = report["test"][delay]
            self.assertEqual(test["trades"], 21)
            self.assertEqual(test["chains"]["base"]["trades"], 14)
            self.assertEqual(test["chains"]["solana"]["trades"], 7)
            self.assertAlmostEqual(test["top_share"], 1 / 3)
            self.assertEqual(test["win_rate"], 1)
            self.assertGreater(test["sharpe"], 0)
