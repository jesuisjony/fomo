import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from research.sprint.h1 import run
from strategies.data import Pool, fetch
from strategies.engine import DAY


class ReplayTest(unittest.TestCase):
    def test_replay_retains_failed_pools_and_checks_history(self):
        pools = []
        rows = []
        for start in (0, 30 * DAY):
            for chain in ("solana", "base"):
                label = chain + str(start)
                pools.append(Pool(chain, label, label, 30, 1, {start: 100, start + DAY + 600: 0},
                                  verified_dead=(start + DAY + 600,)))
                rows.append([[start + 21 * 3600 + i * 60, *([price] * 4), 1, 100 if i < 190 else 0]
                             for i, price in enumerate([100] * 60 + [50] * 60 + [60] * 71)])
        cohort = dict(start=0, end=60 * DAY, pools=[
            dict(vars(p), graduated=min(p.liquidity), concentration={0: 0.2}) for p in pools
        ])
        with tempfile.TemporaryDirectory() as folder:
            manifest = Path(folder) / "cohort.json"
            manifest.write_text(json.dumps(cohort))
            with patch("strategies.data._rows", side_effect=rows):
                cache = fetch(pools, 0, 60 * DAY, folder)
            report = run(manifest, cache)
            self.assertFalse(report["passed"])
            self.assertEqual(report["sha256"], cache.stem)
            for half in ("train", "test"):
                for delay in (60, 300):
                    result = report[half][delay]
                    self.assertAlmostEqual(result["net_return"], -2 / 3)
                    for chain in ("solana", "base"):
                        self.assertEqual(result["chains"][chain]["trades"], 1)
            cohort["pools"][0]["liquidity"][0] = 200
            manifest.write_text(json.dumps(cohort))
            with self.assertRaises(ValueError):
                run(manifest, cache)
