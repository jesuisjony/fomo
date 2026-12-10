import { IO, WSOL, amount, num } from "./common.js";

export async function fetchJson(io, url, ms, headers = {}) {
  const ac = new AbortController(); const t = setTimeout(() => ac.abort(), ms);
  try {
    const r = await io.fetch(url, { signal: ac.signal, headers: { accept: "application/json", ...headers } });
    if (r.ok) return { status: r.status, body: await r.json() };
    const u = new URL(url); console.warn(`lookup http ${r.status} ${u.host}${u.pathname}`); return { status: r.status, body: null };
  }
  catch (e) {
    console.error("lookup failed", url.split("?")[0], String(e).slice(0, 120));
    return { status: ac.signal.aborted ? "timeout" : "error", body: null };
  }
  finally { clearTimeout(t); }
}
export const getJson = async (io, url, ms) => (await fetchJson(io, url, ms)).body;
export const SOL_CACHE_MS = 5 * 60 * 1000;
const SOL_SOURCES = [
  ["jup", `https://lite-api.jup.ag/price/v3?ids=${WSOL}`, j => j[WSOL] && j[WSOL].usdPrice],
  ["cg", "https://api.coingecko.com/api/v3/simple/price?ids=solana&vs_currencies=usd", j => j.solana && j.solana.usd],
];
const JUP_SEARCH_URL = "https://lite-api.jup.ag/tokens/v2/search?query=";
export let _sol = null, _solP = null;
async function refreshSol(env, io, at) {
  for (const [src, url, pick] of SOL_SOURCES) {
    const j = await getJson(io, url, 2000);
    const usd = j && num(pick(j));
    if (usd >= 1 && usd <= 10000) return (_sol = { usd, src, at, ttl: SOL_CACHE_MS });
  }
  return (_sol = { usd: amount(env.SOL_USD), src: "env", at, ttl: 60000 });
}
export async function solPrice(env, io = IO) {
  const now = (io.now || Date.now)();
  if (_sol && now - _sol.at < _sol.ttl) return _sol;
  return _solP || (_solP = refreshSol(env, io, now).finally(() => { _solP = null; }));
}
function dexPools(pairs, mint) {
  const key = mint.startsWith("0x") ? s => String(s).toLowerCase() : s => String(s);
  return (Array.isArray(pairs) ? pairs : []).flatMap(p => {
    const liq = Number(p && p.liquidity && p.liquidity.usd);
    const isBase = !!(p && p.baseToken && key(p.baseToken.address) === key(mint));
    const isQuote = !!(p && p.quoteToken && key(p.quoteToken.address) === key(mint));
    return (isBase || isQuote) && liq > 0 ? [{ liq, symbol: isBase ? p.baseToken.symbol || null : null, src: "dex" }] : [];
  });
}
function gtPools(j, mint) {
  return (j && Array.isArray(j.data) ? j.data : []).flatMap(d => {
    const a = (d && d.attributes) || {}, liq = Number(a.reserve_in_usd);
    const isBase = !!(d.relationships && d.relationships.base_token && d.relationships.base_token.data &&
      d.relationships.base_token.data.id === "solana_" + mint);
    return liq > 0 ? [{ liq, symbol: isBase && a.name ? a.name.split(" / ")[0] || null : null, src: "gt" }] : [];
  });
}
export async function poolLookup(mint, io) {
  const reqs = mint.startsWith("0x")
    ? [[`https://api.dexscreener.com/latest/dex/tokens/${mint}`, j => dexPools(j.pairs, mint)]]
    : [[`https://api.dexscreener.com/token-pairs/v1/solana/${mint}`, j => dexPools(j, mint)],
       [`https://api.geckoterminal.com/api/v2/networks/solana/tokens/${mint}/pools?page=1`, j => gtPools(j, mint)]];
  const res = await dexGtLookup(mint, reqs, io);
  if (mint.startsWith("0x") || res.pool) return res;
  const j = await getJson(io, JUP_SEARCH_URL + encodeURIComponent(mint), 3000);
  const hit = Array.isArray(j) ? j.find(t => t && t.id === mint) : null;
  const liq = hit ? Number(hit.liquidity) : 0;
  return liq > 0 ? { tag: `jup(dex_gt=${res.tag})`, pool: { liq, symbol: hit.symbol || null, src: "jup" } } : res;
}
async function dexGtLookup(mint, reqs, io) {
  const js = await Promise.all(reqs.map(([url]) => getJson(io, url, 3000)));
  if (js.every(j => j == null)) return { tag: "fail", pool: null };
  const unpricedPump = Array.isArray(js[0]) && js[0].some(p => p && (p.dexId === "pumpfun" || p.dexId === "pumpswap") &&
    ((p.baseToken && p.baseToken.address === mint) || (p.quoteToken && p.quoteToken.address === mint)) && !(Number(p.liquidity && p.liquidity.usd) > 0));
  if (reqs.length === 2 && js[1] == null && unpricedPump) return { tag: "partial", pool: null };
  const pool = js.flatMap((j, i) => (j == null ? [] : reqs[i][1](j))).reduce((b, p) => (!b || p.liq > b.liq ? p : b), null);
  return { tag: pool ? pool.src : "none", pool };
}
