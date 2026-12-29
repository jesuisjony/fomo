import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

from scripts import c1_paper as r
from scripts.c1_paper import H

POOL = dict(fee_bps=25, gas_bps=2)
T = 335*H
END = T+H


def bar(price, volume=5000):
    return (price, price, price, price, volume)


def fixture():
    bars = {i*H: bar(100) for i in range(336)}
    bars[T-48*H] = bar(78)
    bars[T-2*H] = bar(75)
    bars[T] = bar(76)
    return bars


class C1(unittest.TestCase):
    def test_shifted_return(self):
        bars = fixture()
        self.assertEqual(r.signal(POOL, bars, T), .25)
        bars[T-48*H], bars[T-50*H] = bar(100), bar(78)
        self.assertIsNone(r.signal(POOL, bars, T))

    def test_guards(self):
        for k, row in [(T, bar(75.7)), (T, bar(76, 0)), (0, bar(220)),
                       (T-2*H, None), (0, None)]:
            bars = fixture()
            if row:
                bars[k] = row
            else:
                del bars[k]
            self.assertIsNone(r.signal(POOL, bars, T))
        bars = fixture()
        self.assertIsNone(r.signal(dict(POOL, fee_bps=31), bars, T))
        for i in range(1, 6):
            del bars[T-(i+2)*H]
        self.assertIsNone(r.signal(POOL, bars, T))

    def setUp(self):
        self.s = r.initial()
        self.b = fixture()

    def step(self, hour, price):
        return r.process(self.s, {"a": POOL}, {"a": self.b}, hour,
                         lambda pool, h: (price, h+120))

    def test_stop_accounting(self):
        def net(x):
            after = x * .9998 * .9975
            return after / (1 + 2 * after / 120000)

        self.step(END, 80)
        qty = net(1/3)/80
        self.assertAlmostEqual(self.s["positions"]["a"]["qty"], qty)
        self.assertAlmostEqual(self.s["equity"], 2/3+net(qty*80))
        self.b[END] = bar(72)
        self.assertEqual(self.step(END+H, 71)[0]["reason"], "SL")
        self.assertAlmostEqual(self.s["equity"], 2/3+net(qty*71))
        self.assertAlmostEqual(self.s["metrics"]["realized"], net(qty*71)-1/3)
        until = END+169*H
        self.assertEqual(self.s["cooldowns"]["a"], until)
        for h in (until-H, until):
            self.b = {k+h-END: v for k,v in fixture().items()}
            self.assertEqual(bool(self.step(h, 80)), h == until)

    def test_exits(self):
        for hours, close, reason in [(1, 90, "TP"), (23, 80, None), (24, 80, "TIME")]:
            self.s = r.initial()
            self.step(END, 80)
            self.b[END+(hours-1)*H] = bar(close)
            events = self.step(END+hours*H, close)
            self.assertEqual(events[0]["reason"] if events else None, reason)
            self.assertFalse(self.s["cooldowns"])

    def test_slots_and_rank(self):
        pools = dict.fromkeys("abcd", POOL)
        data = {k: fixture() for k in pools}
        data["d"][T-50*H] = bar(120)
        r.process(self.s, pools, data, END, lambda p,h: (80, h))
        self.assertEqual(list(self.s["positions"]), ["d", "a", "b"])
        for pos in self.s["positions"].values():
            self.assertAlmostEqual(pos["basis"], 1/3)

    def test_delays(self):
        self.step(END, 80)
        with patch.object(r.time, "time", return_value=END+120), \
             patch.object(r.time, "sleep") as sleep, patch.object(r, "save") as save, \
             patch.object(r, "live", side_effect=[(81, END+180), (82, END+420)]):
            r.checks(self.s, {"a": POOL})
            self.assertEqual([c.args[0] for c in sleep.call_args_list], [60, 300])
            self.assertEqual([c.args[1][0]["price"] for c in save.call_args_list], [81, 82])
            self.assertEqual(self.s["metrics"]["entries"], 1)


class Migration(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.state = self.root / "state.json"
        self.ledger = self.root / "ledger.jsonl"
        self.roster = json.dumps([
            dict(POOL, token=f"private{i}", chain="test", address=f"pool{i}")
            for i in range(47)
        ])
        self.env = dict(FOMO_C1_DIR=directory.name, FOMO_C1_REQUIRE_STATE="1")

    def once(self, **env):
        result = subprocess.run([sys.executable, r.__file__, "--once"],
                                env={**self.env, **env}, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("private", result.stdout + result.stderr)
        self.assertNotIn("pool0", result.stdout + result.stderr)
        return result.stderr

    def test_configuration(self):
        self.assertIn("FOMO_C1_ROSTER", self.once())
        self.once(FOMO_C1_ROSTER_JSON="private")
        self.once(FOMO_C1_ROSTER_JSON=self.roster)
        self.assertFalse(self.state.exists())
        self.assertFalse(self.ledger.exists())
        self.assertTrue((self.root / ".lock").exists())
        self.state.write_text(json.dumps(dict(r.initial(), last_hour=T)))
        self.once(FOMO_C1_ROSTER_JSON=self.roster)
        self.assertFalse(self.ledger.exists())

    def test_continue_and_retry(self):
        state = dict(r.initial(), last_hour=T, fresh=47, fetched=47)
        state["metrics"]["hours"] = 12
        self.state.write_text(json.dumps(state))
        prefix = json.dumps(dict(kind="heartbeat", hour=T)) + "\n"
        self.ledger.write_text(prefix)
        path = self.root / "private.json"
        path.write_text(self.roster)
        with patch.object(r, "ROOT", self.root), patch.dict(os.environ, self.env, clear=True), \
                patch.object(r.time, "time", return_value=END+180), \
                patch.object(r, "fetch", return_value={T: bar(100)}):
            os.environ["FOMO_C1_ROSTER"] = str(path)
            r.cycle()
            saved = self.state.read_bytes()
            ledger = self.ledger.read_text()
            self.assertTrue(ledger.startswith(prefix))
            self.assertEqual(json.loads(ledger[len(prefix):])["hour"], END)
            self.assertEqual(json.loads(saved)["metrics"]["hours"], 13)
            del os.environ["FOMO_C1_ROSTER"]
            os.environ["FOMO_C1_ROSTER_JSON"] = self.roster
            r.cycle()
            self.assertEqual(self.state.read_bytes(), saved)
            self.assertEqual(self.ledger.read_text(), ledger)


if __name__ == "__main__":
    unittest.main()
