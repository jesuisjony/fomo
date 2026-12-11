#!/usr/bin/env python3
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import HERE, admin

SHADOW_LOG = os.environ.get("SHADOW_LOG", os.path.join(HERE, "shadow_log.jsonl"))
SHADOW_CURSOR = os.environ.get("SHADOW_CURSOR", os.path.join(HERE, "shadow_cursor.json"))
PAGE = 500


def to_line(r):
    return {"ts_ms": r.get("ts_ms"), "time_iso_ART": r.get("time_iso_art"), "trader": r.get("trader"), "side": r.get("side"),
            "token": r.get("token_mint"), "symbol": r.get("symbol"), "token_amount": r.get("token_amount"), "usd": r.get("usd_est"),
            "signature": r.get("sig"), "via": f"relay:{r.get('relay_chain')}" if r.get("relay") else "solana", "venue": r.get("route"),
            "quote": r.get("quote"), "quote_amount": r.get("quote_amount"), "mode": r.get("mode"), "liquidity_usd": r.get("liquidity_usd"),
            "impact_300_pct": r.get("impact_300_pct"), "note": r.get("note"), "alerted": False, "source": "worker-v10s"}


def known_sigs(path):
    seen = set()
    if not os.path.exists(path):
        return seen
    with open(path) as f:
        for line in f:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if isinstance(d, dict):
                seen.update(str(d[k]) for k in ("signature", "sig", "tx") if d.get(k))
    return seen


def main(dry_run):
    last_id = 0
    if os.path.exists(SHADOW_CURSOR):
        last_id = int(json.load(open(SHADOW_CURSOR)).get("last_id", 0))
    seen = known_sigs(SHADOW_LOG)
    fetched, lines, dupes, cursor = 0, [], 0, last_id
    while True:
        st, body = admin("GET", f"/shadow?after={cursor}&limit={PAGE}")
        if st != 200:
            sys.exit(f"GET /shadow failed: HTTP {st} {body[:200]}")
        d = json.loads(body)
        rows = d.get("rows") or []
        fetched += len(rows)
        for r in rows:
            if str(r.get("sig")) in seen:
                dupes += 1
                continue
            seen.add(str(r.get("sig")))
            lines.append(json.dumps(to_line(r), ensure_ascii=False))
        cursor = int(d.get("next_after", cursor))
        if len(rows) < PAGE:
            break
    if dry_run:
        for line in lines:
            print(line)
    else:
        if lines:
            os.makedirs(os.path.dirname(SHADOW_LOG) or ".", exist_ok=True)
            with open(SHADOW_LOG, "a+") as f:
                f.seek(0, os.SEEK_END)
                lead = ""
                if f.tell():
                    f.seek(f.tell() - 1)
                    lead = "" if f.read(1) == "\n" else "\n"
                f.write(lead + "".join(l + "\n" for l in lines))
        if cursor != last_id:
            os.makedirs(os.path.dirname(SHADOW_CURSOR) or ".", exist_ok=True)
            tmp = SHADOW_CURSOR + ".tmp"
            with open(tmp, "w") as f:
                json.dump({"last_id": cursor}, f)
            os.replace(tmp, SHADOW_CURSOR)
    print(json.dumps({"fetched": fetched, "appended": 0 if dry_run else len(lines), "would_append": len(lines) if dry_run else None,
                      "skipped_dupe": dupes, "last_id": cursor, "dry_run": dry_run}))


if __name__ == "__main__":
    main("--dry-run" in sys.argv[1:])
