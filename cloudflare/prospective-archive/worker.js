const SOURCE = "https://api.geckoterminal.com/api/v2/networks";
const COINS = {
  solana: new Set(["popcat", "cat-in-a-dogs-world", "bonk", "dogwifcoin", "fartcoin"]),
  base: new Set(["degen-base", "toshi", "keyboard-cat-base", "based-brett"]),
};
const LIQUID = { solana: "BONK", base: "BRETT" };
const VENUES = {
  solana: ["raydium", "pumpswap", "pump-swap"],
  base: ["clanker", "aerodrome", "uniswap-v4-base"],
};

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function sha256hex(text) {
  const d = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return [...new Uint8Array(d)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

async function get(url) {
  for (let attempt = 0; attempt < 5; attempt++) {
    await sleep(2000);
    const response = await fetch(url, { headers: { accept: "application/json" } });
    if (response.ok) return response.json();
    if (response.status !== 429 || attempt === 4) throw new Error(`HTTP ${response.status} from ${new URL(url).pathname}`);
    const retry = response.headers.get("retry-after") ?? "";
    await sleep(Math.max(2 ** (attempt + 1) * 1000, /^\d+$/.test(retry) ? Number(retry) * 1000 : 0));
  }
}

function epoch(value) {
  if (typeof value !== "string") throw new Error("Invalid timestamp");
  const ms = Date.parse(value.endsWith("Z") || /[+-]\d\d:\d\d$/.test(value) ? value : value + "Z");
  if (!Number.isFinite(ms) || ms <= 0) throw new Error("Invalid timestamp");
  return Math.ceil(ms / 1000);
}

function identity(chain, value) {
  if (typeof value !== "string" || !/^[A-Za-z0-9]+$/.test(value)) throw new Error("Invalid identifier");
  return chain === "base" ? value.toLowerCase() : value;
}

async function trade(chain, row) {
  const attrs = row.attributes;
  const sender = identity(chain, attrs.tx_from_address);
  const side = attrs.kind;
  if (side !== "buy" && side !== "sell") throw new Error("Invalid side");
  return { time: epoch(attrs.block_timestamp), side, participant: await sha256hex(`${chain}:${sender}`) };
}

const finite = (x) => Number.isFinite(x);

async function collect(unit, approved) {
  const rows = [];
  const seen = new Set();
  for (const chain of Object.keys(COINS)) {
    const network = `${SOURCE}/${chain}`;
    const search = SOURCE.replace(/\/networks$/, "") + "/search/pools";
    const feeds = {
      new_pools: `${network}/new_pools?include=base_token,dex`,
      trending_pools: `${network}/trending_pools?include=base_token,dex`,
      liquid: `${search}?query=${LIQUID[chain]}&network=${chain}&include=base_token,dex`,
    };
    for (const [feed, url] of Object.entries(feeds)) {
      const page = await get(url);
      if (!Array.isArray(page.data)) throw new Error("Invalid pool list");
      const tokens = {};
      for (const r of page.included ?? []) if (r.type === "token") tokens[r.id] = r.attributes;
      const pools = feed === "liquid" ? page.data.slice(0, 1) : page.data;
      for (const row of pools) {
        const links = row.relationships;
        const venue = links.dex.data.id;
        if (feed === "new_pools" && !VENUES[chain].some((v) => venue.startsWith(v))) continue;
        const tokenId = links.base_token.data.id;
        if (!tokenId.startsWith(chain + "_")) throw new Error("Unexpected network");
        const token = tokens[tokenId];
        const mint = identity(chain, token.address);
        const launched = chain === "solana" && VENUES[chain].some((v) => venue.startsWith(v)) && mint.endsWith("pump");
        if (!(launched || COINS[chain].has(token.coingecko_coin_id) || approved.has(`${chain}:${mint}`))) continue;
        const attrs = row.attributes;
        const address = identity(chain, attrs.address);
        if (seen.has(`${chain}:${address}`)) continue;
        seen.add(`${chain}:${address}`);
        const reserve = Number(attrs.reserve_in_usd);
        if (!finite(reserve) || reserve < 0) throw new Error("Invalid reserve");
        const liquidity = reserve / unit;
        const price = Number(attrs.base_token_price_usd);
        const volume = Number(attrs.volume_usd.h24);
        if (![price, volume, liquidity].every(finite) || price <= 0 || volume < 0) throw new Error("Invalid market data");
        if (feed !== "new_pools" && !liquidity) continue;
        const symbol = token.symbol;
        if (typeof symbol !== "string" || !symbol.trim()) throw new Error("Invalid symbol");
        const created = epoch(attrs.pool_created_at);
        const trades = (await get(`${SOURCE}/${chain}/pools/${address}/trades`)).data;
        if (!Array.isArray(trades)) throw new Error("Invalid trade list");
        const out = [];
        for (const t of trades) out.push(await trade(chain, t));
        rows.push({ chain, address, token: symbol, venue, created_at: created,
          observed_at: Math.ceil(Date.now() / 1000), liquidity, volume_h24: volume, price, trades: out });
      }
    }
  }
  return rows;
}

function pyDumps(value) {
  if (Array.isArray(value)) return "[" + value.map(pyDumps).join(", ") + "]";
  if (value && typeof value === "object") {
    return "{" + Object.keys(value).sort().map((k) => JSON.stringify(k) + ": " + pyDumps(value[k])).join(", ") + "}";
  }
  if (typeof value === "number" && !Number.isFinite(value)) throw new Error("Non-finite number");
  return JSON.stringify(value);
}

async function archive(env, scheduledMs) {
  const unit = Number(env.ARCHIVE_UNIT);
  if (!finite(unit) || unit <= 0) throw new Error("Invalid ARCHIVE_UNIT");
  const approved = new Set((env.MEME_TOKENS ?? "").split(/\s+/).filter(Boolean));
  const slot = Math.floor(scheduledMs / 1000 / 900) * 900;
  if (await env.ARCHIVE.head(`${slot}/pools.jsonl`)) return { slot, status: "already collected" };
  const rows = await collect(unit, approved);
  const body = rows.map((r) => pyDumps(r) + "\n").join("");
  const digest = await sha256hex(body);
  const put = await env.ARCHIVE.put(`${slot}/pools.jsonl`, body, {
    onlyIf: { etagDoesNotMatch: "*" },
    httpMetadata: { contentType: "application/x-ndjson" },
    customMetadata: { pools: String(rows.length), sha256: digest },
  });
  if (put === null) return { slot, status: "already collected" };
  await env.ARCHIVE.put(`${slot}/SHA256SUMS`, `${digest}  pools.jsonl\n`, {
    httpMetadata: { contentType: "text/plain" },
  });
  return { slot, status: "saved", pools: rows.length, bytes: new TextEncoder().encode(body).length, sha256: digest };
}

async function status(env) {
  const listed = await env.ARCHIVE.list({ limit: 1000, include: ["customMetadata"] });
  const slots = listed.objects.filter((o) => o.key.endsWith("/pools.jsonl"))
    .map((o) => ({ slot: Number(o.key.split("/")[0]), bytes: o.size, pools: Number(o.customMetadata?.pools ?? NaN), uploaded: o.uploaded }))
    .sort((a, b) => a.slot - b.slot);
  const gaps = [];
  for (let i = 1; i < slots.length; i++) {
    const missing = (slots[i].slot - slots[i - 1].slot) / 900 - 1;
    if (missing > 0) gaps.push({ after: slots[i - 1].slot, missing });
  }
  return { slots: slots.length, latest: slots.at(-1) ?? null, gaps, recent: slots.slice(-8) };
}

export default {
  async scheduled(event, env, ctx) {
    ctx.waitUntil(archive(env, event.scheduledTime).then((r) => console.log(JSON.stringify(r)),
      (e) => { console.error("archive failed", String(e)); throw e; }));
  },
  async fetch(request, env) {
    const url = new URL(request.url);
    if (request.method !== "GET" || (url.pathname !== "/" && url.pathname !== "/status")) return new Response("not found", { status: 404 });
    return Response.json(await status(env), { headers: { "cache-control": "no-store" } });
  },
};

export { collect, archive, pyDumps };
