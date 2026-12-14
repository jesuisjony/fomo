import re

SOL_MINT = "So11111111111111111111111111111111111111112"


def confirmed_fill(command, outcome):
    delta = outcome.get("delta")
    if outcome.get("state") != "confirmed" or not isinstance(delta, dict):
        return None
    changes = delta.get("tokenChanges")
    if not isinstance(changes, list):
        return None
    fill = {}
    for leg, sign in (("sell", -1), ("buy", 1)):
        asset = command[leg]
        matches = [c for c in changes if isinstance(c, dict) and c.get("address") == asset["address"]]
        if not matches and asset["symbol"] == "SOL" and asset["address"] == SOL_MINT:
            matches = [delta.get("nativeChange")]
        if len(matches) != 1 or not isinstance(matches[0], dict):
            return None
        raw = matches[0].get("delta")
        if not isinstance(raw, str) or not re.fullmatch("-?[0-9]+", raw):
            return None
        amount = sign * int(raw)
        if amount <= 0:
            return None
        fill[leg] = {"amount": str(amount)}
    return fill


def spot_record(base, response):
    outcome = response.get("outcome")
    if not isinstance(outcome, dict):
        return base
    tx, state = outcome.get("tx"), outcome.get("state")
    if (outcome.get("chainKey") != "solana" or not isinstance(tx, str) or not tx.strip()
            or state not in ("held", "submitted", "delayed", "reverted", "confirmed")):
        return base
    record = dict(base, kind="intent", status=state, outcome=outcome)
    for key in ("fill", "cost", "realized", "proceeds", "buy_sigs"):
        record.pop(key, None)
    for item in response.get("txs") or []:
        if isinstance(item, dict) and item.get("txHash") == tx and item.get("from"):
            record["sender"] = item["from"]
    fill = confirmed_fill(base["command"], outcome)
    if fill:
        record.update(kind="fill", fill=fill)
    return record


def reconcile(record, client):
    previous = record["outcome"]
    record = spot_record(record, record)
    if not client or previous["state"] not in ("submitted", "delayed", "confirmed") or record["kind"] == "fill":
        return record
    args = (previous["chainKey"], previous["tx"])
    try:
        response = client.verify_tx(*args, record["sender"]) if record.get("sender") else client.verify_tx(*args)
    except (RuntimeError, OSError):
        return record
    outcome = response.get("outcome") if isinstance(response, dict) else None
    if not isinstance(outcome, dict) or (outcome.get("chainKey"), outcome.get("tx")) != args:
        return record
    return spot_record(record, response)
