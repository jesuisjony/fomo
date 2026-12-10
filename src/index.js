import { adminRoute } from "./admin.js";
import { json, logEv, sha256hex, tsEqual } from "./common.js";
import { missingSettings, settings } from "./filters.js";
import { processBatch } from "./intake.js";
import { prune, pruneRaw } from "./maintenance.js";
import { retryPending } from "./forward.js";
import { getCfg } from "./secure_config.js";

export default {
  async scheduled(event, env, ctx) {
    if (new Date(event.scheduledTime || Date.now()).getUTCMinutes() % 15 === 0) ctx.waitUntil(prune(env));
    ctx.waitUntil(pruneRaw(env, event.scheduledTime || Date.now()));
    ctx.waitUntil(retryPending(env).catch(e => console.error("retry error", String(e)))); },
  async fetch(request, env, ctx) {
    const recv_ms = Date.now();
    const url = new URL(request.url);
    if (env.HOOK_PATH && url.pathname === env.HOOK_PATH) {
      if (request.method !== "POST") return json({ error: "method" }, 405);
      let cfg = {}; try { cfg = await getCfg(env); } catch (e) { console.error("cfg error", String(e).slice(0, 200)); }
      const got = request.headers.get("authorization") || "";
      const exp = cfg.HELIUS_AUTH_HEADER || "";
      if (!exp || !got || !tsEqual(await sha256hex(got), await sha256hex(exp))) {
        ctx.waitUntil(logEv(env, { event: "auth_reject", detail: `ip=${request.headers.get("cf-connecting-ip") || "?"}` }));
        return json({ error: "forbidden" }, 403);
      }
      const missing = missingSettings(settings(env));
      if (missing.length) {
        console.error("settings missing", missing.join(","));
        return json({ error: "config_missing", missing }, 503);
      }
      let body = "";
      try { body = new TextDecoder().decode((await request.arrayBuffer()).slice(0, 2097152)); } catch (e) {}
      ctx.waitUntil(processBatch(env, body, recv_ms).catch(e => console.error("process error", String(e))));
      return json({ ok: true });
    }
    return (await adminRoute(request, env, url)) || new Response("not found", { status: 404 });
  },
};
export { classifyShadow } from "./classify.js";
export { blockAt, EVM_CHAINS, evmLookup } from "./evm.js";
export { normalize, settings, skipReason } from "./filters.js";
export { processBatch } from "./intake.js";
export { relayLookup } from "./relay.js";
export { retryPending } from "./forward.js";
export { SOL_CACHE_MS, solPrice } from "./prices.js";
export { SHADOW_DDL, shadowRow } from "./shadow.js";
