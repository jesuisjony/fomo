import unittest
from dataclasses import replace

from strategies.archive_feed import _trade
from strategies.settlement import Settlement, identity, reconcile


class SettlementTests(unittest.TestCase):
    def test_private_keys_are_chain_scoped_and_leg_specific(self):
        for chain in ("base", "solana"):
            attrs = dict(kind="buy", block_timestamp="2025-01-01T00:00:00Z",
                         tx_from_address="participant", tx_hash="privateReceipt")
            a, b = [_trade(chain, dict(id=i, attributes=attrs)) for i in ("first", "second")]
            self.assertEqual(a["receipt"], b["receipt"])
            self.assertNotEqual(a["leg"], b["leg"])
            self.assertNotIn("privateReceipt", repr(a))
            self.assertNotIn("receipt", _trade(chain, dict(attributes=attrs)))
        self.assertNotEqual(identity("base", "r", 0), identity("solana", "r", 0))

    def setUp(self):
        self.buy = Settlement("base", "actor", "in", frozenset({"a", "b"}), "asset", "cash",
                              1, 1, 2, True, True, 5, -100, 1)
        self.sell = replace(self.buy, receipt="out", legs=frozenset({"c"}), time=4, available=5,
                            token_delta=-5, quote_delta=90)
        self.expected = {"in": self.buy.legs, "out": self.sell.legs}

    def check_rows(self, rows, chain="base"):
        return reconcile(rows, self.expected, chain=chain, participant="actor",
                         token="asset", quote="cash", cutoff=6)

    def test_wallet_net_once_per_receipt_including_costs(self):
        for chain in ("base", "solana"):
            result = self.check_rows([replace(r, chain=chain) for r in (self.sell, self.buy)], chain)
            self.assertEqual(result, dict(receipts=2, cycles=1, net=-12, return_on_spend=-.12,
                                          observed_holds=(3,)))

    def test_missing_duplicate_unavailable_and_unmatched(self):
        for rows in ([self.buy], [self.buy, self.buy, self.sell], []):
            with self.assertRaises(ValueError):
                self.check_rows(rows)
        for change in (dict(chain="solana"), dict(token="other"), dict(quote="other"),
                       dict(finalized=False), dict(complete=False), dict(available=6),
                       dict(participant="other"), dict(legs=frozenset({"a"})),
                       dict(token_delta=-4), dict(token_delta=-6), dict(quote_delta=-1)):
            with self.assertRaises(ValueError):
                self.check_rows([self.buy, replace(self.sell, **change)])

    def test_private_executable_size_and_delay(self):
        from strategies.settlement import Quote, copy_cycles

        for delay in (60, 300):
            sell = replace(self.sell, time=400, available=401)
            buy_quote = Quote("base", "cash", "asset", 2 + delay, 10, 5, 1, True)
            sell_quote = Quote("base", "asset", "cash", 401 + delay, 5, 11, 1, True)

            def replay(quotes, close=sell):
                return copy_cycles([self.buy, close], self.expected, quotes, chain="base",
                                   participant="actor", token="asset", quote="cash",
                                   delay=delay, amount=10, cutoff=800)

            self.assertEqual(replay([buy_quote, sell_quote])["net"], -1)
            self.assertEqual(replay([replace(buy_quote, amount_in=9)])["unfilled"], 1)
            self.assertEqual(replay([replace(buy_quote, supported=False)])["unfilled"], 1)
            self.assertEqual(replay([buy_quote, replace(sell_quote, time=402+delay)])["unresolved"], 1)
            self.assertIsNone(replay([buy_quote])["net"])
            self.assertEqual(replay([], self.sell)["cancelled"], 1)
