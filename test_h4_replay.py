import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from research.sprint.h4 import run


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
