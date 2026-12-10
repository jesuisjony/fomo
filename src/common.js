export const USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v";
export const WSOL = "So11111111111111111111111111111111111111112";
const ART_OFF_MS = -3 * 3600 * 1000;
export async function sha256hex(s) {
  const d = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(s));
  return [...new Uint8Array(d)].map(b => b.toString(16).padStart(2, "0")).join("");
}
export function tsEqual(a, b) {
  if (a.length !== b.length) return false;
  let r = 0; for (let i = 0; i < a.length; i++) r |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return r === 0;
}
export const json = (o, s = 200) => new Response(JSON.stringify(o), { status: s, headers: { "content-type": "application/json" } });
export const artIso = ms => new Date(ms + ART_OFF_MS).toISOString().replace("Z", "-03:00");
export const b64 = u8 => btoa(String.fromCharCode(...u8));
export const unb64 = s => Uint8Array.from(atob(s), c => c.charCodeAt(0));
export const round = (x, d = 6) => Math.round(x * 10 ** d) / 10 ** d;
export const amount = s => {
  const v = String(s ?? "").trim() === "" ? NaN : Number(s);
  return Number.isFinite(v) && v >= 0 ? v : null;
};
export const STABLES = new Set(["USDC", "USDC.E", "USDT", "USDG", "USDBC", "DAI", "PYUSD", "USDS", "USDT0", "USD0", "USDE"]);
export const IO = { fetch: (u, o) => fetch(u, o), sleep: ms => new Promise(r => setTimeout(r, ms)) };
export const num = x => (x == null || x === "" || !Number.isFinite(Number(x)) ? null : Number(x));
export async function logEv(env, r) {
  try {
    await env.DB.prepare("INSERT INTO events (ts_ms, sig, event, kind, usdc_net, status, ms, detail) VALUES (?,?,?,?,?,?,?,?)")
      .bind(Date.now(), r.sig ?? null, r.event, r.kind ?? null, r.usdc_net ?? null, r.status ?? null, r.ms ?? null, (r.detail || "").slice(0, 500)).run();
  } catch (e) { console.error("events insert failed", String(e)); }
}
