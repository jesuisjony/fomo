#!/usr/bin/env python3
import http.client, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import admin, setting

LIMIT = "HEALTH_MAX_WEBHOOK_AGE_MIN"
SOURCES = ("last_event_ms", "last_shadow_ms", "last_raw_ms")


def ago(now_ms, ts_ms):
    return "never" if ts_ms is None else f"{(now_ms - ts_ms) / 60000:.1f} min ago"


def main():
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
