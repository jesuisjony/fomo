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
    pool_accounts = [address, "config", "creator", "mint", "native"] + ["other"] * 4 + ["base", "quote"]
    create = dict(programId="amm", accounts=pool_accounts, data="g4xRkfehbgF")
    return dict(blockTime=100, transaction=dict(message=dict(instructions=[migrate])),
                meta=dict(innerInstructions=[dict(instructions=[create] if created else [])]))


@patch.dict(os.environ, PUMP_PROGRAM="pump")
class BackfillTests(unittest.TestCase):
    def test_requires_creation_and_deduplicates_migrations(self):
        txs = [migration("retry", False), migration("first"), migration("first"), migration("second", v2=True)]
        with patch.object(backfill, "history", return_value=txs):
            rows = list(backfill.graduations(90, 110))
        self.assertEqual([row["address"] for row in rows], ["first", "second"])

        self.assertEqual((rows[0]["coin_vault"], rows[0]["pc_vault"]), ("base", "quote"))

    @patch.dict(os.environ, RAYDIUM_AMM_PROGRAM="ray", PUMP_LEGACY_AUTHORITY="legacy", WRAPPED_SOL_MINT="native")
    def test_legacy_requires_authorized_native_pair_in_either_order(self):
        def init(address, coin, pc, creator="legacy", data="2"):
            accounts = ["other"] * 4 + [address] + ["other"] * 3 + [coin, pc, "left", "right"]
            return dict(programId="ray", accounts=accounts + ["other"] * 5 + [creator], data=data)

        calls = [
            init("foreign", "mint", "native", "other"),
            init("unpaired", "mint", "other"),
            init("swap", "mint", "native", data="A"),
            init("first", "mint", "native"),
            init("first", "mint", "native"),
            init("second", "native", "mint2"),
        ]
        tx = dict(blockTime=100, transaction=dict(message=dict(instructions=calls)), meta=dict(innerInstructions=[]))
        sources = {"legacy": [tx], "pump": [migration("third")]}
        with patch.object(backfill, "history", side_effect=lambda account, *_: sources[account]):
            rows = list(backfill.graduations(90, 110))
        self.assertEqual([(r["venue"], r["address"], r["mint"]) for r in rows], [
            ("raydium", "first", "mint"), ("raydium", "second", "mint2"), ("pumpswap", "third", "mint")
        ])
        self.assertEqual((rows[0]["coin_vault"], rows[0]["pc_vault"]), ("left", "right"))

    def test_discovery_inputs_isolate_checkpoints(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(backfill, "history", return_value=[]):
            root = Path(folder)
            backfill.collect(root, 90, 110, 120)
            with patch.dict(os.environ, PUMP_MIGRATION_ACCOUNT="source"):
                backfill.collect(root, 90, 110, 120)
                with patch.dict(os.environ, RAYDIUM_AMM_PROGRAM="ray"):
                    with self.assertRaises(ValueError):
                        backfill.collect(root, 90, 110, 120)
                    with patch.dict(os.environ, PUMP_LEGACY_AUTHORITY="legacy", WRAPPED_SOL_MINT="native"):
                        backfill.collect(root, 90, 110, 120)
            self.assertEqual(len(list(root.rglob("SHA256SUMS"))), 3)

    @patch.dict(os.environ, RAYDIUM_AMM_PROGRAM="ray", PUMP_LEGACY_AUTHORITY="pump", WRAPPED_SOL_MINT="native")
    def test_discovery_only_checks_every_day_and_verifies_without_observations(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(backfill, "history") as history:
            history.side_effect = [[migration("first")], [], [migration("last")]]
            result = backfill.collect(Path(folder), 90, 172900, 172900, discovery_only=True)
            self.assertEqual(result["pools"], {"pumpswap": 2, "raydium": 0})
            self.assertEqual([c.args for c in history.call_args_list], [
                ("pump", 90, 86490), ("pump", 86490, 172890), ("pump", 172890, 172900)
            ])
            target = next(Path(folder).rglob("DISCOVERY")).parent
            self.assertEqual(backfill.verify(target), result)
            self.assertFalse((target / "activity.json").exists())
            extra = target / "graduations-0.jsonl"
            extra.write_text("{}")
            with self.assertRaisesRegex(ValueError, "Discovery mismatch"):
                backfill.verify(target)
            extra.unlink()
            (target / "graduations-86490.jsonl").write_text("changed")
            with self.assertRaisesRegex(ValueError, "Discovery mismatch"):
                backfill.verify(target)

    def test_resume_inactive_pools_and_detect_damage(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(backfill, "history") as history, \
                patch.object(backfill, "candles", return_value={"15m": [], "1h": []}) as candles, \
                patch.object(backfill, "swaps") as swaps:
            root = Path(folder)
            history.return_value = [migration("first"), migration("dead")]
            swaps.side_effect = [[dict(time=101, side="buy", participant="digest")], OSError(), []]
            with self.assertRaises(OSError):
                backfill.collect(root, 90, 110, 120)
            target, = root.glob("pumpswap-*/90-110-120-604800")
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
