import argparse
import fcntl
import hashlib
import json
import math
import os
import time
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import urlopen

from strategies.archive_feed import collect


def get(url):
    for attempt in range(5):
        time.sleep(2)
        try:
            with urlopen(url, timeout=30) as response:
                return json.load(response)
        except HTTPError as error:
            if error.code != 429 or attempt == 4:
                raise
            delay = error.headers.get("Retry-After", "")
            time.sleep(max(2 ** (attempt + 1), int(delay) if delay.isdigit() else 0))


def archive(root, unit):
    if not math.isfinite(unit) or unit <= 0:
        raise ValueError("Invalid normalization factor")
    root = root.expanduser().resolve()
    if root.is_relative_to(Path(__file__).resolve().parents[1]):
        raise ValueError("Choose a directory outside the checkout")
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (root / ".lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return "Collector busy"
        slot = int(time.time()) // 900 * 900
        target = root / str(slot)
        if target.exists():
            return "Already collected"
        pending = root / ".pending"
        pending.mkdir(mode=0o700, exist_ok=True)
        data = pending / "pools.jsonl"
        digest = hashlib.sha256()
        count = 0
        with data.open("wb") as stream:
            for row in collect(unit, get):
                line = (json.dumps(row, allow_nan=False, sort_keys=True) + "\n").encode()
                stream.write(line)
                digest.update(line)
                count += 1
        (pending / "SHA256SUMS").write_text(f"{digest.hexdigest()}  {data.name}\n")
        pending.rename(target)
        return f"Slot {slot} saved {count} pools"


def main():
    parser = argparse.ArgumentParser(description="Archive public memecoin observations")
    parser.add_argument("--directory", type=Path, default="~/.cache/fomo/archives")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        print(archive(args.directory, float(os.environ["FOMO_ARCHIVE_UNIT"])))
    except (HTTPException, OSError, KeyError, TypeError, ValueError, OverflowError) as error:
        parser.exit(1, f"Archive failed ({type(error).__name__}). Check FOMO_ARCHIVE_UNIT, directory and public feed.\n")


if __name__ == "__main__":
    main()
