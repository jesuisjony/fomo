"""Read local archives and report matched paper benchmarks without trading access."""

import argparse
from datetime import date, datetime, timedelta, timezone
import json
from math import isfinite
import os
from pathlib import Path
from statistics import median

from paper_audit import compare
from paper_replay import history
from strategies.gate import evaluate_frozen, replay_window


def sprint_forward(candidates, start, cutoff, end):
    for name in ("H1", "H2", "H3", "H4"):
        if name not in candidates:
            continue
        bars, fit = candidates[name]
        adverse = name == "H3"
        report, frozen = evaluate_frozen(bars, start, cutoff, fit, adverse=adverse)
        if not report["passed"]:
            continue
        forward = sorted((b for b in bars if cutoff <= b.time < end),
                         key=lambda b: (b.time, b.chain, b.token))
        if not forward:
            raise ValueError("Missing forward history")
        results = replay_window(forward, cutoff, end, frozen, adverse=adverse)
        return dict(hypothesis=name, gate=report, forward=results)
    return None


def stress(root):
    bars, _ = history(root / "2024", "spot")
    moves = [abs(float(row[4]) / float(row[1]) - 1) for row in bars]
    result = median(moves)
    if not all(map(isfinite, moves)) or not isfinite(result) or result <= 0:
        raise ValueError("Invalid historical stress")
    return result


def evaluate(root, today):
    cost = float(os.environ["FOMO_PAPER_COSTS"])
    if cost != stress(root):
        raise ValueError("Cost differs from the historical stress")
    periods = [(date(2024, 12, 31), "retrospective")]
    if today > date(2027, 1, 31):
        periods.append((date(2027, 1, 31), "prospective"))
    reports = []
    for end, label in periods:
        first = date(end.year, 1, 1)
        start = first + timedelta(days=2)
        for kind in ("spot", "futures"):
            data = history(root / str(end.year), kind, year=end.year, through=end.month)
            scenarios = compare(kind, *data, start, end, [0., cost], first=first)
            for scenario in scenarios:
                scenario["stress"] = bool(scenario.pop("cost"))
                reports.append(dict(window=label, start=str(start), end=str(end), **scenario))
    return reports


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--stress", action="store_true")
    args = parser.parse_args()
    if args.stress:
        print(stress(args.root))
    else:
        result = evaluate(args.root, datetime.now(timezone.utc).date())
        print(json.dumps(result, indent=2, allow_nan=False))
