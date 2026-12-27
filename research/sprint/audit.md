# Offline replay audit

Each replay window reports an `audit` for the portfolio and each chain.
The quote counts cover minute pools present in that window. They exclude hourly references.
Observed quotes come from the source. Padding carries the last close forward.
Gaps count absent pool minutes, including those before the first row and after the last.
Older volume proxy caches lack provenance for zero-volume rows. Replay treats those rows as padding.

Replay cancels orders with missing or padded signal or execution quotes.
An open position that loses quote coverage receives a conservative zero valuation.
It counts as an unknown exit. An observed dead pool counts as a confirmed loss.
An open position at the window boundary receives a mark.
Equity includes those valuations. Trade statistics exclude marks and unknown exits.
The exit coverage ratio divides realized trades by entry fills and is null without entries.

## Participant receipts

H4 reports participant settlement separately from simulated exits.
Each activity event is a reported fill. Without receipts, all fills remain unsettled.
Pass `--settlements` a separate private JSON file outside the checkout.
Use an independently collected settlement source. Replay trusts its provenance and performs no network verification.

The file must match the activity window in `start` and `end`.
Each item in `receipts` needs a unique string `id`, a Boolean `confirmed`, and an `event`
with the exact activity fields `time`, `chain`, `token`, `label`, and `buy`.
Only a confirmed match to a single activity event counts.
Repeated activity events remain in the denominator. Multiple receipts for one event count once.
