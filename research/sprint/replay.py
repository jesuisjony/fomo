import argparse
import hashlib
import json
from pathlib import Path

from strategies import data, gate
from strategies.h2 import BENCHMARK, HOUR


def replay(manifest, cache, universe, fit, *, period=HOUR, minimum_age=0, adverse=False):
    payload = Path(manifest).read_bytes()
    cohort = json.loads(payload)
    start, end = cohort["start"], cohort["end"]
    if not 60 * gate.DAY <= end - start <= 90 * gate.DAY:
        raise ValueError("Expected 60 to 90 days")
    if start % period or end % period or (end - start) % (2 * period):
        raise ValueError("Expected two aligned halves")
    pools = []
    for row in cohort["pools"]:
        chain, token = row["chain"], row["token"]
        if token not in universe.get(chain, ()) or min(row["fee_bps"], row["gas_bps"]) <= 0:
            raise ValueError("Unexpected pool or costs")
        proxy = data.VolumeProxy(cohort["unit"], token == BENCHMARK[chain])
        if minimum_age and not proxy.hourly_reference:
            created = row.pop("created_at", None)
            if type(created) is not int or not 0 < created <= start - minimum_age:
                raise ValueError("Missing or insufficient pool age")
        pools.append(data.Pool(**row, liquidity=proxy))
    expected = {(chain, token) for chain, tokens in universe.items() for token in tokens}
    if len(pools) != len(expected) or {(p.chain, p.token) for p in pools} != expected:
        raise ValueError("Expected the complete cohort")
    path = Path(cache) if cache else data.fetch(pools, start, end)
    bars = data.load(path)
    dataset = json.loads(path.read_bytes())
    if (dataset["source"], dataset["start"], dataset["end"]) != (data.SOURCE, start, end):
        raise ValueError("Wrong source or window")
    for p, record in zip(pools, dataset["pools"], strict=True):
        if not p.metadata().items() <= record.items():
            raise ValueError("Cache does not match the cohort")
        if p.liquidity.hourly_reference:
            times = [row[0] + 60 for row in record["rows"]]
            if times != list(range(start + HOUR, end + HOUR, HOUR)):
                raise ValueError("Incomplete regime history")
        elif record["rows"][0][0] >= start + gate.DAY:
            raise ValueError("Missing initial coverage")
    return dict(source=data.SOURCE, fetched_at=dataset["fetched_at"], sha256=path.stem,
                manifest_sha256=hashlib.sha256(payload).hexdigest(),
                **gate.evaluate(bars, start, end, fit, adverse=adverse))


def main(run):
    parser = argparse.ArgumentParser()
    parser.add_argument("manifest")
    parser.add_argument("--cache")
    args = parser.parse_args()
    print(json.dumps(run(args.manifest, args.cache), indent=2, allow_nan=False))
