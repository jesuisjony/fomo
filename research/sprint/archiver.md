# Collect prospective memecoin snapshots

Run from the checkout on Linux. The collector only reads public GeckoTerminal data.
Keep the archive and configuration outside all checkouts.

## Schedule the collector

Create a private environment file and record the checkout path once.

```sh
umask 077
mkdir -p "$HOME/.config/fomo" "$HOME/.cache/fomo"
pwd -P > "$HOME/.config/fomo/checkout"
touch "$HOME/.config/fomo/archive.env"
chmod 600 "$HOME/.config/fomo/archive.env"
```

In that file, export `FOMO_ARCHIVE_UNIT` as the positive normalization factor used
by the backtest. Keep it fixed across runs. Optionally export `FOMO_MEME_TOKENS`
as a quoted, space-separated list of vetted `chain:contract` entries for new
memecoins. Lowercase Base contracts and preserve Solana case.

Test the same command cron will run. Use `--directory PATH` to override the
default archive location.

```sh
. "$HOME/.config/fomo/archive.env"
scripts/collect_memecoin_archive.sh
```

Add this line with `crontab -e`.

```cron
*/15 * * * * umask 077 && . "$HOME/.config/fomo/archive.env" && "$(cat "$HOME/.config/fomo/checkout")/scripts/collect_memecoin_archive.sh" >> "$HOME/.cache/fomo/archive.log" 2>&1
```

To rotate weekly, create the following file once and add the daily cron entry below.

```sh
cat > "$HOME/.config/fomo/archive.logrotate" <<EOF_ROTATE
"$HOME/.cache/fomo/archive.log" {
    weekly
    rotate 4
    compress
    delaycompress
    missingok
    notifempty
}
EOF_ROTATE
```

```cron
7 0 * * * logrotate -s "$HOME/.cache/fomo/rotation.state" "$HOME/.config/fomo/archive.logrotate"
```

## Read a batch

Each UTC quarter hour has one start epoch under `~/.cache/fomo/archives/`.
Concurrent runs and completed slots exit successfully. A failed request or
invalid record leaves an unpublished `.pending` directory for the next run to
rewrite. Retry within the slot to recover it. Later runs cannot backfill gaps.

From a completed directory run `sha256sum -c SHA256SUMS`. Each line of
`pools.jsonl` records a pool, its venue, base token label, normalized reserve,
base token price and rolling daily volume in source units. Use `observed_at`
for availability and `created_at` as a pool creation proxy for graduation.
Both use Unix seconds. Recent trades include time, side and a chain-scoped
SHA-256 participant digest. Digests are pseudonymous. Keep them private.
Trade windows overlap and may truncate busy periods. Do not sum them as
independent events.

## Coverage

The first new and trending pages sample Solana and Base. The collector also
checks the top search result for BONK on Solana and BRETT on Base. It
recognizes selected CoinGecko IDs, private approvals and Pump-origin mints
on PumpSwap and Raydium. This launch marker is a heuristic. For unlisted
Clanker launches on Uniswap v4 and new Aerodrome tokens, approve the token
before collection. Venue alone cannot establish meme status. Pools can fall
off both pages. An absent pool does not establish failure or survival.
