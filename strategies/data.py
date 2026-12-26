import hashlib
import json
import math
import time
from bisect import bisect_right
from dataclasses import dataclass
from decimal import Decimal
from http.client import HTTPException
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Mapping
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

SOURCE = "https://api.geckoterminal.com/api/v2/networks"


@dataclass(frozen=True)
class VolumeProxy:
    unit: float
    hourly_reference: bool = False

    def __post_init__(self):
        if not math.isfinite(self.unit) or self.unit <= 0:
            raise ValueError("Invalid normalization factor")


@dataclass(frozen=True)
class Pool:
    chain: str
    token: str
    address: str
    fee_bps: float
    gas_bps: float
    liquidity: Mapping[int, float] | VolumeProxy
    verified_dead: tuple[int, ...] = ()

    def metadata(self):
        record = dict(chain=self.chain, token=self.token, url=_url(self.chain, self.address),
                      fee_bps=self.fee_bps, gas_bps=self.gas_bps)
        if isinstance(self.liquidity, VolumeProxy):
            record["volume_unit"] = self.liquidity.unit
            record["hourly_reference"] = self.liquidity.hourly_reference
        return record


@dataclass(frozen=True)
class Bar:
    chain: str
    token: str
    time: int
    open: float
    high: float
    low: float
    close: float
    volume: float
    liquidity: float
    fee_bps: float
    gas_bps: float
    source: str = "observed"

    @property
    def supported(self):
        prices = (self.open, self.high, self.low, self.close, self.volume, self.liquidity)
        return (self.source == "observed" and all(math.isfinite(v) and v > 0 for v in prices)
                and self.low <= min(self.open, self.close) <= max(self.open, self.close) <= self.high
                and all(0 <= v < 10000 for v in (self.fee_bps, self.gas_bps)))


def _url(chain, address):
    if chain not in ("solana", "base") or not address.isalnum():
        raise ValueError("Invalid pool")
    return f"{SOURCE}/{chain}/pools/{address}"


def _attributes(url):
    with urlopen(url, timeout=30) as response:
        return json.load(response)["data"]["attributes"]


def snapshot(chain, address, unit, *, attributes=None):
    if not math.isfinite(unit) or unit <= 0:
        raise ValueError("Invalid normalization factor")
    url = _url(chain, address)
    if attributes is None:
        attributes = _attributes(url)
    reserve = float(attributes["reserve_in_usd"])
    if not math.isfinite(reserve) or reserve < 0:
        raise ValueError("Invalid reserve")
    return math.ceil(time.time()), reserve / unit


def _publish(path, payload):
    with NamedTemporaryFile(dir=path.parent, delete=False) as pending:
        pending.write(payload)
    Path(pending.name).replace(path)


def _download(request):
    time.sleep(2.1)
    for attempt in range(4):
        try:
            return _attributes(request)["ohlcv_list"]
        except HTTPError as error:
            if error.code != 429 or attempt == 3:
                raise
            delay = (error.headers or {}).get("Retry-After", "")
            time.sleep(max(61 * 2 ** attempt, int(delay) if delay.isdecimal() else 0))
        except (TimeoutError, URLError, ConnectionError):
            if attempt == 3:
                raise
            time.sleep(3 * 2 ** attempt)


def _page(folder, request, cursor):
    path = folder / (hashlib.sha256(request.encode()).hexdigest() + ".page")
    if path.exists():
        digest, _, payload = path.read_bytes().partition(b"\n")
        if digest == hashlib.sha256(request.encode() + payload).hexdigest().encode():
            entry = json.loads(payload)
            return entry["rows"], entry["fetched_at"]
    rows = _download(request)
    if not isinstance(rows, list):
        raise ValueError("Invalid OHLCV page")
    times = set()
    for timestamp, opening, high, low, close, volume in rows:
        if type(timestamp) is not int or timestamp % 60 or timestamp >= cursor or timestamp in times:
            raise ValueError("Invalid candle time")
        times.add(timestamp)
        values = opening, high, low, close, volume
        if not all(map(math.isfinite, values)) or min(values) < 0:
            raise ValueError("Invalid market data")
        if not low <= min(opening, close) <= max(opening, close) <= high:
            raise ValueError("Invalid price range")
    fetched_at = int(time.time())
    payload = json.dumps(dict(rows=rows, fetched_at=fetched_at), allow_nan=False).encode()
    digest = hashlib.sha256(request.encode() + payload).hexdigest().encode()
    _publish(path, digest + b"\n" + payload)
    return rows, fetched_at


def _rows(pool, start, end, folder, record):
    proxy = pool.liquidity if isinstance(pool.liquidity, VolumeProxy) else None
    interval = "hour" if proxy and proxy.hourly_reference else "minute"
    url = _url(pool.chain, pool.address) + f"/ohlcv/{interval}?aggregate=1&limit=1000&token=base"
    observations = [] if proxy else sorted(pool.liquidity)
    cursor = end
    rows = {}
    while cursor > start:
        page, fetched_at = _page(folder, f"{url}&before_timestamp={cursor - 1}", cursor)
        record["fetched_at"] = max(record.get("fetched_at", 0), fetched_at)
        if not page:
            break
        for timestamp, opening, high, low, close, volume in page:
            if timestamp < start:
                continue
            liquidity = 0
            if not proxy:
                index = bisect_right(observations, timestamp) - 1
                if index < 0:
                    raise ValueError("Missing historical liquidity")
                liquidity = pool.liquidity[observations[index]]
                if not math.isfinite(liquidity) or liquidity < 0:
                    raise ValueError("Invalid liquidity")
            rows[timestamp] = opening, high, low, close, volume, liquidity
        cursor = min(row[0] for row in page)
    if interval == "minute":
        record["missing_minutes"] = (end - start) // 60 - len(rows)
    if not rows:
        raise ValueError("No candles")
    if proxy:
        if proxy.hourly_reference:
            return [[t + 3540, *rows[t]] for t in sorted(rows)]
        record["padded"] = [t for t in range(min(rows), end, 60) if t not in rows]
        return _volume_rows(rows, end, proxy.unit)
    return [[t, *rows[t]] for t in sorted(rows)]


def _volume_rows(rows, end, unit):
    result = []
    trailing = Decimal(0)
    close = 0
    for t in range(min(rows), end, 60):
        opening, high, low, close, volume, _ = rows.get(t, (close, close, close, close, 0, 0))
        result.append([t, opening, high, low, close, volume, float(trailing) / unit])
        trailing += Decimal(str(volume))
        if len(result) > 1440:
            trailing -= Decimal(str(result[-1441][5]))
    return result


def fetch(pools, start, end, cache=None):
    folder = Path(cache or Path.home() / ".cache" / "fomo").resolve()
    if folder.is_relative_to(Path(__file__).resolve().parents[1]):
        raise ValueError("Choose a cache outside the checkout")
    if start >= end or start % 60 or end % 60 or end > time.time():
        raise ValueError("Expected a closed minute window")
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    pages = folder / "pages"
    pages.mkdir(mode=0o700, parents=True, exist_ok=True)
    records = []
    seen = set()
    addresses = set()
    for pool in pools:
        key = pool.chain, pool.token
        address = pool.chain, pool.address.lower() if pool.chain == "base" else pool.address
        if not pool.token or key in seen or address in addresses:
            raise ValueError("Expected one pool per chain and token")
        seen.add(key)
        addresses.add(address)
        if not all(0 <= rate < 10000 for rate in (pool.fee_bps, pool.gas_bps)):
            raise ValueError("Invalid costs")
        record = pool.metadata()
        try:
            record["rows"] = _rows(pool, start, end, pages, record)
            if pool.verified_dead:
                if isinstance(pool.liquidity, VolumeProxy) or any(
                    pool.liquidity.get(t) != 0 for t in pool.verified_dead
                ):
                    raise ValueError("Death requires independent zero depth")
                record["verified_dead"] = pool.verified_dead
        except (OSError, HTTPException, ValueError, TypeError, KeyError) as error:
            record["unavailable"] = f"{type(error).__name__}: {error}"
        records.append(record)
    if not records:
        raise ValueError("Empty cohort")
    fetched_at = max(record.get("fetched_at", 0) for record in records) or None
    dataset = dict(source=SOURCE, fetched_at=fetched_at, start=start, end=end, pools=records)
    payload = json.dumps(dataset, allow_nan=False, separators=(",", ":")).encode()
    path = folder / (hashlib.sha256(payload).hexdigest() + ".json")
    _publish(path, payload)
    return path


def fetch_manifest(path, expected_sha256, cache=None):
    path = Path(path).resolve()
    if path.is_relative_to(Path(__file__).resolve().parents[1]):
        raise ValueError("Choose a manifest outside the checkout")
    payload = path.read_bytes()
    if hashlib.sha256(payload).hexdigest() != expected_sha256:
        raise ValueError("Manifest checksum mismatch")
    manifest = json.loads(payload)
    pools = []
    for row in manifest["pools"]:
        proxy = VolumeProxy(row.pop("volume_unit"))
        pools.append(Pool(**row, liquidity=proxy))
    return fetch(pools, manifest["start"], manifest["end"], cache)


def load(path):
    path = Path(path)
    payload = path.read_bytes()
    if hashlib.sha256(payload).hexdigest() != path.stem:
        raise ValueError("Dataset checksum mismatch")
    bars = []
    for pool in json.loads(payload)["pools"]:
        if "unavailable" in pool:
            raise ValueError(f"Incomplete cohort: {pool['unavailable']}")
        padded = set(pool.get("padded", ()))
        zero = set(pool.get("verified_dead", ()))
        for row in pool["rows"]:
            source = "observed"
            if pool.get("hourly_reference"):
                source = "reference"
            elif row[0] in padded:
                source = "padded"
            elif "volume_unit" in pool and "padded" not in pool and not row[5]:
                source = "unknown"
            elif "volume_unit" not in pool and row[0] in zero and row[6] == 0:
                source = "dead"
            bars.append(Bar(pool["chain"], pool["token"], *row, pool["fee_bps"], pool["gas_bps"], source))
    return tuple(sorted(bars, key=lambda bar: (bar.time, bar.chain, bar.token)))
