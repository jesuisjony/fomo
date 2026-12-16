"""Offline BTCUSDT benchmarks on Binance public monthly archives."""

import csv
from datetime import date
from io import TextIOWrapper
from math import isfinite
from pathlib import Path
import sys
from zipfile import ZipFile


def rows(root, kind, months):
    for month in months:
        with ZipFile(root / f"{kind}-{month:02}.zip") as archive:
            name, = archive.namelist()
            with archive.open(name) as stream:
                reader = csv.reader(TextIOWrapper(stream))
                if kind != "spot":
                    next(reader)
                yield from reader


def history(root, kind, *, year=2024, through=12):
    months = range(1, through + 1)
    bars = list(rows(root, kind, months))
    first = date(year, 1, 1)
    stop = date(year + 1, 1, 1) if through == 12 else date(year, through + 1, 1)
    days = (stop - first).days
    start = (first - date(1970, 1, 1)).days
    unit = 86400000000 if kind == "spot" and year >= 2025 else 86400000
    if [int(b[0]) for b in bars] != [(start + i) * unit for i in range(days)]:
        raise ValueError("Expected complete UTC daily history")
    funding = [0.] * days
    if kind == "futures":
        rates = list(rows(root, "funding", months))
        if [int(r[0]) // 3600000 for r in rates] != list(range(start*24, (start+days)*24, 8)):
            raise ValueError("Incomplete funding history")
        for i, row in enumerate(rates):
            funding[i // 3] += float(row[2])
    return bars, funding


def daily_replay(kind, bars, funding, delay=0):
    """Yield None for idle sessions. Delay counts extra UTC days after the signal."""
    if kind not in ("spot", "futures"):
        raise ValueError("Unknown market")
    if type(delay) is not int or delay < 0:
        raise ValueError("Expected nonnegative whole-day delay")
    lag = delay + 1
    if len(bars) != len(funding) or not all(map(isfinite, funding)):
        raise ValueError("Expected aligned finite funding")
    for bar in bars:
        if not all(isfinite(x) and x > 0 for x in (float(bar[1]), float(bar[4]))):
            raise ValueError("Expected positive finite prices")
        if kind == "spot":
            volume, buys = float(bar[5]), float(bar[9])
            if not isfinite(volume) or not 0 <= buys <= volume:
                raise ValueError("Invalid spot volume")
    for previous, current, rate in zip(bars, bars[lag:], funding[lag:]):
        if kind == "spot":
            buys = float(previous[9])
            sells = float(previous[5]) - buys
            side = int(buys > sells)
        else:
            change = float(previous[4]) - float(previous[1])
            side = (change > 0) - (change < 0)
        if side:
            yield side * (float(current[4]) / float(current[1]) - 1 - rate)
        else:
            yield None


def replay(kind, bars, funding):
    yield from (r for r in daily_replay(kind, bars, funding) if r is not None)


def metrics(returns):
    equity = peak = 1.
    drawdown = wins = count = 0
    for value in returns:
        if not isfinite(value) or value <= -1:
            raise ValueError("Invalid return or exhausted equity")
        equity *= 1 + value
        peak = max(peak, equity)
        drawdown = max(drawdown, 1 - equity / peak)
        count += 1
        wins += value > 0
    if not count:
        raise ValueError("No trades")
    return wins / count, drawdown, equity - 1


if __name__ == "__main__":
    for market in ("spot", "futures"):
        result = metrics(replay(market, *history(Path(sys.argv[1]), market)))
        print(market, "win {:.2%} drawdown {:.2%} PnL {:.2%}".format(*result))
