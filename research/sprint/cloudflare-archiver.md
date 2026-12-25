# Run the prospective archiver on Cloudflare

`cloudflare/prospective-archive` runs the same collector as `strategies/archive.py`
on a Cloudflare Workers Cron Trigger and stores each batch in the R2 bucket
`fomo-prospective-archive`. It keeps the 15-minute cadence when no always-on
Linux host is available.

## What it collects

The Worker ports `strategies/archive_feed.py`: the first new and trending pages
for Solana and Base, plus the top search result for BONK on Solana and BRETT on
Base, with the same venue, CoinGecko ID and Pump-origin filters. Requests use the
same 2-second pacing and 429 backoff as `strategies/archive.py`. Each row keeps
the `pools.jsonl` fields and chain-scoped SHA-256 participant digests.

`ARCHIVE_UNIT` is the normalization factor that `FOMO_ARCHIVE_UNIT` sets for the
local collector. Keep both equal so `liquidity` stays comparable. Optional
`MEME_TOKENS` plays the role of `FOMO_MEME_TOKENS`.

Numbers are serialized by JavaScript, so a row can spell a float differently
from Python (for example `1e-7` versus `1e-07`). Field names, key order and
separators match `json.dumps(row, sort_keys=True)`.

## Layout in R2

Each UTC quarter hour writes two objects, named after the slot start epoch:

- `<slot>/pools.jsonl`: one JSON object per pool, newline terminated.
- `<slot>/SHA256SUMS`: `<sha256>  pools.jsonl`, the same format as the local batch.

Writes are append-only: the Worker skips a slot whose `pools.jsonl` already
exists and writes with an only-if-absent condition. A failed request writes
nothing for that slot, and later runs cannot backfill the gap.

## Deploy

Create the bucket once, then deploy from this directory.

```sh
npx wrangler r2 bucket create fomo-prospective-archive
npx wrangler deploy
```

Do not deploy over the `fomo` Worker, which handles webhook alerts.

## Check status

`GET /` or `GET /status` on the Worker URL returns the slot count, the latest
slot with its byte size and pool count, gaps between stored slots, and the last
eight slots. It lists object metadata only and never returns archive contents.

To copy a batch locally and verify it:

```sh
npx wrangler r2 object get fomo-prospective-archive/<slot>/pools.jsonl --file pools.jsonl --remote
npx wrangler r2 object get fomo-prospective-archive/<slot>/SHA256SUMS --file SHA256SUMS --remote
sha256sum -c SHA256SUMS
```
