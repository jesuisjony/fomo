import { IO, STABLES } from "./common.js";

export const EVM_CHAINS = {
  1: { name: "ethereum", rpcs: ["https://1.rpc.thirdweb.com"], maxRange: 1000, bt: 12 },
  56: { name: "bsc", rpcs: ["https://56.rpc.thirdweb.com"], maxRange: 1000, bt: 0.75 },
  143: { name: "monad", rpcs: ["https://rpc3.monad.xyz", "https://143.rpc.thirdweb.com"], maxRange: 100, bt: 0.4 },
  999: { name: "hyperevm", rpcs: ["https://rpc.hyperliquid.xyz/evm"], maxRange: 1000, bt: 1 },
  4663: { name: "robinhood", rpcs: ["https://rpc.mainnet.chain.robinhood.com"], maxRange: 10000, bt: 0.1 },
  8453: { name: "base", rpcs: ["https://8453.rpc.thirdweb.com"], maxRange: 1000, bt: 2 },
  99901: { name: "elysium", rpcs: ["https://rpc.elysium.kinetiq.xyz"], maxRange: 50000, bt: 0.28 },
};
const TRANSFER_TOPIC = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef";
const EVM_CALLS_LIVE = 24, EVM_CALLS_HIST = 40, EVM_RESERVE = 3, EVM_LIVE_MS = 12000, EVM_HIST_MS = 20000;
const EVM_RPC_MS = 2000, EVM_WIN_S = 45, EVM_LIVE_S = 120, EVM_TOL_S = 10, SPB_TTL_MS = 600000, EVM_SAMPLES = 64;
const _evmMeta = new Map(), _evmRpc = new Map(), _evmSpb = new Map(), _evmSamples = new Map();
const hex = n => "0x" + n.toString(16);
const evmLive = (io, ts) => Math.abs((io.now || Date.now)() / 1000 - ts) <= EVM_LIVE_S;
const evmBudget = (io, live = evmLive(io, 0)) => ({ io, left: live ? EVM_CALLS_LIVE : EVM_CALLS_HIST, floor: EVM_RESERVE,
  until: Date.now() + (live ? EVM_LIVE_MS : EVM_HIST_MS) });
async function evmRpc(chain, method, params, b) {
  for (const url of new Set([_evmRpc.get(chain), ...EVM_CHAINS[chain].rpcs].filter(Boolean))) {
    if (b.left <= b.floor || Date.now() >= b.until) throw new Error("evm_budget");
    b.left--;
    const ac = new AbortController(); const t = setTimeout(() => ac.abort(), EVM_RPC_MS);
    try {
      const r = await b.io.fetch(url, { method: "POST", signal: ac.signal, headers: { "content-type": "application/json", accept: "application/json" },
        body: JSON.stringify({ jsonrpc: "2.0", id: 1, method, params }) });
      const j = r.ok ? await r.json() : null;
      if (j && "result" in j && !j.error) { _evmRpc.set(chain, url); return j.result; }
      console.warn(`evm rpc ${chain} ${method} ${r.status}${j && j.error ? " " + j.error.code : ""}`);
    } catch (e) { console.warn(`evm rpc ${chain} ${method} ${ac.signal.aborted ? "timeout" : "error"}`); }
    finally { clearTimeout(t); }
  }
  throw new Error("evm_rpcfail");
}
async function evmHeader(chain, tag, b) {
  const h = await evmRpc(chain, "eth_getBlockByNumber", [tag, false], b);
  if (!h) throw new Error("evm_rpcfail");
  return { n: Number(h.number), t: Number(h.timestamp) };
}
function evmSample(chain, p) {
  const a = _evmSamples.get(chain) || []; _evmSamples.set(chain, a);
  if (!a.some(x => x.n === p.n)) { a.push(p); if (a.length > EVM_SAMPLES) a.shift(); }
}
export async function blockAt(chain, ts, io = IO, b = evmBudget(io, evmLive(io, ts))) {
  const now = (io.now || Date.now)();
  const latest = await evmHeader(chain, "latest", b);
  if (evmLive(io, ts)) {
    let s = _evmSpb.get(chain);
    if (!s || Math.abs(now - s.at) > SPB_TTL_MS) {
      const old = await evmHeader(chain, hex(Math.max(0, latest.n - 1000)), b);
      const spb = (latest.t - old.t) / (latest.n - old.n);
      _evmSpb.set(chain, s = { spb: spb > 0 ? spb : EVM_CHAINS[chain].bt, at: now });
    }
    const number = Math.max(0, Math.min(latest.n, latest.n - Math.round((latest.t - ts) / s.spb)));
    return { number, t: latest.t - (latest.n - number) * s.spb, spb: s.spb, latest: latest.n };
  }
  const nominal = (_evmSpb.get(chain) || {}).spb || EVM_CHAINS[chain].bt;
  let lo = null, hi = latest, best = latest, prevHi = null, side = 0, wLo = 1, wHi = 1;
  for (const p of _evmSamples.get(chain) || []) {
    if (p.n >= latest.n) continue;
    if (p.t <= ts && (!lo || p.t > lo.t)) lo = p;
    if (p.t > ts && p.t < hi.t) hi = p;
    if (Math.abs(p.t - ts) < Math.abs(best.t - ts)) best = p;
  }
  evmSample(chain, latest);
  let guess = lo ? lo.n + (hi.n - lo.n) * (ts - lo.t) / Math.max(1, hi.t - lo.t) : hi.n - (hi.t - ts) / nominal;
  for (let calls = 1; calls < 8 && Math.abs(best.t - ts) > EVM_TOL_S; calls++) {
    const minN = lo ? lo.n + 1 : 0, maxN = hi.n - 1;
    if (minN > maxN) break;
    const p = await evmHeader(chain, hex(Math.min(maxN, Math.max(minN, Math.round(guess)))), b);
    evmSample(chain, p);
    if (Math.abs(p.t - ts) < Math.abs(best.t - ts)) best = p;
    const s = p.t <= ts ? -1 : 1;
    if (s < 0) { lo = p; wLo = 1; if (side < 0) wHi /= 2; } else { prevHi = hi; hi = p; wHi = 1; if (side > 0) wLo /= 2; }
    side = s;
    if (!lo) { guess = hi.n - (hi.t - ts) * 1.1 * (prevHi ? (prevHi.n - hi.n) / Math.max(1, prevHi.t - hi.t) : 1 / nominal); continue; }
    const fLo = (ts - lo.t) * wLo, fHi = (hi.t - ts) * wHi;
    guess = lo.n + (hi.n - lo.n) * fLo / Math.max(1e-9, fLo + fHi);
  }
  const spb = lo && hi.n > lo.n && hi.t > lo.t ? (hi.t - lo.t) / (hi.n - lo.n) : nominal;
  return { number: best.n, t: best.t, spb, latest: latest.n };
}
function abiString(h) {
  const x = String(h || "").replace(/^0x/, "");
  let body = null;
  if (x.length === 64) body = x;
  else if (x.length >= 128) { const off = parseInt(x.slice(0, 64), 16) * 2, len = parseInt(x.slice(off, off + 64), 16) * 2; body = x.slice(off + 64, off + 64 + len); }
  const u8 = Uint8Array.from((body || "").match(/[0-9a-f]{2}/gi) || [], v => parseInt(v, 16));
  const s = new TextDecoder().decode(u8).replace(/[\u0000-\u001f]/g, "").trim().slice(0, 32);
  return s || null;
}
async function tokenMeta(chain, address, b) {
  const k = `${chain}:${address}`;
  if (_evmMeta.has(k)) return _evmMeta.get(k);
  const call = data => evmRpc(chain, "eth_call", [{ to: address, data }, "latest"], b).catch(() => null);
  const [sym, dec] = await Promise.all([call("0x95d89b41"), call("0x313ce567")]);
  const decimals = /^0x[0-9a-f]+$/i.test(dec || "") ? Number(BigInt(dec)) : NaN;
  if (!(decimals >= 0 && decimals <= 77)) return null;
  const m = { symbol: abiString(sym), decimals };
  _evmMeta.set(k, m);
  return m;
}
function formatUnits(raw, decimals) {
  if (!decimals) return raw.toString();
  const s = raw.toString().padStart(decimals + 1, "0"), frac = s.slice(-decimals).replace(/0+$/, "");
  return s.slice(0, -decimals) + (frac ? "." + frac : "");
}
export async function evmLookup(sig, side, trader, solTs, env = {}, io = IO) {
  try {
    let w = null; try { w = JSON.parse(env.RELAY_EVM_WALLETS || "{}")[trader]; } catch (e) {}
    if (!w || !/^0x[0-9a-f]{40}$/i.test(w.evm || "")) return { leg: null, reason: "evm_nowallet" };
    const live = evmLive(io, solTs), b = evmBudget(io, live), padded = "0x" + w.evm.slice(2).toLowerCase().padStart(64, "0");
    const topics = side === "BUY" ? [TRANSFER_TOPIC, null, padded] : [TRANSFER_TOPIC, padded];
    const logsOf = async (chain, from, to, at) => ((await evmRpc(chain, "eth_getLogs", [{ fromBlock: hex(from), toBlock: to, topics }], b)) || [])
      .filter(l => l && Array.isArray(l.topics) && l.topics.length === 3)
      .map(l => ({ chain, address: String(l.address).toLowerCase(), raw: BigInt(l.data), block: Number(l.blockNumber),
        estT: at.t + (Number(l.blockNumber) - at.number) * at.spb }));
    const probe = async chain => {
      const at = await blockAt(chain, solTs, io, b);
      const half = Math.min(Math.ceil(EVM_WIN_S / at.spb), Math.floor((EVM_CHAINS[chain].maxRange - 1) / 2));
      const to = Math.min(at.latest, at.number + half);
      return { chain, to, at, logs: await logsOf(chain, Math.max(0, at.number - half), hex(to), at) };
    };
    const settle = p => p.catch(e => ({ err: /^evm_(budget|rpcfail)$/.test(e.message) ? e.message : "evm_rpcfail", logs: [] }));
    const metaKey = m => `${m.chain}:${m.address}`;
    const classify = logs => Promise.all([...new Set(logs.map(metaKey))].map(async k => {
      const m = await tokenMeta(k.split(":")[0], k.split(":")[1], b).catch(() => null);
      for (const l of logs) if (metaKey(l) === k) l.meta = m;
    }));
    const isStable = m => !!m.meta && STABLES.has(String(m.meta.symbol || "").toUpperCase());
    const chains = (Array.isArray(w.chains) ? w.chains : []).map(String).filter(c => EVM_CHAINS[c]);
    const res = [];
    if (live) {
      res.push(...await Promise.all(chains.map(c => settle(probe(c)))));
      if (!res.some(r => r.logs.length) && side === "BUY" && Math.abs((io.now || Date.now)() / 1000 - solTs) <= 60) {
        await io.sleep(6000);
        const again = await Promise.all(res.map(r => r.err ? r : settle(logsOf(r.chain, r.to, "latest", r.at).then(logs => ({ logs })))));
        again.forEach((r, i) => { res[i] = r.err ? { ...res[i], err: r.err } : { ...res[i], logs: r.logs }; });
      }
      await classify(res.flatMap(r => r.logs));
    } else {
      for (const c of chains) {
        const r = await settle(probe(c));
        res.push(r);
        await classify(r.logs);
        if (r.err === "evm_budget" || r.logs.some(m => !isStable(m))) break;
      }
    }
    const matches = res.flatMap(r => r.logs);
    if (!matches.length) {
      const errs = res.map(r => r.err).filter(Boolean);
      return { leg: null, reason: errs.includes("evm_budget") ? "evm_budget" : errs.length ? "evm_rpcfail" : "evm_nomatch" };
    }
    const cands = matches.filter(m => !isStable(m));
    let pick = cands[0] || matches[0];
    b.until = Infinity;
    if (cands.length > 1 && cands[1].block !== cands[0].block) {
      b.floor = cands.slice(0, 2).some(m => !m.meta) ? 2 : 0;
      const off = [];
      for (const m of cands.slice(0, 2)) off.push(Math.abs(await evmHeader(m.chain, hex(m.block), b).then(h => h.t, () => m.estT) - solTs));
      if (off[1] < off[0]) pick = cands[1];
    }
    b.floor = 0;
    const meta = pick.meta || await tokenMeta(pick.chain, pick.address, b).catch(() => null);
    return { api: "evm", leg: { token: { address: pick.address, symbol: meta ? meta.symbol : null, chainId: Number(pick.chain) },
      amountFormatted: meta ? formatUnits(pick.raw, meta.decimals) : null, amountUsd: null } };
  } catch (e) {
    console.error("evm lookup failed", String(e).slice(0, 120));
    return { leg: null, reason: "evm_rpcfail" };
  }
}
