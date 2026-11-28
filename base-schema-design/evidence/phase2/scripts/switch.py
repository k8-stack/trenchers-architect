import rpc, json
def ts(n): return int(rpc.block(n,False,only=rpc.FALLBACK)["result"]["timestamp"],16)
# find first block where (ts(n+100)-ts(n))/100 < 1.0 (0.2 s regime) between 53.4M and 53.9M
lo,hi=53480527,53800000
def slope(n): return (ts(n+100)-ts(n))/100
while hi-lo>50:
    m=(lo+hi)//2
    if slope(m)>1.0: lo=m
    else: hi=m
print("switch near",lo,hi)
# refine: per-block deltas
rows=[]
for n in range(lo-5,hi+5): rows.append((n,ts(n)))
out=[]
for (a,ta),(b,tb) in zip(rows,rows[1:]): out.append((b,tb-ta))
first=[b for b,d in out if d<1 and b>lo-5]
res={"lo":lo,"hi":hi,"deltas":out}
sw=None
for b,d in out:
    if d<1: sw=b; break
res["first_fast_block"]=sw; res["ts_at"]=dict(rows).get(sw)
json.dump(res,open("data/switch.json","w"))
print(res["first_fast_block"],res["ts_at"],out[:3],out[-3:])
