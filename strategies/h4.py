from bisect import bisect_left
from collections import defaultdict, deque
from dataclasses import dataclass
from operator import attrgetter
from statistics import median

from .engine import DAY, MINUTE
from .h2 import BENCHMARK, HOUR

WINDOW = 4 * HOUR


@dataclass(frozen=True)
class Event:
    time: int
    chain: str
    token: str
    label: str
    buy: bool
    receipt: str | None = None
    leg: str | None = None


def consensus(events, close):
    first = bisect_left(events, close - WINDOW, key=attrgetter("time"))
    end = bisect_left(events, close, key=attrgetter("time"))
    buyers, sellers = set(), set()
    for event in events[first:end]:
        (buyers if event.buy else sellers).add(event.label)
    return len(buyers - sellers) >= 3


def spike(minutes):
    low = minutes[0].low
    for bar in minutes:
        low = min(low, bar.low)
        if bar.high * 100 > low * 115:
            return True
    return False


class History:
    def __init__(self):
        self.minutes = deque(maxlen=WINDOW // MINUTE)
        self.exit_at = None

    def signal(self, bar, events, floor):
        if self.minutes and self.minutes[-1].time + MINUTE != bar.time:
            self.minutes.clear()
            self.exit_at = None
        if min(bar.low, bar.liquidity) <= 0:
            self.minutes.clear()
            self.exit_at = None
            return None
        self.minutes.append(bar)
        close = bar.time + MINUTE
        if close % HOUR:
            return None
        if self.exit_at is not None:
            if close >= self.exit_at:
                self.exit_at = None
                return False
        elif (len(self.minutes) == self.minutes.maxlen and bar.liquidity >= floor
              and consensus(events, close) and not spike(self.minutes)):
            self.exit_at = close + DAY
            return True
        return None


def fit_h4(events, start, split):
    ordered = sorted(events, key=attrgetter("time"))
    days = defaultdict(list)
    for event in ordered:
        if start <= event.time < split:
            days[event.chain, event.label].append(event.time // DAY)
    selected = {key for key, activity in days.items() if len(activity) == len(set(activity)) >= 2}
    by_pool = defaultdict(list)
    for event in ordered:
        if (event.chain, event.label) in selected:
            by_pool[event.chain, event.token].append(event)

    def fit(train):
        liquidity = defaultdict(list)
        for bar in train:
            if bar.token != BENCHMARK[bar.chain] and bar.liquidity > 0:
                liquidity[bar.chain].append(bar.liquidity)
        floors = {chain: median(values) for chain, values in liquidity.items()}

        def make_strategy():
            histories = defaultdict(History)

            def on_close(minute):
                for bar in minute:
                    key = bar.chain, bar.token
                    if bar.token == BENCHMARK[bar.chain] or bar.chain not in floors:
                        continue
                    signal = histories[key].signal(bar, by_pool[key], floors[bar.chain])
                    if signal is not None:
                        yield (*key, signal)

            return on_close

        return make_strategy

    return fit
