from rpc import rpc
import json,time
tip=rpc('getSlot',[{'commitment':'finalized'}])
end=tip-200
start=end-1_800_000
sk=[]
s=start
while s<=end:
    e=min(s+19_999,end)
    b=set(rpc('getBlocks',[s,e,{'commitment':'finalized'}]))
    sk+= [x for x in range(s,e+1) if x not in b]
    s=e+1; time.sleep(0.2); print(s,len(sk),flush=True)
json.dump({"start":start,"end":end,"tip":tip,"skipped":sk},open("skipped.json","w"))
print(start,end,len(sk))
