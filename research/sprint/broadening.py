import hashlib
import json
from collections import defaultdict, deque
from datetime import datetime, timezone
from math import fsum
from pathlib import Path
from statistics import median, quantiles

from strategies import data, gate
from strategies.engine import DAY, ExitRules, simulate
from strategies.h2 import BENCHMARK


HOUR = 3600
START = int(datetime(2026, 3, 31, tzinfo=timezone.utc).timestamp())
END = int(datetime(2026, 5, 31, tzinfo=timezone.utc).timestamp())
SPLIT = (START + END) // 2
EXITS = ExitRules(1.12, 0.90, 72 * HOUR, 0)
WEEK = 7 * DAY // HOUR


def signals(bars, start, end):
    volumes = defaultdict(lambda: defaultdict(float))
    closes = {}
    references = {}
    for bar in bars:
        if bar.padded or not start <= bar.time < end:
            continue
        now = (bar.time // HOUR + 1) * HOUR
        if bar.hourly_reference:
            references[now, bar.chain] = bar.close
        else:
            key = bar.chain, bar.token
            volumes[key][now] += bar.volume
            closes[now, key] = bar.close

    history = {key: deque(maxlen=WEEK + 1) for key in volumes}
    for now in range(start + DAY, end, HOUR):
        hours = range(now - DAY + HOUR, now + HOUR, HOUR)
        trailing = {key: fsum(row.get(t, 0) for t in hours) for key, row in volumes.items()}
        total = fsum(trailing.values())
        if not total:
            for prior in history.values():
                prior.clear()
            continue
        for key, volume in trailing.items():
            chain, token = key
            share = volume / total
            prior = history[key]
            old = closes.get((now - DAY, key), 0)
            close = closes.get((now, key), 0)
            ref = references.get((now - DAY, chain), 0)
            if (len(prior) == WEEK + 1 and old > 0 and 1 < close / old < 1.15
                    and ref > 0 and references.get((now, chain), 0) / ref >= 0.94):
                values = list(prior)
                if (prior[-1] <= median(values[:-1])
                        and share >= quantiles(values[1:], method="inclusive")[2]):
                    yield now, chain, token, share - prior[-1]
            prior.append(share)


def evaluate(bars):
    ordered = sorted((b for b in bars if START <= b.time < END), key=lambda b: b.time)
    report = {}
    for name, left, right in (("train", START, SPLIT), ("test", SPLIT, END)):
        sample = [b for b in ordered if left <= b.time < right]
        if not sample:
            raise ValueError("Both halves require data")
        priorities = {(now, chain, token): increase
                      for now, chain, token, increase in signals(sample, left, right)}
        entries = [(*key, True) for key in priorities]
        report[name] = {
            delay: gate.metrics(simulate(sample, entries, left, right, delay,
                                         exits=EXITS, priorities=priorities))
            for delay in (60, 300)
        }
    report.update(gate.promotion(report["train"][60], report["test"][60], report["test"][300]))
    return report


def replay(manifest: Path, digest: str):
    payload = manifest.read_bytes()
    if hashlib.sha256(payload).hexdigest() != digest:
        raise ValueError("Manifest checksum mismatch")
    roster = json.loads(payload)
    if (roster["start"], roster["end"]) != (START, END):
        raise ValueError("Expected the frozen broadening window")
    pools = []
    for row in roster["pools"]:
        chain = row["chain"]
        if chain not in BENCHMARK or min(row["fee_bps"], row["gas_bps"]) <= 0:
            raise ValueError("Unexpected chain or costs")
        proxy = data.VolumeProxy(row.pop("volume_unit"), row["token"] == BENCHMARK[chain])
        pools.append(data.Pool(**row, liquidity=proxy))
    for chain in BENCHMARK:
        flags = [p.liquidity.hourly_reference for p in pools if p.chain == chain]
        if flags.count(True) != 1 or False not in flags:
            raise ValueError("Expected one reference and at least one candidate per chain")
    path = data.fetch(pools, START, END, manifest.parent)
    coverage = {}
    records = json.loads(path.read_bytes())["pools"]
    for chain in BENCHMARK:
        cohort = [row for row in records if row["chain"] == chain]
        candidates = [row for row in cohort if not row["hourly_reference"]]
        reference = next(row for row in cohort if row["hourly_reference"])
        coverage[chain] = dict(
            pools=len(candidates),
            unavailable=sum("unavailable" in row for row in cohort),
            candles=sum((END - START) // 60 - row["missing_minutes"]
                        for row in candidates if "rows" in row),
            reference_hours=len(reference.get("rows", ())),
        )
    report = dict(roster_sha256=digest, coverage=coverage)
    if not any(row["unavailable"] for row in coverage.values()):
        report["results"] = evaluate(data.load(path))
    return report
