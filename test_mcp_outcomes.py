import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from whale_mcp import WhaleMcpClient, WhaleStdioClient


def tool_error(outcome):
    text = json.dumps({"error": "transport details", "outcome": outcome})
    return 200, json.dumps({"result": {"isError": True, "content": [{"type": "text", "text": text}]}})


class OutcomeTests(unittest.TestCase):
    def test_http_lookup_keeps_original_sender(self):
        calls = []
        outcome = {"chainKey": "solana", "tx": "signature", "state": "reverted"}

        def request(method, url, body, headers):
            calls.append(body["params"])
            text = json.dumps({"outcome": outcome})
            return 200, json.dumps({"result": {"content": [{"type": "text", "text": text}]}})

        client = WhaleMcpClient("https://example.invalid", request_fn=request)
        self.assertEqual(client.verify_tx("solana", "signature", "sender"), {"outcome": outcome})
        self.assertEqual(calls, [{"name": "verify_tx", "arguments": {
            "chainKey": "solana", "tx": "signature", "address": "sender"}}])

    def test_stdio_lookup_omits_unset_address(self):
        script = """
import json, sys
request = json.loads(sys.stdin.readline())
content = [{"type": "text", "text": json.dumps(request["params"])}]
print(json.dumps({"id": request["id"], "result": {"content": content}}))
"""
        client = WhaleStdioClient([sys.executable, "-I", "-c", script])
        self.addCleanup(client.close)
        self.assertEqual(client.verify_tx("solana", "signature"), {
            "name": "verify_tx", "arguments": {"chainKey": "solana", "tx": "signature"}})

    def test_tool_error_retains_only_delayed_identity(self):
        outcome = {"chainKey": "solana", "tx": "signature", "state": "delayed"}
        client = WhaleMcpClient("https://example.invalid", request_fn=lambda *args: tool_error(outcome))
        self.assertEqual(client.swap({}), {"status": "error", "outcome": outcome})
        outcome["state"] = "confirmed"
        with self.assertRaises(RuntimeError):
            client.swap({})


if __name__ == "__main__":
    unittest.main()
