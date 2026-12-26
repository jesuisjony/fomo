from collections import defaultdict, deque
from itertools import pairwise
from math import hypot, log, log1p
from statistics import fmean, median

from .engine import DAY, MINUTE, SLOTS
from .h2 import BENCHMARK, PERIOD


class History:
    def __init__(self):
        self.minutes = deque(maxlen=PERIOD // MINUTE)
        self.windows = deque(maxlen=DAY // PERIOD + 1)

    def update(self, bar):
        if self.minutes and self.minutes[-1].time + MINUTE != bar.time:
            self.minutes.clear()
            self.windows.clear()
        self.minutes.append(bar)
        if (bar.time + MINUTE) % PERIOD or len(self.minutes) < self.minutes.maxlen:
            return None
        self.windows.append((bar.close, sum(b.volume for b in self.minutes)))
        if len(self.windows) < self.windows.maxlen:
            return None
        prices, volumes = zip(*self.windows)
        baseline = fmean(volumes[:-1])
        if min(prices) <= 0 or prices[-1] <= prices[0] or not volumes[-1] > baseline > 0:
            return None
        returns = [log(b / a) for a, b in pairwise(prices)]
        return sum(returns) / hypot(*returns) * log1p(volumes[-1] / baseline)


def fit_h5(train):
    liquidity = defaultdict(list)
    for bar in train:
        if (bar.token != BENCHMARK[bar.chain] and (bar.time + MINUTE) % PERIOD == 0
                and bar.liquidity > 0):
            liquidity[bar.chain].append(bar.liquidity)
    if not liquidity:
        raise ValueError("No positive training liquidity at rebalance closes")
    floors = {chain: median(values) for chain, values in liquidity.items()}

    def make_strategy():
        histories = defaultdict(History)
        benchmarks = {}
        peaks = {}

        def on_close(minute):
            time = minute[0].time + MINUTE
            rebalance = time % PERIOD == 0
            allowed = set()
            candidates = []
            prices = {}
            for bar in minute:
                if bar.token == BENCHMARK[bar.chain]:
                    if rebalance:
                        prior = benchmarks.get((bar.chain, time - DAY))
                        benchmarks[bar.chain, time] = bar.close
                        if prior and bar.close > prior:
                            allowed.add(bar.chain)
                    continue
                key = bar.chain, bar.token
                prices[key] = bar.close
                score = histories[key].update(bar)
                if key in peaks:
                    peaks[key] = max(peaks[key], bar.close)
                    if bar.close <= 0.85 * peaks[key] or min(bar.open, bar.liquidity) <= 0:
                        del peaks[key]
                        yield (*key, False)
                        continue
                if (score is not None and bar.chain in floors
                        and bar.liquidity >= floors[bar.chain] and bar.open > 0):
                    candidates.append((-score, key))
            for key in peaks.keys() - prices.keys():
                del peaks[key]
            if rebalance:
                ranked = [key for _, key in sorted(candidates) if key[0] in allowed]
                target = set(ranked[:SLOTS])
                for key in sorted(peaks.keys() - target):
                    del peaks[key]
                    yield (*key, False)
                for key in sorted(target - peaks.keys()):
                    peaks[key] = prices[key]
                    yield (*key, True)

        return on_close

    return make_strategy
