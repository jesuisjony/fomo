import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from research.sprint.h4 import run
from research.sprint.h4_exits import reconcile


class ParticipantSettlement(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.manifest = Path(folder.name) / "manifest.json"
        self.activity = self.manifest.with_name("activity.json")
        self.receipts = self.manifest.with_name("receipts.json")
        self.window = dict(start=0, end=120)
        self.manifest.write_text(json.dumps(self.window))
        self.buy = dict(time=10, chain="base", token="BRETT", label="a", buy=True)
        self.sell = dict(self.buy, time=80, buy=False)

    def audit(self, receipts=None, extra=()):
        events = [self.buy, self.sell, *extra]
        self.activity.write_text(json.dumps(dict(self.window, events=events)))
        options = {}
        if receipts is not None:
            self.receipts.write_text(json.dumps(dict(self.window, receipts=receipts)))
            options["settlements"] = self.receipts
        with patch("research.sprint.h4.replay", return_value={}):
            return run(self.manifest, self.activity, **options)["participant_settlement"]

    def test_activity_alone_never_proves_settlement(self):
        self.assertEqual(self.audit(), dict(fills=2, settled=0, coverage=0))

    def test_only_matching_confirmed_receipts_count(self):
        receipts = [
            dict(id="one", confirmed=True, event=self.buy),
            dict(id="two", confirmed=False, event=self.sell),
            dict(id="three", confirmed=True, event=dict(self.sell, label="b")),
            dict(id="four", confirmed=True, event=self.buy),
        ]
        self.assertEqual(self.audit(receipts), dict(fills=2, settled=1, coverage=0.5))
        self.assertEqual(self.audit(receipts, [self.buy]), dict(fills=3, settled=0, coverage=0))

    def test_receipt_cannot_be_reused_across_fills(self):
        with self.assertRaises(ValueError):
            self.audit([dict(id="same", confirmed=True, event=e) for e in (self.buy, self.sell)])


class ExitEvidence(TestCase):
    def test_confirmed_loss_is_already_a_realized_trade(self):
        audit = dict(fills=3, unknown_exits=1, confirmed_losses=1, marks=1,
                     gaps=0, padding=1, observed_quotes=8)
        result = reconcile(dict(trades=1, audit=audit))
        self.assertEqual(result["realized"], 1)
        self.assertEqual(result["padded_exits"], 1)

    def test_ambiguous_or_incomplete_counts_block_attribution(self):
        audit = dict(fills=1, unknown_exits=1, marks=0, gaps=1)
        with self.assertRaisesRegex(ValueError, "gaps"):
            reconcile(dict(trades=0, audit=audit))
        with self.assertRaisesRegex(ValueError, "Unreconciled"):
            reconcile(dict(trades=1, audit=audit))
