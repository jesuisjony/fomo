#!/usr/bin/env python3
import contextlib, io, json, os, shutil, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
tmp = tempfile.mkdtemp(dir=HERE, prefix=".tmp_pull_")
try:
    log, ledger = os.path.join(tmp, "shadow_log.jsonl"), os.path.join(tmp, "paper_ledger.jsonl")
    os.environ.update(SHADOW_LOG=log, FOMO_CONFIG=os.path.join(tmp, "absent.json"))
    os.environ.pop("PAPER_LEDGER", None)
    os.environ.pop("PRICE_URL", None)
    sys.path.insert(0, HERE)
    import paper_ledger

    def row(sig, trader, side, token, amount, usd, key="signature"):
        return {key: sig, "trader": trader, "side": side, "token": token, "symbol": token[-1] * 3, "token_amount": amount, "usd": usd}

    rows = [
        row("a1", "alpha", "BUY", "MINTA", 100, 50),
        row("a2", "alpha", "BUY", "MINTA", 100, 100),
        "not json",
        [1, 2],
        row("x1", "alpha", "TRANSFER", "MINTA", 1, 1),
        {"signature": "x2", "side": "BUY", "token": "MINTA", "token_amount": 1, "usd": 1},
        row("a3", "alpha", "sell", "MINTA", 150, 300),
        row("a1", "alpha", "BUY", "MINTA", 1000, 1),
        row("b1", "bravo", "BUY", "MINTB", 10, 40, key="sig"),
        row("a4", "alpha", "SELL", "MINTB", 3, 9),
        row("b2", "bravo", "SELL", "MINTB", 4, 8, key="tx"),
        row("a5", "alpha", "SELL", "MINTA", 10, 5),
        row("c1", "charlie", "SELL", "MINTA", 5, 10),
        row("a6", "alpha", "SELL", "MINTA", 10, 30),
        row("b3", "bravo", "BUY", "MINTA", 5, None),
        row("b4", "bravo", "SELL", "MINTB", 2, None),
        row("b5", "bravo", "SELL", "MINTB", None, 5),
        row("b6", "bravo", "SELL", "MINTB", 10, 30),
        row("b7", "bravo", "BUY", "MINTB", 3, 6),
    ]
    with open(log, "w") as f:
        f.writelines((r if isinstance(r, str) else json.dumps(r)) + "\n" for r in rows)

    real_fetch, fetches = paper_ledger.fetch_prices, []

    def fetch_prices(tokens):
        fetches.append(list(tokens))
        return {"MINTA": 1.5}

    paper_ledger.fetch_prices = fetch_prices

    def run():
        with contextlib.redirect_stdout(io.StringIO()) as out:
            returned = paper_ledger.main()
        return returned, out.getvalue()

    returned, printed = run()
    expected = {
        "alpha": {"trades": 3, "wins": 2, "win_rate": 0.6667, "realized": 215.0, "unrealized": 15.0, "unpriced": 0},
        "bravo": {"trades": 2, "wins": 0, "win_rate": 0.0, "realized": -12.0, "unrealized": 0.0, "unpriced": 4},
        "charlie": {"trades": 0, "wins": 0, "win_rate": None, "realized": 0.0, "unrealized": 0.0, "unpriced": 0},
    }
    assert printed.count("\n") == 1 and json.loads(printed) == expected, printed
    assert list(json.loads(printed)) == ["alpha", "bravo", "charlie"], printed
    assert returned == expected, returned
    assert fetches == [["MINTA", "MINTB"]], fetches
    assert sorted(os.listdir(tmp)) == ["paper_ledger.jsonl", "shadow_log.jsonl"], os.listdir(tmp)

    def close(sig, trader, token, amount, cost, proceeds, realized, buy_sigs):
        return {"kind": "close", "trader": trader, "token": token, "symbol": token[-1] * 3, "sig": sig, "amount": amount, "cost": cost,
                "proceeds": proceeds, "realized": realized, "buy_sigs": buy_sigs}

    def unpriced(sig, reason, trader, token, side, amount):
        return {"kind": "unpriced", "reason": reason, "trader": trader, "token": token, "symbol": token[-1] * 3, "sig": sig, "side": side,
                "amount": amount}

    want = {
        "close": [
            close("a3", "alpha", "MINTA", 150, 100, 300, 200, ["a1", "a2"]),
            close("b2", "bravo", "MINTB", 4, 16, 8, -8, ["b1"]),
            close("a5", "alpha", "MINTA", 10, 10, 5, -5, ["a2"]),
            close("a6", "alpha", "MINTA", 10, 10, 30, 20, ["a2"]),
            close("b6", "bravo", "MINTB", 4, 16, 12, -4, ["b1"]),
        ],
        "open": [
            {"kind": "open", "trader": "alpha", "token": "MINTA", "symbol": "AAA", "sig": "a2", "amount": 30, "entry": 1.0, "mark": 1.5,
             "unrealized": 15},
        ],
        "unpriced": [
            unpriced("b3", "no trade price", "bravo", "MINTA", "BUY", 5),
            unpriced("b4", "no trade price", "bravo", "MINTB", "SELL", 2),
            unpriced("b5", "no trade price", "bravo", "MINTB", "SELL", None),
            unpriced("b7", "no mark price", "bravo", "MINTB", "BUY", 3),
        ],
    }
    lines = open(ledger).read().splitlines()
    records = [json.loads(l) for l in lines]
    assert all(list(r) == sorted(r) for r in records), "ledger keys are sorted"
    assert [r["kind"] for r in records] == ["close"] * 5 + ["open"] + ["unpriced"] * 4, [r["kind"] for r in records]
    for kind, expected_records in want.items():
        got = sorted((r for r in records if r["kind"] == kind), key=lambda r: r["sig"])
        assert got == sorted(expected_records, key=lambda r: r["sig"]), (kind, got)

    first = open(ledger, "rb").read()
    fetches.clear()
    again, printed_again = run()
    assert open(ledger, "rb").read() == first, "rerun rewrites a byte-identical ledger"
    assert printed_again == printed and again == expected and fetches == [["MINTA", "MINTB"]], printed_again

    tokens = [f"MINT{i:02d}" for i in range(51)]
    responses = [
        {"MINT00": {"usdPrice": 2.5}, "MINT01": {"usdPrice": "2.5"}, "MINT02": {"usdPrice": 0}, "MINT03": {"usdPrice": -1},
         "MINT04": {"usdPrice": None}, "MINT05": {}, "MINT06": 7, "MINT07": {"usdPrice": True}},
        {"MINT50": {"usdPrice": 0.000012}},
    ]
    calls = []

    def req(method, url, body=None, headers=None, timeout=30):
        calls.append((method, url))
        return 200, json.dumps(responses[len(calls) - 1])

    paper_ledger.req = req
    assert real_fetch([]) == {} and calls == [], "empty token list makes no request and reads no setting"
    os.environ["PRICE_URL"] = "https://example.invalid/price"
    assert real_fetch(tokens) == {"MINT00": 2.5, "MINT50": 0.000012}
    assert calls == [("GET", "https://example.invalid/price?ids=" + ",".join(tokens[:50])), ("GET", "https://example.invalid/price?ids=MINT50")], calls

    paper_ledger.req = lambda method, url, body=None, headers=None, timeout=30: (503, "unavailable")
    try:
        real_fetch(["MINTA"])
    except SystemExit:
        pass
    else:
        raise AssertionError("a failed price request stops the run")

    evm_upper = "0xABABABABABABABABABABABABABABABABABABABAB"
    evm_lower = "0xabababababababababababababababababababab"
    evm_open = "0xCDCDCDCDCDCDCDCDCDCDCDCDCDCDCDCDCDCDCDCD"

    paper_ledger.req = req
    calls.clear()
    os.environ.pop("PRICE_URL", None)
    assert real_fetch([evm_upper, evm_open]) == {} and calls == [], "evm-only tokens skip PRICE_URL and req"

    os.environ["PRICE_URL"] = "https://example.invalid/price"
    calls.clear()
    responses[:] = [{"MINTA": {"usdPrice": 2.0}}]
    assert real_fetch([evm_open, "MINTA"]) == {"MINTA": 2.0}
    assert calls == [("GET", "https://example.invalid/price?ids=MINTA")], calls

    extra_rows = [
        row("f1", "delta", "BUY", "MINTF", 0.1, 10),
        row("f2", "delta", "BUY", "MINTF", 0.2, 20),
        row("f3", "delta", "SELL", "MINTF", 0.3, 60),
        row("f4", "delta", "BUY", "MINTG", 100000.1, 10),
        row("f5", "delta", "BUY", "MINTG", 100000.2, 20),
        row("f6", "delta", "SELL", "MINTG", 200000.3, 45),
        row("e1", "echo", "BUY", evm_upper, 5, 10),
        row("e2", "echo", "SELL", evm_lower, 5, 25),
        row("e3", "echo", "BUY", evm_open, 4, 8),
        dict(row("o2", "foxtrot", "SELL", "MINTO", 2, 10), ts_ms=2000),
        dict(row("o1", "foxtrot", "BUY", "MINTO", 2, 4), ts_ms=1000),
    ]
    with open(log, "w") as f:
        f.writelines(json.dumps(r) + "\n" for r in extra_rows)

    paper_ledger.fetch_prices = real_fetch
    calls.clear()
    os.environ.pop("PRICE_URL", None)
    extra_summary, _ = run()
    extra_records = [json.loads(l) for l in open(ledger).read().splitlines()]
    assert calls == [], calls
    assert extra_summary == {
        "delta": {"trades": 2, "wins": 2, "win_rate": 1.0, "realized": 45.0, "unrealized": 0.0, "unpriced": 0},
        "echo": {"trades": 1, "wins": 1, "win_rate": 1.0, "realized": 15.0, "unrealized": 0.0, "unpriced": 1},
        "foxtrot": {"trades": 1, "wins": 1, "win_rate": 1.0, "realized": 6.0, "unrealized": 0.0, "unpriced": 0},
    }, extra_summary
    assert [r for r in extra_records if r["kind"] == "open"] == [], extra_records
    evm_unpriced = [r for r in extra_records if r["kind"] == "unpriced"]
    assert evm_unpriced == [{"kind": "unpriced", "reason": "no mark price", "trader": "echo", "token": evm_open.lower(),
                             "symbol": "DDD", "sig": "e3", "side": "BUY", "amount": 4.0}], evm_unpriced
    closes_by_sig = {r["sig"]: r for r in extra_records if r["kind"] == "close"}
    assert closes_by_sig["f3"]["buy_sigs"] == ["f1", "f2"], closes_by_sig["f3"]
    assert closes_by_sig["f6"]["buy_sigs"] == ["f4", "f5"], closes_by_sig["f6"]
    assert closes_by_sig["e2"]["token"] == evm_lower and closes_by_sig["e2"]["buy_sigs"] == ["e1"], closes_by_sig["e2"]
    assert closes_by_sig["o2"]["buy_sigs"] == ["o1"] and closes_by_sig["o2"]["realized"] == 6.0, closes_by_sig["o2"]
    print("test_paper_ledger: all passed")
finally:
    shutil.rmtree(tmp)
