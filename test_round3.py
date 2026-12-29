import unittest
from dataclasses import replace

from research.sprint.round3 import compare, recent
from strategies.data import Bar
from strategies.gate import DAY


class Continuity(unittest.TestCase):
    bar = Bar("base", "a", 0, 1, 1, 1, 1, 1, 10, 0, 0)
    entry = ("base", "a", True)
    exit = ("base", "a", False)

    def test_only_consecutive_active_pool_minutes_admit_entries(self):
        for first in (self.bar, replace(self.bar, time=-60), replace(self.bar, volume=0),
                      replace(self.bar, volume=0, observed_zero=True), replace(self.bar, token="b"),
                      replace(self.bar, chain="solana"), replace(self.bar, hourly_reference=True)):
            step = recent(lambda: lambda minute: [self.entry, self.exit])
            self.assertEqual(step([first]), [self.exit])
            expected = [self.entry, self.exit] if first == self.bar else [self.exit]
            self.assertEqual(step([replace(self.bar, time=60)]), expected)
            self.assertEqual(step([replace(self.bar, time=120, volume=0)]), [self.exit])

    def test_no_exposure_cannot_prove_improvement(self):
        split = 30 * DAY
        bars = [replace(self.bar, time=t) for t in (split - 60, split, split + 120, split + 360)]
        report = compare(bars, 0, split * 2, lambda _: lambda: lambda m: [self.entry])
        for delay in (60, 300):
            baseline = report["baseline"]["test"][delay]
            self.assertEqual(baseline["unknown_rate"], 0)
            self.assertEqual(baseline["audit"]["marks"], 1)
            self.assertEqual(baseline["trades"], 0)
            self.assertIsNone(report["filtered"]["test"][delay]["unknown_rate"])
        self.assertIsNone(report["supported"])


if __name__ == "__main__":
    import json
    from research.sprint.round3 import fit_h2, fit_h3, fit_h5

    bars = [replace(Continuity.bar, time=start + t) for start in (0, 30 * DAY)
            for t in range(0, 2 * DAY, 60)]
    for name, fit in (("H2", fit_h2), ("H3", fit_h3), ("H5", fit_h5)):
        print(json.dumps({name: compare(bars, 0, 60 * DAY, fit, adverse=name == "H3")},
                         sort_keys=True, allow_nan=False))
