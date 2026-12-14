#!/usr/bin/env python3
import contextlib, io, json, os, shlex, shutil, sys, tempfile
from decimal import Decimal
from unittest.mock import patch

HERE = os.path.dirname(os.path.abspath(__file__))
tmp = tempfile.mkdtemp(dir=HERE, prefix=".tmp_intent_")
try:
    sys.path.insert(0, HERE)
    import intent

    MINT_A = "MintA1111111111111111111111111111111111pump"
    MINT_B = "MintB2222222222222222222222222222222222pump"
    USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
    WSOL = "So11111111111111111111111111111111111111112"

    class FakeWhale:
        def __init__(self, handler=None):
            self.calls = []
            self.handler = handler

        def swap(self, command):
            self.calls.append(command)
            return self.handler(command)

    cfg = {
        "copy_trade_usd": Decimal("25"),
        "copy_max_trade_usd": Decimal("50"),
        "copy_slippage_bps": 100,
        "sol_usd": Decimal("125"),
        "whale_mcp_cmd": None,
        "whale_mcp_url": None,
        "whale_api_key": None,
        "allow_live": None,
    }

    buy_usdc = {
        "sig": "sig-buy-usdc", "trader": "alpha", "side": "BUY", "token_mint": MINT_A,
        "symbol": "AAA", "quote": "USDC", "usd_est": 999, "relay": 1, "relay_chain": "792703809",
    }
    built = intent.build_intent(buy_usdc, cfg)
    assert built["ready"] is True and built["missing"] == [] and not built["over_limit"], built
    assert built["command"] == {
        "idempotencyKey": "fomo:sig-buy-usdc",
        "sell": {"chain": {"kind": "solana"}, "chainKey": "solana", "address": USDC, "symbol": "USDC", "decimals": 6},
        "buy": {"chain": {"kind": "solana"}, "chainKey": "solana", "address": MINT_A, "symbol": "AAA", "decimals": None},
        "sellAmount": "25000000",
        "slippageBps": 100,
        "mode": "paper",
    }, built["command"]
    assert "decimals" in built["command"]["buy"] and built["command"]["buy"]["decimals"] is None

    zero_slip = intent.build_intent(buy_usdc, dict(cfg, copy_slippage_bps=0))
    assert zero_slip["ready"] is True and zero_slip["command"]["slippageBps"] == 0, zero_slip

    buy_sol = {
        "signature": "sig-buy-sol", "trader": "alpha", "side": "BUY", "token": MINT_B,
        "symbol": "BBB", "quote": "SOL", "usd": 40, "via": "solana",
    }
    built_sol = intent.build_intent(buy_sol, cfg)
    assert built_sol["ready"] is True and built_sol["command"]["sell"]["address"] == WSOL
    assert built_sol["command"]["sellAmount"] == "200000000" and built_sol["command"]["buy"]["address"] == MINT_B

    sell_standalone = {
        "signature": "sig-sell-1", "trader": "alpha", "side": "SELL", "token": MINT_A,
        "symbol": "AAA", "quote": "USDC", "token_amount": 12.3456789, "token_decimals": 6,
    }
    built_sell = intent.build_intent(sell_standalone, cfg)
    assert built_sell["ready"] is True and built_sell["command"]["sellAmount"] == "12345678"
    assert built_sell["command"]["sell"] == {"chain": {"kind": "solana"}, "chainKey": "solana", "address": MINT_A, "symbol": "AAA", "decimals": 6}
    assert built_sell["command"]["buy"]["address"] == USDC

    built_sell_held = intent.build_intent({"sig": "sig-sell-2", "trader": "alpha", "side": "SELL", "token": MINT_A, "symbol": "AAA"}, cfg, held_amount=5000000)
    assert built_sell_held["ready"] is True and built_sell_held["command"]["sellAmount"] == "5000000"

    whale = FakeWhale(lambda cmd: (_ for _ in ()).throw(AssertionError("should not be called")))
    missing_cfg = {"copy_trade_usd": None, "copy_max_trade_usd": None, "copy_slippage_bps": None, "sol_usd": None, "allow_live": None}
    res_missing = intent.process_rows([buy_usdc, buy_sol], missing_cfg, client=whale)
    assert whale.calls == [] and len(res_missing["records"]) == 2
    assert all(r["status"] == "not_sent" and r["kind"] == "intent" for r in res_missing["records"])
    assert "COPY_TRADE_USD" in res_missing["records"][0]["reason"] and "COPY_SLIPPAGE_BPS" in res_missing["records"][0]["reason"]

    res_no_client = intent.process_rows([buy_usdc], cfg, client=None)
    assert res_no_client["records"][0]["status"] == "not_sent" and "WHALE_MCP_URL" in res_no_client["records"][0]["reason"]

    res_over = intent.process_rows([buy_usdc], dict(cfg, copy_max_trade_usd=Decimal("10")), client=whale)
    assert whale.calls == [] and res_over["records"][0]["status"] == "skipped" and res_over["summary"]["alpha"]["skipped"] == 1

    unsupported_rows = [
        {"sig": "evm-1", "trader": "alpha", "side": "BUY", "token": MINT_A, "via": "relay:base"},
        {"sig": "eur-1", "trader": "alpha", "side": "BUY", "token": MINT_A, "quote": "EURC"},
    ]
    res_unsup = intent.process_rows(unsupported_rows, cfg, client=whale)
    assert whale.calls == [] and [r["status"] for r in res_unsup["records"]] == ["skipped", "skipped"]

    for fn in (
        lambda: intent.require_mode("live", cfg),
        lambda: intent.build_intent(buy_usdc, cfg, mode="live"),
        lambda: intent.process_rows([buy_usdc], cfg, client=whale, mode="live"),
    ):
        try:
            fn()
        except PermissionError:
            pass
        else:
            raise AssertionError("live mode must be refused by default")
    assert whale.calls == []

    try:
        intent.require_mode("bogus", cfg)
    except ValueError:
        pass
    else:
        raise AssertionError("unsupported mode must raise ValueError")

    fills = {
        "fomo:b1": {"status": "paper_fill", "fill": {"sell": {"amount": "25000000"}, "buy": {"amount": "100000000"}}},
        "fomo:b2": {"status": "paper_fill", "fill": {"sell": {"amount": "25000000"}, "buy": {"amount": "50000000"}}},
        "fomo:s1": {"status": "paper_fill", "fill": {"sell": {"amount": "120000000"}, "buy": {"amount": "48000000"}}},
        "fomo:s2": {"status": "paper_fill", "fill": {"sell": {"amount": "30000000"}, "buy": {"amount": "9000000"}}},
    }
    rt_whale = FakeWhale(lambda cmd: fills[cmd["idempotencyKey"]])
    rt_rows = [
        {"signature": "b1", "trader": "alpha", "side": "BUY", "token": MINT_A, "symbol": "AAA", "quote": "USDC"},
        {"signature": "b1", "trader": "alpha", "side": "BUY", "token": MINT_A, "symbol": "AAA", "quote": "USDC"},
        {"signature": "b2", "trader": "alpha", "side": "BUY", "token": MINT_A, "symbol": "AAA", "quote": "USDC"},
        {"signature": "s1", "trader": "alpha", "side": "SELL", "token": MINT_A, "symbol": "AAA", "quote": "USDC"},
        {"signature": "s2", "trader": "alpha", "side": "SELL", "token": MINT_A, "symbol": "AAA", "quote": "USDC"},
    ]
    log_path = os.path.join(tmp, "intent_log.jsonl")
    rt = intent.process_rows(rt_rows, cfg, client=rt_whale, log_path=log_path)
    assert [c["idempotencyKey"] for c in rt_whale.calls] == ["fomo:b1", "fomo:b2", "fomo:s1", "fomo:s2"]
    assert rt_whale.calls[2]["sellAmount"] == "150000000" and rt_whale.calls[3]["sellAmount"] == "30000000"
    sell_recs = [r for r in rt["records"] if r["side"] == "SELL"]
    assert sell_recs[0]["cost"] == 35.0 and sell_recs[0]["proceeds"] == 48.0 and sell_recs[0]["realized"] == 13.0 and sell_recs[0]["buy_sigs"] == ["b1", "b2"]
    assert sell_recs[1]["cost"] == 15.0 and sell_recs[1]["proceeds"] == 9.0 and sell_recs[1]["realized"] == -6.0 and sell_recs[1]["buy_sigs"] == ["b2"]
    assert rt["summary"]["alpha"] == {"fills": 4, "not_sent": 0, "skipped": 0, "errors": 0, "realized": 7.0, "open_positions": {}}
    written = [json.loads(line) for line in open(log_path).read().splitlines()]
    assert len(written) == 4 and all(list(r) == sorted(r) for r in written)

    rerun_whale = FakeWhale(lambda cmd: (_ for _ in ()).throw(AssertionError("rerun must not call whale")))
    rt2 = intent.process_rows(rt_rows, cfg, client=rerun_whale, log_path=log_path)
    assert rerun_whale.calls == []
    assert rt2["summary"] == rt["summary"] and rt2["records"] == rt["records"]

    xq_fills = {
        "fomo:xq-b1": {"status": "paper_fill", "fill": {"sell": {"amount": "200000000"}, "buy": {"amount": "100000000"}}},
        "fomo:xq-s1": {"status": "paper_fill", "fill": {"sell": {"amount": "100000000"}, "buy": {"amount": "30000000"}}},
    }
    xq_whale = FakeWhale(lambda cmd: xq_fills[cmd["idempotencyKey"]])
    xq_rows = [
        {"signature": "xq-b1", "trader": "beta", "side": "BUY", "token": MINT_B, "symbol": "BBB", "quote": "SOL"},
        {"signature": "xq-s1", "trader": "beta", "side": "SELL", "token": MINT_B, "symbol": "BBB", "quote": "USDC"},
    ]
    xq = intent.process_rows(xq_rows, cfg, client=xq_whale)
    xq_sell = [r for r in xq["records"] if r["side"] == "SELL"][0]
    assert xq_sell["cost"] == 25.0 and xq_sell["proceeds"] == 30.0 and xq_sell["realized"] == 5.0, xq_sell
    assert xq["summary"]["beta"]["realized"] == 5.0

    unpriced_book = intent.PaperBook()
    assert unpriced_book.record_buy("beta", MINT_B, 100, 200000000, "SOL", "u-b1", sol_usd=None) is None
    assert unpriced_book.open_positions("beta")[MINT_B] == {"amount_raw": 100, "cost": None}
    unpriced_sell = unpriced_book.record_sell("beta", MINT_B, 100, 30000000, "USDC", sol_usd=None)
    assert unpriced_sell["cost"] is None and unpriced_sell["proceeds"] == 30.0 and unpriced_sell["realized"] is None

    def flaky_handler(cmd):
        if cmd["idempotencyKey"] == "fomo:err-1":
            return {"status": "paper_fill", "fill": {"sell": {"amount": "25000000"}, "buy": {"amount": "100000000"}}}
        raise RuntimeError("transient rpc failure")

    err_log = os.path.join(tmp, "err_log.jsonl")
    err_rows = [
        {"signature": "err-1", "trader": "gamma", "side": "BUY", "token": MINT_A, "symbol": "AAA", "quote": "USDC"},
        {"signature": "err-2", "trader": "gamma", "side": "SELL", "token": MINT_A, "symbol": "AAA", "quote": "USDC"},
    ]
    err_res = intent.process_rows(err_rows, cfg, client=FakeWhale(flaky_handler), log_path=err_log)
    assert [r["status"] for r in err_res["records"]] == ["paper_fill", "error"]
    assert "transient rpc failure" in err_res["records"][1]["reason"]
    assert err_res["summary"]["gamma"]["fills"] == 1 and err_res["summary"]["gamma"]["errors"] == 1
    persisted = [json.loads(line) for line in open(err_log).read().splitlines()]
    assert len(persisted) == 2 and persisted[0]["status"] == "paper_fill" and persisted[1]["status"] == "error"

    seen_reqs = []

    def fake_req(method, url, body=None, headers=None, timeout=30):
        seen_reqs.append((method, url, body, headers))
        if len(seen_reqs) == 1:
            return 200, json.dumps({"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": json.dumps({"status": "paper_fill"})}]}})
        return 200, "event: message\ndata: " + json.dumps({"jsonrpc": "2.0", "id": 2, "result": {"content": [{"type": "text", "text": json.dumps({"status": "paper_fill"})}]}}) + "\n\n"

    secret_token = "fake-key-for-test"
    client = intent.WhaleMcpClient("https://whale.example.invalid/", api_key=secret_token, request_fn=fake_req)
    assert client.url == "https://whale.example.invalid/mcp"
    assert client.swap(built["command"]) == {"status": "paper_fill"}
    assert client.swap(built["command"]) == {"status": "paper_fill"}
    method, url, payload, headers = seen_reqs[0]
    assert method == "POST" and url == "https://whale.example.invalid/mcp"
    assert payload == {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "swap", "arguments": built["command"]}}
    assert headers["Accept"] == "application/json, text/event-stream" and headers["mcp-protocol-version"] == "2025-06-18"
    assert headers["Authorization"] == f"Bearer {secret_token}"

    for bad_resp in (
        (500, f"boom {secret_token}"),
        (200, json.dumps({"jsonrpc": "2.0", "id": 1, "error": {"code": -32000, "message": f"denied {secret_token}"}})),
        (200, json.dumps({"jsonrpc": "2.0", "id": 1, "result": {"isError": True, "content": [{"type": "text", "text": f"bad {secret_token}"}]}})),
    ):
        err_client = intent.WhaleMcpClient("https://whale.example.invalid/mcp", api_key=secret_token, request_fn=lambda *a, r=bad_resp: r)
        try:
            err_client.swap(built["command"])
        except RuntimeError as e:
            assert secret_token not in str(e), str(e)
        else:
            raise AssertionError("expected RuntimeError")

    stdio_script = (
        "import json, os, sys; req = json.loads(sys.stdin.readline()); "
        "out = {'status': 'paper_fill', 'echoKey': req['params']['arguments']['idempotencyKey'], "
        "'hasApiKey': 'WHALE_API_KEY' in os.environ, "
        "'fill': {'sell': {'amount': '25000000'}, 'buy': {'amount': '100000000'}}}; "
        "print(json.dumps({'jsonrpc': '2.0', 'id': req['id'], 'result': {'content': [{'type': 'text', 'text': json.dumps(out)}]}}))"
    )
    os.environ["WHALE_API_KEY"] = "fake-key-for-test"
    os.environ.pop("WHALE_GATEWAY_URL", None)
    stdio_cmd = f"{shlex.quote(sys.executable)} -c {shlex.quote(stdio_script)}"
    stdio_client = intent.WhaleStdioClient(stdio_cmd)
    stdio_resp = stdio_client.swap(built["command"])
    stdio_client.close()
    assert stdio_resp["status"] == "paper_fill" and stdio_resp["echoKey"] == "fomo:sig-buy-usdc" and stdio_resp["hasApiKey"] is False, stdio_resp
    os.environ.pop("WHALE_API_KEY", None)

    events = os.path.join(tmp, "events")
    session = intent.WhaleStdioClient([sys.executable, "-I", os.path.join(HERE, "fake_mcp.py"), events])
    entry = dict(buy_usdc, sig="entry")
    exit_row = dict(sell_standalone, signature="exit")
    batch = [dict(entry, sig="skip"), sell_standalone, entry, entry, dict(entry, sig="crash"), exit_row, exit_row]
    replay_path = os.path.join(tmp, "replay.jsonl")
    try:
        replay = intent.process_rows(batch, cfg, client=session, log_path=replay_path)
    finally:
        session.close()
    with open(events) as f:
        assert f.read().splitlines() == ["start", "fomo:skip", "fomo:entry", "fomo:crash", "start", "fomo:exit", "closed"]
    records = intent.read_rows(replay_path)
    assert [r["status"] for r in records] == ["skipped", "skipped", "paper_fill", "error", "paper_fill"]
    assert records[1]["reason"] == "no local inventory" and records[1]["command"]["sellAmount"] is None
    assert records[-1]["buy_sigs"] == ["entry"] and records[-1]["command"]["sellAmount"] == "100000000"
    assert replay["summary"]["alpha"] == {
        "fills": 2, "not_sent": 0, "skipped": 2, "errors": 1, "realized": 5.0, "open_positions": {}
    }

    with patch("intent.monotonic", side_effect=[0, 0, 0, 2, 3, 3, 4]):
        timed = intent.process_rows([entry, dict(entry, sig="next")], cfg, FakeWhale(lambda cmd: {"status": "skipped"}))
    assert [(r["queue_ms"], r["whale_ms"]) for r in timed["records"]] == [(0, 2000), (3000, 1000)]

    sol_replay_log = os.path.join(tmp, "sol_replay.jsonl")
    sol_buy_row = {"signature": "sr1", "trader": "alpha", "side": "BUY", "token": MINT_B, "symbol": "BBB", "quote": "SOL"}
    sol_sell_row = {"signature": "sr2", "trader": "alpha", "side": "SELL", "token": MINT_B, "symbol": "BBB", "quote": "USDC"}
    sr_fills = {
        "fomo:sr1": {"status": "paper_fill", "fill": {"sell": {"amount": "200000000"}, "buy": {"amount": "100000000"}}},
        "fomo:sr2": {"status": "paper_fill", "fill": {"sell": {"amount": "100000000"}, "buy": {"amount": "30000000"}}},
    }
    sr_whale = FakeWhale(lambda cmd: sr_fills[cmd["idempotencyKey"]])
    sr1 = intent.process_rows([sol_buy_row], cfg, client=sr_whale, log_path=sol_replay_log)
    assert sr1["records"][0]["cost"] == 25.0
    sr2 = intent.process_rows([sol_buy_row, sol_sell_row], dict(cfg, sol_usd=Decimal("200")), client=sr_whale, log_path=sol_replay_log)
    assert sr2["records"][1]["cost"] == 25.0 and sr2["records"][1]["proceeds"] == 30.0 and sr2["records"][1]["realized"] == 5.0, sr2["records"][1]

    shadow_path = os.path.join(tmp, "shadow_log.jsonl")
    cli_intent_path = os.path.join(tmp, "cli_intent.jsonl")
    with open(shadow_path, "w") as f:
        f.write(json.dumps(buy_usdc) + "\n")
    os.environ.update(SHADOW_LOG=shadow_path, INTENT_LOG=cli_intent_path, FOMO_CONFIG=os.path.join(tmp, "absent.json"))
    for k in ("WHALE_MCP_CMD", "WHALE_MCP_URL", "WHALE_API_KEY", "COPY_TRADE_USD", "COPY_MAX_TRADE_USD", "COPY_SLIPPAGE_BPS", "SOL_USD", "WHALE_ALLOW_LIVE"):
        os.environ.pop(k, None)
    with contextlib.redirect_stdout(io.StringIO()) as out:
        cli_summary = intent.main()
    assert cli_summary == {"alpha": {"fills": 0, "not_sent": 1, "skipped": 0, "errors": 0, "realized": 0.0, "open_positions": {}}}
    assert json.loads(out.getvalue()) == cli_summary and os.path.exists(cli_intent_path)
    print("test_intent: all passed")
finally:
    shutil.rmtree(tmp)
