"""Compare public benchmarks on matching execution dates, using local archives."""

import argparse
from datetime import date, timedelta
import json
from pathlib import Path

from paper_replay import daily_replay, history
from paper_statistics import dated_sensitivity


def compare(kind, bars, funding, start, end, costs, *, first=date(2024, 1, 1)):
    if not first + timedelta(days=2) <= start <= end <= date(first.year, 12, 31):
        raise ValueError("Both signals need prior history within the evaluation year")
    scenarios = []
    for delay in (0, 1):
        returns = daily_replay(kind, bars, funding, delay)
        dated = ((first + timedelta(days=i), r) for i, r in enumerate(returns, delay + 1))
        window = ((day, r) for day, r in dated if start <= day <= end)
        summaries = dated_sensitivity(start, end, window, costs)
        for cost, summary in zip(costs, summaries):
            scenarios.append(dict(market=kind, extra_days=delay, cost=cost, **summary))
    return scenarios


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("start", type=date.fromisoformat)
    parser.add_argument("end", type=date.fromisoformat)
    parser.add_argument("costs", type=float, nargs="+")
    args = parser.parse_args()
    results = []
    for kind in ("spot", "futures"):
        results.extend(compare(kind, *history(args.directory, kind),
                               args.start, args.end, args.costs))
    print(json.dumps(dict(start=str(args.start), end=str(args.end), scenarios=results),
                     allow_nan=False, indent=2))


if __name__ == "__main__":
    main()
