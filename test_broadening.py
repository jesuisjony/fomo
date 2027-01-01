import hashlib
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from research.sprint.broadening import END, HOUR, SPLIT, START, evaluate, replay, signals
from strategies.data import Bar
from strategies.engine import simulate


def quote(t, token, price=100, volume=1, chain="base"):
    return Bar(chain, token, t, price, price, price, price, volume, 1e9, 0, 0,
               hourly_reference=token == "ETH")


def sample(start, price=101, reference=94, surge=25):
    for hour in range(1, 194):
        t = start + hour * HOUR - 60
        last = hour == 193
        yield quote(t, "a", price if last else 100, surge if last else 1)
        yield quote(t, "b", chain="solana")
        yield quote(t, "ETH", reference if last else 100, 500)


class BroadeningTests(unittest.TestCase):
    def test_share_across_chains_excludes_reference_and_requires_full_history(self):
        now = START + 193 * HOUR
        entry, = signals(sample(START), START, SPLIT)
        self.assertEqual(entry[:3], (now, "base", "a"))
        self.assertAlmostEqual(entry[3], 2 / 3 - 1 / 2)
        for bars in (sample(START, price=100), sample(START, price=115),
                     sample(START, reference=93), sample(START, surge=0.5),
                     (b for b in sample(START) if b.token != "ETH"),
                     (b for b in sample(START) if b.time < now - HOUR)):
            self.assertEqual(list(signals(bars, START, SPLIT)), [])

    def test_previous_share_above_median_blocks_a_second_surge(self):
        now = START + 193 * HOUR
        bars = list(sample(START))
        bars.insert(-3, quote(now - HOUR - 120, "a", volume=2))
        self.assertEqual(list(signals(bars, START, SPLIT)), [])

    def test_rank_at_fill_with_an_occupied_slot(self):
        entries = [(60, "base", "a", True)]
        entries.extend((180, "base", token, True) for token in "abcd")
        bars = [quote(t, "a") for t in (0, 60)]
        bars.extend(quote(t, token) for t in (120, 240) for token in "abcd")
        ranks = {entry[:3]: rank for entry, rank in zip(entries, (0, 4, 1, 2, 3))}
        result = simulate(bars, entries, 0, 300, 60, priorities=ranks)
        self.assertEqual({token for _, token, _ in result.trades}, set("acd"))

    def test_delays_reuse_entries_in_both_flat_halves(self):
        self.assertEqual(SPLIT - START, END - SPLIT)
        bars = []
        for start in (START, SPLIT):
            bars.extend(sample(start))
            now = start + 193 * HOUR
            bars.extend(quote(now + delay, "a", price) for delay, price in
                        ((60, 100), (120, 113), (300, 100), (360, 90)))
        report = evaluate(bars)
        for half in ("train", "test"):
            self.assertEqual(report[half][60]["trades"], 1)
            self.assertAlmostEqual(report[half][60]["net_return"], 0.13 / 3)
            self.assertAlmostEqual(report[half][300]["net_return"], -0.10 / 3)
        self.assertFalse(report["passed"])

    def test_digest_and_unavailable_pool_block_scoring(self):
        with TemporaryDirectory() as folder:
            manifest = Path(folder) / "manifest.json"
            pools = [dict(chain=chain, token=token, address=token, volume_unit=1,
                          fee_bps=1, gas_bps=1)
                     for chain, token in (("base", "ETH"), ("base", "a"),
                                          ("solana", "SOL"), ("solana", "b"))]
            manifest.write_text(json.dumps(dict(start=START, end=END, pools=pools)))
            digest = hashlib.sha256(manifest.read_bytes()).hexdigest()
            with self.assertRaisesRegex(ValueError, "checksum"):
                replay(manifest, "wrong")
            with patch("strategies.data._rows", side_effect=ValueError("No candles")):
                report = replay(manifest, digest)
            self.assertNotIn("results", report)
            self.assertEqual(report["coverage"]["base"]["unavailable"], 2)
            self.assertNotIn("address", json.dumps(report))
