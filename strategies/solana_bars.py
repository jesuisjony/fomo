import math
from urllib.error import HTTPError

from strategies import archive, data


def _series(pool, start, end, interval, aggregate, seconds):
    url = data._url("solana", pool["address"])
    mint = pool["mint"]
    if not mint.isalnum():
        raise ValueError("Invalid mint")
    url += f"/ohlcv/{interval}?aggregate={aggregate}&limit=1000&token={mint}"
    cursor = end - end % seconds
    rows = {}
    while cursor - seconds >= start:
        try:
            page = archive.get(f"{url}&before_timestamp={cursor - 1}")["data"]["attributes"]["ohlcv_list"]
        except HTTPError as error:
            if error.code == 404 and not rows:
                return []
            raise
        if not isinstance(page, list):
            raise ValueError("Invalid OHLCV page")
        if not page:
            break
        for row in page:
            timestamp, opening, high, low, close, volume = row
            if type(timestamp) is not int or timestamp % seconds or timestamp >= cursor:
                raise ValueError("Invalid candle time")
            if timestamp < start:
                continue
            if not all(map(math.isfinite, row[1:])) or min(low, volume) < 0:
                raise ValueError("Invalid market data")
            if not low <= min(opening, close) <= max(opening, close) <= high:
                raise ValueError("Invalid price range")
            if rows.setdefault(timestamp, row) != row:
                raise ValueError("Conflicting candles")
        cursor = min(row[0] for row in page)
    return [rows[t] for t in sorted(rows)]


def minute_candles(pool, start, end):
    return _series(pool, max(start, pool["created_at"]), end, "minute", 1, 60)


def candles(pool, start, end):
    start = max(start, pool["created_at"])
    return {
        "15m": _series(pool, start, end, "minute", 15, 900),
        "1h": _series(pool, start, end, "hour", 1, 3600),
    }
