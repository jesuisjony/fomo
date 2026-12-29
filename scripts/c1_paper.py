import argparse
import fcntl
import json
import math
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import urlopen
from http.client import HTTPException

ROOT = Path(os.environ.get("FOMO_C1_DIR", "/data"))
H = 3600
SLOTS = 3
API = "https://api.geckoterminal.com/api/v2/networks/"
next_request = 0


def fetch(pool, limit):
    global next_request
    url = API + "{chain}/pools/{address}/ohlcv/hour".format(**pool)
    for attempt in range(3):
        time.sleep(max(0, next_request - time.monotonic()))
        next_request = time.monotonic() + 2.45
        try:
            with urlopen(url + f"?limit={limit}", timeout=15) as response:
                rows = json.load(response)["data"]["attributes"]["ohlcv_list"]
            bars = {}
            for t, o, high, low, close, volume in rows:
                if (t % H == 0 and volume > 0 and 0 < low <= min(o, close)
                        <= max(o, close) <= high and math.isfinite(high + volume)):
                    bars[t] = (o, high, low, close, volume)
            return bars
        except (OSError, HTTPException, ValueError, KeyError, TypeError) as exc:
            if attempt == 2:
                return None
            time.sleep((30 if getattr(exc, "code", None) == 429 else 3) * 2**attempt)


def volume24(bars, t):
    return sum(row[4] for k, row in bars.items() if t - 24*H < k <= t)


def signal(pool, bars, t):
    if pool["fee_bps"] > 30 or not bars or min(bars) > t - 335*H:
        return None
    if any(k not in bars or bars[k][4] <= 0 for k in (t, t-2*H, t-50*H)):
        return None
    close = bars[t][3]
    high = max(row[1] for k, row in bars.items() if t-336*H < k <= t)
    if close < .35 * high or volume24(bars, t) < 100_000:
        return None
    trough = bars[t-2*H][3]
    score = -(trough / bars[t-50*H][3] - 1)
    if score >= .20 and close / trough >= 1.01:
        return score


def _swap(value, pool, liquidity):
    net = value * (1 - pool["gas_bps"]/10000) * (1 - pool["fee_bps"]/10000)
    return net / (1 + 2 * net / liquidity) if liquidity > 0 else 0.


def initial():
    return dict(cash=1., equity=1., positions={}, cooldowns={}, last_hour=None,
                metrics=dict(entries=0, closed=0, wins=0, stops=0, realized=0.,
                             peak=1., max_drawdown=0., hours=0), checks=[])


def process(state, pools, data, hour, quote):
    t = hour - H
    positions = state["positions"]
    metrics = state["metrics"]
    free = SLOTS - len(positions)
    candidates, exits, events = [], [], []
    for token, pool in pools.items():
        bars = data.get(token, {})
        if token not in positions:
            if hour >= state["cooldowns"].get(token, 0):
                score = signal(pool, bars, t)
                if score is not None:
                    candidates.append((token, score))
            continue
        pos = positions[token]
        if t in bars:
            close = bars[t][3]
            pos["mark"] = _swap(pos["qty"] * close, pool, volume24(bars, t))
            if close <= pos["price"] * (1 - .08):
                pos["exit"] = "SL"
            elif close >= pos["price"] * (1 + .12):
                pos.setdefault("exit", "TP")
            elif hour - pos["start"] >= 24*H:
                pos.setdefault("exit", "TIME")
        if "exit" in pos:
            exits.append((token, pos["exit"]))

    candidates.sort(key=lambda pair: -pair[1])
    for token, reason in exits + [(k, "S1") for k, _ in candidates[:free]]:
        pool = pools[token]
        liquidity = volume24(data.get(token, {}), t)
        price, observed = quote(pool, hour)
        event = dict(token=token, reason=reason, price=price, observed=observed,
                     liquidity=liquidity, delay=0)
        events.append(event)
        if not price or not liquidity:
            event["kind"] = "unfilled"
            continue
        if reason == "S1":
            basis = state["cash"] / (SLOTS - len(positions))
            qty = _swap(basis, pool, liquidity) / price
            state["cash"] -= basis
            positions[token] = dict(start=hour, price=price, qty=qty, basis=basis,
                                    mark=_swap(qty * price, pool, liquidity))
            metrics["entries"] += 1
            event.update(kind="buy", basis=basis, qty=qty)
        else:
            pos = positions.pop(token)
            proceeds = _swap(pos["qty"] * price, pool, liquidity)
            pnl = proceeds - pos["basis"]
            state["cash"] += proceeds
            metrics["closed"] += 1
            metrics["wins"] += int(pnl > 0)
            metrics["realized"] += pnl
            if reason == "SL":
                state["cooldowns"][token] = hour + 168*H
                metrics["stops"] += 1
            event.update(kind="sell", proceeds=proceeds, pnl=pnl)
        for delay in (60, 300):
            state["checks"].append(dict(token=token, hour=hour, delay=delay,
                                        due=observed+delay, side=event["kind"]))
    state["last_hour"] = hour
    equity = state["cash"] + sum(p["mark"] for p in positions.values())
    state["equity"] = equity
    metrics["peak"] = max(metrics["peak"], equity)
    metrics["max_drawdown"] = max(metrics["max_drawdown"], 1-equity/metrics["peak"])
    metrics["hours"] += 1
    return events


def live(pool, hour):
    bars = fetch(pool, 2) or {}
    return (bars[hour][3] if hour in bars else None), time.time()


def save(state, events):
    tmp = ROOT / "state.tmp"
    tmp.write_text(json.dumps(state, indent=2, allow_nan=False) + "\n")
    tmp.replace(ROOT / "state.json")
    with (ROOT / "ledger.jsonl").open("a") as log:
        for event in events:
            print(json.dumps(dict(hour=state["last_hour"], **event)), file=log)


def checks(state, pools):
    queue = state["checks"]
    queue.sort(key=lambda x: x["due"])
    while queue:
        check = queue.pop(0)
        time.sleep(max(0, check["due"] - time.time()))
        price, observed = live(pools[check["token"]], int(time.time())//H*H)
        save(state, [dict(check, kind="quote", price=price, observed=observed,
                          late=observed-check["due"])])


def load_roster():
    raw = os.environ.get("FOMO_C1_ROSTER_JSON")
    path = os.environ.get("FOMO_C1_ROSTER")
    if bool(raw) == bool(path):
        raise SystemExit("Set exactly one of FOMO_C1_ROSTER_JSON or FOMO_C1_ROSTER")
    try:
        rows = json.loads(raw or Path(path).read_text())
    except (ValueError, OSError):
        raise SystemExit("Cannot read C1 roster JSON") from None
    if not isinstance(rows, list) or len(rows) != 47:
        raise SystemExit("Expected 47 frozen pools")
    pools = {}
    for row in rows:
        if not isinstance(row, dict) or not all(
            isinstance(row.get(key), str) and row[key].strip()
            for key in ("token", "address", "chain")
        ):
            raise SystemExit("Invalid C1 roster entry")
        for key in ("fee_bps", "gas_bps"):
            if type(row.get(key)) not in (float, int) or not math.isfinite(row[key]):
                raise SystemExit("Invalid C1 roster costs")
        if row["token"] in pools:
            raise SystemExit("Duplicate C1 roster token")
        pools[row["token"]] = row
    return pools


def cycle():
    pools = load_roster()
    path = ROOT / "state.json"
    ledger = ROOT / "ledger.jsonl"
    required = os.environ.get("FOMO_C1_REQUIRE_STATE", "0")
    if required not in ("0", "1"):
        raise SystemExit("FOMO_C1_REQUIRE_STATE must be 0 or 1")
    if required == "1":
        if not all(p.is_file() and p.stat().st_size for p in (path, ledger)):
            raise SystemExit("FOMO_C1_REQUIRE_STATE needs state.json and ledger.jsonl")
    state = json.loads(path.read_text()) if path.exists() else initial()
    if required == "1" and not state.get("last_hour"):
        raise SystemExit("FOMO_C1_REQUIRE_STATE needs a completed hour in state.json")
    checks(state, pools)
    hour = int(time.time())//H*H
    label = datetime.fromtimestamp(hour, timezone.utc).strftime("%Y-%m-%dT%HZ")
    if state["last_hour"] != hour:
        data = {}
        for key, pool in pools.items():
            bars = fetch(pool, 400)
            if bars is not None:
                data[key] = {k:v for k,v in bars.items() if k < hour}
        fresh = sum(hour-H in bars for bars in data.values())
        if not fresh or int(time.time())//H*H != hour:
            raise RuntimeError("No fresh completed bars or poll crossed UTC hour")
        previous = state["last_hour"]
        events = process(state, pools, data, hour, live)
        state.update(fetched=len(data), fresh=fresh)
        events.append(dict(kind="heartbeat", fetched=len(data), fresh=fresh,
                           missing=[k for k in pools if hour-H not in data.get(k,{})],
                           skipped=(hour-previous)//H-1 if previous else 0,
                           equity=state["equity"], open=len(state["positions"])))
        save(state, events)
        checks(state, pools)
    return f"PAPER C1 {label} fetched={state['fetched']}/47 fresh={state['fresh']}"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true", required=True)
    parser.parse_args()
    os.umask(0o077)
    ROOT.mkdir(parents=True, exist_ok=True)
    with (ROOT / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        print(cycle())


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        raise SystemExit(f"PAPER C1 poll failed ({type(exc).__name__})") from None
