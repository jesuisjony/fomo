import { classifyShadow } from "./classify.js";
import { IO, STABLES, USDC, num, round } from "./common.js";
import { poolLookup } from "./prices.js";
import { relayLookup } from "./relay.js";

export const SHADOW_DDL = "CREATE TABLE IF NOT EXISTS shadow_trades (id INTEGER PRIMARY KEY AUTOINCREMENT, ts_ms INTEGER NOT NULL, time_iso_art TEXT, sig TEXT NOT NULL UNIQUE, trader TEXT, mode TEXT, side TEXT, token_mint TEXT, symbol TEXT, token_amount REAL, quote TEXT, quote_amount REAL, usd_est REAL, route TEXT, relay INTEGER NOT NULL DEFAULT 0, relay_chain TEXT, liquidity_usd REAL, impact_300_pct REAL, note TEXT);";
const SHADOW_COLS = ["ts_ms", "time_iso_art", "sig", "trader", "mode", "side", "token_mint", "symbol", "token_amount", "quote", "quote_amount",
  "usd_est", "route", "relay", "relay_chain", "liquidity_usd", "impact_300_pct", "note"];
const SHADOW_INSERT = `INSERT INTO shadow_trades (${SHADOW_COLS.join(", ")}) VALUES (${SHADOW_COLS.map(() => "?").join(",")}) ON CONFLICT(sig) DO NOTHING`;
export async function shadowRow(tx, n, S, recv_ms, io = IO, env = {}) {
  const row = classifyShadow(tx, n, S, recv_ms);
  if (!row) return null;
  const notes = row.note ? [row.note] : [];
  let usdSrc = "quote";
  if (row.relay && !row.token_mint) {
    const { leg, api, reason, v3 } = await relayLookup(row, env, io);
    if (leg) {
      const c = leg.token;
      if (STABLES.has(String(c.symbol || "").toUpperCase()) || c.address === USDC) return null;
      const mint = c.address ? (/^0x/i.test(c.address) ? c.address.toLowerCase() : c.address) : null;
      Object.assign(row, { token_mint: mint, symbol: c.symbol || null, token_amount: num(leg.amountFormatted),
        relay_chain: c.chainId != null ? String(c.chainId) : null });
      if (num(leg.amountUsd) != null) { row.usd_est = round(num(leg.amountUsd), 2); usdSrc = "relay"; }
      notes.push("relay=" + api);
    } else notes.push("relay_lookup_failed:" + reason);
    notes.push("v3=" + v3);
  }
  let liq = null;
  if (row.token_mint && row.mode === "alerts") liq = "skip_alerts";
  else if (row.token_mint && row.mode === "shadow" && row.usd_est != null && row.usd_est < (S.minTrade[row.trader] || 0)) liq = "skip_min";
  else if (row.token_mint && row.mode === "shadow") {
    const { tag, pool } = await poolLookup(row.token_mint, io);
    liq = tag;
    if (pool) {
      row.liquidity_usd = pool.liq; row.impact_300_pct = round(300 / (pool.liq / 2) * 100, 3);
      row.symbol = row.symbol || pool.symbol;
    }
  }
  notes.push("usd=" + usdSrc);
  if (row.quote === "SOL") notes.push(`sol=${S.solUsd == null ? "unknown" : round(S.solUsd, 1)}/${S.solSrc || "env"}`);
  if (liq) notes.push("liq=" + liq);
  row.note = notes.join(";");
  return row;
}
export async function writeShadow(env, tx, n, S, recv_ms, io) {
  if (n.test) return;
  try {
    const row = await shadowRow(tx, n, S, recv_ms, io, env);
    if (row) await env.DB.prepare(SHADOW_INSERT).bind(...SHADOW_COLS.map(c => row[c] ?? null)).run();
  } catch (e) { console.error("shadow insert failed", String(e).slice(0, 200)); }
}
