"""Builds evidence/sql_audit_fragment.md: every measured wallet tracker statement, with its source
location, purpose, real SQL text and production measurements. The purpose and problem notes are the
analyst's, from the code traces in this folder and in ../evidence/phase2 and ../evidence/phase3."""
import csv,re
csv.field_size_limit(10**9)
E='evidence/'
def rd(f): return list(csv.DictReader(open(E+f),delimiter='\t'))
st=rd('wt_statements_6d.tsv'); loc={x.split('\t')[0]:x.strip().split('\t')[1] for x in open(E+'wt_statement_locations.tsv')}
sql={}
for x in rd('wt_statement_sql.tsv'):
    if x['stmt'] not in sql: sql[x['stmt']]=x
def unesc(s): return s.replace("\\'","'").replace("\\\\","\\")
def mask(q):
    q=unesc(q)
    q=re.sub(r"'[1-9A-HJ-NP-Za-km-z]{80,90}'","'<signature>'",q)
    q=re.sub(r"'[1-9A-HJ-NP-Za-km-z]{32,44}'","'<wallet>'",q)
    q=re.sub(r"'[1-9A-HJ-NP-Za-km-z]{32,44}/(\d+)/(\d+)'","'<wallet>/<slot>/<base>'",q)
    q=re.sub(r"(\[)('<[a-z]+>'(, )?){4,}","[<list of N>, ",q)
    q=re.sub(r"_CAST\(\[(\d+(, )?){6,}\]","_CAST([<list of N slots>]",q)
    q=re.sub(r"('<signature>'(, )?){3,}","<list of N signatures>",q)
    return q
# name: (purpose, trigger / caller, role)
P={
'raw_tx_wallet':("Read the next 1,000 archived raw transactions of one wallet, to re-parse them","Re-parse job, one call per page (`history/rederive.rs:477`)","walker"),
'card_heads':("Read a wallet's stored summary head, all 43 columns","Before every summary write (`store/card_ch.rs:1112`); summary reads; the card seed sweep in batches of 256","writer, API, walker"),
'fold_wallet_tx_page':("Read one height range of a wallet's transactions","Paged fold, checkpoint lineage build, and the stored-identity read of a re-parse page","walker, API"),
'fold_legs_page':("Read the same height range of the wallet's legs","Always issued with the page read above","walker, API"),
'version_probe':("Count a wallet's rows and find its newest write time","Before a fold, to validate the fold cache (`api/pnl.rs:1168`); warm-ups; re-parse guard","API, walker, writer"),
'fold_page_tx_rows':("Count a wallet's transactions in a height range","Memory guard before nearly every read: seed, catch-up, each page of a paged fold, each re-parse page","walker, writer, API"),
'fold_page_leg_rows':("Count a wallet's legs in a height range","Issued as a pair with the count above","walker, writer, API"),
'fold_wallet_tx_capped':("Read a whole wallet's transactions, capped at the in-memory limit","Seeding the writer's in-memory state after a restart, eviction or drop; one wallet every 5 minutes as a check","writer"),
'fold_legs_capped':("Read a whole wallet's legs, capped","Pair of the read above","writer"),
'card_head_exists':("Does this wallet have a stored summary","Before every summary write and catch-up, since 2026-11-18","writer, API, walker"),
'fold_page_bounds':("Find every 20,000th height of a wallet, to plan pages","Start of every paged fold","walker, API"),
'fold_wallet_tx':("Read a whole wallet's transactions","A fold for a request the stored summary cannot answer; first summary; shadow checks","API, walker, writer"),
'card_positions':("Read a wallet's stored positions","Serving a summary","API"),
'fold_legs':("Read a whole wallet's legs","Pair of fold_wallet_tx","API, walker, writer"),
'card_position_vers':("Read the newest version per position set of a wallet","Summary read rule, stamp, advance","writer, API, walker"),
'quoted_trades':("Look up market trades by slot and signature in `pulse.trades`","Valuing a paired swap during a fold or catch-up","walker, API"),
'span_audit_rows':("Count ledger rows in a span","Daily audit of history spans against the ledger","walker"),
'governor_probe':("Read server load from system tables","Every 5 seconds per walker pod, to decide how many walker queries may run","walker"),
'activity_page':("First page of a wallet's activity","Wallet activity and transfers tabs; scan card","API"),
'activity_page_after':("A later page of a wallet's activity","Same, paging","API, writer"),
'armed_set':("Current set of armed wallets, by aggregating the whole armed log","Walker intake every 30 s; KOL feeder and follow-up every 60 s; API coverage, cached 15 s","walker, API, writer"),
'sol_usd_minute_range':("SOL/USD minute bars for a range","Rate book misses","all"),
'fold_wallet_tx_tail':("Rows of a wallet above the summary head","Large-wallet catch-up; 15-minute count check","writer"),
'fold_legs_tail':("Legs of a wallet above the summary head","Pair of the tail read","writer"),
'card_buckets':("A wallet's 15-minute PnL buckets","Calendar on a summary read","API, writer"),
'activity_legs':("Legs for one activity page","After each activity page","API, writer"),
'armed_over':("Arm history over a height range","Gap reconciler","walker"),
'ckpt_assets':("Checkpoint rows for the assets a catch-up touches","Large-wallet catch-up","writer"),
'candle_marks_latest':("Latest candle close for a list of tokens, from `pulse`","Token prices when Redis has none","API"),
'candle_marks_last':("Last candle close for one token","Same","API"),
'epoch_check':("Newest writer epoch","Every 10 seconds, to detect a second writer","writer"),
'ckpt_torn_positions':("Positions left by a half-finished write","Before a checkpoint advance","writer"),
'wallet_created_mints':("Tokens a wallet created, read from every row of the wallet","Created-tokens tab","API"),
'candle_marks_on_days':("Candle closes on given days","Historical token prices","API"),
'candle_marks_newest_day':("Newest candle day for tokens","Same","API"),
'candle_last_close_complete':("Whether the last-close table is complete","Before using it for prices","API"),
'gap_log_after':("Gap rows after a point","Gap reconciler, every 60 s","walker"),
'schema_columns':("Columns of the tracker's tables","Start of every pod","all"),
'fence_policy':("Storage policy check","Start of every pod","all"),
'fence_table_policies':("Storage policy per table","Start of every pod","all"),
'schema_log_read':("Applied schema files","Start of every pod","all"),
'copy_outbox_recent':("Recent copy-trade outbox rows","Start of the writer","writer"),
'legacy_fills_wallets':("Wallets in the legacy copy (table is empty)","Daily shadow check","API"),
'read_watermarks':("Stream cursors and other watermarks","Start; coverage cache","API, writer"),
'schema_merge_caps':("The merge cap setting of the three large tables","Schema apply","schema"),
'size_guard_parts':("Total size of the tracker's parts","Every 300 s per walker pod","walker"),
'card_coverage':("Stored coverage verdict (table is empty)","Summary read","API"),
'size_guard_disks':("Free disk space","Every 300 s per walker pod","walker"),
'coverage_gaps':("Open gaps of a wallet","Coverage on a summary read","API, writer"),
'candle_day_high_complete':("Whether the day-high table is complete","Before using it for prices","API"),
'epoch_claim':("Claim a writer epoch","Start of writer and walker","writer, walker"),
'fence_macro':("Server macro check","Start of every pod","all"),
}
def f(x,d=0): return f"{float(x):,.{d}f}"
tot=sum(float(x['gb_d']) for x in st)
out=["| # | Statement | Defined at (`crates/st-wallet-tracker/src/`) | Purpose | Trigger | Calls/day | GB/day | Share | Rows read | Rows returned | MB/call | avg ms | p50 | p95 | p99 | CPU s/day | Mem MB avg / max | Parts | Granules | Columns read | Failed/day (timeout / memory) |","|---:|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|---:|---|"]
for i,x in enumerate(st,1):
    n=x['stmt'][3:]; p=P.get(n,("not classified","",""))
    out.append(f"| {i} | `{n}` | `{loc.get(n,'not found')}` | {p[0]} | {p[1]} | {f(x['calls_d'])} | {f(x['gb_d'],1)} | {100*float(x['gb_d'])/tot:.1f}% | {f(x['rows_call'])} | {f(x['res_call'],1)} | {x['mb_call']} | {x['avg_ms']} | {f(x['p50'])} | {f(x['p95'])} | {f(x['p99'])} | {f(x['cpu_s_d'])} | {x['mem_mb_avg']} / {f(x['mem_mb_max'])} | {x['parts']} | {f(x['marks'])} | {x['n_cols']} | {x['failed_d']} ({x['timeout_d']} / {x['mem_fail_d']}) |")
open(E+'sql_audit_table.md','w').write('\n'.join(out)+'\n')
# real SQL blocks for the heaviest
blocks=[]
for x in st[:17]:
    n=x['stmt'][3:]; s=sql.get(x['stmt'])
    if not s: continue
    blocks.append(f"<<SQL:{n}>>\n```sql\n{mask(s['q'])}\n```\n")
open(E+'sql_audit_sql_blocks.md','w').write('\n'.join(blocks))
print(len(st),'statements;',len(blocks),'sql blocks; missing purpose:',[x['stmt'] for x in st if x['stmt'][3:] not in P])
