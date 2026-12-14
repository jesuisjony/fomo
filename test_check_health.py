#!/usr/bin/env python3
import http.server, json, os, socket, subprocess, sys, threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = os.path.dirname(os.path.abspath(__file__))
TOKEN = "fake-admin-token-0123"
NOW = 1_800_000_000_000
MIN = 60_000
answer = {}


class Admin(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        ok = self.headers.get("Authorization") == "Bearer " + TOKEN and self.path == "/log?limit=1"
        status, body = (200, answer["body"]) if ok else (401, {"error": "unauthorized"})
        data = json.dumps(body).encode()
        self.send_response(answer.get("status", status) if ok else status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


def log(last_event_ms=None, last_shadow_ms=None, last_raw_ms=None, pending=0):
    return {"now_ms": NOW, "counts": [{"event": "received", "n": 3}, {"event": "skip_small_trade", "n": 9}], "noise_counts": [], "rows": [],
            "intake": {"last_event_ms": last_event_ms, "last_shadow_ms": last_shadow_ms, "last_raw_ms": last_raw_ms, "pending_forwards": pending}}


def run(base, token=TOKEN, limit="30"):
    env = {"PATH": os.environ["PATH"], "WORKER_BASE_URL": base, "ADMIN_TOKEN": token, "FOMO_CONFIG": os.path.join(HERE, "no-such-config.json")}
    if limit is not None:
        env["HEALTH_MAX_WEBHOOK_AGE_MIN"] = limit
    p = subprocess.run([sys.executable, "-I", os.path.join(HERE, "check_health.py")], env=env, capture_output=True, text=True, timeout=30)
    out = p.stdout + p.stderr
    assert TOKEN not in out, out
    return p.returncode, out


server = http.server.HTTPServer(("127.0.0.1", 0), Admin)
threading.Thread(target=server.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{server.server_port}"
try:
    answer.update(body=log(last_event_ms=NOW - 50 * MIN, last_shadow_ms=NOW - 2 * MIN, last_raw_ms=NOW - 40 * MIN, pending=1))
    code, out = run(base)
    assert code == 0, out
    for line in ("last webhook event: 2.0 min ago", "last shadow trade: 2.0 min ago", "events in the last day: received=3 skip_small_trade=9",
                 "pending forwards: 1", "intake alive"):
        assert line in out, (line, out)

    answer.update(body=log(last_event_ms=NOW - 5 * MIN))
    code, out = run(base)
    assert code == 0 and "last shadow trade: never" in out, out

    answer.update(body=log(last_event_ms=NOW - 50 * MIN, last_raw_ms=NOW - 45 * MIN))
    code, out = run(base)
    assert code != 0, out
    assert "stale: last webhook event 45.0 min ago, over the 30 min limit in HEALTH_MAX_WEBHOOK_AGE_MIN" in out, out

    answer.update(body=log())
    code, out = run(base)
    assert code != 0 and "stale: the Worker has recorded no webhook event" in out, out

    answer.update(body={"now_ms": NOW, "counts": [], "rows": []})
    code, out = run(base)
    assert code != 0 and "no intake fields" in out, out

    answer.update(body="<html>", status=502)
    code, out = run(base)
    assert code != 0 and "admin API answered HTTP 502" in out, out
    answer.pop("status")

    code, out = run(base, token="wrong-token")
    assert code != 0 and "admin API answered HTTP 401" in out, out

    code, out = run(base, limit=None)
    assert code != 0 and "missing setting HEALTH_MAX_WEBHOOK_AGE_MIN" in out, out

    code, out = run(base, limit="soon")
    assert code != 0 and "must be a positive number" in out, out
finally:
    server.shutdown()

with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    closed = s.getsockname()[1]
code, out = run(f"http://127.0.0.1:{closed}")
assert code != 0 and "admin API unreachable" in out and "Traceback" not in out, out


OFFLINE_RUN = """
import runpy, sys
def offline(event, args):
    if event.startswith("socket.") or event in ("subprocess.Popen", "os.system"):
        raise AssertionError(event)
sys.addaudithook(offline)
runpy.run_path("check_health.py", run_name="__main__")
"""


def readiness(shadows, outcomes, expected_code):
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        for name in ("check_health.py", "common.py", "intent.py", "spot.py", "authorization.py", "whale_mcp.py"):
            (root / name).write_bytes((Path(HERE) / name).read_bytes())
        logs = {"shadow_log.jsonl": shadows, "intent_log.jsonl": outcomes}
        for name, rows in logs.items():
            (root / name).write_text("".join(json.dumps(row) + "\n" for row in rows))
        before = {name: (root / name).read_bytes() for name in logs}
        result = subprocess.run([sys.executable, "-I", "-c", OFFLINE_RUN, "--readiness", "candidate"],
                                cwd=root, capture_output=True, text=True, timeout=10)
        assert result.returncode == expected_code, result
        assert before == {name: (root / name).read_bytes() for name in logs}
        report = json.loads(result.stdout)
        assert report["can_request_approval"] is (expected_code == 0), report
        return report


today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
week = [today - timedelta(days=i) for i in range(7, 0, -1)]
shadows, fills = [], []
for i, day in enumerate(week):
    trade = dict(trader="candidate", token="asset", side="SELL" if i == 6 else "BUY")
    shadows.append(dict(trade, signature=str(i), ts_ms=int(day.timestamp() * 1000)))
    fills.append(dict(trade, sig=str(i), kind="fill", status="paper_fill", command={"mode": "paper"},
                      fill={"buy": {"amount": "1"}, "sell": {"amount": "1"}}))
fills[-1]["realized"] = -1.25
complete = readiness(shadows, fills, 0)
assert complete["days"] == {day.date().isoformat(): 1 for day in week}, complete
assert complete["realized"] == -1.25, complete
assert complete["rehearsal"]["stopped"] and complete["rehearsal"]["recovered"], complete

other = dict(shadows[0], trader="other")
current = dict(shadows[0], signature="today", ts_ms=int(today.timestamp() * 1000))
missing = readiness(shadows[1:] + [other, current], fills[1:], 1)
assert missing["missing_days"] == [week[0].date().isoformat()], missing
assert readiness(shadows + [dict(shadows[0], signature="pending")], fills, 1)["gaps"]
assert readiness(shadows, fills + [dict(fills[0], sig="orphan")], 1)["gaps"]
assert readiness(shadows + [shadows[0]], fills, 1)["duplicates"]
duplicate = readiness(shadows, fills + [fills[-1]], 1)
assert duplicate["duplicates"] and duplicate["realized"] != -2.5, duplicate
for invalid in (dict(command={"mode": "live"}), dict(status="error"), dict(token="wrong"), dict(fill={})):
    assert readiness(shadows, [dict(fills[0], **invalid)] + fills[1:], 1)["gaps"]
print("test_check_health: all passed")
