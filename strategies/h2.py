from collections import defaultdict, deque
from dataclasses import dataclass
from statistics import median

from .data import Bar
from .engine import DAY, MINUTE

HOUR = 60 * MINUTE
PERIOD = 4 * HOUR
BENCHMARK = {"solana": "SOL", "base": "ETH"}


@dataclass(frozen=True)
class Window:
    volume: float
    liquidity: float
    high: float


@dataclass
class Trade:
    opened: int
    peak: float

    def exit(self, time, close):
        self.peak = max(self.peak, close)
        age = time - self.opened
        return age >= 48 * HOUR or (age >= 8 * HOUR and close <= 0.8 * self.peak)


class History:
    def __init__(self):
        self.minutes: deque[Bar] = deque(maxlen=PERIOD // MINUTE)
        self.windows: deque[Window] = deque(maxlen=7 * DAY // PERIOD)
        self.trade: Trade | None = None

    def update(self, bar):
        if self.minutes and bar.time != self.minutes[-1].time + MINUTE:
            self.minutes.clear()
            self.windows.clear()
            self.trade = None
        self.minutes.append(bar)
        if min(bar.liquidity, bar.open, bar.close) <= 0:
            self.trade = None
        if (bar.time + MINUTE) % PERIOD or len(self.minutes) < self.minutes.maxlen:
            return None
        return Window(sum(b.volume for b in self.minutes), bar.liquidity,
                      max(b.high for b in self.minutes))

    def signal(self, bar, floors, regime):
        time = bar.time + MINUTE
        point = self.update(bar)
        enter = False
        if point:
            volume, liquidity = floors
            enter = (regime and len(self.windows) == self.windows.maxlen
                     and point.liquidity >= liquidity and point.liquidity > 0
                     and point.volume >= volume and point.volume > 0
                     and point.volume >= 3 * median(w.volume for w in self.windows)
                     and bar.close > max(w.high for w in list(self.windows)[-12:]))
            self.windows.append(point)
        if self.trade:
            if time % HOUR == 0 and self.trade.exit(time, bar.close):
                self.trade = None
                return False
        elif enter:
            self.trade = Trade(time, bar.close)
            return True
        return None


def fit_h2(train):
    histories = defaultdict(History)
    points = defaultdict(list)
    for bar in train:
        if bar.token != BENCHMARK[bar.chain]:
            point = histories[bar.chain, bar.token].update(bar)
            if point:
                points[bar.chain].append(point)
    if not points:
        raise ValueError("No complete training windows")
    floors = {chain: (median(w.volume for w in windows), median(w.liquidity for w in windows))
              for chain, windows in points.items()}

    def make_strategy():
        states = defaultdict(History)
        prices = {}

        def on_close(minute):
            allowed = set()
            for bar in minute:
                time = bar.time + MINUTE
                if bar.token == BENCHMARK[bar.chain] and time % PERIOD == 0:
                    prior = prices.get((bar.chain, time - DAY))
                    prices[bar.chain, time] = bar.close
                    if prior and bar.close >= 0.94 * prior:
                        allowed.add(bar.chain)
            for bar in minute:
                if bar.token == BENCHMARK[bar.chain]:
                    continue
                key = bar.chain, bar.token
                signal = states[key].signal(bar, floors[bar.chain], bar.chain in allowed)
                if signal is not None:
                    yield (*key, signal)

        return on_close

    return make_strategy
