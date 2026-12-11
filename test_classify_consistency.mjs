import assert from "node:assert/strict";
import { classifyShadow, normalize, settings, skipReason, shadowRow } from "./worker.js";

const fakeSol = tag => (tag + "1".repeat(44)).slice(0, 44);
const TRADERS = ["alpha", "bravo", "delta"];
const LABELS = Object.fromEntries(TRADERS.flatMap(t => [[fakeSol(`Fake${t}Wa`), `${t}_wallet`], [fakeSol(`Fake${t}Ata`), `${t}_usdc_ata`]]));
const RELAY = fakeSol("FakeRe1ayProgram");
const FIXTURE = {
  WATCH_WALLETS: TRADERS.map(t => fakeSol(`Fake${t}Wa`)),
  WATCH_TOKEN_ACCOUNTS: TRADERS.map(t => fakeSol(`Fake${t}Ata`)),
  SKIP_FEE_SIGNERS: [fakeSol("FakeFeeSigner")],
  RELAY_PROGRAMS: [RELAY],
  RELAY_SOLVERS: [fakeSol("FakeSo1ver")],
  DUST_USD: 7,
  DUST_SOL_LAMPORTS: 12345678,
  LABELS,
  MIN_TRADE_USD: { delta: 123 },
  SOL_USD: 42.5,
  TRADER_MODES: { alpha: "alerts", bravo: "shadow", delta: "shadow" },
};
const env = Object.fromEntries(Object.entries(FIXTURE).map(([k, v]) => [k, typeof v === "string" ? v : JSON.stringify(v)]));
const S = settings(env);
const addrOf = label => Object.keys(LABELS).find(a => LABELS[a] === label);
const ALPHA = addrOf("alpha_wallet"), ALPHA_ATA = addrOf("alpha_usdc_ata");
const BRAVO = addrOf("bravo_wallet");
const DELTA = addrOf("delta_wallet"), DELTA_ATA = addrOf("delta_usdc_ata");
const USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v";
const WSOL = "So11111111111111111111111111111111111111112";
const POOL = fakeSol("PoolVau1t");
const MINT_A = fakeSol("MintA") .slice(0, 40) + "pump";
const MINT_B = fakeSol("MintB");

let sigN = 0;
const mkTx = ({ type = "SWAP", source = "JUPITER", feePayer, programs = [], acct = [], transfers = [] }) => ({
  signature: `sigc${++sigN}`,
  timestamp: 1790123456,
  type,
  source,
  feePayer,
  transactionError: null,
  instructions: programs.map(programId => ({ programId, accounts: [], innerInstructions: [] })),
  tokenTransfers: transfers,
  nativeTransfers: [],
  accountData: acct,
});
const tbc = (userAccount, tokenAccount, mint, raw, decimals) => ({
  userAccount,
  tokenAccount,
  mint,
  rawTokenAmount: { tokenAmount: String(raw), decimals },
});
const res = body => ({ ok: true, status: 200, json: async () => body });

{
  const t = mkTx({
    feePayer: BRAVO,
    acct: [
      { account: BRAVO, nativeBalanceChange: -5000, tokenBalanceChanges: [] },
      { account: "ataA", nativeBalanceChange: 0, tokenBalanceChanges: [tbc(BRAVO, "ataA", MINT_A, -500_000_000, 6)] },
      { account: "ataB", nativeBalanceChange: 0, tokenBalanceChanges: [tbc(BRAVO, "ataB", MINT_B, 250_000_000, 6)] },
    ],
  });
  const n = normalize(t, S, Date.now());
  const row = classifyShadow(t, n, S);
  assert.equal(row.side, "SELL");
  assert.equal(row.note, "token-to-token");
  assert.equal(row.token_mint, MINT_A);
  assert.equal(row.token_amount, 500);
  assert.equal(row.quote, null);
  assert.equal(row.quote_amount, null);
  assert.equal(row.usd_est, null);

  const srow = await shadowRow(t, n, S, Date.now(), {
    sleep: async () => {},
    fetch: async () => res([]),
  });
  assert.equal(srow.quote, null);
  assert.equal(srow.quote_amount, null);
  assert.equal(srow.usd_est, null);
  assert.ok(srow.note.includes("token-to-token"));
  assert.ok(!srow.note.includes("sol="));
}

{
  const t = mkTx({
    feePayer: DELTA,
    acct: [
      { account: DELTA, nativeBalanceChange: -100_000_000, tokenBalanceChanges: [] },
      { account: "ataWsol", nativeBalanceChange: 0, tokenBalanceChanges: [tbc(DELTA, "ataWsol", WSOL, -3_900_000_000, 9)] },
      { account: "ataA", nativeBalanceChange: 0, tokenBalanceChanges: [tbc(DELTA, "ataA", MINT_A, 1_000_000_000, 6)] },
    ],
  });
  const n = normalize(t, S, Date.now());
  const row = classifyShadow(t, n, S);
  assert.equal(n.sol_change, -4);
  assert.equal(skipReason(n, S), null);
  assert.equal(row.side, "BUY");
  assert.equal(row.quote, "SOL");
  assert.equal(row.quote_amount, 4);
}

{
  const t = mkTx({
    feePayer: DELTA,
    acct: [{ account: DELTA, nativeBalanceChange: -200_000_000, tokenBalanceChanges: [] }],
    transfers: [
      { fromUserAccount: DELTA, toUserAccount: POOL, fromTokenAccount: "ataWsol", toTokenAccount: "poolWsol", tokenAmount: 3.8, mint: WSOL },
      { fromUserAccount: POOL, toUserAccount: DELTA, fromTokenAccount: "poolA", toTokenAccount: "ataA", tokenAmount: 1000, mint: MINT_A },
    ],
  });
  const n = normalize(t, S, Date.now());
  const row = classifyShadow(t, n, S);
  assert.equal(n.sol_change, -4);
  assert.equal(skipReason(n, S), null);
  assert.equal(row.side, "BUY");
  assert.equal(row.quote, "SOL");
  assert.equal(row.quote_amount, 4);
}

{
  const t = mkTx({
    feePayer: DELTA,
    acct: [
      { account: DELTA, nativeBalanceChange: -5000, tokenBalanceChanges: [] },
      { account: "ataWsol", nativeBalanceChange: 0, tokenBalanceChanges: [tbc(DELTA, "ataWsol", WSOL, -1_000_000_000, 9)] },
      { account: "ataA", nativeBalanceChange: 0, tokenBalanceChanges: [tbc(DELTA, "ataA", MINT_A, 100_000_000, 6)] },
    ],
  });
  const n = normalize(t, S, Date.now());
  assert.equal(n.sol_change, -1.000005);
  assert.equal(skipReason(n, S), "skip_small_trade");
}

{
  const mkRelayBuy = () => mkTx({
    source: "UNKNOWN",
    feePayer: ALPHA,
    programs: [RELAY],
    acct: [{ account: ALPHA_ATA, nativeBalanceChange: 0, tokenBalanceChanges: [tbc(ALPHA, ALPHA_ATA, USDC, -64_000_000, 6)] }],
  });
  const relayBody = address => ({
    requests: [{
      status: "success",
      data: {
        metadata: {
          currencyIn: { currency: { chainId: 792703809, address: USDC, symbol: "USDC", decimals: 6 }, amount: "64000000", amountFormatted: "64.0", amountUsd: "64.00" },
          currencyOut: { currency: { chainId: 8453, address, symbol: "TOKC", decimals: 18 }, amount: "1000000000000000000", amountFormatted: "1.0", amountUsd: "63.50" },
        },
      },
    }],
  });
  const ioFor = address => ({
    sleep: async () => {},
    now: () => Date.parse("2026-11-23T00:00:00Z"),
    fetch: async () => res(relayBody(address)),
  });

  const t1 = mkRelayBuy();
  const r1 = await shadowRow(t1, normalize(t1, S, Date.now()), S, Date.now(), ioFor("0xAbCdAbCdAbCdAbCdAbCdAbCdAbCdAbCdAbCdAbCd"));
  assert.equal(r1.token_mint, "0xabcdabcdabcdabcdabcdabcdabcdabcdabcdabcd");

  const t2 = mkRelayBuy();
  const r2 = await shadowRow(t2, normalize(t2, S, Date.now()), S, Date.now(), ioFor("0XAbCdAbCdAbCdAbCdAbCdAbCdAbCdAbCdAbCdAbCd"));
  assert.equal(r2.token_mint, "0xabcdabcdabcdabcdabcdabcdabcdabcdabcdabcd");

  const t3 = mkRelayBuy();
  const r3 = await shadowRow(t3, normalize(t3, S, Date.now()), S, Date.now(), ioFor(MINT_A));
  assert.equal(r3.token_mint, MINT_A);
}

{
  const norm = t => normalize(t, S, Date.now());
  const skip = t => skipReason(norm(t), S);
  const swap = (acct, transfers = []) => mkTx({ feePayer: DELTA, acct, transfers });
  const xfer = (from, to, fromAta, toAta, tokenAmount, mint) => ({
    fromUserAccount: from, toUserAccount: to, fromTokenAccount: fromAta, toTokenAccount: toAta, tokenAmount, mint,
  });

  const solSellAcct = swap([
    { account: DELTA, nativeBalanceChange: 500_000_000, tokenBalanceChanges: [] },
    { account: "ataA", nativeBalanceChange: 0, tokenBalanceChanges: [tbc(DELTA, "ataA", MINT_A, -100_000_000, 6)] },
  ]);
  assert.equal(norm(solSellAcct).other_tokens_out, 1);
  assert.equal(skip(solSellAcct), null);

  const solSellTransfers = swap(
    [{ account: DELTA, nativeBalanceChange: 500_000_000, tokenBalanceChanges: [] }],
    [xfer(DELTA, POOL, "ataA", "poolA", 100, MINT_A)],
  );
  assert.equal(norm(solSellTransfers).other_tokens_out, 1);
  assert.equal(skip(solSellTransfers), null);

  const wsolSellAcct = swap([
    { account: DELTA, nativeBalanceChange: -5000, tokenBalanceChanges: [] },
    { account: "ataWsol", nativeBalanceChange: 0, tokenBalanceChanges: [tbc(DELTA, "ataWsol", WSOL, 500_000_000, 9)] },
    { account: "ataA", nativeBalanceChange: 0, tokenBalanceChanges: [tbc(DELTA, "ataA", MINT_A, -100_000_000, 6)] },
  ]);
  assert.deepEqual([norm(wsolSellAcct).other_tokens_in, norm(wsolSellAcct).other_tokens_out], [0, 1]);
  assert.equal(skip(wsolSellAcct), null);

  const wsolSellTransfers = swap(
    [{ account: DELTA, nativeBalanceChange: -5000, tokenBalanceChanges: [] }],
    [xfer(POOL, DELTA, "poolWsol", "ataWsol", 0.5, WSOL), xfer(DELTA, POOL, "ataA", "poolA", 100, MINT_A)],
  );
  assert.deepEqual([norm(wsolSellTransfers).other_tokens_in, norm(wsolSellTransfers).other_tokens_out], [0, 1]);
  assert.equal(skip(wsolSellTransfers), null);

  const usdcSellAcct = swap([
    { account: DELTA_ATA, nativeBalanceChange: 0, tokenBalanceChanges: [tbc(DELTA, DELTA_ATA, USDC, 20_000_000, 6)] },
    { account: "ataA", nativeBalanceChange: 0, tokenBalanceChanges: [tbc(DELTA, "ataA", MINT_A, -100_000_000, 6)] },
  ]);
  assert.equal(skip(usdcSellAcct), null);

  const usdcSellTransfers = swap([], [
    xfer(POOL, DELTA, "poolUsdc", DELTA_ATA, 20, USDC),
    xfer(DELTA, POOL, "ataA", "poolA", 100, MINT_A),
  ]);
  assert.equal(skip(usdcSellTransfers), null);

  const tokenToToken = swap([
    { account: DELTA, nativeBalanceChange: -5000, tokenBalanceChanges: [] },
    { account: "ataA", nativeBalanceChange: 0, tokenBalanceChanges: [tbc(DELTA, "ataA", MINT_A, -500_000_000, 6)] },
    { account: "ataB", nativeBalanceChange: 0, tokenBalanceChanges: [tbc(DELTA, "ataB", MINT_B, 250_000_000, 6)] },
  ]);
  assert.deepEqual([norm(tokenToToken).other_tokens_in, norm(tokenToToken).other_tokens_out], [1, 1]);
  assert.equal(skip(tokenToToken), null);

  const relaySell = mkTx({
    type: "UNKNOWN", source: "UNKNOWN", feePayer: DELTA, programs: [RELAY],
    acct: [{ account: DELTA_ATA, nativeBalanceChange: 0, tokenBalanceChanges: [tbc(DELTA, DELTA_ATA, USDC, 20_000_000, 6)] }],
  });
  assert.equal(norm(relaySell).kind, "sell_via_relay");
  assert.equal(skip(relaySell), null);

  const solBuy = swap([
    { account: DELTA, nativeBalanceChange: -1_000_000_000, tokenBalanceChanges: [] },
    { account: "ataA", nativeBalanceChange: 0, tokenBalanceChanges: [tbc(DELTA, "ataA", MINT_A, 100_000_000, 6)] },
  ]);
  assert.equal(skip(solBuy), "skip_small_trade");

  const wsolBuyTransfers = swap(
    [{ account: DELTA, nativeBalanceChange: -5000, tokenBalanceChanges: [] }],
    [xfer(DELTA, POOL, "ataWsol", "poolWsol", 1, WSOL), xfer(POOL, DELTA, "poolA", "ataA", 100, MINT_A)],
  );
  assert.deepEqual([norm(wsolBuyTransfers).other_tokens_in, norm(wsolBuyTransfers).other_tokens_out], [1, 0]);
  assert.equal(skip(wsolBuyTransfers), "skip_small_trade");

  const usdcBuyAcct = swap([
    { account: DELTA_ATA, nativeBalanceChange: 0, tokenBalanceChanges: [tbc(DELTA, DELTA_ATA, USDC, -50_000_000, 6)] },
    { account: "ataA", nativeBalanceChange: 0, tokenBalanceChanges: [tbc(DELTA, "ataA", MINT_A, 100_000_000, 6)] },
  ]);
  assert.equal(skip(usdcBuyAcct), "skip_small_trade");

  const usdcBuyTransfers = swap([], [
    xfer(DELTA, POOL, DELTA_ATA, "poolUsdc", 50, USDC),
    xfer(POOL, DELTA, "poolA", "ataA", 100, MINT_A),
  ]);
  assert.equal(skip(usdcBuyTransfers), "skip_small_trade");

  const relayBuy = mkTx({
    type: "UNKNOWN", source: "UNKNOWN", feePayer: DELTA, programs: [RELAY],
    acct: [{ account: DELTA_ATA, nativeBalanceChange: 0, tokenBalanceChanges: [tbc(DELTA, DELTA_ATA, USDC, -50_000_000, 6)] }],
  });
  assert.equal(norm(relayBuy).kind, "buy_via_relay");
  assert.equal(skip(relayBuy), "skip_small_trade");

  const xferTx = acct => mkTx({ type: "TRANSFER", source: "SYSTEM_PROGRAM", feePayer: DELTA, acct });
  assert.equal(skip(xferTx([{ account: DELTA_ATA, nativeBalanceChange: 0, tokenBalanceChanges: [tbc(DELTA, DELTA_ATA, USDC, 50_000_000, 6)] }])), "skip_small_trade");
  assert.equal(skip(xferTx([{ account: DELTA_ATA, nativeBalanceChange: 0, tokenBalanceChanges: [tbc(DELTA, DELTA_ATA, USDC, -50_000_000, 6)] }])), "skip_small_trade");
  assert.equal(skip(xferTx([{ account: DELTA, nativeBalanceChange: 1_000_000_000, tokenBalanceChanges: [] }])), "skip_small_trade");
}

console.log("test_classify_consistency ok");
