import json, io, contextlib
from collections import Counter, defaultdict
with contextlib.redirect_stdout(io.StringIO()):
    import analyze as A
import rpc
rr=[]
import glob
for f in ["data/days.jsonl"]+glob.glob("data/run_*.jsonl"):
    for l in open(f):
        r=json.loads(l)
        if "ts" in r and r["n"]>=A.SW: rr.append(r)
sw=[(r["n"],s) for r in rr for s in r["swaps"]]
tot=len(sw)
byto=defaultdict(lambda:{"swaps":0,"txs":set(),"rec_to":0,"fromset":set(),"kinds":Counter()})
for n,s in sw:
    d=byto[s[5]]; d["swaps"]+=1; d["txs"].add((n,s[6])); d["fromset"].add(s[4]); d["kinds"][s[0]]+=1
    if s[0] in("v2","v3","aero") and ("0x"+s[3][-40:])==s[5]: d["rec_to"]+=1
top=sorted(byto.items(),key=lambda x:-x[1]["swaps"])[:14]
out=[]
for a,d in top:
    r=rpc.call("eth_getCode",[a,"latest"],only=rpc.FALLBACK)
    size=(len(r.get("result","0x"))-2)//2 if "result" in r else None
    row={"to":a,"share_swaps":d["swaps"]/tot,"swaps_per_tx":d["swaps"]/len(d["txs"]),"distinct_senders":len(d["fromset"]),"recipient_is_this_contract":d["rec_to"]/d["swaps"],"code_bytes":size,"kinds":dict(d["kinds"])}
    out.append(row); print(row)
json.dump(out,open("data/top_to.json","w"),indent=1)
