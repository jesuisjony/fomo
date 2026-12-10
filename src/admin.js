import { artIso, json, sha256hex, tsEqual } from "./common.js";
import { forwardEnabled } from "./forward.js";
import { _sol } from "./prices.js";
import { CONFIG_NAMES, putCfg, resetCfg } from "./secure_config.js";

async function adminOk(request, env) {
  const auth = request.headers.get("authorization") || "";
  const tok = auth.startsWith("Bearer ") ? auth.slice(7) : "";
  return !!tok && tsEqual(await sha256hex(tok), env.ADMIN_TOKEN_SHA256);
}
export async function adminRoute(request, env, url) {
  if (url.pathname === "/health" && request.method === "GET") return json({ ok: true, name: "fomo", version: env.WORKER_VERSION || "v10s",
    forward_enabled: forwardEnabled(env), now_iso_ART: artIso(Date.now()),
    sol_usd: _sol ? _sol.usd : null, sol_src: _sol ? _sol.src : null, sol_age_s: _sol ? Math.round((Date.now() - _sol.at) / 1000) : null });
  if (url.pathname === "/shadow" && request.method === "GET") {
    if (!(await adminOk(request, env))) return json({ error: "unauthorized" }, 401);
    const after = Math.max(0, parseInt(url.searchParams.get("after") || "0", 10) || 0);
    const l = parseInt(url.searchParams.get("limit") || "500", 10);
    const limit = Number.isFinite(l) ? Math.min(Math.max(l, 1), 500) : 500;
    const rows = (await env.DB.prepare("SELECT * FROM shadow_trades WHERE id > ? ORDER BY id LIMIT ?").bind(after, limit).all()).results || [];
    return json({ rows, next_after: rows.length ? rows[rows.length - 1].id : after });
  }
  if (url.pathname === "/log" && request.method === "GET") {
    if (!(await adminOk(request, env))) return json({ error: "unauthorized" }, 401);
    const limit = Math.min(parseInt(url.searchParams.get("limit") || "50", 10) || 50, 500);
    const r = await env.DB.prepare("SELECT * FROM events ORDER BY id DESC LIMIT ?").bind(limit).all();
    const c = await env.DB.prepare("SELECT event, COUNT(*) n FROM events WHERE ts_ms > ? GROUP BY event").bind(Date.now() - 24 * 3600 * 1000).all();
    let noise = [];
    try { noise = (await env.DB.prepare("SELECT day, reason, n FROM noise_counts WHERE day >= ? ORDER BY day DESC, reason").bind(artIso(Date.now() - 2 * 24 * 3600 * 1000).slice(0, 10)).all()).results; } catch (e) {}
    const intake = await env.DB.prepare("SELECT (SELECT ts_ms FROM events WHERE event NOT IN ('auth_reject', 'forward_gave_up') ORDER BY id DESC LIMIT 1) last_event_ms, (SELECT ts_ms FROM shadow_trades ORDER BY id DESC LIMIT 1) last_shadow_ms, (SELECT ts_ms FROM raw_samples ORDER BY id DESC LIMIT 1) last_raw_ms, (SELECT COUNT(*) FROM pending_forwards) pending_forwards").first();
    return json({ now_ms: Date.now(), counts: c.results, noise_counts: noise, intake, rows: r.results });
  }
  if (url.pathname === "/raw" && request.method === "GET") {
    if (!(await adminOk(request, env))) return json({ error: "unauthorized" }, 401);
    const limit = Math.min(parseInt(url.searchParams.get("limit") || "5", 10) || 5, 50);
    const r = await env.DB.prepare("SELECT * FROM raw_samples ORDER BY id DESC LIMIT ?").bind(limit).all();
    return json({ rows: r.results });
  }
  if (url.pathname === "/admin/config" && request.method === "POST") {
    if (!(await adminOk(request, env))) return json({ error: "unauthorized" }, 401);
    let b; try { b = await request.json(); } catch (e) { return json({ error: "bad json" }, 400); }
    const stored = [];
    for (const k of CONFIG_NAMES) if (typeof b[k] === "string" && b[k].trim()) { await putCfg(env, k, b[k].trim()); stored.push(k); }
    resetCfg();
    const have = (await env.DB.prepare("SELECT k, updated_ms FROM secure_config").all()).results;
    return json({ stored, have });
  }
  return null;
}
