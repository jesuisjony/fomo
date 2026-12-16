"""Offline ratios for a complete calendar of daily net returns."""

from math import isfinite, sqrt
from statistics import fmean, stdev


def daily_statistics(calendar):
    """Use None for idle days and zero for completed break-even trades."""
    series = list(calendar)
    trades = [r for r in series if r is not None]
    if not trades or any(not isfinite(r) or r <= -1 for r in trades):
        raise ValueError("Expected completed trades with valid decimal returns")
    daily = [0.0 if r is None else r for r in series]
    losses = -sum(r for r in trades if r < 0)
    deviation = stdev(daily) if len(daily) > 1 else 0
    downside = sqrt(fmean(min(r, 0) ** 2 for r in daily))
    annual = fmean(daily) * sqrt(365)
    return {
        "completed": len(trades),
        "expectancy": fmean(trades),
        "profit_factor": sum(max(r, 0) for r in trades) / losses if losses else None,
        "sharpe": annual / deviation if deviation else None,
        "sortino": annual / downside if downside else None,
    }


def cost_sensitivity(calendar, costs):
    """Charge each completed round trip once, keeping idle days in the calendar."""
    from paper_replay import metrics

    gross = list(calendar)
    scenarios = []
    for cost in costs:
        if not isfinite(cost) or cost < 0:
            raise ValueError("Expected finite nonnegative execution costs")
        net = [None if r is None else r - cost for r in gross]
        stats = daily_statistics(net)
        win, drawdown, pnl = metrics(r for r in net if r is not None)
        scenarios.append(dict(stats, win_rate=win, drawdown=drawdown, pnl=pnl))
    return scenarios


def dated_sensitivity(start, end, observations, costs):
    """Require explicit idle days so missing evidence cannot improve ratios."""
    from datetime import timedelta

    if end < start:
        raise ValueError("Reversed calendar")
    expected = start
    calendar = []
    for day, value in observations:
        if day != expected or day > end:
            raise ValueError("Missing, repeated or out-of-order day")
        if isinstance(value, bool):
            raise ValueError("Expected decimal return or explicit idle day")
        calendar.append(value)
        if day != end:
            expected += timedelta(days=1)
    if len(calendar) != (end - start).days + 1:
        raise ValueError("Incomplete calendar")
    return cost_sensitivity(calendar, costs)
