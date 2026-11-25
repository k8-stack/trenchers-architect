#!/usr/bin/env python3
"""Checks the proposed curve reserve accounting on one real Pons V2 curve: do the decoded trade
events alone reproduce the reserves the contract reports? Read-only RPC."""
import json, sys, urllib.request
RPC = "https://rpc.mainnet.chain.robinhood.com"
BUY = "0xec36bf571f136799e8dc0b0b8bea4b04d8bd3d43de838aab0d5fc21d4cbfc455"
SELL = "0x8113d738abdcb6b38357e9d53a54a7157861a09031b453651f0fe7fe151f59df"
curve, from_block = sys.argv[1], sys.argv[2]
def rpc(m, p):
    req = urllib.request.Request(RPC, json.dumps({"jsonrpc": "2.0", "id": 1, "method": m, "params": p}).encode(), {"content-type": "application/json", "user-agent": "curl/8.5.0"})
    return json.load(urllib.request.urlopen(req, timeout=30))["result"]
logs = rpc("eth_getLogs", [{"address": curve, "fromBlock": hex(int(from_block)), "toBlock": "latest"}])
res = rpc("eth_call", [{"to": curve, "data": "0x0902f1ac"}, "latest"])[2:]
q_now, t_now = int(res[0:64], 16), int(res[64:128], 16)
real = int(rpc("eth_getBalance", [curve, "latest"]), 16)
dq_gross = dq_fee = dq_w3 = dt = 0
for l in logs:
    w = [int(l["data"][2:][i:i + 64], 16) for i in range(0, len(l["data"]) - 2, 64)]
    name = {BUY: "CurveBuy", SELL: "CurveSell"}.get(l["topics"][0], "other " + l["topics"][0][:10])
    print(int(l["blockNumber"], 16), int(l["logIndex"], 16), name, "topics", len(l["topics"]), "words", w)
    if l["topics"][0] == BUY:
        dq_gross += w[0]; dt -= w[1]; dq_fee += w[2]; dq_w3 += w[3]
    elif l["topics"][0] == SELL:
        dq_gross -= w[1]; dt += w[0]; dq_fee += w[2]; dq_w3 += w[3]
print("sum gross quote in (wei)         ", dq_gross)
print("sum fee (word 2)                 ", dq_fee)
print("sum word 3                       ", dq_w3)
print("sum tokens out (raw)             ", -dt)
print("contract quote reserve now       ", q_now)
print("contract token reserve now       ", t_now)
print("real ETH held by the curve       ", real)
print("implied initial quote reserve if delta = gross - fee        :", q_now - (dq_gross - dq_fee))
print("implied initial quote reserve if delta = gross - fee - word3:", q_now - (dq_gross - dq_fee - dq_w3))
print("implied initial token reserve                               :", t_now - dt)
print("gross - fee        =", dq_gross - dq_fee, " gross - fee - word3 =", dq_gross - dq_fee - dq_w3, " gross - word3 =", dq_gross - dq_w3)
