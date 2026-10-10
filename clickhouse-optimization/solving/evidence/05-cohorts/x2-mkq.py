import sys
# usage: mkq.py <ref.tsv> <A> <B> <day0> <day1> <kind: blocks|buys> [estimate]
ref=[l.rstrip('\n').split('\t') for l in open(sys.argv[1])]
A,B,d0,d1,kind=sys.argv[2:7]; est=len(sys.argv)>7
L=','.join("'%s'"%r[0] for r in ref)
ms='['+','.join("'%s'"%r[0] for r in ref)+']'
vs='['+','.join("'%s'"%r[3] for r in ref)+']'
ss='['+','.join("toUInt64(%s)"%r[1] for r in ref)+']'
cv="transform(mint, %s, %s, '')"%(ms,vs)
tb=f"block_time >= '{d0}' AND block_time < '{d1}'"
if kind=='blocks':
    inner=(f"SELECT mint, slot, signature, trader, side, venue, 0 AS src FROM pulse.trades WHERE slot BETWEEN {A} AND {B} AND {tb} AND mint IN ({L}) "
           f"UNION ALL SELECT mint, slot, signature, trader, side, venue, 1 AS src FROM pulse.trades_unpriced WHERE reason IN ('dust','exotic_quote') AND venue NOT IN ('pumpswap','send.fun') AND mint IN ({L}) AND slot BETWEEN {A} AND {B} AND {tb}")
    q=(f"SELECT mint, slot, uniqExact(signature) AS txs_all, uniqExactIf(signature, venue = cv) AS txs_v, groupUniqArrayIf(trader, side = 'buy' AND trader != '') AS b_all, "
       f"groupUniqArrayIf(trader, side = 'buy' AND trader != '' AND venue = cv) AS b_v, countIf(src = 1) AS n_unpriced, groupUniqArray(venue) AS venues "
       f"FROM (SELECT *, {cv} AS cv FROM ({inner})) GROUP BY mint, slot HAVING (txs_all >= 4 AND notEmpty(b_all)) OR (txs_v >= 4 AND notEmpty(b_v)) ORDER BY mint, slot")
    if est: q=f"EXPLAIN ESTIMATE SELECT mint, slot, signature, trader, side, venue FROM pulse.trades WHERE slot BETWEEN {A} AND {B} AND {tb} AND mint IN ({L})"
else:
    sl=f"transform(mint, {ms}, {ss}, toUInt64(0))"
    inner=(f"SELECT mint, slot, trader, venue, 0 AS src FROM pulse.trades WHERE slot BETWEEN {A} AND {B} AND {tb} AND side = 'buy' AND mint IN ({L}) "
           f"UNION ALL SELECT mint, slot, trader, venue, 1 AS src FROM pulse.trades_unpriced WHERE reason IN ('dust','exotic_quote') AND side = 'buy' AND venue NOT IN ('pumpswap','send.fun') AND mint IN ({L}) AND slot BETWEEN {A} AND {B} AND {tb}")
    q=f"SELECT mint, slot, trader, venue, src FROM ({inner}) WHERE slot <= {sl} + 5 AND slot >= {sl} ORDER BY mint, slot"
    if est: q=f"EXPLAIN ESTIMATE SELECT mint, slot, trader FROM pulse.trades WHERE slot BETWEEN {A} AND {B} AND {tb} AND side = 'buy' AND mint IN ({L})"
print(q)
