from bisect import bisect_right
from collections import deque
from dataclasses import dataclass
from statistics import median
from types import MappingProxyType
from typing import Mapping

from .engine import DAY, MINUTE

HOUR = 60 * MINUTE
QUARTER = 15 * MINUTE


@dataclass(frozen=True)
class Profile:
    graduated: int
    concentration: Mapping[int, float]

    def __post_init__(self):
        if not self.concentration or not all(0 <= x <= 1 for x in self.concentration.values()):
            raise ValueError("Expected historical holder fractions")
        object.__setattr__(self, "concentration", MappingProxyType(dict(self.concentration)))


@dataclass(frozen=True)
class Filters:
    liquidity: float
    concentration: float
    persistence: float


@dataclass
class Trade:
    opened: int
    entry: float
    peak: float

    def exit(self, time, close):
        self.peak = max(self.peak, close)
        age = time - self.opened
        reference = self.entry if age < 12 * HOUR else self.peak
        return close <= 0.8 * reference or age >= 72 * HOUR


class History:
    def __init__(self, profile):
        self.profile = profile
        self.times = sorted(profile.concentration)
        self.minutes = deque(maxlen=180)
        self.trade = None

    def update(self, bar):
        if self.minutes and bar.time != self.minutes[-1].time + MINUTE:
            self.minutes.clear()
            self.trade = None
        self.minutes.append(bar)
        time = bar.time + MINUTE
        if bar.liquidity <= 0 or bar.open <= 0 or bar.close <= 0:
            self.trade = None
        age = time - self.profile.graduated
        if time % HOUR or not DAY <= age <= 7 * DAY or len(self.minutes) < 180:
            return None
        index = bisect_right(self.times, time) - 1
        if index < 0:
            raise ValueError("Missing historical holder concentration")
        bars = list(self.minutes)
        active = sum(any(b.volume > 0 for b in bars[i:i + 15]) for i in range(0, 180, 15))
        return Filters(bar.liquidity, self.profile.concentration[self.times[index]], active / 12)

    def pullback(self):
        bars = list(self.minutes)
        peak = max(b.high for b in bars[:60])
        dip, recovery = bars[60:120], bars[120:]
        low = min(b.low for b in dip)
        return (peak > max(b.high for b in dip)
                and 0.45 * peak <= low <= 0.65 * peak
                and min(b.low for b in recovery) > low
                and sum(b.volume for b in recovery) >= sum(b.volume for b in dip) > 0)

    def signal(self, bar, limits):
        point = self.update(bar)
        time = bar.time + MINUTE
        if self.trade:
            if time % QUARTER == 0 and self.trade.exit(time, bar.close):
                self.trade = None
                return False
        elif (point and point.liquidity >= limits.liquidity and point.liquidity > 0
              and point.concentration <= limits.concentration
              and point.persistence >= limits.persistence and bar.close > 0
              and self.pullback()):
            self.trade = Trade(time, bar.close, bar.close)
            return True
        return None


def fit_h1(profiles):
    def fit(train):
        histories = {key: History(profile) for key, profile in profiles.items()}
        points = []
        for bar in train:
            point = histories[bar.chain, bar.token].update(bar)
            if point:
                points.append(point)
        if not points:
            raise ValueError("No complete age-eligible training windows")
        limits = Filters(median(p.liquidity for p in points),
                         median(p.concentration for p in points),
                         median(p.persistence for p in points))

        def make_strategy():
            states = {key: History(profile) for key, profile in profiles.items()}

            def on_close(minute):
                for bar in minute:
                    key = bar.chain, bar.token
                    signal = states[key].signal(bar, limits)
                    if signal is not None:
                        yield (*key, signal)

            return on_close

        return make_strategy

    return fit
