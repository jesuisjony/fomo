import json
import multiprocessing
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import authorization
import intent

ROW = dict(sig="event", trader="source", side="BUY", token="asset")


def attempt(state, cfg, barrier=None):
    client = Mock()
    client.swap.side_effect = RuntimeError("response lost")
    with patch.object(authorization, "STATE", state):
        if barrier:
            barrier.wait(timeout=15)
        intent.process_rows([ROW], cfg, client, mode="live")
    return client.swap.call_count


class ApprovalTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.state = Path(directory.name)
        self.cfg = dict(run_id="review", test_id="trial", expires_at=int(time.time()) + 300,
                        copy_trade_usd=1, copy_slippage_bps=0)
        self.command = intent.build_intent(ROW, self.cfg, mode="live")["command"]
        self.owner = self.new_signer("owner")
        public = self.owner.with_suffix(".pub").read_text()
        (self.state / "allowed_signers").write_text("jhonny " + public)

    def new_signer(self, name):
        path = self.state / name
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", path], check=True)
        return path

    def sign(self, signer=None, **changes):
        payload = dict(strategy="fomo", action="swap", command=self.command,
                       run_id="review", test_id="trial", expires_at=self.cfg["expires_at"])
        payload.update(changes)
        signature = subprocess.check_output(
            ["ssh-keygen", "-q", "-Y", "sign", "-f", signer or self.owner, "-n", "fomo-live"],
            input=json.dumps(payload, sort_keys=True, separators=(",", ":")).encode())
        (self.state / "approval.sig").write_bytes(signature)

    def test_scope_and_signer(self):
        self.assertEqual(attempt(self.state, self.cfg), 0)
        self.sign(self.new_signer("stranger"))
        self.assertEqual(attempt(self.state, self.cfg), 0)
        for change in [dict(strategy="lee"), dict(action="transfer"), dict(run_id="other"),
                       dict(test_id="other"), dict(expires_at=self.cfg["expires_at"] + 1),
                       dict(command=dict(self.command, sellAmount="different"))]:
            with self.subTest(change=list(change)):
                self.sign(**change)
                self.assertEqual(attempt(self.state, self.cfg), 0)
        self.sign()
        self.assertEqual(attempt(self.state, self.cfg), 1)
        self.sign(run_id="next")
        self.assertEqual(attempt(self.state, dict(self.cfg, run_id="next")), 0)
        self.sign(test_id="fresh")
        self.assertEqual(attempt(self.state, dict(self.cfg, test_id="fresh")), 1)

    def test_expiry_and_legacy_switch(self):
        self.sign()
        with patch.object(time, "time", return_value=self.cfg["expires_at"]):
            with self.assertRaises(PermissionError):
                attempt(self.state, self.cfg)
        with self.assertRaises(PermissionError):
            attempt(self.state, dict(allow_live="live"))
        client = Mock()
        intent.process_rows([ROW], dict(copy_trade_usd=1, copy_slippage_bps=0), client)
        self.assertEqual(client.swap.call_args.args[0]["mode"], "paper")

    def test_concurrent_retry_and_restart_after_lost_response(self):
        self.sign()
        context = multiprocessing.get_context("spawn")
        with context.Manager() as manager, ProcessPoolExecutor(2, mp_context=context) as pool:
            barrier = manager.Barrier(2)
            retries = [pool.submit(attempt, self.state, self.cfg, barrier) for _ in range(2)]
            self.assertEqual(sum(r.result() for r in retries), 1)
        self.assertEqual(attempt(self.state, self.cfg), 0)


if __name__ == "__main__":
    unittest.main()
