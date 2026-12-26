import argparse
import hashlib
import json
import math
from bisect import bisect_right
from pathlib import Path

from strategies import data, gate
from strategies.h1 import Profile, fit_h1


def run(manifest, cache=None):
    payload = Path(manifest).read_bytes()
    cohort = json.loads(payload)
    start, end = cohort["start"], cohort["end"]
    pools = []
    profiles = {}
    for row in cohort["pools"]:
        key = row["chain"], row["token"]
        shares = {int(t): v for t, v in row["concentration"].items()}
        liquidity = {int(t): v for t, v in row["liquidity"].items()}
        if not liquidity or not all(math.isfinite(v) and v >= 0 for v in liquidity.values()):
            raise ValueError("Expected historical liquidity ratios")
        if key in profiles or not 0 < row["fee_bps"] < 10000 or not 0 < row["gas_bps"] < 10000:
            raise ValueError("Expected unique pools with positive costs")
        profiles[key] = Profile(row["graduated"], shares)
        pools.append(data.Pool(*key, row["address"], row["fee_bps"], row["gas_bps"], liquidity,
                               tuple(row.get("verified_dead", ()))))
    if {p.chain for p in pools} != {"solana", "base"}:
        raise ValueError("Expected both chains")
    path = Path(cache) if cache else data.fetch(pools, start, end)
    bars = data.load(path)
    dataset = json.loads(path.read_bytes())
    expected = [(p.chain, p.token, f"{data.SOURCE}/{p.chain}/pools/{p.address}", p.fee_bps, p.gas_bps)
                for p in pools]
    actual = [(p["chain"], p["token"], p["url"], p["fee_bps"], p["gas_bps"])
              for p in dataset["pools"]]
    if (dataset["source"] != data.SOURCE or actual != expected
            or (dataset["start"], dataset["end"]) != (start, end)):
        raise ValueError("Cache does not match the cohort")
    observations = {(p.chain, p.token): sorted(p.liquidity) for p in pools}
    ratios = {(p.chain, p.token): p.liquidity for p in pools}
    confirmed = {(p.chain, p.token): set(p.verified_dead) for p in pools}
    coverage = set()
    split = start + (end - start) // 120 * 60
    for bar in bars:
        key = bar.chain, bar.token
        if (bar.source == "dead") != (bar.time in confirmed[key]):
            raise ValueError("Death evidence differs from manifest")
        times = observations[key]
        i = bisect_right(times, bar.time) - 1
        if i < 0 or ratios[key][times[i]] != bar.liquidity:
            raise ValueError("Historical liquidity differs from cache")
        if 86400 <= bar.time + 60 - profiles[key].graduated <= 7 * 86400:
            coverage.add((bar.chain, bar.time < split))
    if len(coverage) != 4:
        raise ValueError("Expected eligible ages on both chains in both halves")
    return dict(source=data.SOURCE, fetched_at=dataset["fetched_at"], sha256=path.stem,
                manifest_sha256=hashlib.sha256(payload).hexdigest(),
                **gate.evaluate(bars, start, end, fit_h1(profiles)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("manifest")
    parser.add_argument("--cache")
    args = parser.parse_args()
    print(json.dumps(run(args.manifest, args.cache), indent=2, allow_nan=False))
