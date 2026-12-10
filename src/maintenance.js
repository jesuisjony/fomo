import { artIso } from "./common.js";
import { DEDUPE_MS } from "./intake.js";

const LOG_KEEP_MS = 7 * 24 * 3600 * 1000;
const PRUNE_ENABLED = false;
export async function prune(env) {
  if (!PRUNE_ENABLED) return;
  const now = Date.now();
  try {
    await env.DB.batch([
      env.DB.prepare("DELETE FROM dedupe WHERE ts_ms < ?").bind(now - DEDUPE_MS),
      env.DB.prepare("DELETE FROM events WHERE ts_ms < ?").bind(now - LOG_KEEP_MS),
      env.DB.prepare("DELETE FROM noise_counts WHERE day < ?").bind(artIso(now - 90 * 24 * 3600 * 1000).slice(0, 10)),
    ]);
  } catch (e) { console.error("prune failed", String(e)); }
}
const RAW_NOISE_KEEP_MS = 3 * 24 * 3600 * 1000;
const RAW_PRUNE_LIMIT = 100;
export async function pruneRaw(env, t) {
  if (!PRUNE_ENABLED) return;
  const d = new Date(t); const h = d.getUTCHours(), m = d.getUTCMinutes();
  if (!(h < 2 || (h === 2 && m < 30))) return;
  const now = Date.now();
  try {
    const a = await env.DB.prepare("DELETE FROM raw_samples WHERE id IN (SELECT id FROM raw_samples WHERE ts_ms < ? AND (noise IS NULL OR noise = 1) ORDER BY ts_ms LIMIT ?)").bind(now - RAW_NOISE_KEEP_MS, RAW_PRUNE_LIMIT).run();
    const left = RAW_PRUNE_LIMIT - ((a.meta && a.meta.changes) || 0);
    if (left > 0) await env.DB.prepare("DELETE FROM raw_samples WHERE id IN (SELECT id FROM raw_samples WHERE ts_ms < ? ORDER BY ts_ms LIMIT ?)").bind(now - LOG_KEEP_MS, left).run();
  } catch (e) { console.error("raw prune failed", String(e).slice(0, 200)); }
}
