import hashlib
import io
import json
import os
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from strategies.solana_history import history, swaps


def page(rows, cursor=None):
    result = dict(data=rows, paginationToken=cursor)
    return io.BytesIO(json.dumps(dict(result=result)).encode())


def transaction(signature, timestamp, failed=False):
    buy = dict(programId="amm", accounts=["pool", "buyer", "config", "mint"], data="J4mKiQqJzCZ")
    sell = dict(programId="amm", accounts=["pool", "seller", "config", "mint"], data="9gVynCQsA1A")
    message = dict(instructions=[buy, dict(buy, programId="other")])
    inner = [dict(instructions=[sell, dict(sell, accounts=["other", "buyer", "config", "mint"])])]
    return dict(transaction=dict(signatures=[signature], message=message), blockTime=timestamp,
                meta=dict(err="failed" if failed else None, innerInstructions=inner))


@patch.dict(os.environ, HELIUS_API_KEY="placeholder")
@patch("strategies.solana_history.time.sleep")
@patch("strategies.solana_history.urlopen")
class HistoryTest(unittest.TestCase):
    def test_paged_activity(self, fetch, sleep):
        tx = transaction("first", 100)
        fetch.side_effect = [
            page([tx, transaction("failed", 101, True)], "next"),
            page([tx, transaction("last", 102), transaction("outside", 103)]),
        ]
        pool = dict(program="amm", address="pool", mint="mint")
        self.assertEqual(list(swaps(pool, 100, 103)), [
            dict(time=t, side=side, participant=hashlib.sha256(f"solana:{user}".encode()).hexdigest())
            for t in (100, 102) for side, user in (("buy", "buyer"), ("sell", "seller"))
        ])
        options = json.loads(fetch.call_args.args[0].data)["params"][1]
        self.assertEqual(options["paginationToken"], "next")
        self.assertEqual(options["filters"]["blockTime"], dict(gte=100, lt=103))

    def test_rate_limit(self, fetch, sleep):
        limited = HTTPError("endpoint", 429, "busy", {}, None)
        fetch.side_effect = [limited, limited, page([])]
        self.assertEqual(list(history("pool", 100, 103)), [])
        self.assertEqual([c.args[0] for c in sleep.call_args_list if c.args[0] >= 1], [2, 4])

    def test_repeated_cursor(self, fetch, sleep):
        fetch.side_effect = [page([], "next"), page([], "next")]
        with self.assertRaises(ValueError):
            list(history("pool", 100, 103))

    def test_private_error(self, fetch, sleep):
        fetch.side_effect = HTTPError("endpoint", 403, "placeholder", {}, None)
        with self.assertRaises(OSError) as error:
            list(history("pool", 100, 103))
        self.assertNotIn("placeholder", str(error.exception))

    def test_legacy_buy_and_ambiguous_activity(self, fetch, sleep):
        pool = dict(venue="raydium", program="ray", address="pool", mint="mint",
                    coin_mint="native", pc_mint="mint", coin_vault="left", pc_vault="right")
        tx = transaction("first", 100)
        call = dict(programId="ray", data="A", accounts=["program", "pool", "buyer"])
        tx["transaction"]["message"] = dict(accountKeys=[dict(pubkey=k) for k in ("left", "right")],
                                             instructions=[call])

        def balances(coin, pc):
            return [dict(accountIndex=i, mint=mint, uiTokenAmount=dict(uiAmountString=value))
                    for i, (mint, value) in enumerate([("native", coin), ("mint", pc)])]

        tx["meta"].update(preTokenBalances=balances("1", "2"), postTokenBalances=balances("2", "1"))
        fetch.return_value = page([tx])
        reserves = []
        trades = list(swaps(pool, 100, 101, reserves))
        self.assertEqual(reserves, [dict(time=100, coin="2", pc="1")])
        self.assertEqual(trades, [dict(time=100, side="buy",
                                       participant=hashlib.sha256(b"solana:buyer").hexdigest())])
        for opcode in ("C", "H", "J"):
            call["data"] = opcode
            fetch.return_value = page([tx])
            self.assertEqual(list(swaps(pool, 100, 101)), trades)
        tx["transaction"]["message"]["instructions"].append(call)
        fetch.return_value = page([tx])
        with self.assertRaisesRegex(ValueError, "Ambiguous"):
            list(swaps(pool, 100, 101))
