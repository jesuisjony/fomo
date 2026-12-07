#!/usr/bin/env python3
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import admin
if len(sys.argv) > 1 and sys.argv[1] == "raw":
    st, b = admin("GET", f"/raw?limit={sys.argv[2] if len(sys.argv) > 2 else 3}"); print(st, b[:20000])
else:
    st, b = admin("GET", f"/log?limit={sys.argv[1] if len(sys.argv) > 1 else 30}"); d = json.loads(b)
    print("counts:", d["counts"]); print("noise_counts:", d.get("noise_counts"))
    for r in d["rows"]: print(r["id"], r["ts_ms"], (r["sig"] or "")[:20], r["event"], r["kind"], r["usdc_net"], r["status"], (r["detail"] or "")[:80])
