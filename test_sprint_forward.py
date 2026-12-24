import unittest

from paper_forward import sprint_forward
from strategies.data import Bar
from strategies.gate import DAY


CUTOFF = 60 * DAY


def market():
    for start in (0, CUTOFF // 2, CUTOFF):
        for minute in range(16 if start == CUTOFF else 112):
            price = 1.05 if minute % 16 >= 8 else 1
            for token in ("a", "b", "c"):
                yield Bar("base", token, start + minute * 60,
                          price, price, price, price, 1, 10000, 30, 1)


def fit(train):
    def on_close(minute):
        phase = minute[0].time // 60 % 16
        return [(b.chain, b.token, phase == 0) for b in minute if phase in (0, 8)]

    return lambda: on_close


class ForwardTests(unittest.TestCase):
    def test_no_promotion(self):
        failed = list(market()), lambda train: lambda: lambda batch: ()
        self.assertIsNone(sprint_forward({"H2": failed}, 0, CUTOFF, CUTOFF + DAY))

    def test_first_pass_tracks_only_new_bars(self):
        bars = list(market())
        candidates = {"H4": (bars, fit), "H2": (bars, fit),
                      "H1": (bars, lambda train: lambda: lambda batch: ())}
        result = sprint_forward(candidates, 0, CUTOFF, CUTOFF + DAY)
        self.assertEqual(result["hypothesis"], "H2")
        for delay in (60, 300):
            self.assertEqual(result["forward"][delay]["trades"], 3)
            self.assertGreater(result["forward"][delay]["net_return"], 0)
