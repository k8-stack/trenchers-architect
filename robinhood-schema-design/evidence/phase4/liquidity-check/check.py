#!/usr/bin/env python3
"""Reads one Pons V2 token's curve from the public Robinhood Chain RPC and compares candidate
'liquidity in dollars' definitions with the figure Axiom displayed for the same token.
Read-only JSON-RPC calls. Token and Axiom figures come from a screenshot supplied by Anand."""
import json, sys, urllib.request
RPC = "https://rpc.mainnet.chain.robinhood.com"
FACTORY = "0x7ed598bcef8bd9edd8c97a195c6d13f40801ec7e"
LAUNCH = "0x8d4aad4953d0ca700d468f3753aa14432d1b35b43ec6409f051fb6aa43a89607"
BUY = "0xec36bf571f136799e8dc0b0b8bea4b04d8bd3d43de838aab0d5fc21d4cbfc455"
SELL = "0x8113d738abdcb6b38357e9d53a54a7157861a09031b453651f0fe7fe151f59df"
TOKEN = sys.argv[1].lower()
ETH_USD = float(sys.argv[2])
def rpc(method, params):
    req = urllib.request.Request(RPC, json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode(), {"content-type": "application/json", "user-agent": "curl/8.5.0"})
    r = json.load(urllib.request.urlopen(req, timeout=30))
    if "error" in r: raise SystemExit(f"{method}: {r['error']}")
    return r["result"]
head = int(rpc("eth_blockNumber", []), 16)
logs = rpc("eth_getLogs", [{"address": FACTORY, "topics": [LAUNCH, "0x" + "0" * 24 + TOKEN[2:]], "fromBlock": hex(head - 2_000_000), "toBlock": "latest"}])
if not logs: raise SystemExit("no TokenLaunched log found in the last 2,000,000 blocks")
L = logs[0]; curve = "0x" + L["topics"][2][26:]; d = L["data"][2:]
pair = "0x" + d[24:64]; threshold = int(d[128:192], 16)
print("token", TOKEN); print("curve", curve); print("launch_block", int(L["blockNumber"], 16)); print("pair_token", pair, "(zero = native ETH)"); print("graduation_threshold_wei", threshold, "=", threshold / 1e18, "ETH")
res = rpc("eth_call", [{"to": curve, "data": "0x0902f1ac"}, "latest"])[2:]
words = [int(res[i:i + 64], 16) for i in range(0, len(res), 64)]
print("getReserves words", words)
q, t = words[0], words[1]
real = int(rpc("eth_getBalance", [curve, "latest"]), 16)
supply = int(rpc("eth_call", [{"to": TOKEN, "data": "0x18160ddd"}, "latest"]), 16)
trades = rpc("eth_getLogs", [{"address": curve, "fromBlock": L["blockNumber"], "toBlock": "latest"}])
nb = sum(1 for x in trades if x["topics"][0] == BUY); ns = sum(1 for x in trades if x["topics"][0] == SELL)
print("curve logs", len(trades), "buys", nb, "sells", ns)
print("head_block", head)
print("quote_reserve_wei (getReserves word 0)", q, "=", q / 1e18, "ETH")
print("token_reserve_raw (getReserves word 1)", t, "=", t / 1e18, "tokens")
print("curve native balance wei (real ETH held)", real, "=", real / 1e18, "ETH")
print("total supply", supply / 1e18)
price_eth = q / t
print("price ETH per token", price_eth, " USD", price_eth * ETH_USD, " market cap USD", price_eth * ETH_USD * supply / 1e18)
print("--- candidate liquidity figures in USD at ETH =", ETH_USD)
print("A real ETH held by the curve            ", round(real / 1e18 * ETH_USD, 2))
print("B quote reserve incl. virtual, one side  ", round(q / 1e18 * ETH_USD, 2))
print("C two-sided: 2 x quote reserve           ", round(2 * q / 1e18 * ETH_USD, 2))
print("D token side only: token reserve x price ", round(t / 1e18 * price_eth * ETH_USD, 2))
