#!/usr/bin/env python3
import http.client, json, math, os, sys
from datetime import datetime, timedelta, timezone
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import HERE, admin, setting

LIMIT = "HEALTH_MAX_WEBHOOK_AGE_MIN"
SOURCES = ("last_event_ms", "last_shadow_ms", "last_raw_ms")


def ago(now_ms, ts_ms):
    return "never" if ts_ms is None else f"{(now_ms - ts_ms) / 60000:.1f} min ago"


def rehearse_stop(signatures):
    if not signatures:
        return {"stopped": False, "recovered": False}
    recorded = set()
    applied = []

    def ingest(sig):
        if running and sig not in recorded:
            recorded.add(sig)
            applied.append(sig)

    running = True
    for sig in signatures[:-1]:
        ingest(sig)
    checkpoint = recorded.copy()
    running = False
    ingest(signatures[-1])
    stopped = recorded == checkpoint and signatures[-1] not in recorded
    recorded = checkpoint
    running = True
    for sig in signatures:
        ingest(sig)
    return {"stopped": stopped, "recovered": applied == signatures}


def readiness_report(trader, shadows, outcomes, today):
    from intent import parse_row, _fill_amounts

    days = {(today - timedelta(days=n)).isoformat(): 0 for n in range(7, 0, -1)}
    expected, outside, seen, matched = {}, set(), set(), []
    gaps = duplicates = 0
    realized = 0.0
    for row in shadows:
        if row.get("trader") != trader:
            continue
        signal = parse_row(row)
        stamp = row.get("ts_ms")
        if not signal or type(stamp) not in (int, float):
            gaps += 1
            continue
        day = datetime.fromtimestamp(stamp / 1000, timezone.utc).date().isoformat()
        sig = signal["sig"]
        if day not in days or signal["chain_key"] != "solana":
            outside.add(sig)
        elif sig in expected:
            duplicates += 1
        else:
            expected[sig] = (day, signal)

    for row in outcomes:
        if row.get("trader") != trader:
            continue
        sig = row.get("sig")
        if sig not in expected:
            if sig not in outside:
                gaps += 1
            continue
        if sig in seen:
            duplicates += 1
            continue
        seen.add(sig)
        day, signal = expected[sig]
        if (row.get("kind") != "fill" or row.get("status") != "paper_fill"
                or (row.get("command") or {}).get("mode") != "paper"
                or any(row.get(k) != signal[k] for k in ("side", "token"))
                or not all(_fill_amounts(row.get("fill")))):
            continue
        if signal["side"] == "SELL":
            pnl = row.get("realized")
            if type(pnl) not in (int, float) or not math.isfinite(pnl):
                continue
            realized += pnl
        days[day] += 1
        matched.append(sig)

    gaps += len(expected) - len(matched)
    missing = [day for day, fills in days.items() if not fills]
    rehearsal = rehearse_stop(matched)
    return {"days": days, "missing_days": missing, "gaps": gaps, "duplicates": duplicates,
            "realized": round(realized, 6), "rehearsal": rehearsal,
            "can_request_approval": not (missing or gaps or duplicates) and all(rehearsal.values())}


def local_rows(name):
    with open(os.path.join(HERE, name)) as f:
        for line in f:
            yield json.loads(line)


def main():
    if len(sys.argv) > 1:
        if len(sys.argv) != 3 or sys.argv[1] != "--readiness" or not sys.argv[2].strip():
            sys.exit("usage: check_health.py [--readiness TRADER]")
        try:
            report = readiness_report(sys.argv[2], local_rows("shadow_log.jsonl"),
                                      local_rows("intent_log.jsonl"), datetime.now(timezone.utc).date())
            print(json.dumps(report, allow_nan=False))
        except (OSError, ValueError, TypeError, AttributeError, OverflowError):
            sys.exit("missing or invalid local paper evidence")
        sys.exit(0 if report["can_request_approval"] else 1)

    try:
        limit_min = float(setting(LIMIT))
    except ValueError:
        limit_min = 0
    if not limit_min > 0:
        sys.exit(f"{LIMIT} must be a positive number of minutes")
    try:
        status, body = admin("GET", "/log?limit=1")
    except (OSError, ValueError, http.client.HTTPException) as e:
        sys.exit(f"admin API unreachable: {getattr(e, 'reason', e)}")
    if status != 200:
        sys.exit(f"admin API answered HTTP {status}")
    try:
        d = json.loads(body)
        now, intake, counts = d["now_ms"], d["intake"], d["counts"]
        stamps = [intake[k] for k in SOURCES if intake[k] is not None]
        pending = intake["pending_forwards"]
    except (ValueError, KeyError, TypeError):
        sys.exit("admin API answer has no intake fields: deploy the worker.js from this repository")
    last = max(stamps, default=None)
    print("last webhook event:", ago(now, last))
    print("last shadow trade:", ago(now, intake["last_shadow_ms"]))
    print("events in the last day:", " ".join(f"{c['event']}={c['n']}" for c in counts) or "none")
    print("pending forwards:", pending)
    if last is None:
        sys.exit("stale: the Worker has recorded no webhook event")
    if now - last > limit_min * 60000:
        sys.exit(f"stale: last webhook event {ago(now, last)}, over the {limit_min:g} min limit in {LIMIT}")
    print("intake alive")


if __name__ == "__main__":
    main()
