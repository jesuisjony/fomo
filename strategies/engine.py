from dataclasses import dataclass
from typing import Iterable

from .data import Bar


Signal = tuple[int, str, str, bool]
SLOTS = 3
MINUTE = 60
DAY = 86400


@dataclass(frozen=True)
class Result:
    equity: tuple[float, ...]
    drawdown: float
    trades: tuple[tuple[str, str, float], ...]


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
            key = bar.time, bar.chain, bar.token
            if key in prices:
                raise ValueError("Duplicate minute bar")
            prices[key] = bar

    orders = {}
    for close, chain, token, enter in signals:
        if (close - MINUTE, chain, token) in prices and close + delay < end:
            if adverse and enter:
                pending = (prices.get((t, chain, token)) for t in range(close, close + delay, MINUTE))
                if any(b is None or min(b.open, b.close, b.liquidity) <= 0 for b in pending):
                    continue
            orders.setdefault(close + delay, set()).add((enter, chain, token))

    cash = peak = 1.0
    drawdown = 0.0
    daily = [cash]
    positions = {}
    trades = []

    def liquidate(key, proceeds):
        nonlocal cash
        cash += proceeds
        trades.append((*key, proceeds - positions.pop(key).basis))

    for time in range(start, end, MINUTE):
        for key in list(positions):
            bar = prices.get((time, *key))
            if bar is None or bar.liquidity <= 0 or bar.open <= 0:
                liquidate(key, 0.0)

        for enter, chain, token in sorted(orders.get(time, ())):
            key = chain, token
            bar = prices.get((time, *key))
            if not bar or bar.liquidity <= 0 or bar.open <= 0:
                continue
            if enter:
                if key in positions or len(positions) == SLOTS or cash <= 0:
                    continue
                basis = cash / (SLOTS - len(positions))
                price = bar.high if adverse else bar.open
                positions[key] = Position(basis, _swap(basis, bar) / price)
                cash -= basis
            elif key in positions:
                price = bar.low if adverse else bar.open
                liquidate(key, _swap(positions[key].quantity * price, bar))

        equity = cash
        for key, position in list(positions.items()):
            bar = prices[time, *key]
            price = bar.low if adverse and time + MINUTE == end else bar.close
            proceeds = _swap(position.quantity * price, bar)
            equity += proceeds
            if time + MINUTE == end or proceeds == 0:
                liquidate(key, proceeds)

        peak = max(peak, equity)
        drawdown = max(drawdown, (peak - equity) / peak)
        if (time + MINUTE - start) % DAY == 0 or time + MINUTE == end:
            daily.append(equity)

    return Result(tuple(daily), drawdown, tuple(trades))
