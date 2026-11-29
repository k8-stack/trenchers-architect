from rpc import *
h=head(); print("head",h)
for u in URLS:
    print("==",u)
    r=call("eth_blockNumber",[],[u]); print(r.get("result"),r.get("error"),round(r["ms"]))
    r=call("eth_getBlockReceipts",[hex(h-100)],[u]); 
    print("receipts", (len(r["result"]) if "result" in r and r["result"] else r.get("error")), r["bytes"], round(r["ms"]))
    for span in (100,1000,10000,50000):
        r=call("eth_getLogs",[{"fromBlock":hex(h-5000-span),"toBlock":hex(h-5000),"topics":["0xd78ad95fa46c994b6551d0da85fc275fe613ce37657fb8d5e3d130840159d822"]}],[u],retries=2)
        print(" getLogs span",span,(len(r["result"]) if "result" in r else r.get("error")),r["bytes"],round(r["ms"]))
    r=call("eth_getBlockByNumber",["safe",False],[u]); print("safe",int(r["result"]["number"],16) if "result" in r and r["result"] else r.get("error"))
    r=call("eth_getBlockByNumber",["finalized",False],[u]); print("fin",int(r["result"]["number"],16) if "result" in r and r["result"] else r.get("error"))
    r=call("eth_getBlockByNumber",[hex(1000000),False],[u]); print("old block", (r["result"]["timestamp"] if r.get("result") else r.get("error")))
    r=call("eth_getBlockReceipts",[hex(1000000)],[u],retries=2); print("old receipts", (len(r["result"]) if r.get("result") is not None else r.get("error")))
print(STATS)
