import hashlib
import json
import os
import time
from decimal import Decimal
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


BASE58 = "123456789" + "ABCDEFGHJKLMNPQRSTUVWXYZ" + "abcdefghijkmnopqrstuvwxyz"
SIDES = {
    hashlib.sha256(f"global:{name}".encode()).digest()[:8]: name.split("_")[0]
    for name in ("buy", "buy_v2", "buy_exact_quote_in", "buy_exact_quote_in_v2", "sell", "sell_v2")
}


def _page(address, options):
    query = urlencode({"api-key": os.environ["HELIUS_API_KEY"]})
    body = dict(jsonrpc="2.0", id=1, method="getTransactionsForAddress", params=[address, options])
    request = Request(f"https://mainnet.helius-rpc.com/?{query}", json.dumps(body).encode(),
                      {"Content-Type": "application/json"})
    for attempt in range(5):
        time.sleep(0.5)
        try:
            with urlopen(request, timeout=60) as response:
                payload = json.load(response)
        except HTTPError as error:
            if error.code != 429:
                raise OSError(f"History HTTP {error.code}") from None
            retry = error.headers.get("Retry-After", "")
            delay = int(retry) if retry.isdigit() else 0
        except (OSError, HTTPException, ValueError):
            raise OSError("History request failed") from None
        else:
            if "error" not in payload:
                return payload["result"]
            if payload["error"]["code"] != 429:
                raise OSError("History RPC failed")
            delay = 0
        if attempt < 4:
            time.sleep(max(delay, 2 ** (attempt + 1)))
    raise OSError("History rate limited")


def history(address, start, end):
    options = dict(transactionDetails="full", encoding="jsonParsed", maxSupportedTransactionVersion=1,
                   sortOrder="asc", limit=100, filters=dict(status="succeeded", blockTime=dict(gte=start, lt=end)))
    signatures = set()
    cursors = set()
    while True:
        page = _page(address, options)
        for tx in page["data"]:
            signature = tx["transaction"]["signatures"][0]
            if tx["meta"]["err"] is None and start <= tx["blockTime"] < end and signature not in signatures:
                signatures.add(signature)
                yield tx
        cursor = page.get("paginationToken")
        if not cursor:
            return
        if cursor in cursors:
            raise ValueError("Repeated history cursor")
        cursors.add(cursor)
        options["paginationToken"] = cursor


def instructions(tx):
    yield from tx["transaction"]["message"]["instructions"]
    for group in tx["meta"]["innerInstructions"] or ():
        yield from group["instructions"]


def discriminator(data):
    value = 0
    for char in data:
        value = value * 58 + BASE58.index(char)
    prefix = bytes(len(data) - len(data.lstrip("1")))
    return (prefix + value.to_bytes((value.bit_length() + 7) // 8, "big"))[:8]


def vault_balances(pool, tx, field):
    keys = tx["transaction"]["message"]["accountKeys"]
    balances = {keys[b["accountIndex"]]["pubkey"]: b for b in tx["meta"][field]}
    result = {}
    for side in ("coin", "pc"):
        balance = balances.get(pool[side + "_vault"])
        if balance is None:
            return None
        if balance["mint"] != pool[side + "_mint"]:
            raise ValueError("Unexpected vault mint")
        result[side] = balance["uiTokenAmount"]["uiAmountString"]
    return result


def raydium_swap(pool, tx, post):
    calls = [ix for ix in instructions(tx) if ix["programId"] == pool["program"]
             and discriminator(ix["data"])[:1] in (b"\x09", b"\x0b", b"\x10", b"\x11")
             and ix["accounts"][1] == pool["address"]]
    if not calls:
        return
    pre = vault_balances(pool, tx, "preTokenBalances")
    if len(calls) != 1 or not pre or not post:
        raise ValueError("Ambiguous Raydium activity")
    token = "coin" if pool["coin_mint"] == pool["mint"] else "pc"
    if (Decimal(pre["coin"]) - Decimal(post["coin"])) * (Decimal(pre["pc"]) - Decimal(post["pc"])) >= 0:
        raise ValueError("Ambiguous Raydium balances")
    side = "buy" if Decimal(post[token]) < Decimal(pre[token]) else "sell"
    user = calls[0]["accounts"][-1]
    participant = hashlib.sha256(f"solana:{user}".encode()).hexdigest()
    yield dict(time=tx["blockTime"], side=side, participant=participant)


def swaps(pool, start, end, reserves=None):
    for tx in history(pool["address"], start, end):
        post = None
        if "coin_vault" in pool:
            post = vault_balances(pool, tx, "postTokenBalances")
            if post and reserves is not None:
                reserves.append(dict(time=tx["blockTime"], **post))
        if pool.get("venue") == "raydium":
            yield from raydium_swap(pool, tx, post)
            continue
        for instruction in instructions(tx):
            if instruction["programId"] != pool["program"]:
                continue
            side = SIDES.get(discriminator(instruction["data"]))
            if side is None:
                continue
            address, user, _, mint = instruction["accounts"][:4]
            if address == pool["address"] and mint == pool["mint"]:
                participant = hashlib.sha256(f"solana:{user}".encode()).hexdigest()
                yield dict(time=tx["blockTime"], side=side, participant=participant)
