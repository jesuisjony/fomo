import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from strategies.h4 import Event, fit_h4

from .h2 import UNIVERSE
from .replay import replay


def participant_settlement(events, receipts):
    ids = set()
    confirmed = set()
    for receipt in receipts:
        key = receipt["id"]
        event = Event(**receipt["event"])
        if (not isinstance(key, str) or not key.strip() or key != key.strip() or key in ids
                or type(receipt["confirmed"]) is not bool
                or type(event.time) is not int or type(event.buy) is not bool):
            raise ValueError("Invalid settlement receipt")
        ids.add(key)
        if receipt["confirmed"]:
            confirmed.add(event)
    settled = sum(count == 1 and event in confirmed for event, count in Counter(events).items())
    return dict(fills=len(events), settled=settled, coverage=settled / len(events))


def run(manifest, activity, cache=None, *, settlements=None):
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
    receipts = []
    if settlements is not None:
        source = Path(settlements).resolve()
        if source.samefile(path) or source.is_relative_to(Path(__file__).resolve().parents[2]):
            raise ValueError("Supply separate settlement evidence outside the checkout")
        evidence = json.loads(source.read_bytes())
        if (evidence["start"], evidence["end"]) != (start, end):
            raise ValueError("Wrong settlement window")
        receipts = evidence["receipts"]
    fit = fit_h4(events, start, split)
    return dict(activity_sha256=hashlib.sha256(payload).hexdigest(),
                participant_settlement=participant_settlement(events, receipts),
                **replay(manifest, cache, UNIVERSE, fit))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("manifest")
    parser.add_argument("activity")
    parser.add_argument("--cache")
    parser.add_argument("--settlements", help="Independent receipt archive with start, end and receipts "
                        "containing a unique id, confirmed boolean and matching activity event")
    args = parser.parse_args()
    print(json.dumps(run(args.manifest, args.activity, args.cache, settlements=args.settlements),
                     indent=2, allow_nan=False))
