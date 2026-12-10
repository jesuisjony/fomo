import { artIso, logEv } from "./common.js";
import { settings } from "./filters.js";
import { getCfg } from "./secure_config.js";

const STALE_SECS = 15 * 60;
export const forwardEnabled = env => String(env.FORWARD_ENABLED || "false").toLowerCase() === "true";
export async function forwardOne(env, cfg, n, recv_ms, batch) {
  const S = settings(env);
  const alert = { ...n, trader: (n.traders && n.traders.length ? n.traders.join("+") : "unknown"), batch_size: batch, received_at_iso_ART: artIso(recv_ms),
    forwarded_at_iso_ART: artIso(Date.now()), stale: n.age_sec != null && n.age_sec > STALE_SECS,
    forwarded_by: "cloudflare-worker:fomo", mode: "research/alerts only - never trade",
    trader_mode: (n.traders || []).map(t => (S.modes || {})[t] || "unknown").join("+") };
  if (n.test) alert.note = "SYNTHETIC TEST from the fomo Worker. Not a real trade. Do not trade; just confirm receipt.";
  const body = JSON.stringify(alert);
  const ok = await postAlert(env, cfg, n.signature, n.kind, n.usdc.net, body, [[1, 0], [2, 2000], [3, 6000]], "");
  if (!ok.ok && ok.retryable && !n.test) {
    try {
      await env.DB.prepare("INSERT INTO pending_forwards (sig, kind, usdc_net, body, created_ms, next_ms, attempts) VALUES (?,?,?,?,?,?,0) ON CONFLICT(sig) DO NOTHING")
        .bind(n.signature, n.kind, n.usdc.net, body, Date.now(), Date.now() + 60000).run();
      await logEv(env, { sig: n.signature, event: "forward_queued", kind: n.kind, usdc_net: n.usdc.net });
    } catch (e) { console.error("queue insert failed", String(e)); }
  }
  return ok.ok;
}
const isRetryable = (status, resp) => status == null || status === 429 || status >= 500 || (status === 400 && /circuit breaker/i.test(resp || ""));
async function postAlert(env, cfg, sig, kind, usdc_net, body, plan, tag) {
  let key = String(cfg.ROUTINE_WEBHOOK_KEY).trim();
  if (/^authorization:/i.test(key)) key = key.split(":").slice(1).join(":").trim();
  if (/^bearer /i.test(key)) key = key.slice(7).trim();
  const headers = { "Content-Type": "application/json", "User-Agent": "fomo/1.0 (cf-worker)", "Authorization": `Bearer ${key}` };
  let last = { ok: false, retryable: false };
  for (const [attempt, backoff] of plan) {
    if (backoff) await new Promise(r => setTimeout(r, backoff));
    const t0 = Date.now(); let status = null, resp = "";
    try {
      const r = await fetch(cfg.ROUTINE_WEBHOOK_URL.trim(), { method: "POST", headers, body });
      status = r.status; resp = (await r.text()).slice(0, 300);
    } catch (e) { resp = String(e).slice(0, 300); }
    const ok = status >= 200 && status < 300;
    await logEv(env, { sig, event: ok ? (tag ? "forwarded_retry" : "forwarded") : `forward_failed_${tag}${attempt}`, kind, usdc_net, status, ms: Date.now() - t0, detail: ok ? tag : resp });
    last = { ok, retryable: !ok && isRetryable(status, resp) };
    if (ok || !last.retryable) return last;
  }
  return last;
}
const RETRY_WINDOW_MS = 60 * 60 * 1000;
export async function retryPending(env) {
  if (!forwardEnabled(env)) return;
  const cfg = await getCfg(env);
  if (!cfg.ROUTINE_WEBHOOK_URL || !cfg.ROUTINE_WEBHOOK_KEY) return;
  const now = Date.now();
  let rows = [];
  try { rows = (await env.DB.prepare("SELECT * FROM pending_forwards WHERE next_ms <= ? ORDER BY created_ms LIMIT 20").bind(now).all()).results || []; }
  catch (e) { console.error("pending read failed, skipping retry", String(e).slice(0, 200)); return; }
  for (const row of rows) {
    if (now - row.created_ms > RETRY_WINDOW_MS) {
      await logEv(env, { sig: row.sig, event: "forward_gave_up", kind: row.kind, usdc_net: row.usdc_net, detail: `attempts=${row.attempts}` });
      try { await env.DB.prepare("DELETE FROM pending_forwards WHERE sig = ?").bind(row.sig).run(); } catch (e) {} continue;
    }
    let body = row.body;
    try { const a = JSON.parse(body); a.forwarded_at_iso_ART = artIso(Date.now()); a.delayed_retry = true; body = JSON.stringify(a); } catch (e) {}
    const r = await postAlert(env, cfg, row.sig, row.kind, row.usdc_net, body, [[1, 0]], "r");
    try {
      if (r.ok || !r.retryable) await env.DB.prepare("DELETE FROM pending_forwards WHERE sig = ?").bind(row.sig).run();
      else await env.DB.prepare("UPDATE pending_forwards SET attempts = attempts + 1, next_ms = ? WHERE sig = ?").bind(Date.now() + Math.min(60000 * 2 ** row.attempts, 600000), row.sig).run();
    } catch (e) { console.error("pending update failed", String(e).slice(0, 200)); }
  }
}
