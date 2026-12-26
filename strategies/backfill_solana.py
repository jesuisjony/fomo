import argparse
import fcntl
import hashlib
import json
import os
import time
from http.client import HTTPException
from pathlib import Path

from strategies.solana_bars import candles
from strategies.solana_history import discriminator, history, instructions, swaps


DAY = 86400
MIGRATIONS = {
    hashlib.sha256(b"global:migrate").digest()[:8]: 8,
    hashlib.sha256(b"global:migrate_v2").digest()[:8]: 9,
}
CREATE_POOL = hashlib.sha256(b"global:create_pool").digest()[:8]


def graduations(start, end):
    pump = os.environ["PUMP_PROGRAM"]
    account = os.environ.get("PUMP_MIGRATION_ACCOUNT", pump)
    seen = set()
    for tx in history(account, start, end):
        calls = list(instructions(tx))
        for call in calls:
            if call["programId"] != pump:
                continue
            index = MIGRATIONS.get(discriminator(call["data"]))
            if index is None:
                continue
            accounts = call["accounts"]
            program, address = accounts[index:index + 2]
            if address in seen or not any(
                ix["programId"] == program and discriminator(ix["data"]) == CREATE_POOL
                and ix["accounts"][0] == address for ix in calls
            ):
                continue
            seen.add(address)
            mint = accounts[2]
            yield dict(chain="solana", venue="pumpswap", address=address, program=program,
                       mint=mint, token=mint, created_at=tx["blockTime"])


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def checkpoint(path, produce):
    checksum = path.with_suffix(".sha256")
    if checksum.exists():
        if checksum.read_text() != digest(path):
            raise ValueError("Corrupt checkpoint")
        return
    pending = path.with_suffix(".pending")
    with pending.open("w") as stream:
        for row in produce():
            stream.write(json.dumps(row, sort_keys=True, allow_nan=False) + "\n")
    pending.replace(path)
    checksum.write_text(digest(path))


def observations(pool, until, swap_seconds):
    start = pool["created_at"]
    end = min(start + 7 * DAY, until)
    swap_end = min(end, start + swap_seconds)
    yield dict(**pool, observed_at=end, swap_end=swap_end, ohlcv=candles(pool, start, end),
               trades=list(swaps(pool, start, swap_end)))


def activity(target, start, end):
    pending = target / "activity.pending"
    with pending.open("w") as stream:
        stream.write(f'{{"start":{start},"end":{end},"events":[')
        separator = ""
        for path in sorted(target.glob("pool-*.jsonl")):
            pool = json.loads(path.read_text())
            for trade in pool["trades"]:
                event = dict(time=trade["time"], chain="solana", token=pool["token"],
                             label=trade["participant"], buy=trade["side"] == "buy")
                if "receipt" in trade and "leg" in trade:
                    event.update(receipt=trade["receipt"], leg=trade["leg"])
                stream.write(separator + json.dumps(event, sort_keys=True))
                separator = ","
        stream.write("]}\n")
    pending.replace(target / "activity.json")


def collect(root, start, end, until, swap_seconds=7 * DAY):
    root = root.expanduser().resolve()
    if root.is_relative_to(Path(__file__).resolve().parents[1]):
        raise ValueError("Choose a directory outside the checkout")
    if not 0 < swap_seconds <= 7 * DAY or not 0 < start < end <= until <= time.time():
        raise ValueError("Invalid historical bounds")
    target = root / f"{start}-{end}-{until}-{swap_seconds}"
    target.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (target / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        manifest = target / "SHA256SUMS"
        if manifest.exists():
            return verify(target)
        pools = {}
        for left in range(start, end, DAY):
            right = min(left + DAY, end)
            path = target / f"graduations-{left}.jsonl"
            checkpoint(path, lambda: graduations(left, right))
            with path.open() as stream:
                for line in stream:
                    pool = json.loads(line)
                    pools.setdefault(pool["address"], pool)
        for index, pool in enumerate(pools.values()):
            checkpoint(target / f"pool-{index}.jsonl", lambda: observations(pool, until, swap_seconds))
        activity(target, start, until)
        pending = target / "manifest.pending"
        pending.write_text(sums(target))
        pending.rename(manifest)
        return verify(target)


def sums(target):
    return "".join(f"{digest(path)}  {path.name}\n" for path in sorted(target.glob("*.json*")))


def verify(target):
    manifest = target / "SHA256SUMS"
    if not manifest.stat().st_size or manifest.read_text() != sums(target):
        raise ValueError("Manifest mismatch")
    return dict(mode="RESEARCH_AND_PAPER_ONLY", pools=len(list(target.glob("pool-*.jsonl"))),
                window=target.name, manifest_sha256=digest(manifest))


def main():
    parser = argparse.ArgumentParser(description="RESEARCH_AND_PAPER_ONLY Solana backfill, Unix seconds")
    parser.add_argument("--directory", type=Path, default="~/.cache/fomo/backfill")
    parser.add_argument("--end", type=int, default=int(time.time()) // DAY * DAY)
    parser.add_argument("--start", type=int)
    parser.add_argument("--until", type=int)
    parser.add_argument("--swap-seconds", type=int, default=7 * DAY)
    parser.add_argument("--verify", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        if args.verify:
            result = verify(args.verify)
        else:
            start = args.start if args.start is not None else args.end - 60 * DAY
            until = args.until if args.until is not None else args.end
            result = collect(args.directory, start, args.end, until, args.swap_seconds)
        print(json.dumps(result))
    except (HTTPException, OSError, KeyError, TypeError, ValueError, IndexError) as error:
        parser.exit(1, f"Backfill failed ({type(error).__name__}). Check configuration and coverage.\n")


if __name__ == "__main__":
    main()
