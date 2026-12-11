import { USDC, WSOL, artIso, round } from "./common.js";

const RELAY_CHAIN_SOLANA = "792703809";
const traderOf = (S, a) => (S.labels[a] || a).replace(/_(wallet|usdc_ata)$/, "");

function traderFlows(tx, S) {
  const flows = S.wallets.map(w => ({ trader: traderOf(S, w), wallet: w, usdc: 0, lamports: 0, tokens: {} }));
  const byWallet = new Map(flows.map(f => [f.wallet, f]));
  const byAta = new Map();
  for (const a of S.tokenAccounts) { const f = flows.find(f => f.trader === traderOf(S, a)); if (f) byAta.set(a, f); }
  const add = (f, mint, amt) => {
    if (mint === USDC) f.usdc += amt;
    else if (mint === WSOL) f.lamports += amt * 1e9;
    else f.tokens[mint] = (f.tokens[mint] || 0) + amt;
  };
  const owner = (user, tokenAcct, mint) => byWallet.get(user) || (mint === USDC ? byAta.get(tokenAcct) : undefined);
  let tokenChanges = false;
  for (const a of tx.accountData || []) {
    const fw = byWallet.get(a.account); if (fw) fw.lamports += a.nativeBalanceChange || 0;
    for (const c of a.tokenBalanceChanges || []) {
      tokenChanges = true;
      const ra = c.rawTokenAmount || {};
      const f = owner(c.userAccount, c.tokenAccount, c.mint);
      if (f) add(f, c.mint, Number(ra.tokenAmount || 0) / 10 ** (ra.decimals ?? 6));
    }
  }
  if (!tokenChanges) for (const t of tx.tokenTransfers || []) {
    const amt = Number(t.tokenAmount || 0);
    const to = owner(t.toUserAccount, t.toTokenAccount, t.mint), from = owner(t.fromUserAccount, t.fromTokenAccount, t.mint);
    if (to) add(to, t.mint, amt);
    if (from) add(from, t.mint, -amt);
  }
  return flows;
}

export function classifyShadow(tx, n, S, recv_ms = Date.now()) {
  const flows = traderFlows(tx, S);
  const isRelay = n.kind === "buy_via_relay" || n.kind === "sell_via_relay";
  const f = flows.find(f => Object.values(f.tokens).some(d => d !== 0)) || (isRelay ? flows.find(f => Math.abs(f.usdc) >= S.dustUsd) : undefined);
  if (!f) return null;
  const ts_ms = n.timestamp ? n.timestamp * 1000 : recv_ms;
  const usdcLeg = Math.abs(f.usdc) >= S.dustUsd;
  const base = { ts_ms, time_iso_art: artIso(ts_ms), sig: n.signature, trader: f.trader, mode: S.modes[f.trader] || null,
    token_mint: null, symbol: null, token_amount: null, route: n.source || n.type || "unknown", relay: isRelay ? 1 : 0,
    relay_chain: null, liquidity_usd: null, impact_300_pct: null, note: null };
  const toks = Object.entries(f.tokens).filter(([, d]) => d !== 0);
  if (!toks.length) {
    const qa = round(Math.abs(f.usdc));
    return { ...base, side: n.kind === "buy_via_relay" ? "BUY" : "SELL", quote: "USDC", quote_amount: qa, usd_est: round(qa, 2), route: "relay" };
  }
  const biggest = arr => arr.sort((a, b) => Math.abs(b[1]) - Math.abs(a[1]))[0];
  const out = biggest(toks.filter(([, d]) => d < 0)), inn = biggest(toks.filter(([, d]) => d > 0));
  const quoteIn = f.usdc >= S.dustUsd || f.lamports >= S.dustSolLamports;
  const quoteOut = f.usdc <= -S.dustUsd || f.lamports <= -S.dustSolLamports;
  let side, leg, note = null;
  if (out && (quoteIn || inn)) { side = "SELL"; leg = out; if (!quoteIn) note = "token-to-token"; }
  else if (inn && quoteOut) { side = "BUY"; leg = inn; }
  else return null;
  const tokenSwap = note === "token-to-token";
  const quote = tokenSwap ? null : usdcLeg ? "USDC" : "SOL";
  const quote_amount = tokenSwap ? null : round(usdcLeg ? Math.abs(f.usdc) : Math.abs(f.lamports) / 1e9);
  const usd_est = tokenSwap ? null : quote === "USDC" ? round(quote_amount, 2) : S.solUsd == null ? null : round(quote_amount * S.solUsd, 2);
  return { ...base, side, token_mint: leg[0], token_amount: round(Math.abs(leg[1])), quote, quote_amount,
    usd_est, relay_chain: isRelay ? RELAY_CHAIN_SOLANA : null, note };
}
