import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import intent

BUY = dict(sig="event", trader="source", token="asset", side="BUY")
USDC = intent.SOLANA_QUOTE_ASSETS["USDC"]["address"]


def result(state, tx="signature", bought="asset", credit="17", sold=USDC, debit="-2000000"):
    changes = [{"address": bought, "delta": credit}, {"address": sold, "delta": debit}]
    outcome = dict(chainKey="solana", tx=tx, state=state, delta=dict(tokenChanges=changes))
    return dict(status="paper_fill", fill={"buy": {"amount": "99"}, "sell": {"amount": "99"}}, outcome=outcome)


class SpotTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.log = Path(directory.name) / "intent_log.jsonl"
        self.cfg = dict(run_id="review", test_id="trial", expires_at=int(time.time()) + 300,
                        copy_trade_usd=1, copy_slippage_bps=0)
        self.client = Mock()
        approval = patch.object(intent, "consume_approval")
        self.approve = approval.start()
        self.addCleanup(approval.stop)

    def process(self, rows):
        return intent.process_rows(rows, self.cfg, self.client, "live", self.log)["summary"]["source"]

    def test_only_confirmed_changes_affect_fifo(self):
        self.client.swap.side_effect = [
            result("confirmed"),
            result("confirmed", "exit", USDC, "3000000", "asset", "-17"),
        ]
        summary = self.process([BUY, dict(BUY, sig="exit", side="SELL")])
        self.assertEqual(summary["realized"], 1)
        self.assertEqual(summary["open_positions"], {})
        self.assertEqual(self.client.swap.call_args.args[0]["sellAmount"], "17")
        self.assertEqual(intent.reconcile_pending(self.log, self.client)["summary"]["source"], summary)
        self.client.verify_tx.assert_not_called()

    def test_restart_verifies_only_pending_and_never_resends(self):
        states = ["held", "submitted", "reverted", "delayed"]
        rows = [dict(BUY, sig=s) for s in states]
        self.client.swap.side_effect = [result(s, s) for s in states]
        self.assertEqual(self.process(rows)["fills"], 0)
        self.client = Mock()
        self.approve.reset_mock()
        self.client.verify_tx.side_effect = [
            TimeoutError(), result("confirmed", "wrong"),
            result("confirmed", "submitted"), result("reverted", "delayed"),
        ]
        self.assertEqual(self.process(rows)["fills"], 0)
        summary = intent.reconcile_pending(self.log, self.client)["summary"]["source"]
        self.assertEqual(summary["open_positions"], {"asset": {"amount_raw": 17, "cost": 2}})
        self.assertEqual(self.process(rows), summary)
        self.assertEqual([c.args for c in self.client.verify_tx.call_args_list],
                         [("solana", "submitted"), ("solana", "delayed")] * 2)
        self.client.swap.assert_not_called()
        self.approve.assert_not_called()

    def test_replay_uses_outcome_even_if_cached_fill_disagrees(self):
        self.client.swap.return_value = result("confirmed")
        self.process([BUY])
        record = intent.read_rows(self.log)[0]
        record["outcome"]["state"] = "held"
        self.log.write_text(json.dumps(record) + "\n")
        self.assertEqual(self.process([BUY])["fills"], 0)
        self.client.verify_tx.assert_not_called()
        self.client.swap.assert_called_once()

    def test_replay_preserves_sol_sale_valuation(self):
        self.cfg["sol_usd"] = 10
        sale = result("confirmed", "exit", intent.SOL_MINT, "300000000", "asset", "-17")
        self.client.swap.side_effect = [result("confirmed"), sale]
        summary = self.process([BUY, dict(BUY, sig="exit", side="SELL", quote="SOL")])
        self.assertEqual(summary["realized"], 1)
        self.assertEqual(intent.reconcile_pending(self.log, self.client)["summary"]["source"], summary)

    def test_missing_or_wrong_changes_never_use_reported_fill(self):
        replies = [result("confirmed", bought="intermediate"), result("confirmed", debit="1"),
                   result("confirmed", credit="1.5"), result("confirmed"), result("confirmed")]
        del replies[-2]["outcome"]["delta"]
        del replies[-1]["outcome"]
        self.client.swap.side_effect = replies
        self.assertEqual(self.process([dict(BUY, sig=str(i)) for i in range(len(replies))])["fills"], 0)

    def test_native_sol_and_duplicate_transaction(self):
        self.cfg["sol_usd"] = 10
        reply = result("confirmed")
        delta = reply["outcome"]["delta"]
        delta["tokenChanges"].pop()
        delta["nativeChange"] = {"delta": "-200000000"}
        self.client.swap.return_value = reply
        rows = [dict(BUY, quote="SOL", sig=s) for s in ("first", "second")]
        self.assertEqual(self.process(rows)["open_positions"], {"asset": {"amount_raw": 17, "cost": 2}})
        self.assertEqual(self.process(rows)["fills"], 1)
        self.assertEqual(self.client.swap.call_count, 2)


if __name__ == "__main__":
    unittest.main()
