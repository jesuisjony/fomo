#!/usr/bin/env python3
import hashlib, json, os, re, sys
from common import HERE, setting

ver = sys.argv[1] if len(sys.argv) > 1 else "1"
worker_version = sys.argv[2] if len(sys.argv) > 2 and not sys.argv[2].startswith("--") else "v10s"
with open(os.path.join(HERE, "worker.js")) as f:
    src = f.read()
src = re.sub(r"^export \{[^}]*\};\s*$", "", src, flags=re.M).replace("export const SHADOW_DDL", "const SHADOW_DDL")
assert "export {" not in src and "export const" not in src and src.count("export default") == 1


def amount(name):
    v = setting(name)
    try:
        ok = float(v) >= 0
    except ValueError:
        ok = False
    if not ok:
        sys.exit(f"setting {name} must be a non-negative number")
    return v


plain = {"HOOK_PATH": setting("HOOK_PATH"), "ADMIN_TOKEN_SHA256": hashlib.sha256(setting("ADMIN_TOKEN").encode()).hexdigest(),
         "WATCH_WALLETS": setting("WATCH_WALLETS"), "WATCH_TOKEN_ACCOUNTS": setting("WATCH_TOKEN_ACCOUNTS"),
         "SKIP_FEE_SIGNERS": setting("SKIP_FEE_SIGNERS", False) or "[]", "RELAY_PROGRAMS": setting("RELAY_PROGRAMS", False) or "[]",
         "RELAY_SOLVERS": setting("RELAY_SOLVERS", False) or "[]", "DUST_USD": amount("DUST_USD"),
         "DUST_SOL_LAMPORTS": amount("DUST_SOL_LAMPORTS"), "LABELS": setting("LABELS", False) or "{}",
         "FORWARD_UNTIL": setting("FORWARD_UNTIL", False) or "", "MIN_TRADE_USD": setting("MIN_TRADE_USD", False) or "{}",
         "TRADER_MODES": setting("TRADER_MODES", False) or "{}", "FORWARD_ENABLED": (setting("FORWARD_ENABLED", False) or "false").lower(),
         "WORKER_VERSION": worker_version, "RELAY_EVM_WALLETS": setting("RELAY_EVM_WALLETS", False) or "{}"}
if setting("SOL_USD", False):
    plain["SOL_USD"] = amount("SOL_USD")
bindings = [{"type": "d1", "name": "DB", "id": setting("D1_DATABASE_ID")}] + [{"type": "plain_text", "name": k, "text": v} for k, v in plain.items()]
metadata = {"main_module": "worker.js", "compatibility_date": "2025-09-01", "keep_bindings": ["secret_text"], "bindings": bindings,
            "observability": {"enabled": True, "head_sampling_rate": 1}}
name = setting("WORKER_NAME")
create_enc = "--create-enc-key" in sys.argv
js = f"""async () => {{
  const NAME = {json.dumps(name)};
  const CREATE_ENC_KEY = {json.dumps(create_enc)};
  const src = {json.dumps(src)};
  const metadata = {json.dumps(metadata)};
  const base = `/accounts/${{accountId}}/workers/scripts/${{NAME}}`;
  const b = "F" + Date.now();
  const body = ["--"+b, 'Content-Disposition: form-data; name="metadata"', "Content-Type: application/json", "", JSON.stringify(metadata),
    "--"+b, 'Content-Disposition: form-data; name="worker.js"; filename="worker.js"', "Content-Type: application/javascript+module", "", src, "--"+b+"--"].join("\\r\\n");
  const up = await cloudflare.request({{ method: "PUT", path: base, body, headers: {{ "Content-Type": "multipart/form-data; boundary="+b }} }});
  if (!up.success) return {{ upload: up.errors }};
  const secs = ((await cloudflare.request({{ method: "GET", path: base + "/secrets" }})).result || []).map(s => s.name);
  let enc = secs.includes("CONFIG_ENC_KEY") ? "exists" : "MISSING (not created)";
  if (!secs.includes("CONFIG_ENC_KEY") && CREATE_ENC_KEY) {{
    const raw = crypto.getRandomValues(new Uint8Array(32));
    const r = await cloudflare.request({{ method: "PUT", path: base + "/secrets", body: {{ name: "CONFIG_ENC_KEY", text: btoa(String.fromCharCode(...raw)), type: "secret_text" }} }});
    enc = r.success ? "created" : r.errors;
  }}
  const sub = await cloudflare.request({{ method: "POST", path: base + "/subdomain", body: {{ enabled: true, previews_enabled: false }} }});
  const s = await cloudflare.request({{ method: "GET", path: base + "/settings" }});
  const dep = await cloudflare.request({{ method: "GET", path: base + "/deployments" }});
  return {{ etag: up.result && up.result.etag, deployment: ((dep.result && dep.result.deployments) || [])[0], enc, workers_dev: sub.success ? sub.result : sub.errors,
           bindings: ((s.result && s.result.bindings) || []).map(x => x.name + ":" + x.type) }};
}}
"""
with open(os.path.join(HERE, f"deploy-v{ver}.js"), "w") as f:
    f.write(js)
print(f"wrote deploy-v{ver}.js ({len(js)} bytes)")
