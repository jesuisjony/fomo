const USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v";
const WSOL = "So11111111111111111111111111111111111111112";
const ART_OFF_MS = -3 * 3600 * 1000;
async function sha256hex(s) {
  const d = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(s));
  return [...new Uint8Array(d)].map(b => b.toString(16).padStart(2, "0")).join("");
}
function tsEqual(a, b) {
  if (a.length !== b.length) return false;
  let r = 0; for (let i = 0; i < a.length; i++) r |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return r === 0;
}
const json = (o, s = 200) => new Response(JSON.stringify(o), { status: s, headers: { "content-type": "application/json" } });
const artIso = ms => new Date(ms + ART_OFF_MS).toISOString().replace("Z", "-03:00");
const b64 = u8 => btoa(String.fromCharCode(...u8));
const unb64 = s => Uint8Array.from(atob(s), c => c.charCodeAt(0));
const round = (x, d = 6) => Math.round(x * 10 ** d) / 10 ** d;
const amount = s => {
  const v = String(s ?? "").trim() === "" ? NaN : Number(s);
  return Number.isFinite(v) && v >= 0 ? v : null;
};
const STABLES = new Set(["USDC", "USDC.E", "USDT", "USDG", "USDBC", "DAI", "PYUSD", "USDS", "USDT0", "USD0", "USDE"]);
const IO = { fetch: (u, o) => fetch(u, o), sleep: ms => new Promise(r => setTimeout(r, ms)) };
const num = x => (x == null || x === "" || !Number.isFinite(Number(x)) ? null : Number(x));
async function logEv(env, r) {
  try {
    await env.DB.prepare("INSERT INTO events (ts_ms, sig, event, kind, usdc_net, status, ms, detail) VALUES (?,?,?,?,?,?,?,?)")
      .bind(Date.now(), r.sig ?? null, r.event, r.kind ?? null, r.usdc_net ?? null, r.status ?? null, r.ms ?? null, (r.detail || "").slice(0, 500)).run();
  } catch (e) { console.error("events insert failed", String(e)); }
}

const list = s => {
  if (!s) return [];
  try { const v = JSON.parse(s); if (Array.isArray(v)) return v.map(String); } catch (e) {}
  return String(s).split(",").map(x => x.trim()).filter(Boolean);
};
function settings(env) {
  let labels = {}; try { labels = JSON.parse(env.LABELS || "{}"); } catch (e) {}
  return {
    wallets: list(env.WATCH_WALLETS), tokenAccounts: list(env.WATCH_TOKEN_ACCOUNTS),
    feeSigners: list(env.SKIP_FEE_SIGNERS), relayPrograms: list(env.RELAY_PROGRAMS), relaySolvers: list(env.RELAY_SOLVERS),
    dustUsd: amount(env.DUST_USD), dustSolLamports: amount(env.DUST_SOL_LAMPORTS), labels,
    minTrade: (() => { try { return JSON.parse(env.MIN_TRADE_USD || "{}"); } catch (e) { return {}; } })(),
    modes: (() => { try { return JSON.parse(env.TRADER_MODES || "{}"); } catch (e) { return {}; } })(),
    solUsd: amount(env.SOL_USD),
  };
}
const missingSettings = S => [["DUST_USD", S.dustUsd], ["DUST_SOL_LAMPORTS", S.dustSolLamports]].filter(([, v]) => v == null).map(([k]) => k);
const keyOf = k => (typeof k === "string" ? k : k && k.pubkey);
function normalize(tx, S, recv_ms) {
  const watched = new Set([...S.wallets, ...S.tokenAccounts]);
  const msg = tx.transaction && tx.transaction.message;
  const rawKeys = msg && Array.isArray(msg.accountKeys) ? msg.accountKeys.map(keyOf) : [];
  const sig = tx.signature || (tx.transaction && tx.transaction.signatures && tx.transaction.signatures[0]) || null;
  const ts = tx.timestamp || tx.blockTime || null;
  let signers = [];
  if (rawKeys.length) signers = rawKeys.slice(0, (msg.header && msg.header.numRequiredSignatures) || 1);
  const feePayer = tx.feePayer || signers[0] || null;
  if (!signers.length && feePayer) signers = [feePayer];

  const programs = new Set();
  for (const ins of tx.instructions || []) {
    if (ins.programId) programs.add(ins.programId);
    for (const ii of ins.innerInstructions || []) if (ii.programId) programs.add(ii.programId);
  }
  const accounts = new Set([...(tx.accountData || []).map(a => a.account), ...rawKeys]);

  const byAcct = {}; let net = 0, seen = false;
  for (const a of tx.accountData || []) for (const c of a.tokenBalanceChanges || []) {
    if (c.mint !== USDC || !(watched.has(c.userAccount) || watched.has(c.tokenAccount))) continue;
    const ra = c.rawTokenAmount || {};
    const amt = Number(ra.tokenAmount || 0) / 10 ** (ra.decimals ?? 6);
    const k = c.tokenAccount || c.userAccount;
    byAcct[k] = (byAcct[k] || 0) + amt; net += amt; seen = true;
  }
  if (!seen && tx.meta && rawKeys.length) {
    const pre = {}, post = {};
    for (const b of tx.meta.preTokenBalances || []) if (b.mint === USDC) pre[b.accountIndex] = b;
    for (const b of tx.meta.postTokenBalances || []) if (b.mint === USDC) post[b.accountIndex] = b;
    for (const idx of new Set([...Object.keys(pre), ...Object.keys(post)])) {
      const acct = rawKeys[idx], owner = (post[idx] || pre[idx]).owner;
      if (!(watched.has(acct) || watched.has(owner))) continue;
      const amt = Number((post[idx] && post[idx].uiTokenAmount.uiAmount) || 0) - Number((pre[idx] && pre[idx].uiTokenAmount.uiAmount) || 0);
      byAcct[acct] = (byAcct[acct] || 0) + amt; net += amt; seen = true;
    }
  }
  if (!seen) {
    for (const t of tx.tokenTransfers || []) {
      if (t.mint !== USDC) continue;
      const amt = Number(t.tokenAmount || 0);
      if (watched.has(t.toUserAccount) || watched.has(t.toTokenAccount)) { net += amt; byAcct[t.toTokenAccount || t.toUserAccount] = (byAcct[t.toTokenAccount || t.toUserAccount] || 0) + amt; }
      if (watched.has(t.fromUserAccount) || watched.has(t.fromTokenAccount)) { net -= amt; byAcct[t.fromTokenAccount || t.fromUserAccount] = (byAcct[t.fromTokenAccount || t.fromUserAccount] || 0) - amt; }
    }
  }
  const touches = t => watched.has(t.fromUserAccount) || watched.has(t.toUserAccount) || watched.has(t.fromTokenAccount) || watched.has(t.toTokenAccount);
  const transfers = (tx.tokenTransfers || []).filter(touches).map(t => ({
    mint: t.mint, symbol: t.mint === USDC ? "USDC" : undefined, amount: t.tokenAmount,
    dir: (watched.has(t.toUserAccount) || watched.has(t.toTokenAccount)) ? "in" : "out",
    from: S.labels[t.fromUserAccount] || t.fromUserAccount, to: S.labels[t.toUserAccount] || t.toUserAccount }));
  let sol = 0, tokenChanges = false;
  const otherNet = {};
  for (const a of tx.accountData || []) {
    if (S.wallets.includes(a.account)) sol += a.nativeBalanceChange || 0;
    for (const c of a.tokenBalanceChanges || []) {
      tokenChanges = true;
      const ra = c.rawTokenAmount || {};
      if (c.mint === WSOL) {
        if (S.wallets.includes(c.userAccount)) sol += Number(ra.tokenAmount || 0) / 10 ** (ra.decimals ?? 9) * 1e9;
      } else if (c.mint !== USDC && (watched.has(c.userAccount) || watched.has(c.tokenAccount))) {
        otherNet[c.mint] = (otherNet[c.mint] || 0) + Number(ra.tokenAmount || 0) / 10 ** (ra.decimals ?? 6);
      }
    }
  }
  if (!tokenChanges) for (const t of tx.tokenTransfers || []) {
    const amt = Number(t.tokenAmount || 0);
    if (t.mint === WSOL) {
      if (S.wallets.includes(t.toUserAccount)) sol += amt * 1e9;
      if (S.wallets.includes(t.fromUserAccount)) sol -= amt * 1e9;
    } else if (t.mint !== USDC) {
      if (watched.has(t.toUserAccount) || watched.has(t.toTokenAccount)) otherNet[t.mint] = (otherNet[t.mint] || 0) + amt;
      if (watched.has(t.fromUserAccount) || watched.has(t.fromTokenAccount)) otherNet[t.mint] = (otherNet[t.mint] || 0) - amt;
    }
  }
  const otherTokensIn = Object.values(otherNet).filter(v => v > 0).length;
  const otherTokensOut = Object.values(otherNet).filter(v => v < 0).length;

  const relayProgram = S.relayPrograms.some(p => programs.has(p) || accounts.has(p));
  const relaySolver = S.relaySolvers.some(p => signers.includes(p) || feePayer === p);
  const direction = Math.abs(net) < 1e-9 ? "none" : (net < 0 ? "out" : "in");
  let kind = "other";
  if (direction === "out" && relayProgram) kind = "buy_via_relay";
  else if (direction === "in" && (relaySolver || relayProgram)) kind = "sell_via_relay";
  else if (tx.type === "SWAP") kind = direction === "out" ? "buy_swap" : direction === "in" ? "sell_swap" : "swap";
  else if (direction !== "none") kind = direction === "out" ? "usdc_out" : "usdc_in";

  return {
    test: tx.test === true, signature: sig, solscan: sig && !String(sig).startsWith("TEST") ? `https://solscan.io/tx/${sig}` : null,
    timestamp: ts, time_iso_ART: ts ? artIso(ts * 1000) : null, age_sec: ts ? Math.round(recv_ms / 1000 - ts) : null,
    type: tx.type || null, source: tx.source || null, description: tx.description || null,
    fee_payer: feePayer, fee_payer_label: S.labels[feePayer] || null, signers, kind,
    usdc: { net: round(net), direction, by_account: Object.fromEntries(Object.entries(byAcct).map(([k, v]) => [S.labels[k] || k, round(v)])) },
    sol_change: round(sol / 1e9, 9), relay_program_involved: relayProgram, relay_solver_signed: relaySolver,
    token_transfers: transfers.slice(0, 12), token_transfers_total: transfers.length,
    other_tokens_in: otherTokensIn, other_tokens_out: otherTokensOut,
    programs: [...programs].slice(0, 12).map(p => S.labels[p] || p),
    traders: [...new Set([...S.wallets.filter(w => accounts.has(w) || signers.includes(w) || (tx.tokenTransfers || []).some(t => t.fromUserAccount === w || t.toUserAccount === w)),
      ...S.tokenAccounts.filter(a => accounts.has(a))].map(a => (S.labels[a] || a).replace(/_(wallet|usdc_ata)$/, "")))],
    tx_error: tx.transactionError || (tx.meta && tx.meta.err) || null,
  };
}

function skipReason(n, S) {
  if (n.test) return null;
  if (!n.signature) return "skip_no_signature";
  if (n.tx_error) return "skip_failed_tx";
  if (S.feeSigners.includes(n.fee_payer) || n.signers.some(s => S.feeSigners.includes(s))) return "skip_pumpfun_fee";
  const material = Math.abs(n.usdc.net) >= S.dustUsd || n.other_tokens_out > 0 || Math.abs(n.sol_change * 1e9) >= S.dustSolLamports;
  if (!material) return "skip_dust";
  const mins = (n.traders || []).map(t => S.minTrade[t]);
  if (mins.length && mins.every(m => m > 0)) {
    const isExit = n.kind === "sell_via_relay" || n.kind === "sell_swap" || n.other_tokens_out > 0;
    if (isExit) return null;
    if (n.sol_change && S.solUsd == null) return null;
    const usd = Math.max(Math.abs(n.usdc.net), Math.abs(n.sol_change) * S.solUsd);
    if (usd < Math.min(...mins)) return "skip_small_trade";
  }
  return null;
}

const CONFIG_NAMES = ["ROUTINE_WEBHOOK_URL", "ROUTINE_WEBHOOK_KEY", "HELIUS_AUTH_HEADER"];
let _aes = null;
async function aesKey(env) {
  if (!_aes) _aes = await crypto.subtle.importKey("raw", unb64(env.CONFIG_ENC_KEY), "AES-GCM", false, ["encrypt", "decrypt"]);
  return _aes;
}
async function putCfg(env, k, v) {
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const ct = new Uint8Array(await crypto.subtle.encrypt({ name: "AES-GCM", iv, additionalData: new TextEncoder().encode(k) }, await aesKey(env), new TextEncoder().encode(v)));
  await env.DB.prepare("INSERT INTO secure_config (k, iv, ct, updated_ms) VALUES (?,?,?,?) ON CONFLICT(k) DO UPDATE SET iv=excluded.iv, ct=excluded.ct, updated_ms=excluded.updated_ms")
    .bind(k, b64(iv), b64(ct), Date.now()).run();
}
let _cfg = null, _cfgAt = 0;
const resetCfg = () => { _cfg = null; };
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
async function getCfg(env) {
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

const STALE_SECS = 15 * 60;
const forwardEnabled = env => String(env.FORWARD_ENABLED || "false").toLowerCase() === "true";
async function forwardOne(env, cfg, n, recv_ms, batch) {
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
async function retryPending(env) {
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

async function fetchJson(io, url, ms, headers = {}) {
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
const getJson = async (io, url, ms) => (await fetchJson(io, url, ms)).body;
const SOL_CACHE_MS = 5 * 60 * 1000;
const SOL_SOURCES = [
  ["jup", `https://lite-api.jup.ag/price/v3?ids=${WSOL}`, j => j[WSOL] && j[WSOL].usdPrice],
  ["cg", "https://api.coingecko.com/api/v3/simple/price?ids=solana&vs_currencies=usd", j => j.solana && j.solana.usd],
];
const JUP_SEARCH_URL = "https://lite-api.jup.ag/tokens/v2/search?query=";
let _sol = null, _solP = null;
async function refreshSol(env, io, at) {
  for (const [src, url, pick] of SOL_SOURCES) {
    const j = await getJson(io, url, 2000);
    const usd = j && num(pick(j));
    if (usd >= 1 && usd <= 10000) return (_sol = { usd, src, at, ttl: SOL_CACHE_MS });
  }
  return (_sol = { usd: amount(env.SOL_USD), src: "env", at, ttl: 60000 });
}
async function solPrice(env, io = IO) {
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
async function poolLookup(mint, io) {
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

async function adminOk(request, env) {
  const auth = request.headers.get("authorization") || "";
  const tok = auth.startsWith("Bearer ") ? auth.slice(7) : "";
  return !!tok && tsEqual(await sha256hex(tok), env.ADMIN_TOKEN_SHA256);
}
async function adminRoute(request, env, url) {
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

const RELAY_CHAIN_SOLANA = "792703809";
const traderOf = (S, a) => (S.labels[a] || a).replace(/_(wallet|usdc_ata)$/, "");

function traderFlows(tx, S) {
  const flows = S.wallets.map(w => ({ trader: traderOf(S, w), wallet: w, usdc: 0, lamports: 0, tokens: {} }));
  const byWallet = new Map(flows.map(f => [f.wallet, f]));
  const byAta = new Map();
  for (const a of S.tokenAccounts) { const f = flows.find(f => f.trader === traderOf(S, a)); if (f) byAta.set(a, f); }
  const add = (f, mint, amt) => {
    if (mint === USDC) f.usdc += amt;
    else if (mint === WSOL) f.lamports += amt * 1e9;
    else f.tokens[mint] = (f.tokens[mint] || 0) + amt;
  };
  const owner = (user, tokenAcct, mint) => byWallet.get(user) || (mint === USDC ? byAta.get(tokenAcct) : undefined);
  let tokenChanges = false;
  for (const a of tx.accountData || []) {
    const fw = byWallet.get(a.account); if (fw) fw.lamports += a.nativeBalanceChange || 0;
    for (const c of a.tokenBalanceChanges || []) {
      tokenChanges = true;
      const ra = c.rawTokenAmount || {};
      const f = owner(c.userAccount, c.tokenAccount, c.mint);
      if (f) add(f, c.mint, Number(ra.tokenAmount || 0) / 10 ** (ra.decimals ?? 6));
    }
  }
  if (!tokenChanges) for (const t of tx.tokenTransfers || []) {
    const amt = Number(t.tokenAmount || 0);
    const to = owner(t.toUserAccount, t.toTokenAccount, t.mint), from = owner(t.fromUserAccount, t.fromTokenAccount, t.mint);
    if (to) add(to, t.mint, amt);
    if (from) add(from, t.mint, -amt);
  }
  return flows;
}

function classifyShadow(tx, n, S, recv_ms = Date.now()) {
  const flows = traderFlows(tx, S);
  const isRelay = n.kind === "buy_via_relay" || n.kind === "sell_via_relay";
  const f = flows.find(f => Object.values(f.tokens).some(d => d !== 0)) || (isRelay ? flows.find(f => Math.abs(f.usdc) >= S.dustUsd) : undefined);
  if (!f) return null;
  const ts_ms = n.timestamp ? n.timestamp * 1000 : recv_ms;
  const usdcLeg = Math.abs(f.usdc) >= S.dustUsd;
  const base = { ts_ms, time_iso_art: artIso(ts_ms), sig: n.signature, trader: f.trader, mode: S.modes[f.trader] || null,
    token_mint: null, symbol: null, token_amount: null, route: n.source || n.type || "unknown", relay: isRelay ? 1 : 0,
    relay_chain: null, liquidity_usd: null, impact_300_pct: null, note: null };
  const toks = Object.entries(f.tokens).filter(([, d]) => d !== 0);
  if (!toks.length) {
    const qa = round(Math.abs(f.usdc));
    return { ...base, side: n.kind === "buy_via_relay" ? "BUY" : "SELL", quote: "USDC", quote_amount: qa, usd_est: round(qa, 2), route: "relay" };
  }
  const biggest = arr => arr.sort((a, b) => Math.abs(b[1]) - Math.abs(a[1]))[0];
  const out = biggest(toks.filter(([, d]) => d < 0)), inn = biggest(toks.filter(([, d]) => d > 0));
  const quoteIn = f.usdc >= S.dustUsd || f.lamports >= S.dustSolLamports;
  const quoteOut = f.usdc <= -S.dustUsd || f.lamports <= -S.dustSolLamports;
  let side, leg, note = null;
  if (out && (quoteIn || inn)) { side = "SELL"; leg = out; if (!quoteIn) note = "token-to-token"; }
  else if (inn && quoteOut) { side = "BUY"; leg = inn; }
  else return null;
  const tokenSwap = note === "token-to-token";
  const quote = tokenSwap ? null : usdcLeg ? "USDC" : "SOL";
  const quote_amount = tokenSwap ? null : round(usdcLeg ? Math.abs(f.usdc) : Math.abs(f.lamports) / 1e9);
  const usd_est = tokenSwap ? null : quote === "USDC" ? round(quote_amount, 2) : S.solUsd == null ? null : round(quote_amount * S.solUsd, 2);
  return { ...base, side, token_mint: leg[0], token_amount: round(Math.abs(leg[1])), quote, quote_amount,
    usd_est, relay_chain: isRelay ? RELAY_CHAIN_SOLANA : null, note };
}

const EVM_CHAINS = {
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
async function blockAt(chain, ts, io = IO, b = evmBudget(io, evmLive(io, ts))) {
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
async function evmLookup(sig, side, trader, solTs, env = {}, io = IO) {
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

const RELAY_V3_URL = "https://api.relay.link/requests/v3?term=";
const RELAY_REQUESTS_URL = "https://api.relay.link/requests/v2?hash=";
const RELAY_V2_SUNSET_MS = Date.parse("2026-11-24T00:00:00Z");
const relayLeg = c => c && c.currency ? { token: { address: c.currency.address, symbol: c.currency.symbol, chainId: c.currency.chainId },
  amountFormatted: c.amountFormatted, amountUsd: c.amountUsd } : null;
function v3Leg(j, side) {
  const route = j && Array.isArray(j.requests) && j.requests[0] && j.requests[0].data && j.requests[0].data.route;
  for (const r of route ? [route.actual, route.quoted] : []) {
    const c = r && (side === "BUY" ? (r.destination && r.destination.outputCurrency) || (r.origin && r.origin.outputCurrency) : r.origin && r.origin.inputCurrency);
    const leg = relayLeg(c);
    if (leg) return leg;
  }
  return null;
}
async function relayLookup(row, env = {}, io = IO) {
  const { sig, side } = row;
  let v3 = "nokey";
  if (env.RELAY_API_KEY) {
    const { status, body } = await fetchJson(io, RELAY_V3_URL + encodeURIComponent(sig), 3000, { "x-api-key": env.RELAY_API_KEY });
    const leg = status === 200 ? v3Leg(body, side) : null;
    if (leg) return { leg, api: "v3", v3: "ok" };
    v3 = status === 200 ? "empty" : String(status);
  }
  let reason = "v3_" + v3;
  if ((io.now || Date.now)() >= RELAY_V2_SUNSET_MS) reason += ";v2_sunset";
  else {
    for (let i = 0; i < 2; i++) {
      if (i) await io.sleep(4000);
      const j = await getJson(io, RELAY_REQUESTS_URL + encodeURIComponent(sig), 3000);
      const md = j && Array.isArray(j.requests) && j.requests[0] && j.requests[0].data && j.requests[0].data.metadata;
      const leg = md && relayLeg(side === "BUY" ? md.currencyOut : md.currencyIn);
      if (leg) return { leg, api: "v2", v3 };
    }
    reason += ";v2_miss";
  }
  const ev = await evmLookup(sig, side, row.trader, row.ts_ms / 1000, env, io);
  return ev.leg ? { ...ev, v3 } : { leg: null, reason: reason + ";" + ev.reason, v3 };
}

const SHADOW_DDL = "CREATE TABLE IF NOT EXISTS shadow_trades (id INTEGER PRIMARY KEY AUTOINCREMENT, ts_ms INTEGER NOT NULL, time_iso_art TEXT, sig TEXT NOT NULL UNIQUE, trader TEXT, mode TEXT, side TEXT, token_mint TEXT, symbol TEXT, token_amount REAL, quote TEXT, quote_amount REAL, usd_est REAL, route TEXT, relay INTEGER NOT NULL DEFAULT 0, relay_chain TEXT, liquidity_usd REAL, impact_300_pct REAL, note TEXT);";
const SHADOW_COLS = ["ts_ms", "time_iso_art", "sig", "trader", "mode", "side", "token_mint", "symbol", "token_amount", "quote", "quote_amount",
  "usd_est", "route", "relay", "relay_chain", "liquidity_usd", "impact_300_pct", "note"];
const SHADOW_INSERT = `INSERT INTO shadow_trades (${SHADOW_COLS.join(", ")}) VALUES (${SHADOW_COLS.map(() => "?").join(",")}) ON CONFLICT(sig) DO NOTHING`;
async function shadowRow(tx, n, S, recv_ms, io = IO, env = {}) {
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
async function writeShadow(env, tx, n, S, recv_ms, io) {
  if (n.test) return;
  try {
    const row = await shadowRow(tx, n, S, recv_ms, io, env);
    if (row) await env.DB.prepare(SHADOW_INSERT).bind(...SHADOW_COLS.map(c => row[c] ?? null)).run();
  } catch (e) { console.error("shadow insert failed", String(e).slice(0, 200)); }
}

const DEDUPE_MS = 24 * 3600 * 1000;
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
async function processBatch(env, body, recv_ms, io = IO) {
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

const LOG_KEEP_MS = 7 * 24 * 3600 * 1000;
const PRUNE_ENABLED = false;
async function prune(env) {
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
async function pruneRaw(env, t) {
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

export { classifyShadow, blockAt, EVM_CHAINS, evmLookup, normalize, settings, skipReason, processBatch, relayLookup, retryPending, SOL_CACHE_MS, solPrice, SHADOW_DDL, shadowRow };
