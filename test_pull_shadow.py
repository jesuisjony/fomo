#!/usr/bin/env python3
import contextlib, io, json, os, shutil, sys, tempfile, types

HERE = os.path.dirname(os.path.abspath(__file__))
tmp = tempfile.mkdtemp(dir=HERE, prefix=".tmp_pull_")
try:
    log, cur = os.path.join(tmp, "shadow_log.jsonl"), os.path.join(tmp, "cursor.json")
    os.environ.update(SHADOW_LOG=log, SHADOW_CURSOR=cur)
    rows = [{"id": i, "sig": f"s{i}", "time_iso_art": "t", "trader": "bravo", "side": "BUY", "token_mint": "M", "relay": i % 2,
             "relay_chain": "4663" if i % 2 else None, "route": "PUMP_FUN"} for i in range(1, 503)]
    calls = []

    def admin(method, path, body=None):
        calls.append(path)
        after = int(path.split("after=")[1].split("&")[0])
        page = [r for r in rows if r["id"] > after][:500]
        return 200, json.dumps({"rows": page, "next_after": page[-1]["id"] if page else after})

    sys.modules["common"] = types.SimpleNamespace(admin=admin, HERE=HERE)
    sys.path.insert(0, HERE)
    import pull_shadow

    with open(log, "w") as f:
        f.write('{"signature": "s1"}\n{"tx": "s2"}\nnot json\n{"sig": "s3"}')
    with contextlib.redirect_stdout(io.StringIO()) as out:
        pull_shadow.main(dry_run=True)
    assert not os.path.exists(cur), "dry run writes no cursor"
    assert open(log).read().endswith('{"sig": "s3"}'), "dry run leaves log untouched"

    calls.clear()
    with contextlib.redirect_stdout(io.StringIO()) as out:
        pull_shadow.main(dry_run=False)
    summary = json.loads(out.getvalue().strip().splitlines()[-1])
    assert summary == {"fetched": 502, "appended": 499, "would_append": None, "skipped_dupe": 3, "last_id": 502, "dry_run": False}, summary
    assert calls == ["/shadow?after=0&limit=500", "/shadow?after=500&limit=500"], calls
    lines = open(log).read().splitlines()
    assert lines[3] == '{"sig": "s3"}', "missing trailing newline repaired before appending"
    new = [json.loads(l) for l in lines[4:]]
    assert len(new) == 499 and new[0]["signature"] == "s4" and new[0]["alerted"] is False and new[0]["source"] == "worker-v10s"
    assert {new[0]["via"], new[1]["via"]} == {"solana", "relay:4663"}
    assert json.load(open(cur)) == {"last_id": 502}

    calls.clear()
    with contextlib.redirect_stdout(io.StringIO()) as out:
        pull_shadow.main(dry_run=False)
    assert json.loads(out.getvalue().strip())["appended"] == 0 and calls == ["/shadow?after=502&limit=500"], "rerun is a no-op"

    rows.append({"id": 503, "sig": "s503", "ts_ms": 1700000001234, "time_iso_art": "t", "trader": "bravo", "side": "BUY", "token_mint": "M",
                 "relay": 0, "relay_chain": None, "route": "PUMP_FUN"})
    with contextlib.redirect_stdout(io.StringIO()) as out:
        pull_shadow.main(dry_run=False)
    exported = json.loads(open(log).read().splitlines()[-1])
    assert exported["signature"] == "s503" and exported["ts_ms"] == 1700000001234, exported
    print("test_pull_shadow: all passed")
finally:
    shutil.rmtree(tmp)
