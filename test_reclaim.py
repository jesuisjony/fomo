import hashlib
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from research.sprint.reclaim import END, EXITS, HOUR, SPLIT, START, evaluate, replay, signals
from strategies.data import Bar
from strategies.engine import DAY, simulate


def quote(time, price=100, volume=4):
    return Bar("base", "sample", time, price, price, price, price, volume, 1e9, 0, 0)


def breakdown(start, low=99):
    history = [quote(start + hour * HOUR - 60) for hour in range(1, 169)]
    return history + [quote(start + 169 * HOUR - 60, low)]


class ReclaimTests(unittest.TestCase):
    def test_strict_low_and_inclusive_reclaim_deadline_price_and_volume(self):
        for low, hours, price, volume, expected in (
            (99, 24, 102, 4, True),
            (100, 1, 102, 4, False),
            (99, 25, 102, 4, False),
            (99, 1, 101.99, 4, False),
            (99, 1, 102, 3, False),
        ):
            with self.subTest(low=low, hours=hours, price=price, volume=volume):
                close = (169 + hours) * HOUR
                bars = breakdown(0, low) + [quote(close - 60, price, volume)]
                entries = [(close, "base", "sample", True)] if expected else []
                self.assertEqual(list(signals(bars, 0)), entries)

    def test_reclaim_uses_hour_volume_and_fires_once(self):
        close = 170 * HOUR
        bars = breakdown(0) + [
            quote(close - 120, 101, 2), quote(close - 60, 102, 2),
            quote(close + HOUR - 60, 103),
        ]
        self.assertEqual(list(signals(bars, 0)), [(close, "base", "sample", True)])

    def test_both_halves_enter_on_delayed_quote(self):
        bars = []
        for start in (START, SPLIT):
            close = start + 170 * HOUR
            bars.extend(breakdown(start))
            bars.extend([
                quote(close - 60, 102), quote(close, 200),
                quote(close + 60), quote(close + 120, 115),
                quote(close + 300), quote(close + 360, 92),
            ])
        report = evaluate(bars)
        for half in ("train", "test"):
            self.assertEqual(report[half][60]["trades"], 1)
            self.assertEqual(report[half][300]["trades"], 1)
            self.assertAlmostEqual(report[half][60]["net_return"], 0.15 / 3)
            self.assertAlmostEqual(report[half][300]["net_return"], -0.08 / 3)
        self.assertFalse(report["passed"])

    def test_stop_blocks_fills_until_seven_days_after_exit(self):
        expiry = 180 + 7 * DAY
        bars = [quote(0), quote(120), quote(180, 92), quote(240),
                quote(expiry - 180), quote(expiry - 120), quote(expiry - 60, 80), quote(expiry)]
        orders = [(t, "base", "sample", True) for t in (60, 180, expiry - 120, expiry - 60)]
        result = simulate(bars, orders, 0, expiry + 60, 60, exits=EXITS)
        self.assertEqual(result.audit["fills"], 2)
        self.assertEqual(result.audit["marks"], 1)
        self.assertEqual(len(result.realized), 1)

    def test_timeout_runs_from_fill(self):
        expiry = 360 + 72 * HOUR
        bars = [quote(0)] + [quote(t) for t in range(360, expiry, 60)] + [quote(expiry, 103)]
        result = simulate(bars, [(60, "base", "sample", True)], 0, expiry + 60, 300, exits=EXITS)
        self.assertEqual(len(result.realized), 1)
        self.assertAlmostEqual(result.equity[-1], 1.01)

    @patch("strategies.data.fetch_manifest")
    def test_manifest_checks_precede_download_and_incomplete_roster_blocks_scoring(self, fetch):
        with TemporaryDirectory() as folder:
            manifest = Path(folder) / "manifest.json"
            pools = [{"chain": "solana"}, {"chain": "base"}]
            for start, cohort in ((SPLIT, pools), (START, pools[:1]), (START, pools)):
                payload = json.dumps(dict(start=start, end=END, pools=cohort)).encode()
                manifest.write_bytes(payload)
                digest = hashlib.sha256(payload).hexdigest()
                with self.assertRaises(ValueError):
                    replay(manifest, digest if start != START or len(cohort) == 1 else "wrong")
                fetch.assert_not_called()
            fetch.return_value = Path(folder) / "snapshot.json"
            fetch.return_value.write_text(json.dumps({
                "pools": [dict(pool, unavailable="missing") for pool in pools]
            }))
            report = replay(manifest, digest)
            self.assertEqual(report["coverage"]["base"]["unavailable"], 1)
            self.assertNotIn("results", report)
