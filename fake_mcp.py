import json, sys

with open(sys.argv[1], "a") as events:
    print("start", file=events, flush=True)
    for line in sys.stdin:
        request = json.loads(line)
        assert request["method"] == "tools/call" and request["params"]["name"] == "swap"
        command = request["params"]["arguments"]
        key = command["idempotencyKey"]
        print(key, file=events, flush=True)
        if key == "fomo:crash":
            sys.exit(1)
        if key == "fomo:skip":
            result = {"status": "skipped", "reason": "no route"}
        else:
            output = "30000000" if key == "fomo:exit" else "100000000"
            result = {"status": "paper_fill", "fill": {"sell": {"amount": command["sellAmount"]}, "buy": {"amount": output}}}
        content = [{"type": "text", "text": json.dumps(result)}]
        print(json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": {"content": content}}), flush=True)
    print("closed", file=events)
