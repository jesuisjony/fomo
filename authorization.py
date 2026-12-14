import json
import sqlite3
import subprocess
import time
from contextlib import closing
from pathlib import Path

STATE = Path(__file__).resolve().parent / "secrets"


def approval_payload(run_id, test_id, expires_at, command):
    payload = {"strategy": "fomo", "run_id": run_id, "test_id": test_id,
               "expires_at": expires_at, "action": "swap", "command": command}
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def require_live_test(cfg):
    run_id, test_id, expires_at = (cfg.get(k) for k in ("run_id", "test_id", "expires_at"))
    if not all(isinstance(i, str) and i.strip() for i in (run_id, test_id)):
        raise PermissionError("missing live test identity")
    if type(expires_at) is not int or expires_at <= time.time():
        raise PermissionError("invalid live test scope or expiry")
    return run_id, test_id, expires_at


def consume_approval(cfg, command):
    run_id, test_id, expires_at = require_live_test(cfg)
    try:
        subprocess.run(
            ["ssh-keygen", "-Y", "verify", "-f", STATE / "allowed_signers",
             "-I", "jhonny", "-n", "fomo-live", "-s", STATE / "approval.sig"],
            input=approval_payload(run_id, test_id, expires_at, command),
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, timeout=5,
        )
        with closing(sqlite3.connect(STATE / "fomo-approvals.sqlite3")) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS consumed (test_id TEXT PRIMARY KEY)")
            if expires_at <= time.time():
                raise PermissionError("expired live test")
            db.execute("INSERT INTO consumed VALUES (?)", (test_id,))
    except (OSError, subprocess.SubprocessError, sqlite3.Error, ValueError) as exc:
        raise PermissionError("live approval refused") from exc
