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
current baseline with the filtered report. No fresh holdout or frozen
input files were available here. Market comparison remains unscored.

The [fixture manifest](../round3-fixture/MANIFEST.json) covers only
`python3 test_round3.py`. It runs all three strategies on flat synthetic
bars for the first two days of each half. The window starts at Unix epoch.
It checks integration only. The holdout flag stays true because the target
market split was already used. Private artifacts remain local under D24.
