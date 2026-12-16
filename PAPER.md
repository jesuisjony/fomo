# Public flow and trend benchmarks

Run from the repository root with Bash. Use a fresh external directory for the public Binance BTCUSDT archives.

```bash
data=$(mktemp -d)
base=https://data.binance.vision/data
for month in {01..12}; do
  for path in spot futures/um; do
    curl -fsSL "$base/$path/monthly/klines/BTCUSDT/1d/BTCUSDT-1d-2024-$month.zip" -o "$data/${path%/um}-$month.zip" || exit 1
  done
  curl -fsSL "$base/futures/um/monthly/fundingRate/BTCUSDT/BTCUSDT-fundingRate-2024-$month.zip" -o "$data/funding-$month.zip" || exit 1
done
python3 paper_replay.py "$data"
python3 -m unittest test_paper_replay
```

Spot follows aggressive buyers when their base volume exceeds aggressive sellers, otherwise staying flat. This public flow benchmark does not measure private trader copying. The perpetual benchmark follows the previous daily candle direction, skipping ties. Both use the prior completed UTC day, enter at the next open and exit at that day's close. The first day supplies history only.

The report compounds directional returns and measures maximum peak-to-trough loss at daily closes. Win rate excludes flat days without trades. Perpetual returns approximate funding by charging the sum of the day's published rates to longs and crediting shorts, including the opening settlement. Exact settlement timing, liquidation, fees, latency and slippage are omitted. These are idealized historical benchmarks only.

| Market (2024) | Win rate | Max drawdown | PnL |
|---|---:|---:|---:|
| Spot | 53.69% | 16.26% | +77.95% |
| Perpetual | 46.30% | 37.87% | -24.97% |

Use `paper_statistics.cost_sensitivity(calendar, costs)` with one decimal return per UTC day after funding and before execution costs. Use None on idle days and zero on completed flat trades. Each supplied decimal cost covers both sides of a trade including fees, spread and slippage. Scenario order follows input order. This summary assumes at most one round trip per day. It cannot reconstruct missing fills or enforce signal timing.

Use `dated_sensitivity(start, end, observations, costs)` with inclusive UTC dates and ordered (date, return) pairs for a fixed research window. Record idle days explicitly. Never mark a missing feed as idle.

## Compare execution delays offline

Choose the evaluation dates and round-trip decimal costs before reviewing results.
For example, with the local archives above, compare July through December at zero
and ten basis points per completed trade.

```bash
python3 paper_audit.py "$data" 2024-07-01 2024-12-31 0 0.001
```

Both scenarios use the same inclusive UTC execution window. The baseline trades
on the next open after the signal. The delayed run waits one additional full day.
Each uses its own execution day's open, close and funding. The earliest common
start is January 3. Prior observations supply signals only. Idle days count in
daily risk ratios and incur no cost. A window without completed trades in any
scenario has undefined trade statistics and stops the comparison.

The output contains aggregate scenarios only. Costs are illustrative, and a
whole-day delay does not model intraday latency. The full 2024 results above
were already observed. A retrospective split cannot establish independent
out-of-sample performance. That requires an unseen period and rules fixed in
advance. These public archives cannot validate historical private trader rankings.

## Frozen public paper evaluation

The [paper workflow](.github/workflows/paper.yml) separates public data retrieval
from offline evaluation. It runs a historical comparison on the workflow PR and
can be dispatched manually. Scheduled February runs on the 5th, 12th and 19th
allow time for Binance to publish monthly files. All retries use the same fixed
periods. Only the first completed prospective report counts as an unseen test.
Later runs replicate that test. They cannot provide additional independent trials.

The historical window uses January 3 through December 31, 2024. The prospective
window is January 3 through 31, 2027 UTC. Both use January 1 and 2 for signal
history. The collector cannot request the prospective month before February 2027.
It accepts official Binance BTCUSDT monthly spot and USD-M klines and funding
ZIPs only, verifies their published SHA-256 checksums and leaves them on the
ephemeral runner. Newer spot archives use microsecond timestamps. Perpetual
and funding series use milliseconds. A failed download, bad checksum, unexpected
calendar or missing funding record stops the run. The workflow pins the replay
implementation by hashing the source files. Do not update it after observing
prospective results and describe the rerun as unseen.

To reproduce with an empty directory outside the checkout, acquire the data first.

```bash
data=$(mktemp -d)
python3 paper_archives.py "$data"
```

Then run the following offline.

```bash
FOMO_PAPER_COSTS=$(python3 paper_forward.py "$data" --stress)
export FOMO_PAPER_COSTS
python3 paper_forward.py "$data"
```

Each market and delay has a gross and a stressed scenario. The workflow derives
the round-trip stress from the median absolute 2024 spot open-to-close return.
This deliberately severe sensitivity test is shared across markets. It does not
estimate actual fees or execution quality. The replay rejects absent or altered
stress values. No repository variable, credential or trading setting is needed.
Only aggregate statistics reach the run summary. Missing public archives must
not be replaced by a different venue or by idle sessions. The short prospective
window cannot validate private rankings or establish durable profitability.
