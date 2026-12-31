import hashlib
import json
from collections import defaultdict, deque
from datetime import datetime, timezone
from itertools import groupby
from pathlib import Path
from statistics import median

from strategies import data, gate
from strategies.engine import DAY, ExitRules, simulate


HOUR = 3600
START = int(datetime(2026, 5, 31, tzinfo=timezone.utc).timestamp())
SPLIT = START + 30 * DAY
END = SPLIT + 30 * DAY
EXITS = ExitRules(1.15, 0.92, 72 * HOUR, 7 * DAY)


def signals(bars, start):
    history = defaultdict(deque)
    pending = defaultdict(list)
    for hour, minutes in groupby(bars, key=lambda b: b.time // HOUR):
        now = (hour + 1) * HOUR
        volumes = defaultdict(float)
        closes = {}
        for bar in minutes:
            if bar.padded or bar.hourly_reference:
                continue
            key = bar.chain, bar.token
            volumes[key] += bar.volume
            closes[key] = bar.close

        for key, close in closes.items():
            prior = history[key]
            while prior and prior[0][0] < now - 7 * DAY:
                prior.popleft()
            levels = [(t, low) for t, low in pending[key] if t >= now - DAY]
            positive = [v for t, _, v in prior if t >= now - DAY and v > 0]
            if levels and positive and volumes[key] >= median(positive):
                remaining = [(t, low) for t, low in levels if close < low * 1.02]
                if len(remaining) < len(levels):
                    yield now, *key, True
                levels = remaining
            if prior and now > start + 7 * DAY and close > 0:
                low = min(price for _, price, _ in prior)
                if close < low:
                    levels.append((now, low))
            pending[key] = levels
            prior.append((now, close, volumes[key]))


def evaluate(bars):
    ordered = sorted((b for b in bars if START <= b.time < END), key=lambda b: b.time)
    report = {}
    for name, left, right in (("train", START, SPLIT), ("test", SPLIT, END)):
        sample = [b for b in ordered if left <= b.time < right]
        if not sample:
            raise ValueError("Both halves require data")
        entries = list(signals(sample, left))
        report[name] = {
            delay: gate.metrics(simulate(sample, entries, left, right, delay, exits=EXITS))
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
        raise ValueError("Expected the frozen reclaim window")
    chains = {pool["chain"] for pool in roster["pools"]}
    if chains != {"solana", "base"}:
        raise ValueError("Expected Solana and Base")
    path = data.fetch_manifest(manifest, digest, manifest.parent)
    coverage = {}
    pools = json.loads(path.read_bytes())["pools"]
    for chain in sorted(chains):
        cohort = [pool for pool in pools if pool["chain"] == chain]
        coverage[chain] = dict(
            pools=len(cohort),
            unavailable=sum("unavailable" in pool for pool in cohort),
            candles=sum((END - START) // 60 - pool["missing_minutes"]
                        for pool in cohort if "rows" in pool),
        )
    report = dict(roster_sha256=digest, coverage=coverage)
    if not any(row["unavailable"] for row in coverage.values()):
        report["results"] = evaluate(data.load(path))
    return report
