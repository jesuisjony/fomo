from bisect import bisect_left
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Iterable

from .data import Bar


Signal = tuple[int, str, str, bool]
SLOTS = 3
MINUTE = 60
DAY = 86400


@dataclass(frozen=True)
class Result:
    equity: tuple[float | None, ...]
    drawdown: float | None
    trades: tuple[tuple[str, str, float], ...]
    marks: tuple[tuple[str, str, float], ...] = ()
    coverage: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Position:
    basis: float
    quantity: float


def _swap(value: float, bar: Bar) -> float:
    if bar.liquidity <= 0:
        return 0.0
    net = value * (1 - bar.gas_bps / 10000) * (1 - bar.fee_bps / 10000)
    return net / (1 + 2 * net / bar.liquidity)


def simulate(bars: Iterable[Bar], signals: Iterable[Signal],
             start: int, end: int, delay: int, *, adverse=False) -> Result:
    if start >= end or delay < 0 or any(t % MINUTE for t in (start, end, delay)):
        raise ValueError("Expected an increasing minute window and nonnegative minute delay")

    prices = {}
    for bar in bars:
        if start <= bar.time < end:
            if bar.time % MINUTE or bar.source not in ("observed", "unknown", "padded", "reference", "dead"):
                raise ValueError("Invalid bar time or provenance")
            key = bar.time, bar.chain, bar.token
            if key in prices:
                raise ValueError("Duplicate minute bar")
            prices[key] = bar

    orders = {}
    counts = Counter(dict.fromkeys((
        "requested", "cancelled", "filled", "unsupported_signal", "unsupported_entry",
        "unsupported_path", "late", "blocked", "write_offs", "missed_exits", "missing_marks",
    ), 0))
    for bar in prices.values():
        counts["bars_" + bar.source] += 1
    instruments = {(b.chain, b.token) for b in prices.values() if b.source != "reference"}
    counts["absent_minutes"] = len(instruments) * ((end - start) // MINUTE) - sum(
        (b.chain, b.token) in instruments for b in prices.values()
    )
    departures = defaultdict(list)
    events = sorted(set(signals))
    for close, chain, token, enter in events:
        if start < close <= end and not enter:
            departures[chain, token].append(close)

    for close, chain, token, enter in events:
        if not start < close <= end:
            continue
        if close % MINUTE:
            raise ValueError("Unaligned signal")
        key = chain, token
        due = close + delay
        if enter:
            counts["requested"] += 1
            exits = departures[key]
            i = bisect_left(exits, close)
            if i < len(exits) and exits[i] <= due and exits[i] < end:
                counts["cancelled"] += 1
                continue
            signal = prices.get((close - MINUTE, *key))
            if not signal or signal.source != "observed" or signal.volume <= 0:
                counts["unsupported_signal"] += 1
                continue
            if due >= end:
                counts["late"] += 1
                continue
            if adverse and any(not (b := prices.get((t, *key))) or not b.supported
                               for t in range(close, due, MINUTE)):
                counts["unsupported_path"] += 1
                continue
        if due < end:
            orders.setdefault(due, set()).add((enter, chain, token))

    cash = peak = 1.0
    drawdown = 0.0
    daily = [cash]
    positions = {}
    trades = []
    marks = []
    unresolved = set()

    def liquidate(key, proceeds):
        nonlocal cash
        cash += proceeds
        trades.append((*key, proceeds - positions.pop(key).basis))
        unresolved.discard(key)

    for time in range(start, end, MINUTE):
        for key in list(positions):
            bar = prices.get((time, *key))
            if bar and bar.source == "dead" and bar.liquidity == 0:
                liquidate(key, 0.0)
                counts["write_offs"] += 1

        for enter, chain, token in sorted(orders.get(time, ())):
            key = chain, token
            bar = prices.get((time, *key))
            if enter:
                if not bar or not bar.supported:
                    counts["unsupported_entry"] += 1
                    continue
                if key in positions or len(positions) == SLOTS or cash <= 0:
                    counts["blocked"] += 1
                    continue
                basis = cash / (SLOTS - len(positions))
                price = bar.high if adverse else bar.open
                positions[key] = Position(basis, _swap(basis, bar) / price)
                cash -= basis
                counts["filled"] += 1
            elif key in positions:
                if not bar or not bar.supported:
                    counts["missed_exits"] += 1
                    unresolved.add(key)
                    continue
                price = bar.low if adverse else bar.open
                liquidate(key, _swap(positions[key].quantity * price, bar))

        equity = cash
        terminal = time + MINUTE == end
        known = True
        for key, position in positions.items():
            bar = prices.get((time, *key))
            if not bar or not bar.supported:
                counts["missing_marks"] += 1
                known = False
                if terminal:
                    unresolved.add(key)
                continue
            price = bar.low if adverse and terminal else bar.close
            proceeds = _swap(position.quantity * price, bar)
            equity += proceeds
            if terminal:
                marks.append((*key, proceeds - position.basis))

        if known:
            peak = max(peak, equity)
            drawdown = max(drawdown, (peak - equity) / peak)
        if (time + MINUTE - start) % DAY == 0 or terminal:
            daily.append(equity if known else None)

    counts["unresolved"] = len(unresolved)
    counts["terminal_marks"] = len(marks)
    counts["unfilled"] = counts["requested"] - counts["filled"] - counts["cancelled"]
    return Result(tuple(daily), None if counts["missing_marks"] else drawdown,
                  tuple(trades), tuple(marks), dict(counts))
