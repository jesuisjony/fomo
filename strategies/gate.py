from collections import defaultdict
from itertools import groupby
from math import sqrt
from statistics import fmean, stdev

from .engine import simulate


DAY = 86400


def metrics(result):
    contributions = defaultdict(float)
    for chain, token, pnl in result.realized:
        contributions[chain, token] += pnl
    count = len(result.realized)
    total = sum(contributions.values())
    net = result.equity[-1] - 1
    daily = [b / a - 1 if a else 0 for a, b in zip(result.equity, result.equity[1:])]
    deviation = stdev(daily) if len(daily) > 1 else 0
    return {
        "trades": count,
        "audit": dict(result.audit, exit_coverage=count / result.audit["fills"]
                      if result.audit["fills"] else None),
        "win_rate": sum(pnl > 0 for _, _, pnl in result.realized) / count if count else None,
        "net_return": net,
        "sharpe": sqrt(365) * fmean(daily) / deviation if deviation else None,
        "drawdown": result.drawdown,
        "top_share": max(contributions.values()) / total
        if total > 0 else None,
    }


def promotion(train, test, sensitivity):
    checks = {
        "train_positive": train["net_return"] > 0,
        "test_positive": test["net_return"] > 0,
        "sensitivity_positive": sensitivity["net_return"] > 0,
        "enough_trades": test["trades"] >= 20,
        "diversified": test["top_share"] is not None and test["top_share"] < 0.5,
        "drawdown": test["drawdown"] <= 0.25,
    }
    return {"checks": checks, "passed": all(checks.values())}


def replay_window(sample, left, right, make_strategy, *, adverse=False):
    on_close = make_strategy()
    signals = [
        (t + 60, chain, token, enter)
        for t, minute in groupby(sample, key=lambda b: b.time)
        for chain, token, enter in on_close(tuple(minute))
    ]
    reports = {}
    for delay in (60, 300):
        result = metrics(simulate(sample, signals, left, right, delay, adverse=adverse))
        result["chains"] = {
            chain: metrics(simulate(
                [b for b in sample if b.chain == chain],
                [s for s in signals if s[1] == chain], left, right, delay, adverse=adverse,
            ))
            for chain in ("solana", "base")
        }
        reports[delay] = result
    return reports


def evaluate(bars, start, end, fit, *, adverse=False):
    report, _ = evaluate_frozen(bars, start, end, fit, adverse=adverse)
    return report


def evaluate_frozen(bars, start, end, fit, *, adverse=False):
    if start % 60 or end % 60 or not 60 * DAY <= end - start <= 90 * DAY:
        raise ValueError("Expected a minute-aligned window of 60 to 90 days")
    split = start + ((end - start) // 120) * 60
    ordered = sorted((b for b in bars if start <= b.time < end),
                     key=lambda b: (b.time, b.chain, b.token))
    train = tuple(b for b in ordered if b.time < split)
    test = tuple(b for b in ordered if b.time >= split)
    if not train or not test:
        raise ValueError("Both halves require data")
    make_strategy = fit(train)
    reports = {
        "train": replay_window(train, start, split, make_strategy, adverse=adverse),
        "test": replay_window(test, split, end, make_strategy, adverse=adverse),
    }
    decision = promotion(reports["train"][60], reports["test"][60], reports["test"][300])
    return dict(reports, **decision), make_strategy
