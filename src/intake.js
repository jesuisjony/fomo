import { IO, artIso, logEv } from "./common.js";
import { normalize, settings, skipReason } from "./filters.js";
import { forwardEnabled, forwardOne } from "./forward.js";
import { solPrice } from "./prices.js";
import { getCfg } from "./secure_config.js";
import { writeShadow } from "./shadow.js";

export const DEDUPE_MS = 24 * 3600 * 1000;
const EMERGENCY_BRAKE = true;
const BRAKE_UNTIL_MS = Date.parse("2026-11-05T00:00:00Z");
const braked = () => EMERGENCY_BRAKE;
const _brakeCounts = new Map(); let _brakeLogAt = 0;
function brakeCount(k, n = 1) {
  _brakeCounts.set(k, (_brakeCounts.get(k) || 0) + n);
  if (Date.now() - _brakeLogAt >= 60000) { _brakeLogAt = Date.now(); console.log("brake_counts " + JSON.stringify(Object.fromEntries(_brakeCounts))); _brakeCounts.clear(); }
}
const _seen = new Map();
function memClaim(sig, now) {
  const t = _seen.get(sig); if (t && now - t < DEDUPE_MS) return false;
  _seen.set(sig, now);
  if (_seen.size > 5000) for (const [k, v] of _seen) { if (now - v >= DEDUPE_MS || _seen.size > 4000) _seen.delete(k); else break; }
  return true;
}
async function claim(env, sig, now) {
  const mem = memClaim(sig, now);
  if (braked()) return mem;
  try {
    const r = await env.DB.prepare("INSERT INTO dedupe (sig, ts_ms) VALUES (?, ?) ON CONFLICT(sig) DO UPDATE SET ts_ms = excluded.ts_ms WHERE dedupe.ts_ms < ? RETURNING sig")
      .bind(sig, now, now - DEDUPE_MS).first();
    return !!r;
  } catch (e) { console.error("dedupe D1 failed, memory fallback", String(e).slice(0, 200)); return mem; }
}
const RAW_BODY_CAP = 4096;
function rawBody(tx, n) {
  const key = { v: 9, sig: n.signature, ts: n.timestamp, type: n.type, source: n.source, fee_payer: n.fee_payer, signers: n.signers,
    kind: n.kind, usdc_net: n.usdc && n.usdc.net, sol_change: n.sol_change, traders: n.traders, tx_error: n.tx_error,
    tt_total: n.token_transfers_total, tt: (tx.tokenTransfers || []).slice(0, 8).map(t => [t.mint, t.tokenAmount, t.fromUserAccount, t.toUserAccount]) };
  let k = JSON.stringify(key);
  if (k.length > RAW_BODY_CAP - 200) k = JSON.stringify({ ...key, tt: key.tt.slice(0, 2) }).slice(0, RAW_BODY_CAP - 200);
  const full = JSON.stringify(tx);
  return JSON.stringify({ key: k, raw_len: full.length, raw_head: full.slice(0, Math.max(0, RAW_BODY_CAP - k.length - 60)) });
}

const RAW_SAMPLE_RATE = 0.05;
async function bumpNoise(env, counts) {
  if (!counts.size) return;
  if (braked()) { for (const [reason, n] of counts) brakeCount(reason, n); return; }
  const day = artIso(Date.now()).slice(0, 10);
  try {
    await env.DB.batch([...counts].map(([reason, n]) => env.DB.prepare("INSERT INTO noise_counts (day, reason, n) VALUES (?,?,?) ON CONFLICT(day, reason) DO UPDATE SET n = n + excluded.n").bind(day, reason, n)));
  } catch (e) { console.error("noise_counts upsert failed", String(e).slice(0, 200)); }
}
export async function processBatch(env, body, recv_ms, io = IO) {
  const counts = new Map();
  try { await processBatchInner(env, body, recv_ms, counts, io); } finally { await bumpNoise(env, counts); }
}
async function processBatchInner(env, body, recv_ms, counts, io) {
  const now = Date.now();
  let p; try { p = JSON.parse(body); } catch (e) { await logEv(env, { event: "bad_json", detail: body.slice(0, 200) }); return; }
  const txs = Array.isArray(p) ? p : [p];
  const S = settings(env);
  const until = Date.parse(env.FORWARD_UNTIL || "");
  const fwd = forwardEnabled(env);
  const cfg = fwd ? await getCfg(env) : null;
  const fillSol = async () => { if (!S.solSrc) { const sp = await solPrice(env, io); S.solUsd = sp.usd; S.solSrc = sp.src; } };
  for (const tx of txs) {
    if (!tx || typeof tx !== "object") continue;
    const n = normalize(tx, S, recv_ms);
    const rawStmt = (noise) => env.DB.prepare("INSERT INTO raw_samples (ts_ms, sig, body, noise) VALUES (?,?,?,?)").bind(now, n.signature, rawBody(tx, n), noise);
    const recv = { sig: n.signature, event: "received", kind: n.kind, usdc_net: n.usdc.net, detail: `${n.type || "?"}|${n.source || "?"}|fp=${n.fee_payer}` };
    if (n.signature && !(await claim(env, n.signature, now))) { if (braked()) brakeCount("dedupe_skip"); else await logEv(env, { sig: n.signature, event: "dedupe_skip", kind: n.kind }); continue; }
    if (Math.abs(n.sol_change) > 0) await fillSol();
    const why = skipReason(n, S);
    if (why) {
      counts.set(why, (counts.get(why) || 0) + 1);
      if (why === "skip_small_trade") await logEv(env, { sig: n.signature, event: "skip_small_trade", kind: n.kind, usdc_net: n.usdc.net, detail: `${n.type || "?"}|${n.source || "?"}|fp=${n.fee_payer}` });
      if (!braked() && Math.random() < RAW_SAMPLE_RATE) { try { await rawStmt(1).run(); } catch (e) {} }
      continue;
    }
    if (!n.test) await fillSol();
    await writeShadow(env, tx, n, S, recv_ms, io);
    if (!braked()) { try { await rawStmt(0).run(); } catch (e) {} }
    if (!fwd) continue;
    await logEv(env, recv);
    if (!isNaN(until) && Date.now() >= until && !n.test) { await logEv(env, { sig: n.signature, event: "skip_after_end", kind: n.kind }); continue; }
    if (!cfg.ROUTINE_WEBHOOK_URL || !cfg.ROUTINE_WEBHOOK_KEY) { await logEv(env, { sig: n.signature, event: "config_missing" }); continue; }
    await forwardOne(env, cfg, n, recv_ms, txs.length);
  }
}
