import json

from strategies import gate
from strategies.h2 import fit_h2
from strategies.h3 import fit_h3
from strategies.h5 import fit_h5

from .round2 import inputs


def recent(make):
    on_close = make()
    previous = set()

    def filtered(minute):
        nonlocal previous
        now = minute[0].time
        active = {(b.chain, b.token, now) for b in minute
                  if not b.hourly_reference and b.volume > 0}
        signals = [(chain, token, enter) for chain, token, enter in on_close(minute)
                   if not enter or ((chain, token, now) in active
                                    and (chain, token, now - 60) in previous)]
        previous = active
        return signals

    return filtered


def compare(bars, start, end, fit, adverse=False):
    baseline, make = gate.evaluate_frozen(bars, start, end, fit, adverse=adverse)
    filtered = gate.evaluate(bars, start, end, lambda _: lambda: recent(make), adverse=adverse)
    comparisons = []
    for delay in (60, 300):
        before, after = (report["test"][delay] for report in (baseline, filtered))
        for result in (before, after):
            audit = result["audit"]
            result["unknown_rate"] = audit["unknown_exits"] / audit["fills"] if audit["fills"] else None
        if before["unknown_rate"] is None or after["unknown_rate"] is None:
            supported = None
        else:
            supported = (after["net_return"] > before["net_return"]
                         and after["unknown_rate"] < before["unknown_rate"])
        comparisons.append(supported)
    return dict(baseline=baseline, filtered=filtered,
                supported=None if None in comparisons else all(comparisons))


if __name__ == "__main__":
    sample = inputs()
    for name, fit in (("H2", fit_h2), ("H3", fit_h3), ("H5", fit_h5)):
        print(json.dumps({name: compare(*sample, fit, adverse=name == "H3")},
                         allow_nan=False), flush=True)
