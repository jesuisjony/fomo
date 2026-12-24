from strategies.h2 import PERIOD, fit_h2

from .replay import main, replay


UNIVERSE = {"solana": {"SOL", "MEW", "POPCAT"}, "base": {"ETH", "BRETT", "DEGEN"}}


def run(manifest, cache=None):
    return replay(manifest, cache, UNIVERSE, fit_h2, period=PERIOD)


if __name__ == "__main__":
    main(run)
