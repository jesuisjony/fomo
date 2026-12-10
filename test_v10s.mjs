import assert from "node:assert/strict";
import worker, { classifyShadow, normalize, settings, skipReason, shadowRow, relayLookup, processBatch, retryPending, solPrice, SOL_CACHE_MS, SHADOW_DDL, evmLookup, blockAt, EVM_CHAINS } from "./worker.js";

const TRADERS = ["alpha", "bravo", "charlie", "delta", "echo"];
const fakeSol = tag => (tag + "1".repeat(44)).slice(0, 44);
const LABELS = Object.fromEntries(TRADERS.flatMap(t => [[fakeSol(`Fake${t}Wa`), `${t}_wallet`], [fakeSol(`Fake${t}Ata`), `${t}_usdc_ata`]]));
const RELAY = fakeSol("FakeRe1ayProgram");
const FIXTURE = {
  WATCH_WALLETS: TRADERS.map(t => fakeSol(`Fake${t}Wa`)), WATCH_TOKEN_ACCOUNTS: TRADERS.map(t => fakeSol(`Fake${t}Ata`)),
  SKIP_FEE_SIGNERS: [fakeSol("FakeFeeSigner")], RELAY_PROGRAMS: [RELAY], RELAY_SOLVERS: [fakeSol("FakeSo1ver")],
  DUST_USD: 7, DUST_SOL_LAMPORTS: 12345678, LABELS, MIN_TRADE_USD: { delta: 123 }, SOL_USD: 42.5,
  TRADER_MODES: { alpha: "alerts", bravo: "shadow", charlie: "shadow", delta: "shadow", echo: "shadow" },
};
const baseEnv = () => ({ ...Object.fromEntries(Object.entries(FIXTURE).map(([k, v]) => [k, typeof v === "string" ? v : JSON.stringify(v)])), FORWARD_UNTIL: "" });
const S = settings(baseEnv());
const SOL = FIXTURE.SOL_USD, SOL_NOTE = `sol=${Math.round(SOL * 10) / 10}/env`, PUMP_USD = Math.round(1.5 * SOL * 100) / 100;
const addrOf = label => Object.keys(LABELS).find(a => LABELS[a] === label);
const ALPHA = addrOf("alpha_wallet"), ALPHA_ATA = addrOf("alpha_usdc_ata");
const BRAVO = addrOf("bravo_wallet"), BRAVO_ATA = addrOf("bravo_usdc_ata");
const USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v";
const POOL = "PoolVau1t111111111111111111111111111111111";
const OTHER = "0therUser11111111111111111111111111111111111";
const MINT_A = "MintA1111111111111111111111111111111111pump";
const MINT_B = "MintB11111111111111111111111111111111111111";

let sigN = 0;
const tx = ({ type = "SWAP", source = "UNKNOWN", feePayer, programs = [], acct = [], transfers = [] }) => ({
  signature: `sig${++sigN}`, timestamp: 1790123456, type, source, feePayer, transactionError: null,
  instructions: programs.map(programId => ({ programId, accounts: [], innerInstructions: [] })),
  tokenTransfers: transfers, nativeTransfers: [], accountData: acct,
});
const tbc = (userAccount, tokenAccount, mint, raw, decimals) => ({ userAccount, tokenAccount, mint, rawTokenAmount: { tokenAmount: String(raw), decimals } });
const run = t => { const n = normalize(t, S, Date.now()); return { n, row: classifyShadow(t, n, S) }; };

const res = (body, ok = true, status = ok ? 200 : 500) => ({ ok, status, json: async () => body });
const mockIO = (handler) => {
  const calls = [];
  const headers = [];
  return { calls, headers, sleep: async () => {}, fetch: async (url, o = {}) => { calls.push(url); headers.push(o.headers || {}); return handler(url, calls.length); } };
};
const routeIO = (map, now) => {
  const io = mockIO(url => {
    const k = Object.keys(map).find(k => url.includes(k));
    if (!k) throw new Error("unexpected " + url);
    return typeof map[k] === "function" ? map[k]() : map[k];
  });
  if (now) io.now = now;
  return io;
};
const DEX = "api.dexscreener.com/token-pairs", GT = "api.geckoterminal.com", JUP = "lite-api.jup.ag", CG = "api.coingecko.com";
const WSOL = "So11111111111111111111111111111111111111112";
const pair = (base, quote, usd, symbol = "AAA") => ({ baseToken: { address: base, symbol }, quoteToken: { address: quote, symbol: "SOL" }, liquidity: usd == null ? {} : { usd } });
const gtPool = (mint, reserve, name = "PUMPY / SOL") => ({ attributes: { name, reserve_in_usd: String(reserve) },
  relationships: { base_token: { data: { id: "solana_" + mint } }, quote_token: { data: { id: "solana_" + WSOL } } } });
const down = () => { throw new Error("timeout"); };
const dexBody = mint => ({ pairs: [
  { baseToken: { address: mint, symbol: "AAA" }, priceUsd: "0.0003", liquidity: { usd: 20000 } },
  { baseToken: { address: mint, symbol: "AAA" }, priceUsd: "0.0002", liquidity: { usd: 60000 } },
  { baseToken: { address: "someoneElse", symbol: "ZZZ" }, priceUsd: "9", liquidity: { usd: 9e9 } },
] });
const relaySample = { requests: [{ status: "success", data: { metadata: {
  currencyIn: { currency: { chainId: 792703809, address: USDC, symbol: "USDC", decimals: 6 }, amount: "64000000", amountFormatted: "64.0", amountUsd: "63.990000" },
  currencyOut: { currency: { chainId: 4663, address: "0xcececececececececececececececececececece", symbol: "TOKC", decimals: 18 },
    amount: "123456789000000000000000", amountFormatted: "123456.789", amountUsd: "61.250000" } } } }] };
const relayWithOut = currency => {
  const r = structuredClone(relaySample);
  r.requests[0].data.metadata.currencyOut.currency = { ...r.requests[0].data.metadata.currencyOut.currency, ...currency };
  return r;
};

const SUNSET = Date.parse("2026-11-24T00:00:00Z"), PRE = SUNSET - 3600e3, POST = SUNSET + 1;
const cur = (chainId, address, symbol, amountFormatted, amountUsd) => ({ currency: { chainId, address, symbol, decimals: 6 }, amount: "1", amountFormatted, amountUsd });
const EVM_TOKEN = "0xd0d0d0d0d0d0d0d0d0d0d0d0d0d0d0d0d0d0d0d0";
const v3Route = (dstOut = cur(56, EVM_TOKEN, "TOKD", "333333.5", "1111.11")) => ({
  origin: { inputCurrency: cur(792703809, USDC, "USDC", "1200.4", "1200.32"), outputCurrency: cur(792703809, USDC, "USDC", "1200.4", "1200.32") },
  destination: { inputCurrency: cur(56, "0x0000000000000000000000000000000000000000", "BNB", "3.8", "1190.5"), outputCurrency: dstOut } });
const v3Body = ({ actual = v3Route(), quoted = v3Route(cur(56, EVM_TOKEN, "TOKD", "222222", "999")) } = {}) =>
  ({ requests: [{ id: "0x51", status: "success", data: { inTxs: [], outTxs: [], route: { ...(actual ? { actual } : {}), quoted } } }] });
const KEY = "fake-relay-api-key";

const pumpBuy = () => tx({ source: "PUMP_FUN", feePayer: BRAVO,
  acct: [{ account: BRAVO, nativeBalanceChange: -1_500_000_000, tokenBalanceChanges: [] },
         { account: "ataA", nativeBalanceChange: 0, tokenBalanceChanges: [tbc(BRAVO, "ataA", MINT_A, 1_000_000_000_000, 6)] }],
  transfers: [{ fromUserAccount: POOL, toUserAccount: BRAVO, fromTokenAccount: "poolA", toTokenAccount: "ataA", tokenAmount: 1_000_000, mint: MINT_A }] });

{
  const { n, row } = run(pumpBuy());
  assert.equal(skipReason(n, S), null, "pump.fun buy passes skipReason");
  assert.deepEqual([row.side, row.quote, row.quote_amount, row.token_mint, row.token_amount, row.trader, row.route, row.relay],
    ["BUY", "SOL", 1.5, MINT_A, 1_000_000, "bravo", "PUMP_FUN", 0], "pump.fun SOL buy -> BUY SOL");
  assert.equal(row.usd_est, PUMP_USD);
}
{
  const t = tx({ source: "JUPITER", feePayer: ALPHA,
    acct: [{ account: "ataB", nativeBalanceChange: 0, tokenBalanceChanges: [tbc(ALPHA, "ataB", MINT_B, -500_000_000, 6)] },
           { account: ALPHA_ATA, nativeBalanceChange: 0, tokenBalanceChanges: [tbc(ALPHA, ALPHA_ATA, USDC, 1_805_120_000, 6)] }] });
  const { n, row } = run(t);
  assert.equal(skipReason(n, S), null);
  assert.deepEqual([row.side, row.quote, row.quote_amount, row.token_mint, row.token_amount, row.trader, row.usd_est],
    ["SELL", "USDC", 1805.12, MINT_B, 500, "alpha", 1805.12], "Jupiter USDC sell -> SELL USDC");
}
{
  const t = tx({ type: "TRANSFER", feePayer: ALPHA,
    acct: [{ account: ALPHA_ATA, nativeBalanceChange: 0, tokenBalanceChanges: [tbc(ALPHA, ALPHA_ATA, USDC, -1_000_000_000, 6)] },
           { account: "vaultAta", nativeBalanceChange: 0, tokenBalanceChanges: [tbc(OTHER, "vaultAta", USDC, 1_000_000_000, 6)] }] });
  assert.equal(run(t).row, null, "USDC vault transfer -> null");
}
{
  const t = tx({ type: "TRANSFER", feePayer: OTHER,
    acct: [{ account: "ataA", nativeBalanceChange: 0, tokenBalanceChanges: [tbc(BRAVO, "ataA", MINT_A, 5_000_000, 6)] }] });
  assert.equal(run(t).row, null, "airdrop with no payment -> null");
}
{
  const t = tx({ type: "TRANSFER", feePayer: BRAVO,
    acct: [{ account: BRAVO, nativeBalanceChange: -5000, tokenBalanceChanges: [] },
           { account: "ataA", nativeBalanceChange: 0, tokenBalanceChanges: [tbc(BRAVO, "ataA", MINT_A, -5_000_000, 6)] }] });
  assert.equal(run(t).row, null, "token transfer out with nothing back -> null");
}
{
  const t = tx({ source: "JUPITER", feePayer: OTHER,
    acct: [{ account: BRAVO, nativeBalanceChange: -2_000_000_000, tokenBalanceChanges: [] },
           { account: "otherAta", nativeBalanceChange: 0, tokenBalanceChanges: [tbc(OTHER, "otherAta", MINT_A, 9_000_000, 6)] }],
    transfers: [{ fromUserAccount: POOL, toUserAccount: OTHER, tokenAmount: 9, mint: MINT_A }] });
  assert.equal(run(t).row, null, "swap where the watched wallet is not the token owner -> null");
}

const relayBuy = () => tx({ type: "UNKNOWN", feePayer: BRAVO, programs: [RELAY],
  acct: [{ account: BRAVO_ATA, nativeBalanceChange: 0, tokenBalanceChanges: [tbc(BRAVO, BRAVO_ATA, USDC, -64_000_000, 6)] }] });
{
  const t = relayBuy(); const n = normalize(t, S, Date.now());
  assert.equal(n.kind, "buy_via_relay");
  const io = mockIO((url, i) => url.includes("relay.link") ? res(i === 1 ? { requests: [] } : relaySample) : res(dexBody("0xCECECECECECECECECECECECECECECECECECECECE")));
  io.now = () => PRE;
  const row = await shadowRow(t, n, S, Date.now(), io);
  assert.deepEqual([row.side, row.relay, row.relay_chain, row.token_mint, row.symbol, row.quote, row.quote_amount, row.route],
    ["BUY", 1, "4663", "0xcececececececececececececececececececece", "TOKC", "USDC", 64, "relay"], "relay buy -> BUY relay=1 with chain");
  assert.equal(row.token_amount, 123456.789);
  assert.equal(row.usd_est, 61.25, "relay amountUsd preferred over dexscreener");
  assert.equal(row.liquidity_usd, 60000, "EVM mint matched case-insensitively, highest liquidity pair");
  assert.equal(row.impact_300_pct, 1);
  assert.equal(row.note, "relay=v2;v3=nokey;usd=relay;liq=dex");
  assert.equal(io.calls.filter(u => u.includes("relay.link")).length, 2, "not found once -> exactly one retry");
}
{
  const t = relayBuy(); const n = normalize(t, S, Date.now());
  const io = mockIO(() => res(relayWithOut({ symbol: "USDC", address: "0xba5eba5eba5eba5eba5eba5eba5eba5eba5eba5e", chainId: 8453 })));
  io.now = () => PRE;
  assert.equal(await shadowRow(t, n, S, Date.now(), io), null, "relay USDC->USDC bridge -> null");
}
{
  const t = relayBuy(); const n = normalize(t, S, Date.now());
  const io = mockIO(() => { throw new Error("network down"); });
  io.now = () => PRE;
  const e = console.error; console.error = () => {};
  const row = await shadowRow(t, n, S, Date.now(), io);
  assert.deepEqual([row.side, row.relay, row.token_mint, row.note], ["BUY", 1, null, "relay_lookup_failed:v3_nokey;v2_miss;evm_nowallet;v3=nokey;usd=quote"], "relay lookup failure still writes a row");
  console.error = e;
  assert.equal(io.calls.length, 2, "never more than two relay attempts");
}
{
  const V3 = "relay.link/requests/v3", V2 = "relay.link/requests/v2", ANY_DEX = "api.dexscreener.com";
  const logged = [], saved = ["log", "warn", "error"].map(k => [k, console[k]]);
  for (const [k] of saved) console[k] = (...a) => logged.push(a.map(String).join(" "));
  const relaySell = () => tx({ type: "UNKNOWN", feePayer: BRAVO, programs: [RELAY],
    acct: [{ account: BRAVO_ATA, nativeBalanceChange: 0, tokenBalanceChanges: [tbc(BRAVO, BRAVO_ATA, USDC, 2_500_000_000, 6)] }] });
  const rows = [];
  const go = async (t, map, now, env = { RELAY_API_KEY: KEY }) => {
    const io = routeIO({ [ANY_DEX]: res(dexBody(EVM_TOKEN)), [GT]: res({ data: [] }), ...map }, () => now);
    const row = await shadowRow(t, normalize(t, S, Date.now()), S, Date.now(), io, env);
    io.calls.forEach((u, i) => {
      assert.ok(!u.includes(KEY), "key never in a URL");
      if (u.includes(V3)) assert.equal(io.headers[i]["x-api-key"], KEY, "v3 gets the x-api-key header");
      else assert.ok(!JSON.stringify(io.headers[i]).includes(KEY), "key sent only to v3: " + u);
    });
    if (row) rows.push(row);
    return { row, io };
  };
  const v3Hits = io => io.calls.filter(u => u.includes(V3)).length, v2Hits = io => io.calls.filter(u => u.includes(V2)).length;
  const notOwned = res({ errorCode: "REQUEST_NOT_OWNED" }, false, 403);

  let { row, io } = await go(relayBuy(), { [V3]: res(v3Body()) }, PRE);
  assert.deepEqual([row.side, row.token_mint, row.symbol, row.token_amount, row.relay_chain, row.usd_est, row.note],
    ["BUY", EVM_TOKEN, "TOKD", 333333.5, "56", 1111.11, "relay=v3;v3=ok;usd=relay;liq=dex"], "v3 BUY -> route.actual.destination.outputCurrency");
  assert.deepEqual([v3Hits(io), v2Hits(io)], [1, 0], "v3 hit -> v2 never called");

  const sellRoute = { origin: { inputCurrency: cur(56, EVM_TOKEN, "TOKD", "444.5", "1210.1"), outputCurrency: cur(56, "0x0000000000000000000000000000000000000000", "BNB", "3.8", "2500") },
    destination: { inputCurrency: cur(792703809, USDC, "USDC", "2500", "2500"), outputCurrency: cur(792703809, USDC, "USDC", "2500", "2500") } };
  ({ row } = await go(relaySell(), { [V3]: res(v3Body({ actual: sellRoute, quoted: sellRoute })) }, PRE));
  assert.deepEqual([row.side, row.token_mint, row.symbol, row.token_amount, row.usd_est, row.note],
    ["SELL", EVM_TOKEN, "TOKD", 444.5, 1210.1, "relay=v3;v3=ok;usd=relay;liq=dex"], "v3 SELL -> route.actual.origin.inputCurrency");

  ({ row } = await go(relayBuy(), { [V3]: res(v3Body({ actual: null })) }, PRE));
  assert.deepEqual([row.token_amount, row.usd_est, row.note], [222222, 999, "relay=v3;v3=ok;usd=relay;liq=dex"], "no route.actual -> route.quoted");

  ({ row, io } = await go(relayBuy(), { [V3]: notOwned, [V2]: res(relaySample) }, PRE));
  assert.deepEqual([row.token_mint, row.symbol, row.note], ["0xcececececececececececececececececececece", "TOKC", "relay=v2;v3=403;usd=relay;liq=none"], "v3 403 before sunset -> v2");
  assert.deepEqual([v3Hits(io), v2Hits(io)], [1, 1]);

  ({ row, io } = await go(relayBuy(), { [V3]: notOwned }, POST));
  assert.deepEqual([row.token_mint, row.symbol, row.note], [null, null, "relay_lookup_failed:v3_403;v2_sunset;evm_nowallet;v3=403;usd=quote"], "v3 403 after sunset, no wallet map -> soft failure, no v2");
  assert.deepEqual([v3Hits(io), v2Hits(io)], [1, 0]);

  ({ row, io } = await go(relayBuy(), { [V2]: res(relaySample) }, PRE, {}));
  assert.deepEqual([row.note, v3Hits(io), v2Hits(io)], ["relay=v2;v3=nokey;usd=relay;liq=none", 0, 1], "no key -> v2 only, before sunset");
  ({ row, io } = await go(relayBuy(), {}, POST, {}));
  assert.deepEqual([row.token_mint, row.note, io.calls.length], [null, "relay_lookup_failed:v3_nokey;v2_sunset;evm_nowallet;v3=nokey;usd=quote", 0], "no key after sunset -> no calls");

  ({ row } = await go(relayBuy(), { [V3]: res({ requests: [] }), [V2]: res({ requests: [] }) }, PRE));
  assert.equal(row.note, "relay_lookup_failed:v3_empty;v2_miss;evm_nowallet;v3=empty;usd=quote", "v3 empty + v2 miss");
  ({ row } = await go(relayBuy(), { [V3]: down, [V2]: down }, PRE));
  assert.equal(row.note, "relay_lookup_failed:v3_error;v2_miss;evm_nowallet;v3=error;usd=quote", "v3 throw + v2 throw");

  const usdcDst = cur(8453, "0xba5eba5eba5eba5eba5eba5eba5eba5eba5eba5e", "USDC", "2500", "2500");
  ({ row } = await go(relayBuy(), { [V3]: res(v3Body({ actual: v3Route(usdcDst), quoted: v3Route(usdcDst) })) }, PRE));
  assert.equal(row, null, "v3 USDC->USDC bridge -> row skipped");

  for (const [k, f] of saved) console[k] = f;
  assert.ok(logged.some(l => l.includes("lookup http 403 api.relay.link/requests/v3")), "403 warn logged compactly");
  assert.ok(logged.every(l => !l.includes(KEY)), "key never logged");
  assert.ok(rows.every(r => !JSON.stringify(r).includes(KEY)), "key never in a row");
}
{
  const t = relayBuy(); const n = normalize(t, S, Date.now());
  const io = { now: () => POST, sleep: async () => {},
    fetch: (u, o) => new Promise((_, rej) => o.signal.addEventListener("abort", () => rej(new Error("aborted")))) };
  const e = console.error; console.error = () => {};
  const row = await shadowRow(t, n, S, Date.now(), io, { RELAY_API_KEY: KEY });
  console.error = e;
  assert.equal(row.note, "relay_lookup_failed:v3_timeout;v2_sunset;evm_nowallet;v3=timeout;usd=quote", "v3 hangs past 3 s -> v3_timeout");
}
{
  const t = pumpBuy(); const n = normalize(t, S, Date.now());
  const io = routeIO({ [DEX]: res([pair(MINT_A, WSOL, 20000), pair(MINT_A, WSOL, 60000), pair("someoneElse", WSOL, 9e9)]), [GT]: res({ data: [gtPool(MINT_A, 9674)] }) });
  const row = await shadowRow(t, n, S, Date.now(), io);
  assert.deepEqual([row.liquidity_usd, row.impact_300_pct, row.symbol, row.usd_est, row.note], [60000, 1, "AAA", PUMP_USD, `usd=quote;${SOL_NOTE};liq=dex`],
    "DexScreener pool bigger than GeckoTerminal -> liq=dex, usd_est stays quote x SOL");
  assert.equal(io.calls.length, 2, "one DexScreener + one GeckoTerminal call, no retries");
  const failed = await shadowRow(t, n, S, Date.now(), mockIO(down));
  assert.deepEqual([failed.liquidity_usd, failed.impact_300_pct, failed.usd_est, failed.note], [null, null, PUMP_USD, `usd=quote;${SOL_NOTE};liq=fail`], "both lookups fail -> null, liq=fail");
}
{
  const t = pumpBuy(); const n = normalize(t, S, Date.now());
  const row = await shadowRow(t, n, S, Date.now(), routeIO({ [DEX]: res([pair(MINT_A, WSOL, null), pair(MINT_A, WSOL, null)]), [GT]: res({ data: [gtPool(MINT_A, 9674)] }) }));
  assert.deepEqual([row.liquidity_usd, row.symbol, row.note], [9674, "PUMPY", `usd=quote;${SOL_NOTE};liq=gt`], "pump.fun curve: DexScreener null liquidity, GeckoTerminal fills it");
  assert.equal(row.impact_300_pct, Math.round(300 / (9674 / 2) * 100 * 1000) / 1000);
}
{
  const t = pumpBuy(); const n = normalize(t, S, Date.now());
  const warns = []; const w = console.warn; console.warn = m => warns.push(m);
  const row = await shadowRow(t, n, S, Date.now(), routeIO({ [DEX]: res({}, false, 429), [GT]: res({ data: [gtPool(MINT_A, 9674)] }) }));
  console.warn = w;
  assert.deepEqual([row.liquidity_usd, row.note], [9674, `usd=quote;${SOL_NOTE};liq=gt`], "DexScreener 429 + GeckoTerminal ok -> filled");
  assert.deepEqual(warns, [`lookup http 429 api.dexscreener.com/token-pairs/v1/solana/${MINT_A}`], "non-OK status is logged compactly");
  const young = [{ ...pair(MINT_A, WSOL, 3.4), dexId: "meteora" }, { ...pair(MINT_A, WSOL, null), dexId: "pumpswap" }];
  console.warn = () => {};
  const partial = await shadowRow(t, n, S, Date.now(), routeIO({ [DEX]: res(young), [GT]: res({}, false, 429) }));
  console.warn = w;
  assert.deepEqual([partial.liquidity_usd, partial.impact_300_pct, partial.note], [null, null, `usd=quote;${SOL_NOTE};liq=partial`],
    "GT 429 + DexScreener pump pool unpriced -> do not store the side pool");
  const gtUp = await shadowRow(t, n, S, Date.now(), routeIO({ [DEX]: res(young), [GT]: res({ data: [gtPool(MINT_A, 9674)] }) }));
  assert.deepEqual([gtUp.liquidity_usd, gtUp.note], [9674, `usd=quote;${SOL_NOTE};liq=gt`], "GT up -> max across sources still applies");
  const none = await shadowRow(t, n, S, Date.now(), routeIO({ [DEX]: res([]), [GT]: res({ data: [] }) }));
  assert.deepEqual([none.liquidity_usd, none.note], [null, `usd=quote;${SOL_NOTE};liq=none`], "both answer with no pool -> liq=none");
}
{
  const t = pumpBuy(); const n = normalize(t, S, Date.now());
  const JUPS = "lite-api.jup.ag/tokens/v2/search";
  const jupOk = res([{ id: "someOtherMint", liquidity: 9e9, symbol: "NOPE" }, { id: MINT_A, liquidity: 12000, usdPrice: 0.0001, symbol: "PUMPJ" }]);
  const quiet = async f => { const w = console.warn, e = console.error; console.warn = console.error = () => {}; try { return await f(); } finally { console.warn = w; console.error = e; } };
  const lim = res({}, false, 429), jupHits = io => io.calls.filter(u => u.includes(JUPS)).length;

  let io = routeIO({ [DEX]: lim, [GT]: lim, [JUPS]: jupOk });
  let row = await quiet(() => shadowRow(t, n, S, Date.now(), io));
  assert.deepEqual([row.liquidity_usd, row.impact_300_pct, row.symbol, row.note], [12000, 5, "PUMPJ", `usd=quote;${SOL_NOTE};liq=jup(dex_gt=fail)`],
    "dex 429 + gt 429 + jup ok -> filled from the matching Jupiter token");
  assert.equal(io.calls.findIndex(u => u.includes(JUPS)), 2, "Jupiter called after both, once");
  assert.equal(jupHits(io), 1);

  const young = [{ ...pair(MINT_A, WSOL, 3.4), dexId: "meteora" }, { ...pair(MINT_A, WSOL, null), dexId: "pumpswap" }];
  row = await quiet(() => shadowRow(t, n, S, Date.now(), routeIO({ [DEX]: res(young), [GT]: lim, [JUPS]: jupOk })));
  assert.deepEqual([row.liquidity_usd, row.symbol, row.note], [12000, "PUMPJ", `usd=quote;${SOL_NOTE};liq=jup(dex_gt=partial)`],
    "partial + jup ok -> filled, symbol from Jupiter");

  row = await shadowRow(t, n, S, Date.now(), routeIO({ [DEX]: res([]), [GT]: res({ data: [] }), [JUPS]: jupOk }));
  assert.equal(row.note, `usd=quote;${SOL_NOTE};liq=jup(dex_gt=none)`, "none + jup ok -> filled");

  io = routeIO({ [DEX]: res([pair(MINT_A, WSOL, 60000)]), [GT]: lim, [JUPS]: jupOk });
  row = await quiet(() => shadowRow(t, n, S, Date.now(), io));
  assert.deepEqual([row.liquidity_usd, row.note, jupHits(io)], [60000, `usd=quote;${SOL_NOTE};liq=dex`, 0], "dex ok -> Jupiter never called");

  io = routeIO({ [DEX]: lim, [GT]: lim, [JUPS]: lim });
  row = await quiet(() => shadowRow(t, n, S, Date.now(), io));
  assert.deepEqual([row.liquidity_usd, row.impact_300_pct, row.note, jupHits(io)], [null, null, `usd=quote;${SOL_NOTE};liq=fail`, 1], "all three fail -> liq=fail");

  row = await quiet(() => shadowRow(t, n, S, Date.now(), routeIO({ [DEX]: lim, [GT]: lim, [JUPS]: res([{ id: MINT_A, liquidity: 0 }, { id: "x", liquidity: 5 }]) })));
  assert.deepEqual([row.liquidity_usd, row.note], [null, `usd=quote;${SOL_NOTE};liq=fail`], "Jupiter zero liquidity or wrong id -> original tag");
}
{
  const S2 = { ...S, solUsd: 74.3, solSrc: "jup" };
  const t = pumpBuy(); const n = normalize(t, S2, Date.now());
  const row = await shadowRow(t, n, S2, Date.now(), routeIO({ [DEX]: res([]), [GT]: res({ data: [] }) }));
  assert.equal(row.usd_est, Math.round(1.5 * 74.3 * 100) / 100, "SOL row usd_est = SOL leg x live price");
  assert.match(row.note, /(^|;)sol=74\.3\/jup(;|$)/);
}
{
  const t = tx({ source: "JUPITER", feePayer: ALPHA,
    acct: [{ account: "ataB", nativeBalanceChange: 0, tokenBalanceChanges: [tbc(ALPHA, "ataB", MINT_B, -500_000_000, 6)] },
           { account: ALPHA_ATA, nativeBalanceChange: 0, tokenBalanceChanges: [tbc(ALPHA, ALPHA_ATA, USDC, 1_805_120_000, 6)] }] });
  const io = mockIO(down);
  const row = await shadowRow(t, normalize(t, S, Date.now()), S, Date.now(), io);
  assert.deepEqual([row.mode, row.liquidity_usd, row.note, io.calls.length], ["alerts", null, "usd=quote;liq=skip_alerts", 0], "alerts-mode row: no lookup, self-explaining null");
}
{
  const t = tx({ source: "PUMP_FUN", feePayer: addrOf("delta_wallet"),
    acct: [{ account: addrOf("delta_wallet"), nativeBalanceChange: -1_000_000_000, tokenBalanceChanges: [] },
           { account: "ataR", nativeBalanceChange: 0, tokenBalanceChanges: [tbc(addrOf("delta_wallet"), "ataR", MINT_A, 1_000_000, 6)] }] });
  const io = mockIO(down);
  const row = await shadowRow(t, normalize(t, S, Date.now()), S, Date.now(), io);
  assert.deepEqual([row.trader, row.note, io.calls.length], ["delta", `usd=quote;${SOL_NOTE};liq=skip_min`, 0], "below-minimum shadow row: no lookup, liq=skip_min");
}
{
  const fiveSol = { test: false, signature: "s", tx_error: null, fee_payer: "x", signers: [], usdc: { net: 0 }, other_tokens_out: 0, sol_change: -5, traders: ["delta"] };
  assert.equal(S.minTrade.delta, 123);
  assert.equal(skipReason(fiveSol, { ...S, solUsd: 20 }), "skip_small_trade", "5 SOL at $20 < $123 min");
  assert.equal(skipReason(fiveSol, { ...S, solUsd: 25 }), null, "5 SOL at $25 >= $123 min");
  assert.equal(skipReason(fiveSol, { ...S, solUsd: null }), null, "unknown SOL price -> min filter stays off");
}

const fakeDB = () => {
  const sql = [];
  const stmt = s => ({ bind: () => stmt(s), run: async () => ({ meta: { changes: 1 } }), all: async () => ({ results: [] }), first: async () => null });
  return { sql, prepare: s => { sql.push(s); return stmt(s); }, batch: async arr => { sql.push(`batch(${arr.length})`); return []; } };
};
{
  const env = { ...baseEnv(), DB: fakeDB() };
  const io = routeIO({ [JUP]: res({ [WSOL]: { usdPrice: 74.31 } }), [DEX]: res([pair(MINT_A, WSOL, 60000)]), [GT]: res({ data: [] }) }, () => Date.now() + 10 * SOL_CACHE_MS);
  await processBatch(env, JSON.stringify([pumpBuy()]), Date.now(), io);
  assert.equal(io.calls.filter(u => u.includes(JUP)).length, 1, "batch fetched the live SOL price once");
  assert.equal(env.DB.sql.length, 1, `FORWARD_ENABLED unset: exactly one statement, got ${JSON.stringify(env.DB.sql)}`);
  assert.match(env.DB.sql[0], /^INSERT INTO shadow_trades \(.*\) VALUES \(.*\) ON CONFLICT\(sig\) DO NOTHING$/);
  assert.equal(env.DB.sql.filter(s => /SELECT/i.test(s)).length, 0, "zero SELECTs on the write path");
  assert.ok(SHADOW_DDL.includes("sig TEXT NOT NULL UNIQUE"));
}
{
  const env = { ...baseEnv(), DB: fakeDB() };
  await processBatch(env, JSON.stringify([{ ...pumpBuy(), test: true }]), Date.now(), mockIO(() => res({})));
  assert.equal(env.DB.sql.length, 0, "test tx gets no shadow row and no forward while disabled");
}
{
  const env = { ...baseEnv(), DB: fakeDB() };
  await retryPending(env);
  assert.equal(env.DB.sql.length, 0, "retryPending issues zero statements while forwarding is off");
}
{
  const env = { ...baseEnv(), FORWARD_ENABLED: "TRUE", DB: fakeDB() };
  await processBatch(env, JSON.stringify([pumpBuy()]), Date.now(), mockIO(() => res({})));
  const kinds = env.DB.sql.map(s => s.split(" ").slice(0, 3).join(" "));
  assert.deepEqual(kinds, ["SELECT k, iv,", "INSERT INTO shadow_trades", "INSERT INTO events", "INSERT INTO events"],
    "FORWARD_ENABLED=true: getCfg, shadow row, then v9e received + config_missing");
}
{
  const r = await worker.fetch(new Request("https://x/health"), { ...baseEnv(), WORKER_VERSION: "v10s" }, { waitUntil() {} });
  const h = await r.json();
  assert.deepEqual([h.version, h.forward_enabled, h.sol_usd, h.sol_src], ["v10s", false, 74.31, "jup"], "/health reports the cached SOL price");
}

let T = Date.now() + 1000 * SOL_CACHE_MS;
const clock = () => T;
const env = { SOL_USD: "61.5", DB: fakeDB() };
const jupOk = res({ [WSOL]: { usdPrice: 74.31 } }), cgOk = res({ solana: { usd: 73.9 } });
{
  T += 1e9;
  const io = routeIO({ [JUP]: jupOk, [CG]: cgOk }, clock);
  assert.deepEqual([(await solPrice(env, io)).usd, (await solPrice(env, io)).src], [74.31, "jup"]);
  assert.equal(io.calls.length, 1, "two calls within 5 min -> one fetch");
  T += SOL_CACHE_MS - 1; await solPrice(env, io);
  assert.equal(io.calls.length, 1, "still cached just before 5 min");
  T += 2; await solPrice(env, io);
  assert.equal(io.calls.length, 2, "refetch after 5 min");
}
{
  T += 1e9;
  const io = routeIO({ [JUP]: res({}, false, 503), [CG]: cgOk }, clock);
  const w = console.warn; console.warn = () => {};
  const sp = await solPrice(env, io); console.warn = w;
  assert.deepEqual([sp.usd, sp.src], [73.9, "cg"], "jup fails -> coingecko");
}
{
  T += 1e9;
  const io = routeIO({ [JUP]: res({ [WSOL]: { usdPrice: 0.5 } }), [CG]: down }, clock);
  const e = console.error; console.error = () => {};
  const sp = await solPrice(env, io);
  assert.deepEqual([sp.usd, sp.src, io.calls.length], [61.5, "env", 2], "out-of-range jup + cg down -> env fallback");
  T += 59_000; await solPrice(env, io);
  assert.equal(io.calls.length, 2, "env fallback cached for 60 s");
  T += 2000; await solPrice(env, io); console.error = e;
  assert.equal(io.calls.length, 4, "retries both sources after 60 s");
}
{
  T += 1e9;
  let release; const gate = new Promise(r => { release = r; });
  const io = routeIO({ [JUP]: () => gate.then(() => jupOk) }, clock);
  const both = Promise.all([solPrice(env, io), solPrice(env, io)]);
  release();
  const [a, b] = await both;
  assert.deepEqual([a.src, b.src, io.calls.length], ["jup", "jup", 1], "concurrent callers share one in-flight fetch");
  assert.equal(env.DB.sql.length, 0, "price code never touches D1");
}
const TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef";
const WALLETS = {
  alpha: { evm: "0x" + "a1".repeat(20), chains: [8453, 4663, 56, 143, 99901] },
  bravo: { evm: "0x" + "b2".repeat(20), chains: [4663, 56, 8453] },
  charlie: { evm: "0x" + "c3".repeat(20), chains: [4663, 8453] },
  delta: { evm: "0x" + "d4".repeat(20), chains: [8453] },
  echo: { evm: "0x" + "e5".repeat(20), chains: [8453, 4663, 56, 99901, 1] },
};
const pad = a => "0x" + a.slice(2).toLowerCase().padStart(64, "0");
const u256 = v => "0x" + BigInt(v).toString(16).padStart(64, "0");
const hx = n => "0x" + n.toString(16);
const abiStr = s => { const h = Buffer.from(s).toString("hex"); return "0x" + u256(32).slice(2) + u256(s.length).slice(2) + h.padEnd(64 * Math.ceil(h.length / 64), "0"); };
const b32 = s => "0x" + Buffer.from(s).toString("hex").padEnd(64, "0");
const linear = (anchorN, anchorT, spb) => ({ time: n => anchorT + (n - anchorN) * spb, blockOf: ts => anchorN + Math.ceil((ts - anchorT) / spb),
  headAt: ts => anchorN + Math.floor((ts - anchorT) / spb) });
const fakeChain = (id, { time, blockOf, headAt } = linear(50_000_000, 1_700_000_000, EVM_CHAINS[id].bt), head = null) => ({ id, time, blockOf, headAt, head, logs: [], tokens: {} });
const evmIO = ({ chains = [], now, routes = {}, rpcDown = false }) => {
  const byId = Object.fromEntries(chains.map(c => [c.id, c]));
  const io = { rpc: [], sleeps: [], clock: now, now: () => io.clock, sleep: async ms => { io.sleeps.push(ms); io.clock += ms; }, calls: [] };
  const reply = result => ({ ok: true, status: 200, json: async () => ({ jsonrpc: "2.0", id: 1, ...result }) });
  io.fetch = async (url, o = {}) => {
    io.calls.push(url);
    const id = Object.keys(EVM_CHAINS).find(c => EVM_CHAINS[c].rpcs.includes(url));
    if (!id) { const k = Object.keys(routes).find(k => url.includes(k)); if (!k) throw new Error("unexpected " + url); return routes[k]; }
    const { method, params } = JSON.parse(o.body);
    io.rpc.push({ chain: id, method });
    if (rpcDown) throw new Error("connect refused");
    const c = byId[id] || (byId[id] = fakeChain(id));
    const head = c.head ?? c.headAt(io.clock / 1000);
    const blk = tag => (tag === "latest" ? head : parseInt(tag, 16));
    if (method === "eth_getBlockByNumber") {
      const n = blk(params[0]);
      return reply({ result: n > head ? null : { number: hx(n), timestamp: hx(Math.floor(c.time(n))) } });
    }
    if (method === "eth_getLogs") {
      const { fromBlock, toBlock, topics } = params[0], from = blk(fromBlock), to = Math.min(blk(toBlock), head);
      if (to - from + 1 > EVM_CHAINS[id].maxRange) return reply({ error: { code: -32005, message: "range too large" } });
      return reply({ result: c.logs.filter(l => l.block >= from && l.block <= to && topics.every((t, i) => t == null || l.topics[i] === t))
        .map(l => ({ address: l.address, topics: l.topics, data: l.data, blockNumber: hx(l.block) })) });
    }
    if (method === "eth_call") {
      const t = c.tokens[params[0].to];
      return reply(t ? { result: params[0].data === "0x95d89b41" ? t.symbol : u256(t.decimals) } : { result: "0x" });
    }
    return reply({ error: { code: -32601 } });
  };
  return io;
};
const addLog = (c, { ts, token, from = "0x" + "11".repeat(20), to = "0x" + "22".repeat(20), raw, symbol, decimals = 18 }) => {
  c.logs.push({ block: c.blockOf(ts), address: token, topics: [TRANSFER, pad(from), pad(to)], data: u256(raw) });
  if (symbol) c.tokens[token] = { symbol: symbol.startsWith("0x") ? symbol : abiStr(symbol), decimals };
};
const quiet = async f => { const s = ["warn", "error"].map(k => [k, console[k]]); console.warn = console.error = () => {}; try { return await f(); } finally { for (const [k, v] of s) console[k] = v; } };
const walletEnv = (extra = {}) => ({ RELAY_EVM_WALLETS: JSON.stringify(WALLETS), ...extra });
const ethCalls = io => io.rpc.filter(r => r.method === "eth_call").length;
const AETHER = "0xaeaeaeaeaeaeaeaeaeaeaeaeaeaeaeaeaeaeaeae", JUGG = "0xabababababababababababababababababababab", BSC7 = "0x7e7e7e7e7e7e7e7e7e7e7e7e7e7e7e7e7e7e7e7e";
{
  const sol = 1791000001, e = fakeChain("99901");
  addLog(e, { ts: 1791000002, token: AETHER, to: WALLETS.alpha.evm, raw: "2000000000000000000000000", symbol: "TOKAE" });
  const io = evmIO({ chains: [e], now: sol * 1000 + 3000 });
  const r = await evmLookup("sigA", "BUY", "alpha", sol, walletEnv(), io);
  assert.deepEqual(r, { api: "evm", leg: { token: { address: AETHER, symbol: "TOKAE", chainId: 99901 }, amountFormatted: "2000000", amountUsd: null } },
    "BUY 99901 -> AETHER with symbol/decimals from eth_call");
  assert.deepEqual([...new Set(io.rpc.map(c => c.chain))].sort(), ["143", "4663", "56", "8453", "99901"], "every chain of the trader probed");
  assert.ok(io.rpc.length <= 24, `call budget: ${io.rpc.length}`);
  assert.deepEqual(io.sleeps, [], "found on the first pass -> no sleep");
}
{
  const sol = 1791100040, rh = fakeChain("4663");
  addLog(rh, { ts: 1791100039, token: JUGG, from: WALLETS.bravo.evm, raw: "5555555500000000000000000", symbol: "TOKJ" });
  addLog(rh, { ts: 1791100039, token: "0x" + "33".repeat(20), to: WALLETS.bravo.evm, raw: "5", symbol: "INBOUND" });
  const r = await evmLookup("sigS", "SELL", "bravo", sol, walletEnv(), evmIO({ chains: [rh], now: sol * 1000 + 2000 }));
  assert.deepEqual([r.api, r.leg.token, r.leg.amountFormatted], ["evm", { address: JUGG, symbol: "TOKJ", chainId: 4663 }, "5555555.5"],
    "SELL 4663 -> JUGGERNAUT, inbound transfers ignored");
}
{
  const sol = 1791200001, bsc = fakeChain("56", linear(100000000, 1791200000, 0.75));
  addLog(bsc, { ts: 1791200000, token: BSC7, from: WALLETS.bravo.evm, raw: "7777777700000000000000000", symbol: b32("TOKS") });
  const io = evmIO({ chains: [bsc], now: (sol + 2 * 86400) * 1000 });
  const r = await evmLookup("sigB", "SELL", "bravo", sol, walletEnv(), io);
  assert.deepEqual([r.leg.token, r.leg.amountFormatted], [{ address: BSC7, symbol: "TOKS", chainId: 56 }, "7777777.7"], "SELL 56, bytes32 symbol");
  assert.ok(io.rpc.length <= 24, `historical call budget: ${io.rpc.length}`);
}
const relayTx = (who, raw, ts) => ({ ...tx({ type: "UNKNOWN", feePayer: addrOf(who + "_wallet"), programs: [RELAY],
  acct: [{ account: addrOf(who + "_usdc_ata"), nativeBalanceChange: 0, tokenBalanceChanges: [tbc(addrOf(who + "_wallet"), addrOf(who + "_usdc_ata"), USDC, raw, 6)] }] }), timestamp: ts });
const shadowOf = (t, io, env) => quiet(() => shadowRow(t, normalize(t, S, Date.now()), S, Date.now(), io, env));
const LIVE = Math.floor(POST / 1000) + 600;
{
  const rh = fakeChain("4663");
  addLog(rh, { ts: LIVE - 1, token: JUGG, from: WALLETS.charlie.evm, raw: "5555555500000000000000000", symbol: "TOKJ" });
  const io = evmIO({ chains: [rh], now: LIVE * 1000 + 4000, routes: { "relay.link/requests/v3": res({ errorCode: "REQUEST_NOT_OWNED" }, false, 403), "api.dexscreener.com": res(dexBody(JUGG)) } });
  const row = await shadowOf(relayTx("charlie", 2_500_000_000, LIVE), io, walletEnv({ RELAY_API_KEY: KEY }));
  assert.deepEqual([row.side, row.relay, row.relay_chain, row.token_mint, row.symbol, row.token_amount, row.usd_est, row.note],
    ["SELL", 1, "4663", JUGG, "TOKJ", 5555555.5, 2500, "relay=evm;v3=403;usd=quote;liq=dex"], "v3 403 after sunset -> relay=evm");
  assert.equal(io.calls.filter(u => u.includes("requests/v2")).length, 0, "v2 never called after its sunset");
}
{
  const base = fakeChain("8453");
  addLog(base, { ts: LIVE - 1, token: "0xba5eba5eba5eba5eba5eba5eba5eba5eba5eba5e", from: WALLETS.alpha.evm, raw: "2500000000", symbol: "USDC", decimals: 6 });
  assert.equal(await shadowOf(relayTx("alpha", 2_500_000_000, LIVE), evmIO({ chains: [base], now: LIVE * 1000 + 2000 }), walletEnv()), null, "USDC-only SELL -> skipped");
  const rh = fakeChain("4663");
  addLog(rh, { ts: LIVE + 1, token: "0x" + "44".repeat(20), to: WALLETS.alpha.evm, raw: "7000000000000000000", symbol: "REAL" });
  addLog(base, { ts: LIVE + 1, token: "0xba5eba5eba5eba5eba5eba5eba5eba5eba5eba5e", to: WALLETS.alpha.evm, raw: "1000000", symbol: "USDC", decimals: 6 });
  const row = await shadowOf(relayTx("alpha", -2_500_000_000, LIVE), evmIO({ chains: [base, rh], now: LIVE * 1000 + 3000 }), walletEnv());
  assert.deepEqual([row.side, row.symbol, row.token_amount, row.relay_chain, row.note], ["BUY", "REAL", 7, "4663", "relay=evm;v3=nokey;usd=quote;liq=skip_alerts"], "stablecoin ignored next to a token");
}
{
  const { bravo, ...noBravo } = WALLETS;
  const io = evmIO({ now: LIVE * 1000 });
  const row = await shadowOf(relayTx("bravo", 900_000_000, LIVE), io, { RELAY_EVM_WALLETS: JSON.stringify(noBravo) });
  assert.deepEqual([row.token_mint, row.note, io.calls.length], [null, "relay_lookup_failed:v3_nokey;v2_sunset;evm_nowallet;v3=nokey;usd=quote", 0], "no wallet -> evm_nowallet, no calls");
}
{
  const io = evmIO({ now: LIVE * 1000, rpcDown: true });
  const row = await shadowOf(relayTx("bravo", 900_000_000, LIVE), io, walletEnv());
  assert.deepEqual([row.token_mint, row.symbol, row.token_amount, row.relay_chain, row.usd_est, row.note],
    [null, null, null, null, 900, "relay_lookup_failed:v3_nokey;v2_sunset;evm_rpcfail;v3=nokey;usd=quote"], "all RPCs down -> evm_rpcfail, blank token row");
  assert.equal(io.rpc.length, 3, "one attempt per chain, no retries on a dead RPC");
}
{
  const V3 = "relay.link/requests/v3", env = walletEnv({ RELAY_API_KEY: KEY });
  const logged = [], saved = ["log", "warn", "error"].map(k => [k, console[k]]);
  for (const [k] of saved) console[k] = (...a) => logged.push(a.map(String).join(" "));
  const hang = io => { const f = io.fetch; io.fetch = (u, o) => u.includes(V3) ? new Promise((_, rej) => o.signal.addEventListener("abort", () => rej(new Error("aborted")))) : f(u, o); return io; };
  const evmChain = () => { const rh = fakeChain("4663"); addLog(rh, { ts: LIVE - 1, token: JUGG, from: WALLETS.charlie.evm, raw: "5555555500000000000000000", symbol: "TOKJ" }); return rh; };
  const sell = () => relayTx("charlie", 2_500_000_000, LIVE), buy = () => relayTx("charlie", -2_500_000_000, LIVE);
  const notes = [], rows = [];
  try {
    for (const [io, want, mk] of [
      [evmIO({ now: LIVE * 1000, routes: { [V3]: res(v3Body()), "api.dexscreener.com": res(dexBody(EVM_TOKEN)) } }), "relay=v3;v3=ok;", buy],
      [evmIO({ chains: [evmChain()], now: LIVE * 1000 + 4000, routes: { [V3]: res({ errorCode: "REQUEST_NOT_OWNED" }, false, 403), "api.dexscreener.com": res(dexBody(JUGG)) } }), "relay=evm;v3=403;"],
      [evmIO({ chains: [evmChain()], now: LIVE * 1000 + 4000, routes: { [V3]: { get ok() { throw new Error("boom"); } }, "api.dexscreener.com": res(dexBody(JUGG)) } }), "relay=evm;v3=error;"],
      [hang(evmIO({ chains: [evmChain()], now: LIVE * 1000 + 4000, routes: { "api.dexscreener.com": res(dexBody(JUGG)) } })), "relay=evm;v3=timeout;"],
      [evmIO({ now: LIVE * 1000, rpcDown: true, routes: { [V3]: res({ requests: [] }) } }), "relay_lookup_failed:v3_empty;v2_sunset;evm_rpcfail;v3=empty;"],
    ]) {
      const t = (mk || sell)(), row = await shadowRow(t, normalize(t, S, Date.now()), S, Date.now(), io, env);
      rows.push(row); notes.push(row.note);
      assert.ok(row.note.startsWith(want), `${row.note} starts with ${want}`);
    }
    const t = sell();
    const r = await relayLookup(classifyShadow(t, normalize(t, S, Date.now()), S, Date.now()), env,
      evmIO({ chains: [evmChain()], now: LIVE * 1000 + 4000, routes: { [V3]: res({ errorCode: "REQUEST_NOT_OWNED" }, false, 403) } }));
    assert.deepEqual([r.api, r.v3], ["evm", "403"], "relayLookup returns v3 next to an evm leg");
  } finally { for (const [k, f] of saved) console[k] = f; }
  assert.ok(rows.every(r => !JSON.stringify(r).includes(KEY)), "key never in a row: " + notes.join(" | "));
  assert.ok(logged.length > 0 && logged.every(l => !l.includes(KEY)), "key never in console output");
}
{
  const TOK = "0x" + "55".repeat(20), sol = LIVE + 3600, base = fakeChain("8453");
  addLog(base, { ts: sol - 1, token: TOK, from: WALLETS.delta.evm, raw: "1234500", symbol: "CACHED", decimals: 4 });
  const first = evmIO({ chains: [base], now: sol * 1000 + 2000 }), second = evmIO({ chains: [base], now: sol * 1000 + 2000 });
  const a = await evmLookup("c1", "SELL", "delta", sol, walletEnv(), first), b = await evmLookup("c2", "SELL", "delta", sol, walletEnv(), second);
  assert.deepEqual([a.leg.amountFormatted, b.leg.amountFormatted, b.leg.token.symbol], ["123.45", "123.45", "CACHED"]);
  assert.deepEqual([ethCalls(first), ethCalls(second)], [2, 0], "symbol+decimals fetched once");
}
{
  const TOK = "0x" + "66".repeat(20), sol = LIVE + 7200, e = fakeChain("99901");
  addLog(e, { ts: sol + 2, token: TOK, to: WALLETS.alpha.evm, raw: "3000000000000000000", symbol: "LATE" });
  const io = evmIO({ chains: [e], now: sol * 1000 + 500 });
  const r = await evmLookup("late", "BUY", "alpha", sol, walletEnv(), io);
  assert.deepEqual([r.leg && r.leg.token.symbol, r.leg && r.leg.amountFormatted, io.sleeps], ["LATE", "3", [6000]], "live BUY retry sleeps once then finds the log");
  assert.ok(io.rpc.length <= 24, `retry stays in budget: ${io.rpc.length}`);
  const miss = evmIO({ now: sol * 1000 + 500 });
  assert.deepEqual([await evmLookup("m", "BUY", "alpha", sol, walletEnv(), miss), miss.sleeps],
    [{ leg: null, reason: "evm_nomatch" }, [6000]], "still nothing after the retry -> evm_nomatch");
  const sellMiss = evmIO({ now: sol * 1000 + 500 });
  assert.deepEqual([(await evmLookup("m", "SELL", "alpha", sol, walletEnv(), sellMiss)).reason, sellMiss.sleeps], ["evm_nomatch", []], "SELL never waits");
}
{
  let seed = 7; const rnd = () => (seed = (seed * 1103515245 + 12345) % 2 ** 31) / 2 ** 31;
  const N = 600_000, times = new Float64Array(N); times[0] = 1_790_000_000;
  for (let i = 1; i < N; i++) times[i] = times[i - 1] + (i % 50_000 < 25_000 ? 0.05 + rnd() * 0.3 : 0.3 + rnd() * 0.6);
  const head = N - 1, c = fakeChain("99901", { time: n => times[n] }, head);
  for (const back of [30 * 60, 6 * 3600, 36 * 3600, 60 * 3600]) {
    const ts = Math.floor(times[head]) - back, io = evmIO({ chains: [c], now: times[head] * 1000 + 1000 });
    const r = await blockAt("99901", ts, io);
    const headers = io.rpc.filter(x => x.method === "eth_getBlockByNumber").length;
    assert.ok(headers <= 8, `blockAt ${back}s back used ${headers} calls`);
    assert.ok(Math.abs(Math.floor(times[r.number]) - ts) <= 10, `blockAt ${back}s back landed ${Math.floor(times[r.number]) - ts}s off`);
    assert.ok(r.spb > 0 && r.latest === head);
  }
}
{
  const TOK = "0x" + "77".repeat(20), sol = LIVE + 9000, rh = fakeChain("4663");
  addLog(rh, { ts: sol - 1, token: TOK, from: WALLETS.bravo.evm, raw: "42000000000000000000", symbol: "DBROW" });
  const env = { ...baseEnv(), ...walletEnv(), DB: fakeDB() };
  const io = evmIO({ chains: [rh], now: sol * 1000 + 2000, routes: { [JUP]: res({ [WSOL]: { usdPrice: 74.31 } }), "api.dexscreener.com": res(dexBody(TOK)) } });
  await quiet(() => processBatch(env, JSON.stringify([relayTx("bravo", 1_000_000_000, sol)]), Date.now(), io));
  assert.equal(env.DB.sql.length, 1, `one statement, got ${JSON.stringify(env.DB.sql)}`);
  assert.match(env.DB.sql[0], /^INSERT INTO shadow_trades /);
  assert.equal(env.DB.sql.filter(s => /SELECT/i.test(s)).length, 0, "zero SELECTs");
  await retryPending(env);
  assert.equal(env.DB.sql.length, 1, "retryPending still issues nothing while forwarding is off");
}
const wavy = (k, P = 20000, anchorN = 40_000_000, anchorT = 1_780_000_000) => {
  const time = n => anchorT + (n - anchorN) * k + 0.8 * k * P * Math.sin((n - anchorN) / P);
  const first = ts => { let lo = 0, hi = 2 ** 40; while (lo < hi) { const m = Math.floor((lo + hi) / 2); if (Math.floor(time(m)) < ts) lo = m + 1; else hi = m; } return lo; };
  return { time, blockOf: first, headAt: ts => first(Math.floor(ts) + 1) - 1 };
};
let isolates = 0;
const coldWorker = () => import(`./worker.js?isolate=${++isolates}`);
const ECHO_CHAINS = ["8453", "4663", "56", "99901", "1"];
const echoChains = () => WALLETS.echo.chains.map(String).map(id => fakeChain(id, wavy(EVM_CHAINS[id].bt * 1.37)));
const probedOrder = io => [...new Set(io.rpc.map(r => r.chain))];
const USDC_BASE = "0xba5eba5eba5eba5eba5eba5eba5eba5eba5eba5e";
{
  assert.deepEqual(WALLETS.echo.chains.map(String), ECHO_CHAINS, "fixture: echo has 5 chains in this order");
  const W = await coldWorker(), sol = 1791500000, chains = echoChains(), TOK = "0x" + "88".repeat(20);
  addLog(chains[1], { ts: sol - 1, token: USDC_BASE, from: WALLETS.echo.evm, raw: "2500000000", symbol: "USDC", decimals: 6 });
  addLog(chains[3], { ts: sol - 1, token: TOK, from: WALLETS.echo.evm, raw: "5555555500000000000000000", symbol: "FOURTH" });
  const io = evmIO({ chains, now: (sol + 3 * 86400) * 1000 });
  const r = await quiet(() => W.evmLookup("replay", "SELL", "echo", sol, walletEnv(), io));
  assert.deepEqual([r.leg.token, r.leg.amountFormatted], [{ address: TOK, symbol: "FOURTH", chainId: 99901 }, "5555555.5"],
    "historical 5-chain trader, match on the 4th chain -> symbol + amount");
  assert.ok(io.rpc.length <= 40, `historical cap: ${io.rpc.length} calls`);
  assert.deepEqual(probedOrder(io), ECHO_CHAINS.slice(0, 4), "sequential in configured order, stops at the first non-stable match (USDC on 4663 kept going)");
}
{
  const W = await coldWorker(), sol = 1791500000, chains = echoChains();
  addLog(chains[1], { ts: sol - 1, token: USDC_BASE, from: WALLETS.echo.evm, raw: "2500000000", symbol: "USDC", decimals: 6 });
  const io = evmIO({ chains, now: (sol + 3 * 86400) * 1000 });
  const r = await quiet(() => W.evmLookup("bridge", "SELL", "echo", sol, walletEnv(), io));
  assert.deepEqual([r.leg.token.symbol, probedOrder(io)], ["USDC", ECHO_CHAINS], "stable-only replay -> every chain probed, stable leg returned (bridge rule skips the row)");
  assert.ok(io.rpc.length <= 40, `historical cap: ${io.rpc.length} calls`);
}
{
  const W = await coldWorker(), sol = 1791500000, chains = echoChains(), TOK = "0x" + "99".repeat(20);
  for (const [i, sym] of [[0, "USDC"], [1, "USDC"], [2, "USDT"]])
    addLog(chains[i], { ts: sol - 1, token: "0x" + String(i + 1).repeat(40), from: WALLETS.echo.evm, raw: "2500000000", symbol: sym, decimals: 6 });
  addLog(chains[3], { ts: sol - 1, token: TOK, from: WALLETS.echo.evm, raw: "5000000000000000000", symbol: "RESERVED" });
  const io = evmIO({ chains, now: (sol + 3 * 86400) * 1000 });
  const r = await quiet(() => W.evmLookup("reserve", "SELL", "echo", sol, walletEnv(), io));
  const metaAt = io.rpc.findIndex(x => x.chain === "99901" && x.method === "eth_call");
  assert.ok(metaAt >= 37, `scenario must exhaust the probe allowance first (match meta at call ${metaAt})`);
  assert.deepEqual([r.leg.token.symbol, r.leg.amountFormatted], ["RESERVED", "5"], "meta fetched from the reserve after the probes ran dry");
  assert.ok(io.rpc.length <= 40, `historical cap: ${io.rpc.length} calls`);
}
{
  const W = await coldWorker(), sol = 1791500000, c = fakeChain("99901", wavy(0.28 * 1.37));
  const headers = io => io.rpc.filter(r => r.method === "eth_getBlockByNumber").length;
  const a = evmIO({ chains: [c], now: (sol + 3 * 86400) * 1000 }), b = evmIO({ chains: [c], now: (sol + 3 * 86400) * 1000 });
  await quiet(() => W.blockAt("99901", sol, a));
  const r = await quiet(() => W.blockAt("99901", sol + 600, b));
  assert.ok(Math.abs(Math.floor(c.time(r.number)) - (sol + 600)) <= 10, "seeded search still lands within tolerance");
  assert.ok(headers(b) < headers(a), `seeded search is cheaper: ${headers(a)} -> ${headers(b)}`);
}
{
  const auth = "Bearer fake-hook-auth";
  const hookEnv = extra => ({ ...baseEnv(), HOOK_PATH: "/hook", DB: fakeDB(), FB_ROUTINE_WEBHOOK_URL: "https://example.invalid/hook",
    FB_ROUTINE_WEBHOOK_KEY: "fake-key", FB_HELIUS_AUTH_HEADER: auth, ...extra });
  const post = async env => {
    const pending = [];
    const r = await quiet(() => worker.fetch(new Request("https://x/hook", { method: "POST", headers: { authorization: auth }, body: "[]" }), env, { waitUntil: p => pending.push(p) }));
    await Promise.all(pending);
    return [r.status, (await r.json()).missing, pending.length];
  };
  assert.deepEqual(await post(hookEnv({ DUST_USD: "" })), [503, ["DUST_USD"], 0], "unset dust threshold -> hook refuses, nothing processed");
  const { DUST_USD, DUST_SOL_LAMPORTS, ...noDust } = hookEnv();
  assert.deepEqual(await post(noDust), [503, ["DUST_USD", "DUST_SOL_LAMPORTS"], 0], "no dust settings -> hook refuses");
  assert.deepEqual(await post(hookEnv({ DUST_SOL_LAMPORTS: "lots" })), [503, ["DUST_SOL_LAMPORTS"], 0], "non-numeric threshold counts as unset");
  assert.deepEqual(await post(hookEnv()), [200, undefined, 1], "configured thresholds -> batch accepted");
}
{
  T += 1e9;
  const io = routeIO({ [JUP]: res({}, false, 503), [CG]: down }, clock);
  const sp = await quiet(() => solPrice({}, io));
  assert.deepEqual([sp.usd, sp.src], [null, "env"], "no SOL_USD and no live price -> unknown, no built-in fallback");
}
{
  const S3 = { ...S, solUsd: null, solSrc: "env" };
  const t = pumpBuy(), n = normalize(t, S3, Date.now());
  const row = await quiet(() => shadowRow(t, n, S3, Date.now(), routeIO({ [DEX]: res([]), [GT]: res({ data: [] }) })));
  assert.deepEqual([row.quote, row.usd_est], ["SOL", null], "unknown SOL price -> SOL row has no USD estimate");
  assert.match(row.note, /(^|;)sol=unknown\/env(;|$)/);
  const d = tx({ source: "PUMP_FUN", feePayer: addrOf("delta_wallet"),
    acct: [{ account: addrOf("delta_wallet"), nativeBalanceChange: -1_000_000_000, tokenBalanceChanges: [] },
           { account: "ataR", nativeBalanceChange: 0, tokenBalanceChanges: [tbc(addrOf("delta_wallet"), "ataR", MINT_A, 1_000_000, 6)] }] });
  const dn = normalize(d, S3, Date.now());
  assert.equal(skipReason(dn, S3), null, "unknown SOL price -> per-trader minimum stays off");
  const drow = await quiet(() => shadowRow(d, dn, S3, Date.now(), routeIO({ [DEX]: res([]), [GT]: res({ data: [] }) })));
  assert.match(drow.note, /liq=jup\(dex_gt=none\)|liq=none/, "unknown USD -> no skip_min");
}
{
  const token = "fake-admin-token";
  const sha = (await import("node:crypto")).createHash("sha256").update(token).digest("hex");
  const intake = { last_event_ms: 1000, last_shadow_ms: 3000, last_raw_ms: 2000, pending_forwards: 4 };
  const DB = { prepare: s => ({ bind: () => DB.prepare(s), all: async () => ({ results: [] }), first: async () => (/pending_forwards/.test(s) ? intake : null) }) };
  const r = await worker.fetch(new Request("https://x/log?limit=1", { headers: { authorization: `Bearer ${token}` } }), { ...baseEnv(), ADMIN_TOKEN_SHA256: sha, DB }, { waitUntil() {} });
  assert.deepEqual((await r.json()).intake, intake, "/log reports intake ages and pending forwards");
}
console.log("test_v10s: all passed");
