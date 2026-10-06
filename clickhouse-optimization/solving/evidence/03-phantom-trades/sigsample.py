import csv,json,random,time,collections
from rpc import rpc
E='/home/anand/TrenchersAI/architect/clickhouse-optimization/solving/evidence/03-phantom-trades/'
kp={r['signature'] for r in json.load(open(E+'42-kept-phantom-pairs.json'))}
allpairs={r['signature'] for r in csv.DictReader(open(E+'41-fork-pairs-kept1.tsv'),delimiter='\t')}
tw={r['signature'] for r in csv.DictReader(open(E+'33-twins-of-phantoms.tsv'),delimiter='\t')}
ph={r['signature'] for r in csv.DictReader(open(E+'32-phantom-rows.tsv'),delimiter='\t')}
F=E+'35-phantom-sig-statuses-public-rpc.json'
done=json.load(open(F))
noled=sorted(ph-allpairs)
lost=sorted(kp-tw)
random.seed(7)
groups={'no_ledger_random250':random.sample(noled,250),'kept_phantom_no_twin_all':lost}
for g,sigs in groups.items():
    todo=[s for s in sigs if s not in done]
    for i in range(0,len(todo),32):
        ch=todo[i:i+32]
        v=rpc('getSignatureStatuses',[ch,{'searchTransactionHistory':True}])['value']
        for s,x in zip(ch,v): done[s]=x
        json.dump(done,open(F,'w'))
    c=collections.Counter()
    for s in sigs:
        x=done[s]; c['never_landed' if not x else ('landed_failed_tx' if x.get('err') else 'landed_ok')]+=1
    print(g,len(sigs),dict(c),flush=True)
