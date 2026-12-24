from collections import defaultdict, deque
from dataclasses import dataclass
from statistics import median

from .data import Bar
from .engine import DAY, MINUTE
from .h2 import BENCHMARK, HOUR


@dataclass(frozen=True)
class Hour:
    close: float
    low: float
    volume: float
    liquidity: float
    minimum: float


@dataclass(frozen=True)
class Flush:
    low: float
    target: float
    minimum: float


@dataclass(frozen=True)
class Trade:
    flush: Flush
    opened: int

    def exit(self, time, close):
        age = time - self.opened
        return (close < self.flush.low or age >= DAY
                or (age >= 6 * HOUR and close >= self.flush.target))


class History:
    def __init__(self):
        self.minutes: list[Bar] = []
        self.hours: deque[Hour] = deque(maxlen=24)
        self.state: Flush | Trade | None = None
        self.next_time = None

    def update(self, bar):
        dead = min(bar.open, bar.close, bar.liquidity) <= 0
        if bar.time != self.next_time or dead:
            self.minutes.clear()
            self.hours.clear()
            self.state = None
        self.next_time = bar.time + MINUTE
        if dead:
            return None
        self.minutes.append(bar)
        if self.next_time % HOUR:
            return None
        minutes, self.minutes = self.minutes, []
        if len(minutes) != HOUR // MINUTE:
            return None
        return Hour(bar.close, min(b.low for b in minutes), sum(b.volume for b in minutes),
                    bar.liquidity, min(b.liquidity for b in minutes))

    def detect(self, hour, floor):
        if len(self.hours) < 24 or hour.liquidity < floor:
            return None
        start = self.hours[-6]
        if not 70 * start.close <= 100 * hour.close <= 82 * start.close:
            return None
        typical = median(h.volume for h in self.hours)
        if typical <= 0 or hour.volume < 2 * typical:
            return None
        window = list(self.hours)[-5:] + [hour]
        minimum = start.liquidity / 2
        if min(h.minimum for h in window) < minimum:
            return None
        low = min(h.low for h in window)
        return Flush(low, (start.close + low) / 2, minimum)

    def signal(self, bar, floor, stable):
        hour = self.update(bar)
        time = bar.time + MINUTE
        signal = None
        if isinstance(self.state, Trade):
            if self.state.exit(time, bar.close):
                self.state = None
                signal = False
        elif hour:
            flush = self.state
            if (flush and stable and hour.minimum >= flush.minimum and hour.liquidity >= floor
                    and hour.low >= flush.low and self.hours[-1].close < hour.close < flush.target):
                self.state = Trade(flush, time)
                signal = True
            else:
                self.state = self.detect(hour, floor)
        if hour:
            self.hours.append(hour)
        return signal


def fit_h3(train):
    histories = defaultdict(History)
    samples = defaultdict(list)
    for bar in train:
        if bar.token == BENCHMARK[bar.chain]:
            continue
        hour = histories[bar.chain, bar.token].update(bar)
        if hour and bar.time + MINUTE > train[0].time + DAY:
            samples[bar.chain].append(hour.liquidity)
    if not samples:
        raise ValueError("No complete training hours after warmup")
    floors = {chain: median(values) for chain, values in samples.items()}

    def make_strategy():
        states = defaultdict(History)
        references = {}

        def on_close(minute):
            stable = set()
            for bar in minute:
                if bar.token == BENCHMARK[bar.chain] and (bar.time + MINUTE) % HOUR == 0:
                    prior = references.get(bar.chain)
                    if prior and prior.time + HOUR == bar.time and bar.close >= prior.close > 0:
                        stable.add(bar.chain)
                    references[bar.chain] = bar
            for bar in minute:
                if bar.token == BENCHMARK[bar.chain]:
                    continue
                key = bar.chain, bar.token
                signal = states[key].signal(bar, floors[bar.chain], bar.chain in stable)
                if signal is not None:
                    yield (*key, signal)

        return on_close

    return make_strategy
