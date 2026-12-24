import argparse
import hashlib
import json
from pathlib import Path

from strategies.h4 import Event, fit_h4

from .h2 import UNIVERSE
from .replay import replay


def run(manifest, activity, cache=None):
    cohort = json.loads(Path(manifest).read_bytes())
    start, end = cohort["start"], cohort["end"]
    path = Path(activity).resolve()
    if path.is_relative_to(Path(__file__).resolve().parents[2]):
        raise ValueError("Keep activity outside the checkout")
    payload = path.read_bytes()
    archive = json.loads(payload)
    if (archive["start"], archive["end"]) != (start, end) or not archive["events"]:
        raise ValueError("Expected activity for the full cohort window")
    events = [Event(**row) for row in archive["events"]]
    for event in events:
        if (type(event.time) is not int or not start <= event.time < end
                or type(event.buy) is not bool or not isinstance(event.label, str)
                or not event.label.strip() or event.token not in UNIVERSE.get(event.chain, ())
                or event.token in ("SOL", "ETH")):
            raise ValueError("Invalid activity")
    split = (start + end) // 2
    if not min(e.time for e in events) < split <= max(e.time for e in events):
        raise ValueError("Missing activity in one half")
    fit = fit_h4(events, start, split)
    return dict(activity_sha256=hashlib.sha256(payload).hexdigest(),
                **replay(manifest, cache, UNIVERSE, fit))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("manifest")
    parser.add_argument("activity")
    parser.add_argument("--cache")
    args = parser.parse_args()
    print(json.dumps(run(args.manifest, args.activity, args.cache), indent=2, allow_nan=False))
