# Round 3 protocol

The premise is that isolated quotes precede more missing exits. For each
Round 2 entry signal require positive reported swap volume in the same
chain and pool in both the just-closed minute and its immediate predecessor.
Two consecutive minutes are the smallest continuity check beyond a single
active candle. OHLCV shows activity by minute, without identifying individual
swaps or proving execution. Ignore hourly references. Missing minutes,
padding and observed zeros break continuity. Reset history at the split.

Filter emitted entries only. Preserve exits, strategy state, rankings,
costs, H3 adverse fills and the [Round 2 sample](universe_round2.md).
Replay baseline and filter through the same current engine. The published
Round 2 scores predate the sparse-fill audit. Do not overwrite them.

Compare combined holdout net return and unknown exits per fill at 60 and
300 seconds per strategy. Require higher return and lower unknown rate
at both delays for evidence consistent with the premise. No fills means
undefined coverage. Report fills and closed trades to expose lost exposure.
A write-off affects simulated equity. It cannot prove a sale or its price.

This is retrospective. The November 26 split has already been used.
No promotion. Keep the gate unchanged. Training and test at 60 seconds
and test at 300 seconds must each return above zero. Test at 60 seconds
also requires at least 20 closed trades, top share below 50% and drawdown
at most 25%.

## Replay status

Run `python3 -m research.sprint.round3` with the private
[Round 2 inputs](scoreboard.md#round-2-replay). The output pairs each
current baseline with the filtered report. The [market manifest](../round3/MANIFEST.json) pins the aggregate output.
The last included day is December 25, 2026 UTC. No fresh holdout was available.

The [fixture manifest](../round3-fixture/MANIFEST.json) covers only
`python3 test_round3.py`. It runs all three strategies on flat synthetic
bars for the first two days of each half. The window starts at Unix epoch.
It checks integration only. The holdout flag stays true because the target
market split was already used. Private artifacts remain local under D24.

## Retrospective results

Only H5 met the comparison rule. Its unknown exit rate fell at both
delays, yet it still lost nearly all simulated equity. Each filtered H5
run also ended with one mark. Neither a mark nor a write-off is a closed
trade. H2 took fewer entries but still lost exit coverage on every fill.
H3 had the same single unknown exit at each delay.

| Strategy | Entry rule | Train 60s | Test 60s | Test 300s | Unknown / fills 60s | Unknown / fills 300s | Closed 60s | Drawdown 60s |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| H2 | Baseline | -97.07% | -98.84% | -98.27% | 11/11 | 10/10 | 0 | 98.85% |
| H2 | Recent | -91.22% | -98.27% | -97.40% | 10/10 | 9/9 | 0 | 98.27% |
| H3 | Baseline | 0.00% | -33.33% | -33.33% | 1/1 | 1/1 | 0 | 33.45% |
| H3 | Recent | 0.00% | -33.33% | -33.33% | 1/1 | 1/1 | 0 | 33.45% |
| H5 | Baseline | -99.96% | -100.00% | -100.00% | 26/27 | 29/31 | 1 | 100.00% |
| H5 | Recent | -99.42% | -99.99% | -99.99% | 22/24 | 21/23 | 1 | 99.99% |

Except for training returns, columns describe the holdout. Percentages
round to two decimals. Every filtered strategy failed all six checks.
No return was positive, none closed 20 trades, top share was undefined
and every drawdown exceeded 25%. The gate includes conservative write-offs
in equity. These data cannot establish realized losses or the cause of
missing quotes.
