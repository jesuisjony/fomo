import { USDC, WSOL, amount, artIso, round } from "./common.js";

const list = s => {
  if (!s) return [];
  try { const v = JSON.parse(s); if (Array.isArray(v)) return v.map(String); } catch (e) {}
  return String(s).split(",").map(x => x.trim()).filter(Boolean);
};
export function settings(env) {
  let labels = {}; try { labels = JSON.parse(env.LABELS || "{}"); } catch (e) {}
  return {
    wallets: list(env.WATCH_WALLETS), tokenAccounts: list(env.WATCH_TOKEN_ACCOUNTS),
    feeSigners: list(env.SKIP_FEE_SIGNERS), relayPrograms: list(env.RELAY_PROGRAMS), relaySolvers: list(env.RELAY_SOLVERS),
    dustUsd: amount(env.DUST_USD), dustSolLamports: amount(env.DUST_SOL_LAMPORTS), labels,
    minTrade: (() => { try { return JSON.parse(env.MIN_TRADE_USD || "{}"); } catch (e) { return {}; } })(),
    modes: (() => { try { return JSON.parse(env.TRADER_MODES || "{}"); } catch (e) { return {}; } })(),
    solUsd: amount(env.SOL_USD),
  };
}
export const missingSettings = S => [["DUST_USD", S.dustUsd], ["DUST_SOL_LAMPORTS", S.dustSolLamports]].filter(([, v]) => v == null).map(([k]) => k);
const keyOf = k => (typeof k === "string" ? k : k && k.pubkey);
export function normalize(tx, S, recv_ms) {
  const watched = new Set([...S.wallets, ...S.tokenAccounts]);
  const msg = tx.transaction && tx.transaction.message;
  const rawKeys = msg && Array.isArray(msg.accountKeys) ? msg.accountKeys.map(keyOf) : [];
  const sig = tx.signature || (tx.transaction && tx.transaction.signatures && tx.transaction.signatures[0]) || null;
  const ts = tx.timestamp || tx.blockTime || null;
  let signers = [];
  if (rawKeys.length) signers = rawKeys.slice(0, (msg.header && msg.header.numRequiredSignatures) || 1);
  const feePayer = tx.feePayer || signers[0] || null;
  if (!signers.length && feePayer) signers = [feePayer];

  const programs = new Set();
  for (const ins of tx.instructions || []) {
    if (ins.programId) programs.add(ins.programId);
    for (const ii of ins.innerInstructions || []) if (ii.programId) programs.add(ii.programId);
  }
  const accounts = new Set([...(tx.accountData || []).map(a => a.account), ...rawKeys]);

  const byAcct = {}; let net = 0, seen = false;
  for (const a of tx.accountData || []) for (const c of a.tokenBalanceChanges || []) {
    if (c.mint !== USDC || !(watched.has(c.userAccount) || watched.has(c.tokenAccount))) continue;
    const ra = c.rawTokenAmount || {};
    const amt = Number(ra.tokenAmount || 0) / 10 ** (ra.decimals ?? 6);
    const k = c.tokenAccount || c.userAccount;
    byAcct[k] = (byAcct[k] || 0) + amt; net += amt; seen = true;
  }
  if (!seen && tx.meta && rawKeys.length) {
    const pre = {}, post = {};
    for (const b of tx.meta.preTokenBalances || []) if (b.mint === USDC) pre[b.accountIndex] = b;
    for (const b of tx.meta.postTokenBalances || []) if (b.mint === USDC) post[b.accountIndex] = b;
    for (const idx of new Set([...Object.keys(pre), ...Object.keys(post)])) {
      const acct = rawKeys[idx], owner = (post[idx] || pre[idx]).owner;
      if (!(watched.has(acct) || watched.has(owner))) continue;
      const amt = Number((post[idx] && post[idx].uiTokenAmount.uiAmount) || 0) - Number((pre[idx] && pre[idx].uiTokenAmount.uiAmount) || 0);
      byAcct[acct] = (byAcct[acct] || 0) + amt; net += amt; seen = true;
    }
  }
  if (!seen) {
    for (const t of tx.tokenTransfers || []) {
      if (t.mint !== USDC) continue;
      const amt = Number(t.tokenAmount || 0);
      if (watched.has(t.toUserAccount) || watched.has(t.toTokenAccount)) { net += amt; byAcct[t.toTokenAccount || t.toUserAccount] = (byAcct[t.toTokenAccount || t.toUserAccount] || 0) + amt; }
      if (watched.has(t.fromUserAccount) || watched.has(t.fromTokenAccount)) { net -= amt; byAcct[t.fromTokenAccount || t.fromUserAccount] = (byAcct[t.fromTokenAccount || t.fromUserAccount] || 0) - amt; }
    }
  }
  const touches = t => watched.has(t.fromUserAccount) || watched.has(t.toUserAccount) || watched.has(t.fromTokenAccount) || watched.has(t.toTokenAccount);
  const transfers = (tx.tokenTransfers || []).filter(touches).map(t => ({
    mint: t.mint, symbol: t.mint === USDC ? "USDC" : undefined, amount: t.tokenAmount,
    dir: (watched.has(t.toUserAccount) || watched.has(t.toTokenAccount)) ? "in" : "out",
    from: S.labels[t.fromUserAccount] || t.fromUserAccount, to: S.labels[t.toUserAccount] || t.toUserAccount }));
  let sol = 0, tokenChanges = false;
  const otherNet = {};
  for (const a of tx.accountData || []) {
    if (S.wallets.includes(a.account)) sol += a.nativeBalanceChange || 0;
    for (const c of a.tokenBalanceChanges || []) {
      tokenChanges = true;
      const ra = c.rawTokenAmount || {};
      if (c.mint === WSOL) {
        if (S.wallets.includes(c.userAccount)) sol += Number(ra.tokenAmount || 0) / 10 ** (ra.decimals ?? 9) * 1e9;
      } else if (c.mint !== USDC && (watched.has(c.userAccount) || watched.has(c.tokenAccount))) {
        otherNet[c.mint] = (otherNet[c.mint] || 0) + Number(ra.tokenAmount || 0) / 10 ** (ra.decimals ?? 6);
      }
    }
  }
  if (!tokenChanges) for (const t of tx.tokenTransfers || []) {
    const amt = Number(t.tokenAmount || 0);
    if (t.mint === WSOL) {
      if (S.wallets.includes(t.toUserAccount)) sol += amt * 1e9;
      if (S.wallets.includes(t.fromUserAccount)) sol -= amt * 1e9;
    } else if (t.mint !== USDC) {
      if (watched.has(t.toUserAccount) || watched.has(t.toTokenAccount)) otherNet[t.mint] = (otherNet[t.mint] || 0) + amt;
      if (watched.has(t.fromUserAccount) || watched.has(t.fromTokenAccount)) otherNet[t.mint] = (otherNet[t.mint] || 0) - amt;
    }
  }
  const otherTokensIn = Object.values(otherNet).filter(v => v > 0).length;
  const otherTokensOut = Object.values(otherNet).filter(v => v < 0).length;

  const relayProgram = S.relayPrograms.some(p => programs.has(p) || accounts.has(p));
  const relaySolver = S.relaySolvers.some(p => signers.includes(p) || feePayer === p);
  const direction = Math.abs(net) < 1e-9 ? "none" : (net < 0 ? "out" : "in");
  let kind = "other";
  if (direction === "out" && relayProgram) kind = "buy_via_relay";
  else if (direction === "in" && (relaySolver || relayProgram)) kind = "sell_via_relay";
  else if (tx.type === "SWAP") kind = direction === "out" ? "buy_swap" : direction === "in" ? "sell_swap" : "swap";
  else if (direction !== "none") kind = direction === "out" ? "usdc_out" : "usdc_in";

  return {
    test: tx.test === true, signature: sig, solscan: sig && !String(sig).startsWith("TEST") ? `https://solscan.io/tx/${sig}` : null,
    timestamp: ts, time_iso_ART: ts ? artIso(ts * 1000) : null, age_sec: ts ? Math.round(recv_ms / 1000 - ts) : null,
    type: tx.type || null, source: tx.source || null, description: tx.description || null,
    fee_payer: feePayer, fee_payer_label: S.labels[feePayer] || null, signers, kind,
    usdc: { net: round(net), direction, by_account: Object.fromEntries(Object.entries(byAcct).map(([k, v]) => [S.labels[k] || k, round(v)])) },
    sol_change: round(sol / 1e9, 9), relay_program_involved: relayProgram, relay_solver_signed: relaySolver,
    token_transfers: transfers.slice(0, 12), token_transfers_total: transfers.length,
    other_tokens_in: otherTokensIn, other_tokens_out: otherTokensOut,
    programs: [...programs].slice(0, 12).map(p => S.labels[p] || p),
    traders: [...new Set([...S.wallets.filter(w => accounts.has(w) || signers.includes(w) || (tx.tokenTransfers || []).some(t => t.fromUserAccount === w || t.toUserAccount === w)),
      ...S.tokenAccounts.filter(a => accounts.has(a))].map(a => (S.labels[a] || a).replace(/_(wallet|usdc_ata)$/, "")))],
    tx_error: tx.transactionError || (tx.meta && tx.meta.err) || null,
  };
}

export function skipReason(n, S) {
  if (n.test) return null;
  if (!n.signature) return "skip_no_signature";
  if (n.tx_error) return "skip_failed_tx";
  if (S.feeSigners.includes(n.fee_payer) || n.signers.some(s => S.feeSigners.includes(s))) return "skip_pumpfun_fee";
  const material = Math.abs(n.usdc.net) >= S.dustUsd || n.other_tokens_out > 0 || Math.abs(n.sol_change * 1e9) >= S.dustSolLamports;
  if (!material) return "skip_dust";
  const mins = (n.traders || []).map(t => S.minTrade[t]);
  if (mins.length && mins.every(m => m > 0)) {
    const isExit = n.kind === "sell_via_relay" || n.kind === "sell_swap" || n.other_tokens_out > 0;
    if (isExit) return null;
    if (n.sol_change && S.solUsd == null) return null;
    const usd = Math.max(Math.abs(n.usdc.net), Math.abs(n.sol_change) * S.solUsd);
    if (usd < Math.min(...mins)) return "skip_small_trade";
  }
  return null;
}
