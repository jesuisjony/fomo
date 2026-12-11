#!/usr/bin/env python3
import json, math, os, sys
from collections import deque
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import HERE, req, setting

SHADOW_LOG = os.environ.get("SHADOW_LOG", os.path.join(HERE, "shadow_log.jsonl"))
PAPER_LEDGER = os.environ.get("PAPER_LEDGER", os.path.join(os.path.dirname(SHADOW_LOG), "paper_ledger.jsonl"))
PRICE_BATCH = 50
LOT_EPS = 1e-12


def dust(remaining, scale):
    return remaining <= max(LOT_EPS, scale * LOT_EPS)


def positive(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) and x > 0


def norm_token(token):
    return token.lower() if token.startswith(("0x", "0X")) else token


def parse_ts(x):
    return int(x) if isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) else None


def read_trades(path):
    trades, seen = [], set()
    with open(path) as f:
        for line in f:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if not isinstance(d, dict):
                continue
            side = str(d.get("side") or "").upper()
            sig = next((str(d[k]) for k in ("signature", "sig", "tx") if d.get(k)), None)
            if side not in ("BUY", "SELL") or not d.get("trader") or not d.get("token") or not sig or sig in seen:
                continue
            seen.add(sig)
            amount = float(d["token_amount"]) if positive(d.get("token_amount")) else None
            price = d["usd"] / amount if amount and positive(d.get("usd")) else None
            trades.append({"sig": sig, "trader": str(d["trader"]), "side": side, "token": norm_token(str(d["token"])),
                           "symbol": d.get("symbol"), "amount": amount, "price": price, "ts_ms": parse_ts(d.get("ts_ms"))})
    if any(t["ts_ms"] is not None for t in trades):
        trades = [t for _, t in sorted(enumerate(trades), key=lambda p: (0, p[0]) if p[1]["ts_ms"] is None else (1, p[1]["ts_ms"]))]
    return trades


def as_unpriced(t, reason):
    return {"kind": "unpriced", "reason": reason, "trader": t["trader"], "token": t["token"], "symbol": t["symbol"], "sig": t["sig"],
            "side": t["side"], "amount": t["amount"]}


def replay(trades):
    lots, closes, unpriced = {}, [], []
    for t in trades:
        key = (t["trader"], t["token"])
        if t["side"] == "BUY":
            if t["price"] is None:
                unpriced.append(as_unpriced(t, "no trade price"))
            else:
                lots.setdefault(key, deque()).append([t["amount"], t["price"], t["sig"], t["amount"]])
            continue
        held = lots.get(key)
        if not held:
            continue
        if t["amount"] is None:
            unpriced.append(as_unpriced(t, "no trade price"))
            continue
        matched, cost, buys = 0.0, 0.0, []
        while held and not dust(t["amount"] - matched, t["amount"]):
            lot = held[0]
            take = min(t["amount"] - matched, lot[0])
            lot[0] -= take
            matched += take
            cost += take * lot[1]
            buys.append(lot[2])
            if dust(lot[0], lot[3]):
                held.popleft()
        if t["price"] is None:
            unpriced.append(as_unpriced(t, "no trade price"))
            continue
        proceeds = matched * t["price"]
        closes.append({"kind": "close", "trader": t["trader"], "token": t["token"], "symbol": t["symbol"], "sig": t["sig"], "amount": matched,
                       "cost": round(cost, 6), "proceeds": round(proceeds, 6), "realized": round(proceeds - cost, 6), "buy_sigs": buys})
    return lots, closes, unpriced


def mark(lots, symbols, prices):
    opens, unpriced = [], []
    for (trader, token), held in lots.items():
        for amount, entry, sig, _ in held:
            lot = {"trader": trader, "token": token, "symbol": symbols.get(token), "sig": sig, "amount": amount}
            if token in prices:
                opens.append(dict(lot, kind="open", entry=entry, mark=prices[token], unrealized=round(amount * (prices[token] - entry), 6)))
            else:
                unpriced.append(dict(lot, kind="unpriced", reason="no mark price", side="BUY"))
    return opens, unpriced


def fetch_prices(tokens):
    tokens = [t for t in tokens if not t.startswith(("0x", "0X"))]
    if not tokens:
        return {}
    url = setting("PRICE_URL")
    prices = {}
    for i in range(0, len(tokens), PRICE_BATCH):
        batch = tokens[i:i + PRICE_BATCH]
        st, body = req("GET", f"{url}?ids={','.join(batch)}")
        if st != 200:
            sys.exit(f"GET {url} failed: HTTP {st} {body[:200]}")
        data = json.loads(body)
        for token in batch:
            entry = data.get(token) if isinstance(data, dict) else None
            price = entry.get("usdPrice") if isinstance(entry, dict) else None
            if positive(price):
                prices[token] = float(price)
    return prices


def summarize(trades, records):
    summary = {t["trader"]: {"trades": 0, "wins": 0, "realized": 0.0, "unrealized": 0.0, "unpriced": 0} for t in trades}
    for r in records:
        s = summary[r["trader"]]
        if r["kind"] == "close":
            s["trades"] += 1
            s["wins"] += r["realized"] > 0
            s["realized"] += r["realized"]
        elif r["kind"] == "open":
            s["unrealized"] += r["unrealized"]
        else:
            s["unpriced"] += 1
    for s in summary.values():
        s.update(win_rate=round(s["wins"] / s["trades"], 4) if s["trades"] else None, realized=round(s["realized"], 2),
                 unrealized=round(s["unrealized"], 2))
    return dict(sorted(summary.items()))


def main():
    if not os.path.exists(SHADOW_LOG):
        sys.exit(f"no shadow log at {SHADOW_LOG}: run pull_shadow.py first")
    trades = read_trades(SHADOW_LOG)
    lots, closes, trade_unpriced = replay(trades)
    prices = fetch_prices(sorted({token for (_, token), held in lots.items() if held}))
    opens, mark_unpriced = mark(lots, {t["token"]: t["symbol"] for t in trades if t["symbol"]}, prices)
    records = closes + opens + trade_unpriced + mark_unpriced
    os.makedirs(os.path.dirname(PAPER_LEDGER) or ".", exist_ok=True)
    tmp = PAPER_LEDGER + ".tmp"
    with open(tmp, "w") as f:
        f.writelines(json.dumps(r, sort_keys=True, ensure_ascii=False) + "\n" for r in records)
    os.replace(tmp, PAPER_LEDGER)
    summary = summarize(trades, records)
    print(json.dumps(summary, sort_keys=True))
    return summary


if __name__ == "__main__":
    main()
