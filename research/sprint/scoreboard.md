# Memecoin sprint scoreboard

## Fixed engine

**H2, H3 and H5 still fail.** Each lost less on the same [Round 2 split](#round-2-replay)
than its [Round 3 baseline](round3.md#retrospective-results). All three passed
drawdown. Only H5 cleared the trade minimum. None passed any return check.
Top-token share is undefined because realized profit was negative in each test.

| Strategy | Train 60s | Test 60s | Test 300s | Closed | Top share | Max drawdown | Unknown exits | Confirmed losses | Stale exits | Marks | Gate |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| H2 | -21.35% | -18.37% | -17.18% | 11 | N/A | 23.08% | 0 | 0 | 10 | 0 | FAIL |
| H3 | 0.00% | -0.13% | -0.48% | 1 | N/A | 0.77% | 0 | 0 | 1 | 0 | FAIL |
| H5 | -11.99% | -14.87% | -12.31% | 31 | N/A | 17.51% | 0 | 0 | 20 | 1 | FAIL |

The first three columns after strategy show net returns. All other metrics
use the combined 60s test. The unchanged gate requires positive returns in
all three runs, at least 20 closed trades, top share below 50% and drawdown
at most 25%. This retrospective replay used the unfiltered strategies once.
No strategy advances to paper trading.

| Published baseline | Train 60s | Test 60s | Test 300s | Closed 60s | Unknown exits 60s | Max drawdown 60s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Round 3 H2 | -97.07% | -98.84% | -98.27% | 0 | 11 | 98.85% |
| Round 3 H3 | 0.00% | -33.33% | -33.33% | 0 | 1 | 33.45% |
| Round 3 H5 | -99.96% | -100.00% | -100.00% | 1 | 26 | 100.00% |
| H4 | -99.23% | -86.83% | -95.61% | 0 | 5 | 86.83% |

**H4 was not re-scored.** The original price cache and cohort manifest
remain unavailable. The [H4 exit audit](h4.md) explains the historical
write-offs. A new download or another window would change the comparison.

### How the engine handles quiet minutes

The [engine](../../strategies/engine.py) carries the last traded close,
liquidity and costs through padding and gaps. Five quiet minutes match
the longest gate delay. This gives a delayed order one full delay interval
before the holding becomes stale. We chose this limit before the replay.
After more than five quiet minutes, the first valid quote triggers a sale
at the open, or the low for H3, with normal costs. That sale counts as
closed. An observed nonpositive open, liquidity or held close confirms
a loss. A quiet holding at the split or end remains a mark and contributes
only to equity and drawdown.

## Round 3

**Retrospective FAIL.** Only H5 improved both return and unknown exits
per fill at both delays. It closed one holdout trade at 60 seconds.
H2 and H3 closed none. All three failed every gate check.
[Protocol, matched baselines and evidence](round3.md). No paper promotion.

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
| [H4 Slow consensus](https://github.com/jesuisjony/fomo/issues/44) | Scored with observed signers and senders | -99.23% | -86.83% | -95.61% | 0 | Undefined | 86.83% | FAIL | [Coverage and replay](h4.md) |

**No promotion.** H1 lacks historical coverage. H2 and H3 missed the return and trade count gates. H4 failed every gate check. No hypothesis cleared every check. The [paper runner](h4.md#forward-paper-tracking) stays idle.

All three net returns must exceed zero. The held-out 60s run needs at least 20 closed trades, a top token share below 50%, and drawdown at most 25%. Link each result to its script, dataset digest, source, retrieval time, and full report. Explain every failed check before moving on.

## H4 frozen pool replay

**FAIL.** The [frozen replay](h4.py) used 283,796 buys and sells from October 25, 2026 at 00:00 UTC to December 24 at 00:00 UTC, exclusive. MEW, POPCAT, BRETT and DEGEN each had activity on all 60 days. The holdout began November 24 at 00:00 UTC.

All three required returns were negative. At 60 seconds the holdout had no closed trades against a minimum of 20. All five entries had unknown exits. The evaluator wrote them off, so drawdown exceeded 25% and profit concentration was undefined. These are simulated write-offs. See the [coverage limits and results by chain](h4.md).

The Round 1 H2 manifest SHA-256 in Base64 is `hV/AeboLxL3Wz+F8c3WRpd1t0UDugZhjY6j6utXP0ZE=`. The private activity SHA-256 in Base64 is `cNM3SfF59zUsQML6pGbk8/1OQxRNe0vFYVpKLbWcW5Y=`.

## Retrospective Solana coverage

**H1 remains unscored.** Discovery did not supply the inputs below.

The Helius discovery archive covers 2026-10-28 00:00 UTC through 2026-12-27 00:00 UTC, exclusive. All 60 daily files contain records within their bounds. We found 50,133 distinct PumpSwap pools and zero matching legacy Raydium creations. The verified discovery manifest SHA-256 is
`b2e1d24020a95549` `4c6814c7b05cfbef` `3f347cf2c2205d85` `68edf41b2cb71fe2`.

Discovery counts successful migrations by pool address, regardless of later activity. It checks PumpSwap pool creation and legacy Raydium AMM initialization by the configured authority. The scan assumes the migration index stayed constant. A creation record cannot establish pool death. Missing candles can mean missing provider coverage. We cannot count dead pools without subsequent withdrawal and liquidity history.

The updated PumpSwap pilot covers the same two pools and UTC bounds as the original pilot below. It returned 41 complete minute candles and 1,507 paired post-transaction vault balances. The balances cover only the first minute per pool. They are raw token quantities, so they do not establish normalized historical liquidity. The verified pilot manifest SHA-256 is
`f9ae102dd529453a` `88114f1a10f4b52f` `1bd8658336786f50` `e824b07dba92852e`.

- [H1](h1.md) still needs complete minute histories, normalized historical reserves and contemporaneous top-ten holder shares through the eligible first week. Pool transactions do not enumerate all holders. We also lack the matching Base graduation cohort and histories.
- The [H4 replay](#h4-frozen-pool-replay) used the original pools independently of graduation discovery.

### Repeat discovery

Set the Pump variables described below. For both venues, also set `RAYDIUM_AMM_PROGRAM`, `PUMP_LEGACY_AUTHORITY` and `WRAPPED_SOL_MINT` locally. Use the [Raydium AMM program](https://github.com/raydium-io/raydium-amm) and the historical migration authority for the requested dates. Omitting all three selects PumpSwap alone.

```sh
python3 -m strategies.backfill_solana --discovery-only --start 1793145600 --end 1798329600
python3 -m strategies.backfill_solana --verify "$ARCHIVE"
python3 -m research.sprint.reconcile_solana "$ARCHIVE" "$H2_CACHE"
```

Set `ARCHIVE` to the window directory under the configuration-specific cache directory. Set `H2_CACHE` to the original H2 price file. The comparison uses exact pool addresses and verifies the frozen cache digest. It reports overlap only. Omit `--discovery-only` to resume observation collection from the same daily files. The `DISCOVERY` manifest covers graduations alone. Only a completed observation run writes `SHA256SUMS`.

## Solana backfill pilot

**The pilot alone could not score H1 or H4.** On 2026-12-26 UTC, Helius returned two distinct PumpSwap pool creations for Pump migrations from 2026-12-25 00:00 through 00:05 UTC, exclusive. We kept both without filtering on current liquidity. Later pool deaths remain unknown. This pilot covers no legacy Raydium migrations.

GeckoTerminal returned seven complete 15-minute candles and two hourly candles across the pools before 02:00 UTC. Helius returned 601 swaps in the first minute of each pool combined. The SHA-256 of the verified `SHA256SUMS` file, in four consecutive hex groups, is
`555a38813744bbd6` `94a087eae17cae67` `2e7d893d99abec18` `d3cb93141988b21c`.

The [gate](../../strategies/gate.py) requires 60 to 90 days and minute bars for delayed fills. [H1](h1.py) also requires historical reserves, holder concentration and both chains. [H4](h4.py) rejects these tokens outside its frozen H2 cohort. One minute of swaps cannot establish four-hour consensus. Neither replay produced a trade report.

### Repeat the pilot

Set `HELIUS_API_KEY` locally. Set `PUMP_PROGRAM` to the address from the [Pump program interface](https://github.com/pump-fun/pump-public-docs/blob/main/idl/pump.json). For the pilot we also set `PUMP_MIGRATION_ACCOUNT` to the Pump global withdrawal authority. Only use that index over periods where the authority is known to be constant. Omitting it scans the full program history, which can require many more requests.

```sh
python3 -m strategies.backfill_solana --directory ~/.cache/fomo/backfill/pilot --start 1798156800 --end 1798157100 --until 1798164000 --swap-seconds 60
python3 -m strategies.backfill_solana --verify ~/.cache/fomo/backfill/pilot/pumpswap-*/1798156800-1798157100-1798164000-60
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

## Multi-day failed-breakdown reclaim (#75)

**Blocked before scoring.** We lack a verifiable Solana and Base pool list
as of May 31, 2026 at 00:00 UTC. The [December search](universe_round2.md#selection)
can omit pools that died. No roster digest, coverage, returns, exit counts
or gate verdict are available. The window remains unused.

### Frozen rule

Start flat with empty history on May 31 and June 30 at midnight UTC.
Stop before July 30. After seven days in each half, compare each completed
UTC hour's last observed close with the minimum observed hourly close in
the preceding seven days. Ignore empty hours and padding.

Keep each strict new low's prior minimum for the next 24 hours, inclusive.
The first later close at least 2% above that minimum qualifies if hourly
volume meets the median of positive hourly volumes in the preceding
24 hours. Skip an empty baseline. Combine simultaneous reclaims into
one signal per token. The engine cancels orders without a real final
signal minute or delayed quote.

Replay identical entries at 60 and 300 seconds with three equal slots
and standard fills. At the first observed minute open up 15%, down 8%
or at least 72 hours after the fill, sell at that open with normal costs.
A stop blocks fills for that token for seven days, including when a stale
recovery also hits the stop. Keep the [fixed engine](#fixed-engine)
stale exits, marks, confirmed losses and gate. No promotion or C1 change.

### Resume

Verify the opening roster's provenance and retain every pool, including
those that later died. Freeze the private [manifest](universe_round2.md#reproduce-the-snapshot)
and record its SHA-256 before scoring. Call
`research.sprint.reclaim.replay(manifest_path, digest)` with a private
`pathlib.Path`. Unavailable pools block scoring. Publish only the digest,
aggregate coverage and combined metrics in the fixed engine table format.

## Participation broadening (#76)

**Blocked before scoring.** The cached snapshots start in October. The
[December search](universe_round2.md#selection) can omit pools that died.
Neither establishes membership on March 31. No roster digest or coverage
is available. Train and test returns at both delays, closed trades, top-token
share, maximum drawdown, stale exits, confirmed losses, marks and the gate
verdict remain unreported. No promotion or C1 change.

### Frozen rule

The specified UTC endpoints span 61 days despite the issue's 60-day
description. Keep March 31, 2026 inclusive and May 31 exclusive. Split at
April 30 12:00 UTC. Start each half flat with empty history.

At each completed hour, divide each pool's trailing 24-hour volume by
the combined volume across both chains. Exclude references and padding.
Empty hours contribute zero volume. A zero denominator resets history.
Compare the previous share with the median of its preceding 168 shares
and the current share with the linearly interpolated 75th percentile
of its preceding 168 shares. Require the former at or below its median
and the latter at or above its threshold.

Use observed hourly closes at both ends of each 24-hour return. Require
a pool return above zero and below 15%. Require SOL on Solana or ETH on
Base to return at least -6%. Rank simultaneous entries by absolute share
increase since the previous hour, largest first. Break ties by chain and
token. Replay the same signals at 60 and 300 seconds with three equal
slots and one position per token. Keep the [fixed engine](#fixed-engine)
quote checks, costs, stale exits and gate. Exit at the first observed
open up 12%, down 10% or 72 hours after entry. Apply no cooldown.

### Resume

Verify both chains' opening membership from dated evidence. Keep pools
that later died. Freeze a private [manifest](universe_round2.md#reproduce-the-snapshot)
with one pool per chain and token plus SOL and ETH reference rows.
Record its SHA-256 before scoring. Call
`research.sprint.broadening.replay(manifest_path, digest)` with a private
`pathlib.Path`. Unavailable pools block scoring. Publish only the digest,
aggregate coverage and combined metrics here.
