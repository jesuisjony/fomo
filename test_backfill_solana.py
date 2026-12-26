import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from strategies import backfill_solana as backfill


def migration(address, created=True, v2=False):
    accounts = ["global", "authority", "mint"] + ["other"] * (6 if v2 else 5) + ["amm", address]
    migrate = dict(programId="pump", accounts=accounts, data="YQq8B6nbicx" if v2 else "T5bZvAk4s5f")
    create = dict(programId="amm", accounts=[address], data="g4xRkfehbgF")
    return dict(blockTime=100, transaction=dict(message=dict(instructions=[migrate])),
                meta=dict(innerInstructions=[dict(instructions=[create] if created else [])]))


@patch.dict(os.environ, PUMP_PROGRAM="pump")
class BackfillTests(unittest.TestCase):
    def test_requires_creation_and_deduplicates_migrations(self):
        txs = [migration("retry", False), migration("first"), migration("first"), migration("second", v2=True)]
        with patch.object(backfill, "history", return_value=txs):
            rows = list(backfill.graduations(90, 110))
        self.assertEqual([row["address"] for row in rows], ["first", "second"])

    def test_resume_inactive_pools_and_detect_damage(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(backfill, "history") as history, \
                patch.object(backfill, "candles", return_value={"15m": [], "1h": []}) as candles, \
                patch.object(backfill, "swaps") as swaps:
            root = Path(folder)
            history.return_value = [migration("first"), migration("dead")]
            swaps.side_effect = [[dict(time=101, side="buy", participant="digest")], OSError(), []]
            with self.assertRaises(OSError):
                backfill.collect(root, 90, 110, 120)
            target = root / "90-110-120-604800"
            self.assertFalse((target / "SHA256SUMS").exists())
            result = backfill.collect(root, 90, 110, 120)
            self.assertEqual(result["pools"], 2)
            self.assertEqual(backfill.collect(root, 90, 110, 120), result)
            history.assert_called_once()
            self.assertEqual(candles.call_count, 3)
            activity = json.loads((target / "activity.json").read_text())
            self.assertEqual(activity, dict(start=90, end=120, events=[
                dict(time=101, chain="solana", token="mint", label="digest", buy=True)
            ]))
            shard = target / "pool-1.jsonl"
            self.assertEqual(json.loads(shard.read_text())["trades"], [])
            shard.write_text("{}\n")
            with self.assertRaisesRegex(ValueError, "Manifest mismatch"):
                backfill.collect(root, 90, 110, 120)

    def test_reject_checkout(self):
        with self.assertRaises(ValueError):
            backfill.collect(Path(__file__).resolve().parent, 90, 110, 120)
