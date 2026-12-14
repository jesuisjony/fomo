#!/usr/bin/env python3
import json, os, sys
from collections import deque
from time import monotonic
from decimal import Decimal, InvalidOperation, ROUND_FLOOR
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from authorization import consume_approval, require_live_test
from common import HERE, setting
from spot import SOL_MINT, reconcile, spot_record
from whale_mcp import WhaleMcpClient, WhaleStdioClient

SOLANA_CHAIN = {"kind": "solana"}
SOLANA_QUOTE_ASSETS = {
    "USDC": {"chain": SOLANA_CHAIN, "chainKey": "solana", "address": "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v", "symbol": "USDC", "decimals": 6},
    "SOL": {"chain": SOLANA_CHAIN, "chainKey": "solana", "address": SOL_MINT, "symbol": "SOL", "decimals": 9},
}
ALLOWED_MODES, RELAY_SOLANA_CHAINS = ("paper", "dry_run", "live"), {"solana", "792703809"}

def _pos_decimal(value):
    if value is None or isinstance(value, bool): return None
    try: d = Decimal(str(value).strip())
    except (InvalidOperation, ValueError): return None
    return d if d.is_finite() and d > 0 else None

def _parse_int(value, min_val=1):
    if value is None or isinstance(value, bool): return None
    if isinstance(value, float): return int(value) if value.is_integer() and value >= min_val else None
    try: n = int(str(value).strip())
    except ValueError: return None
    return n if n >= min_val else None

def _safe_json(text):
    try: return json.loads(text)
    except ValueError: return None

def load_settings():
    s = lambda k: setting(k, required=False)
    return {"copy_trade_usd": _pos_decimal(s("COPY_TRADE_USD")), "copy_max_trade_usd": _pos_decimal(s("COPY_MAX_TRADE_USD")),
            "copy_slippage_bps": _parse_int(s("COPY_SLIPPAGE_BPS"), 0), "sol_usd": _pos_decimal(s("SOL_USD")),
            "whale_mcp_cmd": s("WHALE_MCP_CMD"), "whale_mcp_url": s("WHALE_MCP_URL"),
            "whale_api_key": s("WHALE_API_KEY"), "run_id": s("FOMO_RUN_ID"),
            "test_id": s("FOMO_TEST_ID"), "expires_at": _parse_int(s("FOMO_EXPIRES_AT"))}

def require_mode(mode, cfg):
    if mode not in ALLOWED_MODES: raise ValueError(f"unsupported mode: {mode}")
    if mode == "live": require_live_test(cfg or {})
    return mode

def _chain_key(row):
    val = str(row.get("relay_chain") or row.get("via") or row.get("chain_key") or "solana").strip().lower()
    val = (val.split(":", 1)[1].strip() or "solana") if val.startswith("relay:") else val
    return "solana" if val in RELAY_SOLANA_CHAINS else val

def parse_row(row):
    if not isinstance(row, dict): return None
    side = str(row.get("side") or "").upper()
    sig = next((str(row[k]) for k in ("signature", "sig", "tx") if row.get(k)), None)
    trader, token = (str(row["trader"]) if row.get("trader") else None), (str(row.get("token") or row.get("token_mint") or "") or None)
    if side not in ("BUY", "SELL") or not sig or not trader or not token: return None
    dec = _parse_int(row.get("token_decimals"), 0)
    return {"sig": sig, "trader": trader, "side": side, "token": token, "symbol": str(row.get("symbol") or "").strip() or "UNKNOWN",
            "quote": str(row.get("quote") or "USDC").strip().upper() or "USDC", "token_amount": _pos_decimal(row.get("token_amount")),
            "token_decimals": _parse_int(row.get("decimals"), 0) if dec is None else dec, "chain_key": _chain_key(row)}

def _floor_units(amount, decimals):
    raw = int((amount * Decimal(10 ** decimals)).to_integral_value(rounding=ROUND_FLOOR))
    return str(raw) if raw > 0 else None

def build_intent(row, cfg, mode="paper", held_amount=None):
    require_mode(mode, cfg)
    parsed = parse_row(row)
    if parsed is None: return None
    cfg = cfg or {}
    unsupported = f"unsupported chain: {parsed['chain_key']}" if parsed["chain_key"] != "solana" else (
        f"unsupported quote: {parsed['quote']}" if parsed["quote"] not in SOLANA_QUOTE_ASSETS else None)
    token_asset = {"chain": SOLANA_CHAIN, "chainKey": "solana", "address": parsed["token"], "symbol": parsed["symbol"], "decimals": parsed["token_decimals"]}
    quote_asset = dict(SOLANA_QUOTE_ASSETS[parsed["quote"]]) if parsed["quote"] in SOLANA_QUOTE_ASSETS else None
    missing, over_limit, sell_amount = [], False, None
    if parsed["side"] == "BUY":
        sell_asset, buy_asset = quote_asset, token_asset
        trade_usd, max_usd = _pos_decimal(cfg.get("copy_trade_usd")), _pos_decimal(cfg.get("copy_max_trade_usd"))
        if trade_usd is None: missing.append("COPY_TRADE_USD")
        else:
            over_limit = max_usd is not None and trade_usd > max_usd
            if parsed["quote"] == "USDC": sell_amount = _floor_units(trade_usd, 6)
            elif parsed["quote"] == "SOL":
                sol_usd = _pos_decimal(cfg.get("sol_usd"))
                if sol_usd is None: missing.append("SOL_USD")
                else: sell_amount = _floor_units(trade_usd / sol_usd, 9)
    else:
        sell_asset, buy_asset, held_int = token_asset, quote_asset, _parse_int(held_amount, 1)
        if held_int is not None: sell_amount = str(held_int)
        elif held_amount is None and parsed["token_amount"] is not None and parsed["token_decimals"] is not None:
            sell_amount = _floor_units(parsed["token_amount"], parsed["token_decimals"])
        else:
            missing += [k for k, cond in (("held_amount", parsed["token_amount"] is None), ("token_decimals", parsed["token_decimals"] is None)) if cond]
    slippage_bps = _parse_int(cfg.get("copy_slippage_bps"), 0)
    if slippage_bps is None: missing.append("COPY_SLIPPAGE_BPS")
    command = {"idempotencyKey": f"fomo:{parsed['sig']}", "sell": sell_asset, "buy": buy_asset, "sellAmount": sell_amount, "slippageBps": slippage_bps, "mode": mode}
    ready = unsupported is None and not over_limit and not missing and sell_amount is not None and int(sell_amount) > 0
    return {"sig": parsed["sig"], "trader": parsed["trader"], "side": parsed["side"], "token": parsed["token"], "symbol": parsed["symbol"],
            "quote": parsed["quote"], "command": command, "missing": missing, "over_limit": over_limit, "unsupported": unsupported, "ready": ready}

def _quote_usd(raw_amount, quote, sol_usd=None):
    if quote == "USDC": return float(Decimal(int(raw_amount)) / Decimal(10 ** 6))
    price = _pos_decimal(sol_usd) if quote == "SOL" else None
    return float((Decimal(int(raw_amount)) / Decimal(10 ** 9)) * price) if price is not None else None

class PaperBook:
    def __init__(self): self.lots = {}
    def held_raw(self, trader, token): return sum(lot[0] for lot in self.lots.get((trader, token), ()))
    def record_buy(self, trader, token, buy_raw, sell_raw, quote, sig, sol_usd=None, cost_override=None):
        cost = float(cost_override) if cost_override is not None else _quote_usd(sell_raw, quote, sol_usd)
        self.lots.setdefault((trader, token), deque()).append([int(buy_raw), cost, sig, quote])
        return round(cost, 6) if cost is not None else None
    def record_sell(self, trader, token, sell_raw, buy_raw, quote, sol_usd=None):
        proceeds = _quote_usd(buy_raw, quote, sol_usd)
        held, remaining, matched, cost, unpriced, buy_sigs = self.lots.get((trader, token)), int(sell_raw), 0, 0.0, False, []
        while held and remaining > 0:
            lot = held[0]
            take = min(remaining, lot[0])
            if lot[1] is None: unpriced = True
            else:
                lot_cost = lot[1] * (take / lot[0]) if lot[0] > 0 else 0.0
                lot[1], cost = lot[1] - lot_cost, cost + lot_cost
            lot[0], remaining, matched = lot[0] - take, remaining - take, matched + take
            buy_sigs.append(lot[2])
            if lot[0] <= 0: held.popleft()
        cost_out, proc_out = (None if unpriced else round(cost, 6)), (None if proceeds is None else round(proceeds, 6))
        return {"matched": matched, "cost": cost_out, "proceeds": proc_out,
                "realized": None if (proc_out is None or cost_out is None) else round(proceeds - cost, 6), "buy_sigs": buy_sigs}
    def open_positions(self, trader):
        return {token: {"amount_raw": sum(l[0] for l in held), "cost": None if any(l[1] is None for l in held) else round(sum(l[1] for l in held), 6)}
                for (t, token), held in sorted(self.lots.items()) if t == trader and sum(l[0] for l in held) > 0}

def _fill_amounts(fill):
    return (_parse_int((fill.get("buy") or {}).get("amount"), 1), _parse_int((fill.get("sell") or {}).get("amount"), 1)) if isinstance(fill, dict) else (None, None)

def process_rows(rows, cfg, client=None, mode="paper", log_path=None):
    require_mode(mode, cfg)
    return _process_rows(rows, cfg, client, mode, log_path)

def reconcile_pending(log_path, client, cfg=None):
    return _process_rows((), cfg, client, "live", log_path)

def _process_rows(rows, cfg, client, mode, log_path):
    book, records, seen, traders, sol_usd = PaperBook(), [], set(), set(), (cfg or {}).get("sol_usd")
    history = read_rows(log_path) if log_path and os.path.exists(log_path) else []
    other, transactions = [], set()

    def save():
        if log_path is None: return
        os.makedirs(os.path.dirname(log_path) or ".", exist_ok=True)
        tmp = str(log_path) + ".tmp"
        with open(tmp, "w") as f:
            f.writelines(json.dumps(r, sort_keys=True, ensure_ascii=False) + "\n" for r in other + records)
        os.replace(tmp, log_path)

    def book_record(r):
        records.append(r)
        if r["kind"] != "fill": return
        buy_raw, sell_raw = _fill_amounts(r["fill"])
        quote = r.get("quote") or ((r.get("command") or {}).get("sell" if r["side"] == "BUY" else "buy") or {}).get("symbol") or "USDC"
        price = r.get("sol_usd", sol_usd)
        if r["side"] == "BUY":
            r["cost"] = book.record_buy(r["trader"], r["token"], buy_raw, sell_raw, quote, r["sig"], price, r.get("cost"))
        else:
            closed = book.record_sell(r["trader"], r["token"], sell_raw, buy_raw, quote, price)
            if mode == "paper" and "realized" in r: return
            r.update({k: closed[k] for k in ("realized", "cost", "proceeds", "buy_sigs")})

    for r in history:
        cmd = r.get("command") if isinstance(r.get("command"), dict) else {}
        if cmd.get("mode", "paper") != mode:
            other.append(r)
            continue
        if not (r.get("sig") and r.get("trader") and r.get("token")) or r["sig"] in seen or r.get("side") not in ("BUY", "SELL"):
            continue
        if mode == "live":
            if r.get("status") == "duplicate":
                seen.add(r["sig"])
                records.append(r)
                traders.add(r["trader"])
                continue
            if not r.get("outcome"): continue
            r = reconcile(r, client)
            tx = r["outcome"]["tx"]
            if tx in transactions: continue
            transactions.add(tx)
        elif r.get("kind") != "fill" or r.get("status") != "paper_fill" or not all(_fill_amounts(r.get("fill"))):
            continue
        seen.add(r["sig"])
        traders.add(r["trader"])
        book_record(r)
    queued_at = monotonic()
    for row in rows:
        queue_ms = (monotonic() - queued_at) * 1000
        parsed = parse_row(row)
        if parsed is None or parsed["sig"] in seen: continue
        seen.add(parsed["sig"]); traders.add(parsed["trader"])
        held_raw = book.held_raw(parsed["trader"], parsed["token"]) if parsed["side"] == "SELL" else 0
        intent = build_intent(parsed, cfg, mode=mode, held_amount=held_raw)
        base = {k: intent[k] for k in ("sig", "trader", "side", "token", "symbol", "command")}
        if intent["unsupported"] or intent["over_limit"]:
            records.append(dict(base, kind="intent", status="skipped", reason=intent["unsupported"] or "over COPY_MAX_TRADE_USD"))
            continue
        if parsed["side"] == "SELL" and not held_raw:
            records.append(dict(base, kind="intent", status="skipped", reason="no local inventory"))
            continue
        if not intent["ready"] or client is None:
            reasons = list(intent["missing"]) + (["WHALE_MCP_CMD/WHALE_MCP_URL"] if client is None else [])
            records.append(dict(base, kind="intent", status="not_sent", reason="missing " + ", ".join(reasons) if reasons else "not ready"))
            continue
        if mode == "live":
            try:
                consume_approval(cfg, intent["command"])
            except PermissionError:
                records.append(dict(base, kind="intent", status="not_sent", reason="live approval refused"))
                continue
        started = monotonic()
        try:
            resp = client.swap(intent["command"])
        except (RuntimeError, OSError) as e:
            resp = {"status": "error", "reason": str(e)}
        base.update(queue_ms=queue_ms, whale_ms=(monotonic() - started) * 1000)
        if not isinstance(resp, dict): resp = {}
        rec = dict(base, kind="intent", status=resp.get("status", "unknown"), reason=resp.get("reason"))
        if mode == "live":
            if intent["quote"] == "SOL" and sol_usd is not None: rec["sol_usd"] = str(sol_usd)
            rec = spot_record(rec, resp)
            if "outcome" in rec:
                tx = rec["outcome"]["tx"]
                if tx in transactions: rec = dict(base, kind="intent", status="duplicate")
                transactions.add(tx)
        elif mode == "paper" and "outcome" not in resp and rec["status"] == "paper_fill" and all(_fill_amounts(resp.get("fill"))):
            rec.update(kind="fill", fill=resp["fill"])
        book_record(rec)
        if mode == "live": save()
    save()
    summary = {t: {"fills": 0, "not_sent": 0, "skipped": 0, "errors": 0, "realized": 0.0, "open_positions": book.open_positions(t)} for t in sorted(traders)}
    for r in records:
        s = summary[r["trader"]]
        if r["kind"] == "fill":
            s["fills"] += 1
            if r.get("realized") is not None: s["realized"] += r["realized"]
        else:
            s["skipped" if r["status"] == "skipped" else ("errors" if r["status"] == "error" else "not_sent")] += 1
    for s in summary.values(): s["realized"] = round(s["realized"], 6)
    return {"records": records, "summary": summary}

def read_rows(path):
    with open(path) as f:
        return [d for line in f for d in (_safe_json(line),) if isinstance(d, dict)]

def main(mode="paper"):
    shadow_log = os.environ.get("SHADOW_LOG", os.path.join(HERE, "shadow_log.jsonl"))
    intent_log = os.environ.get("INTENT_LOG", os.path.join(os.path.dirname(shadow_log), "intent_log.jsonl"))
    if mode in ("live", "reconcile"): intent_log += ".live"
    if mode != "reconcile" and not os.path.exists(shadow_log): sys.exit(f"no shadow log at {shadow_log}: run pull_shadow.py first")
    cfg = load_settings()
    client = WhaleStdioClient(cfg["whale_mcp_cmd"]) if cfg["whale_mcp_cmd"] else (
        WhaleMcpClient(cfg["whale_mcp_url"], cfg["whale_api_key"]) if cfg["whale_mcp_url"] else None)
    try:
        if mode == "reconcile": result = reconcile_pending(intent_log, client, cfg)
        else: result = process_rows(read_rows(shadow_log), cfg, client=client, mode=mode, log_path=intent_log)
    finally:
        if isinstance(client, WhaleStdioClient): client.close()
    print(json.dumps(result["summary"], sort_keys=True))
    return result["summary"]

if __name__ == "__main__":
    main("reconcile" if sys.argv[1:] == ["--reconcile"] else "paper")
