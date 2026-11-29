import re,sys,collections
tag=sys.argv[1]
ip={}
for l in open('podips.txt'):
    p=l.split()
    if len(p)>=2 and re.match(r'\d+\.',p[1]):
        n=re.sub(r'-[0-9a-f]{8,10}-[a-z0-9]{5}$','',p[0]); n=re.sub(r'-[a-z0-9]{5}$','',n) if n==p[0] else n
        ip[p[1]]=n
agg=collections.defaultdict(lambda:collections.Counter())
rows=[]
for l in open(f'{tag}.clients.txt'):
    d=dict(x.split('=',1) for x in l.split() if '=' in x)
    if 'addr' not in d: continue
    host=d['addr'].rsplit(':',1)[0]
    svc=ip.get(host,'?'+host)
    a=agg[svc]
    a['conns']+=1
    if d['flags']=='P' or int(d['sub'])>0 or int(d['psub'])>0: a['pubsub_conns']+=1
    a['subs']+=int(d['sub']); a['psubs']+=int(d['psub'])
    a['omem']+=int(d['omem']); a['maxomem']=max(a['maxomem'],int(d['omem']))
    a['qbuf']+=int(d['qbuf']); a['totmem']+=int(d['tot-mem'])
    a['maxage']=max(a['maxage'],int(d['age']))
    a['blocked']+= 1 if 'b' in d['flags'] else 0
    a['cmd_'+d['cmd']]+=1
print(tag)
for s,a in sorted(agg.items()):
    cm={k[4:]:v for k,v in a.items() if k.startswith('cmd_')}
    print(f"{s:34} conns={a['conns']:3} pubsub={a['pubsub_conns']:3} subs={a['subs']:3} psubs={a['psubs']} omem_sum={a['omem']} omem_max={a['maxomem']} qbuf_sum={a['qbuf']} totmem={a['totmem']} blocked={a['blocked']} maxage={a['maxage']} cmds={cm}")
