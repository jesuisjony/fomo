import hashlib
import math
import os
import time
from datetime import datetime

from strategies import data
from strategies.settlement import identity


COINS = {
    "solana": {"popcat", "cat-in-a-dogs-world", "bonk", "dogwifcoin", "fartcoin"},
    "base": {"degen-base", "toshi", "keyboard-cat-base", "based-brett"},
}
LIQUID = {"solana": "BONK", "base": "BRETT"}
VENUES = {
    "solana": ("raydium", "pumpswap", "pump-swap"),
    "base": ("clanker", "aerodrome", "uniswap-v4-base"),
}


def _epoch(value):
    instant = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if instant.tzinfo is None or instant.timestamp() <= 0:
        raise ValueError("Invalid timestamp")
    return math.ceil(instant.timestamp())


def _identity(chain, value):
    if not isinstance(value, str) or not value.isascii() or not value.isalnum():
        raise ValueError("Invalid identifier")
    return value.lower() if chain == "base" else value


def _trade(chain, row):
    attrs = row["attributes"]
    sender = _identity(chain, attrs["tx_from_address"])
    side = attrs["kind"]
    if side not in ("buy", "sell"):
        raise ValueError("Invalid side")
    digest = hashlib.sha256(f"{chain}:{sender}".encode()).hexdigest()
    keys = {}
    if attrs.get("tx_hash") and row.get("id"):
        keys = identity(chain, attrs["tx_hash"], row["id"])
    return dict(time=_epoch(attrs["block_timestamp"]), side=side, participant=digest, **keys)


def collect(unit, get):
    approved = set(os.environ.get("FOMO_MEME_TOKENS", "").split())
    seen = set()
    for chain in COINS:
        network = f"{data.SOURCE}/{chain}"
        search = data.SOURCE.removesuffix("/networks") + "/search/pools"
        feeds = {
            "new_pools": f"{network}/new_pools?include=base_token,dex",
            "trending_pools": f"{network}/trending_pools?include=base_token,dex",
            "liquid": f"{search}?query={LIQUID[chain]}&network={chain}&include=base_token,dex",
        }
        for feed, url in feeds.items():
            page = get(url)
            if not isinstance(page["data"], list):
                raise ValueError("Invalid pool list")
            tokens = {r["id"]: r["attributes"] for r in page["included"] if r["type"] == "token"}
            pools = page["data"][:1] if feed == "liquid" else page["data"]
            for row in pools:
                links = row["relationships"]
                venue = links["dex"]["data"]["id"]
                if feed == "new_pools" and not venue.startswith(VENUES[chain]):
                    continue
                token_id = links["base_token"]["data"]["id"]
                if not token_id.startswith(chain + "_"):
                    raise ValueError("Unexpected network")
                token = tokens[token_id]
                mint = _identity(chain, token["address"])
                launched = chain == "solana" and venue.startswith(VENUES[chain]) and mint.endswith("pump")
                if not (launched or token.get("coingecko_coin_id") in COINS[chain]
                        or f"{chain}:{mint}" in approved):
                    continue
                attrs = row["attributes"]
                address = _identity(chain, attrs["address"])
                if (chain, address) in seen:
                    continue
                seen.add((chain, address))
                _, liquidity = data.snapshot(chain, address, unit, attributes=attrs)
                price = float(attrs["base_token_price_usd"])
                volume = float(attrs["volume_usd"]["h24"])
                if not all(map(math.isfinite, (price, volume, liquidity))) or price <= 0 or volume < 0:
                    raise ValueError("Invalid market data")
                if feed != "new_pools" and not liquidity:
                    continue
                symbol = token["symbol"]
                if not isinstance(symbol, str) or not symbol.strip():
                    raise ValueError("Invalid symbol")
                created = _epoch(attrs["pool_created_at"])
                trades = get(f"{data.SOURCE}/{chain}/pools/{address}/trades")["data"]
                if not isinstance(trades, list):
                    raise ValueError("Invalid trade list")
                yield dict(chain=chain, address=address, token=symbol, venue=venue, created_at=created,
                           observed_at=math.ceil(time.time()), liquidity=liquidity, volume_h24=volume,
                           price=price, trades=[_trade(chain, trade) for trade in trades])
