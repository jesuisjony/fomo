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


if __name__ == "__main__":
    unittest.main()
