# Memecoin sprint scoreboard

## Round 2

**No paper promotion.** All three strategies lost on the [32-pool holdout](universe_round2.md) at both delays. The paper runner stays idle.

| Strategy | Train 60s | Test 60s | Test 5m | Trades | Top share | Drawdown | Gate |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| [H2](h2.md) | -42.00% | -42.34% | -41.65% | 21 | N/A | 46.87% | FAIL |
| [H3](h3.md) | 0.00% | -8.88% | -8.55% | 2 | N/A | 9.87% | FAIL |
| [H5](h5.md) | -50.42% | -46.09% | -47.92% | 150 | N/A | 52.03% | FAIL |

The [gate](../../strategies/gate.py) requires three strictly positive returns. All three strategies failed each return check. H3 had no training trades, so its training return was zero. Each held-out portfolio lost money, leaving top-token profit share undefined. None passed the below-50% concentration check.

At 60s, H2 and H5 cleared the 20-trade minimum but exceeded the 25% drawdown cap. H3 passed drawdown but closed only two trades. For Round 3, test whether requiring recent observed swaps reduces losses on stale quotes. Freeze that rule before collecting a new holdout.

## Round 2 replay

Run `python3 -m research.sprint.round2` with the private [pool snapshot](universe_round2.md) in `~/.cache/fomo/round2/` and the hourly snapshot under `refs/` there. The [script](round2.py) pins both files by SHA-256. GeckoTerminal supplied the same Orca SOL and Uniswap v3 WETH reference pairs as Round 1. The hourly download finished December 26, 2026 at 17:20:51 UTC. Each pair has all 1,440 closes. Reference bars become visible at hour close.

The 60 days start October 27, 2026 UTC and end before December 26. Training ends when the holdout starts on November 26. Each half starts flat with fresh signal histories. The gate fits once on training bars. It replays the same signals at both delays with three equal slots, pool fees, overhead and impact based on prior daily volume. H3 keeps adverse fills. H2 and H5 use delayed opens.

The combined portfolio decides promotion. Chain rows replay that chain's signals separately. H5 ranks globally before the split by chain. N/A means undefined. Sparse candles and retrospective selection limit what this sample can establish.

## Round 1

[Shared evaluation #40](https://github.com/jesuisjony/fomo/issues/40) defines the gate. Each hypothesis owns its trading rules and market evidence.

| Hypothesis | Status | Train 60s | Test 60s | Test 5m | Trades | Top share | Drawdown | Gate | Evidence |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| [H1 Post-graduation pullback](https://github.com/jesuisjony/fomo/issues/41) | Blocked | N/A | N/A | N/A | N/A | N/A | N/A | Unscored | [Coverage and replay](h1.md) |
| [H2 Volume breakout](https://github.com/jesuisjony/fomo/issues/42) | Scored with volume proxy | -13.49% | -1.67% | -2.35% | 1 | Undefined | 3.98% | FAIL | [Results and replay](h2.md) |
| [H3 Panic reversal](https://github.com/jesuisjony/fomo/issues/43) | Scored with volume proxy | 0.00% | -4.05% | -3.96% | 1 | Undefined | 4.63% | FAIL | [Results and replay](h3.md) |
| [H4 Slow consensus](https://github.com/jesuisjony/fomo/issues/44) | Missing activity archive | N/A | N/A | N/A | N/A | N/A | N/A | Unscored | [Coverage and replay](h4.md) |

**No promotion.** H1 lacks historical coverage. H2 and H3 missed the return and trade count gates. H4 lacks historical activity by participant. No hypothesis cleared every check. The [paper runner](h4.md#forward-paper-tracking) stays idle.

All three net returns must exceed zero. The held-out 60s run needs at least 20 closed trades, a top token share below 50%, and drawdown at most 25%. Link each result to its script, dataset digest, source, retrieval time, and full report. Explain every failed check before moving on.

## Solana backfill pilot

**H1 and H4 remain unscored.** On 2026-12-26 UTC, Helius returned two distinct PumpSwap pool creations for Pump migrations from 2026-12-25 00:00 through 00:05 UTC, exclusive. We kept both without filtering on current liquidity. Later pool deaths remain unknown. This pilot covers no legacy Raydium migrations.

GeckoTerminal returned seven complete 15-minute candles and two hourly candles across the pools before 02:00 UTC. Helius returned 601 swaps in the first minute of each pool combined. The SHA-256 of the verified `SHA256SUMS` file, in four consecutive hex groups, is
`555a38813744bbd6` `94a087eae17cae67` `2e7d893d99abec18` `d3cb93141988b21c`.

The [gate](../../strategies/gate.py) requires 60 to 90 days and minute bars for delayed fills. [H1](h1.py) also requires historical reserves, holder concentration and both chains. [H4](h4.py) rejects these tokens outside its frozen H2 cohort. One minute of swaps cannot establish four-hour consensus. Neither replay produced a trade report.

### Repeat the pilot

Set `HELIUS_API_KEY` locally. Set `PUMP_PROGRAM` to the address from the [Pump program interface](https://github.com/pump-fun/pump-public-docs/blob/main/idl/pump.json). For the pilot we also set `PUMP_MIGRATION_ACCOUNT` to the Pump global withdrawal authority. Only use that index over periods where the authority is known to be constant. Omitting it scans the full program history, which can require many more requests.

```sh
python3 -m strategies.backfill_solana --directory ~/.cache/fomo/backfill/pilot --start 1798156800 --end 1798157100 --until 1798164000 --swap-seconds 60
python3 -m strategies.backfill_solana --verify ~/.cache/fomo/backfill/pilot/1798156800-1798157100-1798164000-60
```

The default scan covers the last 60 complete UTC days. Each pool gets up to seven days of candles and swaps through the observation cutoff, which defaults to the discovery end. Empty candle series indicate missing bars. Each discovery day and pool has a separate checkpoint. Repeat the same command to resume. Use a new directory if you change the program or authority. The local `activity.json` uses H4 event fields. Each pool file records the actual swap cutoff in `swap_end`.

## Reproduce the gate checks

Run `python3 -m unittest test_gate`. The synthetic fixture repeats the same price move across both chains. This checks the evaluator only.

| Fixture | Expected decision |
| --- | --- |
| Profitable entries and exits on three assets at both delays | Pass |
| Zero net return in any required run | Fail |
| Fewer than 20 closed trades | Fail |
| Top share of 50% or undefined | Fail |
| Drawdown above 25% | Fail |

## Evaluate a hypothesis

Freeze the Solana and Base memecoin pool list at the start of the window. Use historical liquidity for eligibility. Keep failed pools and zero observations. Keep all identifiers and raw data outside the checkout.

Create one `strategies.data.Pool(chain, token, address, fee_bps, gas_bps, liquidity)` per chain and token. Use a unique local token label and a GeckoTerminal pool where the memecoin is the base token. Supply the pool's swap fee and a chain overhead estimate per side.

Map historical Unix observation times to pool liquidity in multiples of the same normalized unit. To collect observations locally, call `snapshot(chain, address, unit)` with the normalization factor in the reserve's denomination. The loader carries the latest known ratio forward. A current snapshot cannot fill earlier history.

Call `path = fetch(pools, start, end)` from `strategies.data`. The default cache is `~/.cache/fomo`. Record the SHA-256 from `path.stem`. Use `load(path)` to verify it. Inspect the cached source and fetch time. An unavailable pool blocks scoring. Check gaps against provider coverage before interpreting losses. Even a quiet minute without a candle can trigger a write-off.

Pass the verified minute bars and UTC Unix bounds to `strategies.gate.evaluate(bars, start, end, fit)`. Use a 60 to 90 day window with an exclusive end. The evaluator calls `fit(training_bars)` once. Return a factory that creates a fresh `on_close` function with the chosen parameters for each half. Each call receives a tuple of bars for one minute and returns an iterable of `(chain, token, enter)` tuples. Use true for entry and false for exit.

Both halves start flat. Both delays replay the same signals at the delayed minute open unless a hypothesis specifies adverse fills. Each free slot receives an equal share of remaining cash, with three slots in total. The engine deducts overhead and pool fees on each side. It estimates constant-product impact from half the pool liquidity on the quote side. A missing held bar or lost liquidity writes off the position. The last close liquidates remaining positions after costs.

The report includes standalone chain replays of the same signals. Sharpe uses daily net returns, zero carry and a 365-day year. A constant series has no Sharpe. Drawdown uses minute closing liquidation values. Top share divides the largest chain-token net contribution by total net profit.
