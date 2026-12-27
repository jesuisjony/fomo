import argparse
import base64
import hashlib
import json
from pathlib import Path

from strategies.backfill_solana import verify
from .h2 import UNIVERSE


H2_CACHE = "nxumJTxbjczzEfIsZDhlmbmskL/3TMrHQxTDXS8zRtY="


def reconcile(directory, cache):
    result = verify(directory)
    payload = cache.read_bytes()
    if base64.b64encode(hashlib.sha256(payload).digest()).decode() != H2_CACHE:
        raise ValueError("Expected frozen H2 cache")
    cohort = json.loads(payload)
    expected = {p["url"].rsplit("/", 1)[1]: p["token"] for p in cohort["pools"]
                if p["chain"] == "solana" and p["token"] != "SOL"}
    if set(expected.values()) != UNIVERSE["solana"] - {"SOL"}:
        raise ValueError("Unexpected H2 cohort")
    matches = set()
    for path in directory.glob("graduations-*.jsonl"):
        with path.open() as stream:
            for line in stream:
                address = json.loads(line)["address"]
                if address in expected:
                    matches.add(expected[address])
    start, end, _, _ = map(int, directory.name.split("-"))
    return dict(**result, matched=sorted(matches), missing=sorted(set(expected.values()) - matches),
                same_discovery_window=(start, end) == (cohort["start"], cohort["end"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("cache", type=Path)
    args = parser.parse_args()
    print(json.dumps(reconcile(args.directory, args.cache)))
