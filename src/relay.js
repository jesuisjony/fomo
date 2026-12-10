import { IO } from "./common.js";
import { evmLookup } from "./evm.js";
import { fetchJson, getJson } from "./prices.js";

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
export async function relayLookup(row, env = {}, io = IO) {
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
