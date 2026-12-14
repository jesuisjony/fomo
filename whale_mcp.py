import json, os, select, shlex, subprocess
from time import monotonic
from common import req

MCP_PROTOCOL_VERSION = "2025-06-18"

def _parse_mcp_body(body):
    text = (body or "").strip()
    if text.startswith("{"): return json.loads(text)
    for line in text.splitlines():
        if line.startswith("data:") and line[5:].strip().startswith("{"): return json.loads(line[5:].strip())
    raise ValueError("no JSON payload in MCP response")

def _unwrap_mcp_result(data, safe=str):
    if isinstance(data, dict) and data.get("error"): raise RuntimeError(safe(f"whale mcp rpc error: {data['error']}"))
    result = data.get("result") if isinstance(data, dict) else None
    if not isinstance(result, dict): raise RuntimeError("whale mcp missing result")
    text = next((c.get("text") for c in (result.get("content") or []) if isinstance(c, dict) and c.get("type") == "text" and isinstance(c.get("text"), str)), None)
    if result.get("isError"):
        try: detail = json.loads(text or "{}")
        except ValueError: detail = None
        outcome = detail.get("outcome") if isinstance(detail, dict) else None
        if isinstance(outcome, dict) and outcome.get("state") == "delayed":
            return {"status": "error", "outcome": {k: outcome.get(k) for k in ("chainKey", "tx", "state")}}
        raise RuntimeError(safe(f"whale mcp tool error: {text or result}"))
    if text is None: raise RuntimeError("whale mcp missing text content")
    try: return json.loads(text)
    except ValueError as e: raise RuntimeError(safe(f"whale mcp invalid tool JSON: {e}"))

def _tool_rpc(req_id, name, arguments):
    return {"jsonrpc": "2.0", "id": req_id, "method": "tools/call", "params": {"name": name, "arguments": arguments}}

class _WhaleTools:
    def swap(self, command):
        return self._call("swap", command)

    def verify_tx(self, chain, tx, address=None):
        arguments = {"chainKey": chain, "tx": tx}
        if address is not None: arguments["address"] = address
        return self._call("verify_tx", arguments)

class WhaleMcpClient(_WhaleTools):
    def __init__(self, url, api_key=None, request_fn=None):
        base = str(url).rstrip("/")
        self.url, self.api_key, self._req, self._id = (base if base.endswith("/mcp") else base + "/mcp"), api_key, request_fn or req, 0
    def _safe(self, text):
        return str(text).replace(self.api_key, "[REDACTED]") if self.api_key else str(text)
    def _call(self, name, arguments):
        self._id += 1
        headers = {"Accept": "application/json, text/event-stream", "mcp-protocol-version": MCP_PROTOCOL_VERSION}
        if self.api_key: headers["Authorization"] = f"Bearer {self.api_key}"
        status, body = self._req("POST", self.url, _tool_rpc(self._id, name, arguments), headers)
        if status != 200: raise RuntimeError(self._safe(f"whale mcp HTTP {status}: {str(body)[:200]}"))
        try: data = _parse_mcp_body(body)
        except ValueError as e: raise RuntimeError(self._safe(f"whale mcp invalid JSON: {e}"))
        return _unwrap_mcp_result(data, self._safe)

class WhaleStdioClient(_WhaleTools):
    def __init__(self, cmd, env=None, timeout=30):
        self._proc, self.timeout = None, timeout
        self.argv, self.env, self._id = (shlex.split(cmd) if isinstance(cmd, str) else list(cmd)), env, 0
    def _run_env(self):
        if self.env is not None: return self.env
        env = dict(os.environ)
        if not env.get("WHALE_GATEWAY_URL"): env.pop("WHALE_API_KEY", None)
        return env
    def close(self):
        proc, self._proc = self._proc, None
        if proc is None: return
        proc.stdin.close()
        proc.stdout.close()
        try: proc.wait(timeout=1)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()

    def _exchange(self, proc, request):
        deadline = monotonic() + self.timeout
        pending = memoryview((json.dumps(request) + "\n").encode())
        response = bytearray()
        while True:
            remaining = deadline - monotonic()
            if remaining <= 0: raise TimeoutError("whale mcp stdio timeout")
            readable, writable, _ = select.select([proc.stdout], [proc.stdin] if pending else [], [], remaining)
            if writable:
                pending = pending[os.write(proc.stdin.fileno(), pending[:select.PIPE_BUF]):]
            if readable:
                chunk = os.read(proc.stdout.fileno(), 65536)
                if not chunk: raise EOFError
                response.extend(chunk)
                while b"\n" in response:
                    line, _, response = response.partition(b"\n")
                    try: msg = json.loads(line)
                    except ValueError: continue
                    if isinstance(msg, dict) and msg.get("id") == request["id"]: return msg

    def _call(self, name, arguments):
        if self._proc is None or self._proc.poll() is not None:
            self.close()
            self._proc = subprocess.Popen(self.argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                          stderr=subprocess.DEVNULL, env=self._run_env())
        self._id += 1
        try:
            msg = self._exchange(self._proc, _tool_rpc(self._id, name, arguments))
        except (EOFError, OSError) as e:
            self.close()
            if isinstance(e, TimeoutError): raise
            raise RuntimeError("whale mcp stdio disconnected") from e
        return _unwrap_mcp_result(msg)
