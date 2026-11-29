import json, time, urllib.request

URL = "https://rpc.mainnet.chain.robinhood.com"
_last = [0.0]
CALLS = [0]


def rpc(method, params, retries=4):
    """One JSON-RPC call, paced to under 8 calls a second."""
    for attempt in range(retries):
        dt = time.time() - _last[0]
        if dt < 0.13:
            time.sleep(0.13 - dt)
        _last[0] = time.time()
        CALLS[0] += 1
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
        req = urllib.request.Request(
            URL,
            data=body,
            headers={"Content-Type": "application/json", "User-Agent": "Mozilla/5.0 (compatible; generic-client)"},
        )
        try:
            with urllib.request.urlopen(req, timeout=90) as r:
                j = json.loads(r.read())
        except Exception as e:  # network error: back off and retry
            if attempt == retries - 1:
                return None, {"message": "transport: %s" % type(e).__name__}
            time.sleep(2 * (attempt + 1))
            continue
        if "error" in j:
            return None, j["error"]
        return j["result"], None
    return None, {"message": "retries"}
