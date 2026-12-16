import unittest
from paper_replay import metrics, replay


class ReplayTest(unittest.TestCase):
    def test_prior_flow_only(self):
        buy = [None, 1, None, None, 1, 1, None, None, None, 1]
        sell = [None, 1, None, None, 2, 1, None, None, None, 0]
        self.assertEqual(list(replay("spot", [buy, sell, buy], [0]*3)), [1])

    def test_short_receives_funding_and_long_pays(self):
        down = [None, 2, None, None, 1]
        up = [None, 1, None, None, 2]
        self.assertEqual(list(replay("futures", [down, up, down], [0, .25, .25])),
                         [-.75, -.75])

    def test_compounding_and_peak(self):
        self.assertEqual(metrics([1, -.5]), (.5, .5, 0))
        with self.assertRaises(ValueError):
            metrics([])




class CalendarTest(unittest.TestCase):
    def test_idle_days_and_flat_trades(self):
        from paper_statistics import daily_statistics

        result = daily_statistics([None, .02, -.01, 0])
        self.assertEqual(result["completed"], 3)
        self.assertAlmostEqual(result["expectancy"], .01 / 3)
        self.assertEqual(result["profit_factor"], 2)
        self.assertAlmostEqual(result["sortino"], 365 ** .5 / 2)
        self.assertIsNone(daily_statistics([0])["sharpe"])
        with self.assertRaises(ValueError):
            daily_statistics([float("nan")])




class InputTest(unittest.TestCase):
    def test_invalid_rows_cannot_silently_remove_days(self):
        bar = [None, 1, None, None, 1, 1, None, None, None, 0]
        for funding in ([0], [0, 0, 0], [0, float("nan")]):
            with self.assertRaises(ValueError):
                list(replay("spot", [bar, bar], funding))
        for column, value in [(1, 0), (4, float("nan")), (5, float("inf")), (9, 2)]:
            bad = bar.copy()
            bad[column] = value
            with self.assertRaises(ValueError):
                list(replay("spot", [bad, bar], [0, 0]))

    def test_cost_sensitivity_includes_flat_trades_and_preserves_idle_days(self):
        from paper_statistics import cost_sensitivity, daily_statistics

        gross = [None, .1, 0, -.1]
        base, stress = cost_sensitivity(iter(gross), [0, .01])
        self.assertEqual(base["completed"], 3)
        self.assertAlmostEqual(stress["pnl"], 1.09 * .99 * .89 - 1)
        self.assertAlmostEqual(stress["sharpe"], daily_statistics([None, .09, -.01, -.11])["sharpe"])
        self.assertEqual(gross, [None, .1, 0, -.1])
        for cost in (-1, float("nan"), float("inf"), 1):
            with self.assertRaises(ValueError):
                cost_sensitivity(gross, [cost])


if __name__ == "__main__":
    unittest.main()


class CalendarTests(unittest.TestCase):
    def test_explicit_idle_days_and_leap_day(self):
        from datetime import date
        from paper_statistics import dated_sensitivity, cost_sensitivity

        start, leap, end = date(2024, 2, 28), date(2024, 2, 29), date(2024, 3, 1)
        rows = [(start, 0.), (leap, None), (end, -.01)]
        self.assertEqual(dated_sensitivity(start, end, iter(rows), [0]),
                         cost_sensitivity([0., None, -.01], [0]))
        for bad in [rows[::2], rows[:-1], rows + rows[-1:], rows[::-1],
                    [(start, False)] + rows[1:]]:
            with self.assertRaises(ValueError):
                dated_sensitivity(start, end, bad, [0])
