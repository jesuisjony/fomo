import { b64, unb64 } from "./common.js";

export const CONFIG_NAMES = ["ROUTINE_WEBHOOK_URL", "ROUTINE_WEBHOOK_KEY", "HELIUS_AUTH_HEADER"];
let _aes = null;
async function aesKey(env) {
  if (!_aes) _aes = await crypto.subtle.importKey("raw", unb64(env.CONFIG_ENC_KEY), "AES-GCM", false, ["encrypt", "decrypt"]);
  return _aes;
}
export async function putCfg(env, k, v) {
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const ct = new Uint8Array(await crypto.subtle.encrypt({ name: "AES-GCM", iv, additionalData: new TextEncoder().encode(k) }, await aesKey(env), new TextEncoder().encode(v)));
  await env.DB.prepare("INSERT INTO secure_config (k, iv, ct, updated_ms) VALUES (?,?,?,?) ON CONFLICT(k) DO UPDATE SET iv=excluded.iv, ct=excluded.ct, updated_ms=excluded.updated_ms")
    .bind(k, b64(iv), b64(ct), Date.now()).run();
}
let _cfg = null, _cfgAt = 0;
export const resetCfg = () => { _cfg = null; };
const CFG_CACHE_URL = "https://fomo.internal/cfg-v7";
const cfgOk = c => !!(c && c.ROUTINE_WEBHOOK_URL && c.ROUTINE_WEBHOOK_KEY && c.HELIUS_AUTH_HEADER);
async function cacheCfgPut(env, out) {
  try {
    const iv = crypto.getRandomValues(new Uint8Array(12));
    const ct = new Uint8Array(await crypto.subtle.encrypt({ name: "AES-GCM", iv, additionalData: new TextEncoder().encode("cfg-cache") }, await aesKey(env), new TextEncoder().encode(JSON.stringify(out))));
    await caches.default.put(CFG_CACHE_URL, new Response(JSON.stringify({ iv: b64(iv), ct: b64(ct) }), { headers: { "cache-control": "max-age=2592000" } }));
  } catch (e) { console.error("cfg cache put failed"); }
}
async function cacheCfgGet(env) {
  try {
    const r = await caches.default.match(CFG_CACHE_URL); if (!r) return null;
    const j = await r.json();
    const pt = await crypto.subtle.decrypt({ name: "AES-GCM", iv: unb64(j.iv), additionalData: new TextEncoder().encode("cfg-cache") }, await aesKey(env), unb64(j.ct));
    return JSON.parse(new TextDecoder().decode(pt));
  } catch (e) { console.error("cfg cache get failed"); return null; }
}
function secretCfg(env) {
  const o = {}; for (const k of CONFIG_NAMES) if (env["FB_" + k]) o[k] = String(env["FB_" + k]); return o;
}
export async function getCfg(env) {
  if (_cfg && Date.now() - _cfgAt < 60000) return _cfg;
  try {
    const r = await env.DB.prepare("SELECT k, iv, ct FROM secure_config").all();
    const out = {};
    for (const row of r.results || []) {
      try {
        const pt = await crypto.subtle.decrypt({ name: "AES-GCM", iv: unb64(row.iv), additionalData: new TextEncoder().encode(row.k) }, await aesKey(env), unb64(row.ct));
        out[row.k] = new TextDecoder().decode(pt);
      } catch (e) { console.error("decrypt failed for", row.k); }
    }
    if (cfgOk(out)) {
      const changed = !_cfg || CONFIG_NAMES.some(k => _cfg[k] !== out[k]);
      _cfg = out; _cfgAt = Date.now();
      if (changed) await cacheCfgPut(env, out);
      return out;
    }
  } catch (e) { console.error("cfg D1 read failed, using fallback", String(e).slice(0, 200)); }
  if (cfgOk(_cfg)) { _cfgAt = Date.now() - 30000; return _cfg; }
  const c = await cacheCfgGet(env);
  if (cfgOk(c)) { _cfg = c; _cfgAt = Date.now() - 30000; return c; }
  const s2 = secretCfg(env);
  if (cfgOk(s2)) { _cfg = s2; _cfgAt = Date.now() - 30000; return s2; }
  return _cfg || s2 || {};
}
