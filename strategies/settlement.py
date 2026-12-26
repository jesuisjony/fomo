"""Private, offline reconciliation of finalized wallet deltas in integer asset units."""

from dataclasses import dataclass
from hashlib import sha256


def identity(chain, transaction, leg):
    if chain not in ("base", "solana") or not isinstance(transaction, str) or not transaction:
        raise ValueError("Missing receipt identity")
    if chain == "base":
        transaction = transaction.lower()
    if type(leg) not in (str, int) or not str(leg):
        raise ValueError("Missing leg identity")
    receipt = sha256(f"{chain}:{transaction}".encode()).hexdigest()
    return dict(receipt=receipt, leg=sha256(f"{receipt}:{leg}".encode()).hexdigest())


@dataclass(frozen=True, repr=False)
class Settlement:
    chain: str
    participant: str
    receipt: str
    legs: frozenset[str]
    token: str
    quote: str
    time: int
    sequence: int
    available: int
    finalized: bool
    complete: bool
    token_delta: int
    quote_delta: int
    extra_cost: int


def reconcile(rows, expected, *, chain, participant, token, quote, cutoff):
    """One chain and participant, one quote and token, known flat opening inventory.

    Expected maps private receipt IDs to the complete independent set of leg IDs.
    Quote changes must be wallet-net, including all routes. Extra costs include only
    expenses outside those changes converted into quote units at settlement time.
    """
    if chain not in ("base", "solana") or not all((participant, token, quote)) or token == quote:
        raise ValueError("Invalid settlement scope")
    if not expected or any(not k or not v or not all(v) for k, v in expected.items()):
        raise ValueError("Incomplete receipt inventory")
    receipts = {}
    order = set()
    for row in rows:
        if (row.chain, row.participant, row.token, row.quote) != (chain, participant, token, quote):
            raise ValueError("Mixed settlement scope")
        if not (row.finalized is True and row.complete is True and
                row.receipt in expected and row.legs == expected[row.receipt]):
            raise ValueError("Unverified settlement")
        values = row.time, row.sequence, row.available, row.token_delta, row.quote_delta, row.extra_cost
        if (not all(type(x) is int for x in values) or not 0 <= row.time <= row.available < cutoff
                or min(row.sequence, row.extra_cost) < 0):
            raise ValueError("Invalid settlement inputs")
        if row.receipt in receipts or (row.time, row.sequence) in order:
            raise ValueError("Duplicate or ambiguous settlement")
        receipts[row.receipt] = row
        order.add((row.time, row.sequence))
    if receipts.keys() != expected.keys():
        raise ValueError("Missing settlements")
    holdings = paid = collected = expenses = cycles = 0
    holds = []
    opened = None
    last_available = -1
    for key in sorted(receipts, key=lambda k: (receipts[k].time, receipts[k].sequence)):
        row = receipts[key]
        if row.available < last_available:
            raise ValueError("Receipt availability out of order")
        last_available = row.available
        expenses += row.extra_cost
        if row.token_delta == row.quote_delta == 0:
            continue
        if row.token_delta * row.quote_delta >= 0:
            raise ValueError("Unmatched transfer or unsupported conversion")
        if not holdings:
            opened = row.available
        holdings += row.token_delta
        if holdings < 0:
            raise ValueError("Missing opening inventory")
        paid += max(0, -row.quote_delta)
        collected += max(0, row.quote_delta)
        if not holdings:
            holds.append(row.available - opened)
            cycles += 1
    if holdings or not paid:
        raise ValueError("Unclosed or empty inventory")
    return dict(receipts=len(receipts), cycles=cycles, net=collected-paid-expenses,
                return_on_spend=(collected-paid-expenses)/paid, observed_holds=tuple(holds))


@dataclass(frozen=True, repr=False)
class Quote:
    chain: str
    sold: str
    bought: str
    time: int
    amount_in: int
    net_out: int
    cost_in_quote: int
    supported: bool


def copy_cycles(rows, expected, quotes, *, delay, amount, **scope):
    """Replay full flat-to-flat cycles with exact-time, exact-input private quotes.

    Net output includes exchange fees and adverse execution. Cost in quote adds
    external expenses only. A partial leader sale cancels any pending buy.
    """
    rows = list(rows)
    reconcile(rows, expected, **scope)
    if any(type(v) is not int or v <= 0 for v in (amount, delay)):
        raise ValueError("Invalid paper replay inputs")
    chain, token, quote = scope["chain"], scope["token"], scope["quote"]
    book = {}
    for q in quotes:
        if q.chain != chain or (q.sold, q.bought) not in ((token, quote), (quote, token)):
            raise ValueError("Quote outside scope")
        if not q.supported:
            continue
        if q.supported is not True or not all(type(v) is int for v in (
            q.time, q.amount_in, q.net_out, q.cost_in_quote
        )) or min(q.amount_in, q.net_out) <= 0 or q.cost_in_quote < 0:
            raise ValueError("Invalid executable quote")
        key = q.time, q.sold, q.amount_in
        if key in book:
            raise ValueError("Ambiguous executable quote")
        book[key] = q
    completed = cancelled = unfilled = unresolved = pnl = late = blocked = 0
    inventory = 0
    busy_until = -1
    for row in sorted(rows, key=lambda r: (r.time, r.sequence)):
        if not row.token_delta:
            continue
        if not inventory:
            entry = row.available + delay
            first_sale = None
        inventory += row.token_delta
        if row.token_delta < 0 and first_sale is None:
            first_sale = row.available
        if inventory:
            continue
        exit_time = row.available + delay
        if first_sale <= entry:
            cancelled += 1
        elif entry >= scope["cutoff"]:
            late += 1
        elif entry <= busy_until:
            blocked += 1
        elif not (buy := book.get((entry, quote, amount))):
            unfilled += 1
        elif exit_time >= scope["cutoff"] or not (sell := book.get((exit_time, token, buy.net_out))):
            unresolved += 1
            busy_until = scope["cutoff"]
        else:
            busy_until = exit_time
            completed += 1
            pnl += sell.net_out - amount - buy.cost_in_quote - sell.cost_in_quote
    return dict(completed=completed, cancelled=cancelled, unfilled=unfilled, late=late,
                blocked=blocked, unresolved=unresolved,
                net=None if unresolved or not completed else pnl)
