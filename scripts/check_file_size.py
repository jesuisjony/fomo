#!/usr/bin/env python3
import subprocess, sys

BUDGET = 300
GENERATED = {"worker.js"}
RATCHET = {"test_v10s.mjs": 699}
SOURCE = (".js", ".mjs", ".py", ".sh")

files = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"], capture_output=True, text=True, check=True).stdout.split()
bad = []
for path in sorted(set(files)):
    if not path.endswith(SOURCE) or path in GENERATED:
        continue
    try:
        with open(path) as f:
            lines = sum(1 for _ in f)
    except FileNotFoundError:
        continue
    limit = RATCHET.get(path, BUDGET)
    if lines > limit:
        bad.append(f"{path}: {lines} lines, budget {limit}. Split it by feature.")
    elif path in RATCHET and lines < limit:
        bad.append(f"{path}: {lines} lines, ratchet {limit}. Lower its RATCHET entry to {lines}, or delete it once the file is within {BUDGET}.")
missing = [p for p in RATCHET if p not in files]
bad += [f"{p}: in RATCHET but not tracked. Delete the entry." for p in missing]
if bad:
    sys.exit("\n".join(bad))
print(f"file sizes ok (budget {BUDGET} lines)")
