# F-226 step 2: served 5m (cards.json) vs ClickHouse (ch.txt). Over = served trades > CH*1.10 and >= 2 more.
import json
T0=int(open('t0').read()); cards=json.load(open('cards.json')); ch={}
for l in open('ch.txt'):
    p=l.split(); ch[p[0]]=(int(p[1]),int(p[2]),float(p[3]),int(p[4]))
over=0; idle=0; idle_over=0
for m,c in cards.items():
    sb,ss=c.get('buy_count_5m') or 0,c.get('sell_count_5m') or 0
    cb,cs,cv,lt=ch.get(m[:8],(0,0,0.0,None))
    st,ct=sb+ss,cb+cs; o=st>ct*1.10 and st-ct>=2
    over+=o
    if lt and T0-lt>60 and st>0: idle+=1; idle_over+=o
    if o: print(m, f"served {sb}/{ss} vs CH {cb}/{cs}", f"idle {T0-lt if lt else '-'}s")
print(f"cards {len(cards)} over>10% {over}; idle>60s non-zero 5m {idle}, of which over {idle_over}")
