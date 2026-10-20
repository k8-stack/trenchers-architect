import re, urllib.request, urllib.parse, sys
URL="http://localhost:18124/"
def q(sql, **s):
    url = URL + ("?" + urllib.parse.urlencode({k: str(v) for k, v in s.items()}) if s else "")
    try:
        return urllib.request.urlopen(urllib.request.Request(url, data=sql.encode()), timeout=300).read().decode()
    except urllib.error.HTTPError as e:
        raise SystemExit(e.read().decode()[:400])
def ddl(n):
    s=open("/tmp/claude-1000/-home-anand-TrenchersAI/fb470376-2982-4629-9d7e-a950d2ba2252/scratchpad/chproof/ddl_%s.sql"%n).read().strip()
    s=re.sub(r" TTL toDateTime\(block_time\) \+ toIntervalDay\(60\) TO VOLUME 'cold'","",s)
    s=s.replace("storage_policy = 'hot_cold', ","")
    s=re.sub(r" TTL ts \+ toIntervalDay\(\d+\)","",s)  # old test days must not TTL away
    return s
def mig(path):
    t="\n".join(l for l in open(path).read().splitlines() if not l.lstrip().startswith("--"))
    for st in [x.strip() for x in t.split(";") if x.strip()]: q(st)
q("DROP DATABASE IF EXISTS pulse SYNC"); q("CREATE DATABASE pulse")
for t in ["trades","candles_1s","candles_1m","candles_1s_mv","candles_1m_mv"]: q(ddl(t))
mig("/home/anand/TrenchersAI/st-wt-candle-recover/migrations/clickhouse/0105_candle_repair_queue.sql")
import calendar, datetime
def seed(mint, day, n, sol_usd=180., minute_offset=0, slot0=380000000):
    y,m,d=int(day[:4]),int(day[4:6]),int(day[6:])
    t0=calendar.timegm(datetime.datetime(y,m,d).timetuple())+minute_offset*60
    q(f"""INSERT INTO pulse.trades (block_time, slot, signature, event_index, mint, trader, creator, side, ix_name,
      sol_amount_lamports, token_amount_raw, token_decimals, token_decimals_known, fee_lamports, creator_fee_lamports,
      buyback_fee_lamports, is_mayhem, virtual_sol_reserves, virtual_token_reserves, real_sol_reserves, real_token_reserves,
      venue, sol_usd, pre_price_sol, post_price_sol, ohlc_main)
      SELECT toDateTime64({t0}, 3, 'UTC') + number * 2, {slot0} + number, concat('{mint}{day}{minute_offset}', toString(number)), 0, '{mint}', 't', 'c',
        if(number % 2 = 0, 'buy', 'sell'), 'buy', 100000000, 5000000000, 6, 1, 0, 0, 0, 0, 30000000000, 1000000000000000, 1000, 1000,
        'pump.fun', {sol_usd}, 0.00000003, 0.000000031, 2 FROM numbers({n})""")
# 10-10: K1 hole
for mm in ["MintK1a","MintK1b","MintK1c","MintK1d"]: seed(mm,"20261010",20)
q("ALTER TABLE pulse.candles_1m DELETE WHERE mint IN ('MintK1a','MintK1b') SETTINGS mutations_sync=2")
q("ALTER TABLE pulse.candles_1s DELETE WHERE mint IN ('MintK1a','MintK1b') SETTINGS mutations_sync=2")
V=1000*1024
q(f"""INSERT INTO pulse.candle_repair_queue (day, mint, reason, state, attempts, detail, ver) VALUES
 (20261010,'MintK1a','fold_parity','failed',5,'a statement kept failing: Code: 241',{V}),
 (20261010,'MintK1b','fold_parity','failed',5,'invalid key: the mint is not base58',{V}),
 (20261010,'MintK1c','fold_parity','done',0,'rebuilt and verified',{V}),
 (20261010,'MintK1d','fold_parity','failed',5,'candles_1m holds no partition for this day',{V}),
 (20261010,'MintK1c','fold_parity','queued',0,'',{V-1})""")
# 10-16: K2 view skipped in 17:56 for two mints
for mm in ["MintK2a","MintK2b","MintK2c"]: seed(mm,"20261016",10, minute_offset=600)
q("DETACH TABLE pulse.candles_1s_mv")
seed("MintK2a","20261016",7, minute_offset=17*60+56, slot0=390000000)
seed("MintK2b","20261016",3, minute_offset=17*60+56, slot0=390100000)
q("ATTACH TABLE pulse.candles_1s_mv")
# 10-18: K3 sol_usd = 0
seed("MintK3a","20261018",15, sol_usd=0.)
seed("MintK3b","20261018",15)
print("seeded")
