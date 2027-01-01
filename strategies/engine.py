from dataclasses import dataclass
from typing import Iterable

from .data import Bar


Signal = tuple[int, str, str, bool]
Trade = tuple[str, str, float]
SLOTS = 3
MINUTE = 60
STALE_MINUTES = 5
DAY = 86400


@dataclass(frozen=True)
class Result:
    equity: tuple[float, ...]
    drawdown: float
    trades: tuple[Trade, ...]
    realized: tuple[Trade, ...]
    audit: dict[str, int]


@dataclass(frozen=True)
class ExitRules:
    target: float
    stop: float
    duration: int
    cooldown: int


@dataclass(frozen=True)
class Position:
    basis: float
    quantity: float
    last: Bar
    entered: int
    price: float


def _swap(value: float, bar: Bar) -> float:
    if bar.liquidity <= 0:
        return 0.0
    net = value * (1 - bar.gas_bps / 10000) * (1 - bar.fee_bps / 10000)
    return net / (1 + 2 * net / bar.liquidity)


def simulate(bars: Iterable[Bar], signals: Iterable[Signal],
             start: int, end: int, delay: int, *, adverse=False,
             exits: ExitRules | None = None,
             priorities: dict[tuple[int, str, str], float] | None = None) -> Result:
    if start >= end or delay < 0 or any(t % MINUTE for t in (start, end, delay)):
        raise ValueError("Expected an increasing minute window and nonnegative minute delay")

    prices = {}
    pools = set()
    padding = 0
    for bar in bars:
        if start <= bar.time < end and not bar.hourly_reference:
            key = bar.time, bar.chain, bar.token
            if key in prices:
                raise ValueError("Duplicate minute bar")
            pools.add((bar.chain, bar.token))
            padding += bar.padded
            prices[key] = None if bar.padded else bar

    audit = dict(observed_quotes=len(prices) - padding, padding=padding,
                 gaps=len(pools) * ((end - start) // MINUTE) - len(prices),
                 cancellations=0, confirmed_losses=0, marks=0, unknown_exits=0,
                 stale_exits=0, fills=0)

    orders = {}
    for close, chain, token, enter in signals:
        if prices.get((close - MINUTE, chain, token)) is None or close + delay >= end:
            audit["cancellations"] += 1
            continue
        if adverse and enter:
            pending = (prices.get((t, chain, token)) for t in range(close, close + delay, MINUTE))
            if any(b is None or min(b.open, b.close, b.liquidity) <= 0 for b in pending):
                audit["cancellations"] += 1
                continue
        priority = priorities[close, chain, token] if priorities and enter else 0
        orders.setdefault(close + delay, set()).add((enter, -priority, chain, token))

    cash = peak = 1.0
    drawdown = 0.0
    daily = [cash]
    positions = {}
    blocked_until = {}
    trades = []
    realized = []

    def liquidate(key, proceeds, outcome=None):
        nonlocal cash
        cash += proceeds
        trade = (*key, proceeds - positions.pop(key).basis)
        trades.append(trade)
        if outcome:
            audit[outcome] += 1
        if outcome not in ("unknown_exits", "marks"):
            realized.append(trade)

    for time in range(start, end, MINUTE):
        for key, position in list(positions.items()):
            bar = prices.get((time, *key))
            if bar is None:
                continue
            quiet_minutes = (time - position.last.time) // MINUTE - 1
            if bar.liquidity <= 0 or bar.open <= 0:
                liquidate(key, 0.0, "confirmed_losses")
                continue
            stale = quiet_minutes > STALE_MINUTES
            stopped = exits and bar.open <= position.price * exits.stop
            if stopped:
                blocked_until[key] = time + exits.cooldown
            if stale or stopped or (exits and (
                    bar.open >= position.price * exits.target or time >= position.entered + exits.duration)):
                price = bar.low if adverse else bar.open
                liquidate(key, _swap(position.quantity * price, bar), "stale_exits" if stale else None)
            else:
                positions[key] = Position(position.basis, position.quantity, bar,
                                          position.entered, position.price)

        for enter, _, chain, token in sorted(orders.get(time, ())):
            key = chain, token
            bar = prices.get((time, *key))
            if not bar or bar.liquidity <= 0 or bar.open <= 0:
                audit["cancellations"] += 1
                continue
            if enter:
                if time < blocked_until.get(key, start):
                    continue
                if key in positions or len(positions) == SLOTS or cash <= 0:
                    continue
                basis = cash / (SLOTS - len(positions))
                price = bar.high if adverse else bar.open
                positions[key] = Position(basis, _swap(basis, bar) / price, bar, time, price)
                cash -= basis
                audit["fills"] += 1
            elif key in positions:
                price = bar.low if adverse else bar.open
                liquidate(key, _swap(positions[key].quantity * price, bar))

        equity = cash
        for key, position in list(positions.items()):
            bar = position.last
            if bar.close <= 0:
                liquidate(key, 0.0, "confirmed_losses")
                continue
            price = bar.low if adverse and bar.time + MINUTE == end else bar.close
            proceeds = _swap(position.quantity * price, bar)
            equity += proceeds
            if time + MINUTE == end:
                liquidate(key, proceeds, "marks")

        peak = max(peak, equity)
        drawdown = max(drawdown, (peak - equity) / peak)
        if (time + MINUTE - start) % DAY == 0 or time + MINUTE == end:
            daily.append(equity)

    return Result(tuple(daily), drawdown, tuple(trades), tuple(realized), audit)
