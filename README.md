# fomo

A Cloudflare Worker that receives Solana transaction webhooks for a configured watch list, drops noise, and records each real trade as a row in a D1 `shadow_trades` table. It can also forward trade alerts to a webhook, but forwarding is off by default. The Worker never trades.

## Layout

| File | Purpose |
| --- | --- |
| `src/` | The Worker source, one module per feature: `index.js` (entry and webhook route), `intake.js` (batch processing and dedupe), `filters.js` (settings, normalizing, skip rules), `classify.js` (trade classification), `shadow.js` (shadow rows), `prices.js`, `relay.js` and `evm.js` (price, liquidity and cross-chain lookups), `forward.js` (alert forwarding), `secure_config.js` (encrypted config), `maintenance.js` (pruning), `admin.js` (health and admin endpoints), `common.js` (shared helpers). |
| `worker.js` | Generated. The single-file Worker that `bundle.py` builds from `src/`. Edit `src/` and run `python3 bundle.py`. The check fails when `worker.js` is out of date. |
| `bundle.py` | Joins the `src/` modules into `worker.js` in import order. Supports only plain `import { a, b } from "./x.js"` lines, and re-exports from `src/index.js`. |
| `schema.sql` | D1 schema. |
| `test_v10s.mjs` | Offline tests for the Worker. Every address, trader, and amount in them is a fake fixture. |
| `build_deploy.py` | Writes a deploy snippet for the Cloudflare API from the `src/` bundle and your settings. It does not deploy anything. |
| `common.py` | Settings loader and admin HTTP client shared by the helper scripts. |
| `check_log.py` | Shows recent Worker events through the admin API. |
| `check_health.py` | Reports whether webhook intake is alive: the age of the last webhook event, the age of the last shadow trade, event counts for the last day, and pending forwards. Exits non-zero when the last webhook event is older than `HEALTH_MAX_WEBHOOK_AGE_MIN` minutes or the admin API is unreachable, so a scheduler can alert on it. It only reads. It needs a Worker deployed from this repository. `test_check_health.py` tests it offline. |
| `pull_shadow.py` | Appends new `shadow_trades` rows to a local JSONL log. `test_pull_shadow.py` tests it offline. |
| `paper_ledger.py` | Replays the local shadow log into FIFO paper positions and marks open positions with current prices. Writes a JSONL ledger beside the log and prints a per-trader summary. It places no order and holds no key. `test_paper_ledger.py` tests it offline. |
| `intent.py` | Maps `shadow_trades` / `shadow_log.jsonl` rows into Whale MCP `swap` commands (`mode: "paper"` by default), requests stateless paper fills over MCP stdio or HTTP when configured, and tracks fomo's own FIFO paper ledger, balances, and realized PnL in `intent_log.jsonl`. `test_intent.py` tests it offline. |
| `config.example.json` | Every setting name, with placeholders only. |

## Run the checks

```sh
./scripts/verify.sh
```

This needs Node.js 22 or later and Python 3. It checks that `worker.js` matches `src/`, checks file sizes, runs the Worker and helper tests, then runs the secret scan. CI runs the same script.

No source file may exceed 300 lines. `scripts/check_file_size.py` holds the budget. `test_v10s.mjs` is over it and is pinned at its current size. It may shrink but not grow, and its limit must come down when it shrinks. The generated `worker.js` is exempt.

The secret scan has two parts:

- `scripts/scan_wallets.py` checks tracked files and every blob in git history. It looks for EVM addresses, 64-character hex keys, Solana-style base58 addresses and keys, and bech32 addresses. A value passes only if it is obviously fake (an EVM or hex value with at most four distinct digits, or a base58 value with a run of ten identical characters) or is one of the public constants listed in the script.
- `scripts/gitleaks.sh` runs gitleaks with redaction on the tracked files and on the full git history. If gitleaks is not on `PATH`, the script downloads a pinned release and checks its SHA-256 sum first.

## Configuration

Nothing private lives in this repository.

The Worker reads its settings from Worker variables and Worker secrets:

- Variables: `HOOK_PATH`, `ADMIN_TOKEN_SHA256`, `WATCH_WALLETS`, `WATCH_TOKEN_ACCOUNTS`, `SKIP_FEE_SIGNERS`, `RELAY_PROGRAMS`, `RELAY_SOLVERS`, `LABELS`, `TRADER_MODES`, `MIN_TRADE_USD`, `DUST_USD`, `DUST_SOL_LAMPORTS`, `SOL_USD`, `FORWARD_ENABLED`, `FORWARD_UNTIL`, `RELAY_EVM_WALLETS`, `WORKER_VERSION`.
- Secrets: `CONFIG_ENC_KEY`, `RELAY_API_KEY`, and the fallback forwarding settings `FB_ROUTINE_WEBHOOK_URL`, `FB_ROUTINE_WEBHOOK_KEY`, `FB_HELIUS_AUTH_HEADER`.

The source has no built-in numbers for the filter thresholds:

- If `DUST_USD` or `DUST_SOL_LAMPORTS` is unset or not a number, the webhook answers `503 config_missing` and processes nothing.
- If `SOL_USD` is unset and no live SOL price is available, SOL-quoted rows get no USD estimate, and the per-trader minimum in `MIN_TRADE_USD` does not apply to them.
- A trader with no entry in `MIN_TRADE_USD` has no minimum.

The helper scripts read each setting from an environment variable with the same name. If the variable is unset, they fall back to a gitignored `config.local.json` next to the scripts. Set `FOMO_CONFIG` to use a file in another location. Start from the example:

```sh
cp config.example.json config.local.json
```

Fill in your own values. List and object settings may be written as JSON values or as JSON text. The helper scripts also use `WORKER_NAME`, `D1_DATABASE_ID`, `WORKER_BASE_URL`, `ADMIN_TOKEN`, and `PRICE_URL`. `HEALTH_MAX_WEBHOOK_AGE_MIN` is the number of minutes `check_health.py` allows since the last webhook event. The Worker logs no event for noise, so pick a limit longer than the quietest normal gap in your feed. `PRICE_URL` is a public price endpoint, such as Jupiter's price v3 API, that `paper_ledger.py` uses to mark open positions. `intent.py` reads `WHALE_MCP_CMD` (Whale's local stdio MCP server, which supports `mode: "paper"`), `WHALE_MCP_URL` (an HTTP MCP endpoint serving the same `swap` tool), `WHALE_API_KEY`, `COPY_TRADE_USD`, `COPY_MAX_TRADE_USD`, `COPY_SLIPPAGE_BPS` and `SOL_USD`. `build_deploy.py` stops with an error when a required setting is missing, and it stores only the SHA-256 of `ADMIN_TOKEN` in the Worker.

`config.local.json`, generated `deploy-v*.js` files, local shadow logs, local paper ledgers, and local intent logs are gitignored. Never commit them.

### Reconcile spot outcomes after a restart

Run `python3 -I intent.py --reconcile` with Whale MCP configured. Fomo reads
`intent_log.jsonl.live` or the path in `INTENT_LOG` with `.live` appended.
It calls only `verify_tx` for submitted or delayed transactions and confirmations
with missing or unmatched changes. Run it again if verification remains pending.
Held and reverted transactions stay unbooked. Fomo records a fill only when
confirmed changes show both the intended debit and credit.

Running `intent.py` without arguments still uses paper mode and a separate log.

### Review a paper week

Run `python3 -I check_health.py --readiness <trader>` with the local trader label from
`shadow_log.jsonl`. Keep that file and `intent_log.jsonl` beside the script. This
offline mode reads existing records only. The command without arguments still
checks Worker intake.

The JSON report covers the last seven completed UTC days. It dates Solana paper
fills by the matching shadow event and sums realized results from Fomo's records.
Inspect the daily counts, missing dates, unmatched records and duplicates. A
day without a confirmed fill leaves the week incomplete. A pass means the
evidence is ready to request Jhonny's separate approval. Jhonny still reviews
performance. The command neither sends a request nor starts a trade.

To stop a paper run, pause the scheduler or stop invoking the paper runner.
Preserve both logs. Check outstanding signatures against recorded outcomes
before resuming. Resolve gaps and duplicates from the original evidence and
keep the runner stopped if any outcome is uncertain. Resume in paper mode only
and repeat the report. The report rehearses this sequence in memory by pausing
replay, checking that a new record is blocked, and recovering from a checkpoint
without counting an earlier fill twice. It cannot verify an external shutdown.

## Single-use live approvals

Fomo defaults to paper mode. Paper and dry runs need no approval. The old `WHALE_ALLOW_LIVE` setting has no effect.

For a live test, Fomo takes the reviewed run ID from `FOMO_RUN_ID`, a unique test ID from `FOMO_TEST_ID` and the expiry in Unix seconds from `FOMO_EXPIRES_AT`. These identify the proposed test. Only Jhonny’s signature authorizes it.

Jhonny reviews the exact bytes from `authorization.approval_payload(run_id, test_id, expires_at, command)` and signs them with OpenSSH in the `fomo-live` namespace. The payload includes the strategy, action and complete live swap command. Store the detached signature in `secrets/approval.sig`. Provision `secrets/allowed_signers` independently with only the `jhonny` principal and his trusted public key. Keep signing material off the runner.

All processes must share the same persistent `secrets/fomo-approvals.sqlite3` database. Fomo records the test ID before sending. A crash or lost response consumes the approval. Reconcile the outcome before requesting a fresh test. Never reset the database or restore an older copy while approvals are valid.
