from strategies.engine import DAY
from strategies.h3 import fit_h3

from .replay import main, replay


UNIVERSE = {"solana": {"SOL", "MEW", "POPCAT", "WIF"},
            "base": {"ETH", "BRETT", "DEGEN", "TOSHI"}}


def run(manifest, cache=None):
    return replay(manifest, cache, UNIVERSE, fit_h3, minimum_age=14 * DAY, adverse=True)


if __name__ == "__main__":
    main(run)
