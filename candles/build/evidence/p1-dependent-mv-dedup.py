import sys
sys.argv=[sys.argv[0], '/home/anand/TrenchersAI/st-wt-candle-repair/migrations/clickhouse/0179_candle_repair_stage.sql']
src=open('proof.py').read()
cut=src.index('# ---------------------------------------------------------------- 2. ledger + fence')
exec(compile(src[:cut], 'proof', 'exec'))
DEP = dict(insert_deduplicate=1, deduplicate_blocks_in_dependent_materialized_views=1, max_query_size=4194304)
def swap2(token):
    for t in ["candles_1m", "candles_q_1m", "candles_usd_1m", "candles_1s", "candles_q_1s", "candles_usd_1s"]:
        q(delete_sql(t))
    for t, sfx in [("candles_1s", ""), ("candles_q_1s", ":quote"), ("candles_usd_1s", ":usd")]:
        q(publish_sql(t), insert_deduplication_token=token + sfx, **DEP)
def A_all(): return {k: v.get(A) for k, v in snapshot().items()}
swap2("tok:1")
print("first copy      ", A_all())
for t, sfx in [("candles_1s", ""), ("candles_q_1s", ":quote"), ("candles_usd_1s", ":usd")]:
    q(publish_sql(t), insert_deduplication_token="tok:1" + sfx, **DEP)
print("retry same token", A_all())
swap2("tok:2")
print("resume new token", A_all())
swap2("tok:2")
print("old token after delete (trap)", A_all())
swap2("tok:3")
print("fresh token again", A_all())
