"""Per-family root cause table for 03-root-cause-analysis.md. The judgements are the analyst's reading of SQL, EXPLAIN and code; the numbers come from evidence/phase2/families_6d.tsv."""
import csv
# family: (cause of read cost, extra rows?, extra columns?, repeats earlier work?, rebuilds state from history?, needed?, can be incremental?, where the problem is, classes)
# classes: S schema, P physical organization, Q query, A application architecture, L data lifecycle, D duplicate processing, U unnecessary workload
R={
'wt:raw_tx_wallet':("Re-parse of stored raw transactions; 59 parts x 1,024 rows of a 4.6 KB column per page","yes: 57 rows read per row returned","no: needs the body","yes: per parser change","re-reads inputs","yes, while parsers change","no","both","L, P"),
'ath_seed':("All-time high recomputed from a token's whole history at the end of every counter rebuild; on trades the token is not in the sort key","yes","no","yes","yes","the value is; the recompute is not","yes","both","P, A, D"),
'wt:card_heads':("Summary head read before every summary write; selects 2 JSON columns","yes: 3,820 rows for 0.2 returned","yes: JSON columns for a version check","yes","no","the guard is","the guard could be a key-only check","both","A, S"),
'wt:fold_wallet_tx_page':("Whole wallet re-read page by page on rebuild and re-parse; each page statement ran twice on average","floor of 30 parts x 2,048","reads 44 of 52 columns","yes","yes","partly","yes, from a checkpoint","application","A, D, P"),
'wt:fold_legs_page':("Same as the page read above, for legs","floor of 23 parts x 2,048","25 of 35 columns","yes","yes","partly","yes, from a checkpoint","application","A, D, P"),
'terminal_pools':("24-hour activity per pool: a scan of whole days of trades for one token and its pools","yes: bloom filter removes nothing (3,275 of 3,275 granules)","no","cached 300 s","no","yes","yes: per-pool running totals","ClickHouse layout","P"),
'wt:version_probe':("Counts every row of a wallet to learn if anything changed","yes: whole wallet for 1 row","no","yes","no","the answer is","yes: a stored version","application","A, Q"),
'top_traders_rollup':("Reads every (trader, day) row of one token to rank traders; plus a trades read for the newest part where the bloom removes nothing","partly: the trades part","no","20 s cache","no","yes","partly: per-token top-N","both","P (trades part), inherent (rollup part)"),
'tape_page':("Older pages of a token's trade list on a slot-sorted table","yes: 4,716 of 10,757 granules after the bloom","no","no","no","yes","no","ClickHouse layout","P"),
'wt:fold_page_tx_rows':("Count before each read, as a memory guard","yes: 61,105 rows for 1","no","yes","no","the guard is","yes: a stored count","application","D, P"),
'coverage_lookup':("min and max slot and count of a token's trades, over its whole life, on a slot-sorted table; plus a point read of coverage","yes: 27.7 M rows for 1 on the trades statement","no","yes","yes","the value is","yes","both","P, A"),
'wt:fold_page_leg_rows':("Count before each read, legs","yes","no","yes","no","the guard is","yes","application","D, P"),
'counters_split':("One day of raw trades for one token, to replace a distrusted rollup cell","yes","no","yes","yes","only while a cell is distrusted","n/a","both","P, D"),
'wt:fold_wallet_tx_capped':("Whole wallet read to rebuild in-memory state after restart, eviction or drop","floor","44 columns","yes","yes","partly","yes: persist the state","application","A"),
'quote_price_pool':("Every 120 s: read almost all of pools (410 of 496 granules) to pick pools for up to 1,000 assets","yes","no","yes: 721 times a day, never the same text","no","yes","yes: keep the chosen pool","both","Q, S"),
'chart_1s':("Bars for one token and a window","no: 8 of 462 granules","no","partly","no","yes","no","none","inherent"),
'api_consistency_parity':("Daily check that user fills exist in trades: signature IN list on whole days; 5 distinct statements run 283 times","yes: 3,598 of 3,598 granules","no","yes: 98% identical repeats","no","the check is","n/a","both","P, D"),
'wt:fold_legs_capped':("Same as the capped read above, legs","floor","25 columns","yes","yes","partly","yes","application","A"),
'wt:card_head_exists':("Does this wallet have a summary: asked before every write","floor: 2 parts x 8,192","no","yes: one wallet 161,935 times in a day","no","the guard is","yes: remember the answer","application","A, D"),
'wt:fold_page_bounds':("Scans a large wallet's heights to plan pages","yes","no","yes","yes","only for paged folds","yes: resume point","application","A"),
'token_card_lookup':("Read the stored card before writing it, up to 128 tokens per batch","yes: 480 of 6,327 granules for a batch","reads 30 columns","yes: before every write","no","the guard is","partly","both","A, P"),
'chart_trades_exist':("Is there any trade for this token in this window, asked after an empty candle read","yes: whole days (1,802 of 1,802 granules) for no rows","no","yes","no","the answer is","yes: a per-token 'has trades since' fact","both","P, Q"),
'wt:fold_wallet_tx':("Whole wallet read to compute PnL for a request the summary cannot answer","floor","44 columns","partly","yes","yes","yes","application","A"),
'wt:card_positions':("Positions of a wallet; the 3.4 KB report column at 8,192 rows per granule","yes: 37,626 rows for 2.6","yes: the report for every row in the granule","no","no","yes","no","ClickHouse layout","S, P"),
'candle_backfill':("Counts and re-folds whole days of trades for candle maintenance","no: it is a day scan","no","yes: 60 texts run 6,147 times","yes","partly","n/a","application","D"),
'terminal_marks':("Trade markers: reads the token-first copy plus four small event tables","no: 112 of 31,898 granules","no","no","no","yes","no","none","inherent, several tables"),
'ath_candle_floor':("Batch read of candles to check all-time-high values","no: key read","no","yes","yes","partly","yes","application","D, A"),
'candle_trust':("Per-day counts over candles and trades to decide whether candles can be trusted","yes: whole tables grouped by day","no","yes: every 60 s","yes","the verdict is","yes: a per-day ledger","application","D, Q"),
'candle_repair':("Re-reads a day of trades per batch of tokens to repair candles","yes","no","yes","yes","only on damage","n/a","application","D, P"),
'wt:fold_legs':("Same as fold_wallet_tx, legs","floor","25 columns","partly","yes","yes","yes","application","A"),
'rollup_repair':("Rebuilds one (token, day) cell from raw trades","yes","no","yes","yes","only on damage","n/a","both","P, D"),
'api_identity_lookup':("Names for a list of tokens from creates; the IN list touches nearly every granule (801 of 835)","yes","no","yes: the indexer reads the same columns","no","yes","no","both","P, D"),
'dev_tokens':("Tokens created by a wallet: creates is sorted by token, so the creator filter scans it (831 of 832 granules)","yes","no","no","no","yes","no","ClickHouse layout","P"),
'consistency_jobs':("Detectors that re-count trades by window","yes","no","yes","yes","the checks are","n/a","application","D"),
'api_kol_day_chunk':("Trades of a list of traders for one day; the bloom removes nothing (3,352 of 3,352 granules)","yes","no","no","yes","yes","yes: per-trader state","ClickHouse layout","P"),
'identity_lookup':("Names for tokens from creates and the identity cache","yes: floor","no","yes","no","yes","no","both","P, D"),
'wt_token_identity':("Metadata for up to 200 tokens; 923,365 rows read","yes","no","no","no","yes","no","ClickHouse layout","P"),
'card_base_bulk':("At each restart: 16 passes, each scanning all of mint_daily, to load counters","yes: 16 full scans for one result","no","yes: 16 times","yes","yes","yes: one pass, or a stored state","both","Q, A"),
'fold_confirm':("Every 270 s: aggregates all of mint_daily by day to compare with part row counts","yes","no","yes","yes","the verdict is","yes","application","D, Q"),
'mint_daily_counters':("Lifetime counters of one token from the daily rollup","floor: 12 parts x 1,024","no","partly","no","yes","already a rollup","ClickHouse layout","P"),
'terminal_holder_flows':("Transfer flows for a list of wallets on one token","no: 2,409 of 324,366 granules","no","no","no","yes","no","none","inherent"),
'pro_trader':("Classifies traders across all tokens from a table sorted by token","yes: full scan","no","every 6 h","yes","yes","yes","ClickHouse layout","P"),
'wt:card_position_vers':("Versions of a wallet's positions, read by several steps","floor","no","yes","no","the guard is","yes","application","A, D"),
'token_completeness':("One completeness row per token","floor: 5 parts x 8,192","no","no","no","yes","no","ClickHouse layout","P"),
'search_mint_in':("Cold token card and cold search: 11 to 13 statements over up to 11 tables, some on trades by token","yes on the trades statements","no","partly","partly","yes","yes: one stored card","both","P, S"),
'ai_pulse_window':("AI tool: counts over trades for a window","yes","no","no","yes","yes","partly","ClickHouse layout","P"),
'counters_reconcile':("Daily exact reconcile of the daily rollup against raw trades","no: by design a full pass","no","yes","yes","the check is","n/a","application","D"),
'ai_token_summary':("AI tool: one token's trades since a date","yes","no","no","yes","yes","partly","ClickHouse layout","P"),
'insider_graph':("Wallet-to-funder links for a batch of wallets","floor","no","partly","no","yes","no","ClickHouse layout","P"),
'wt:quoted_trades':("Wallet tracker price lookups in trades by slot and signature lists","partly","no","no","no","yes","no","both","P"),
'terminal_completeness':("The coverage row of a token, per page open","floor: 7 parts x 8,192","no","yes: the indexer wrote the row itself","no","yes","could be served from memory","both","P, A"),
'stonkfun_backfill':("One-off backfill: tokens in lists of 1,000 from creates","yes","no","once","no","once","n/a","application","U after completion"),
'cohort_backfill':("Stored launch cohort per token","floor: 13 parts x 256","no","partly","no","yes","no","ClickHouse layout","P"),
'graduations_lookup':("One graduation row per token","floor: 5 parts x 8,192","no","partly","no","yes","no","ClickHouse layout","P"),
'dex_checked_lookup':("Dex-paid answers for 128 tokens; 429,003 rows read","yes","no","every 60 s","no","yes","yes","ClickHouse layout","P"),
'wt:span_audit_rows':("Daily audit count over a wallet","yes","no","daily","no","the check is","n/a","application","D"),
'holder_meta':("One holder-book row per token","floor","no","no","no","yes","no","ClickHouse layout","P"),
'card_base':("Lifetime counters of one token: same SQL as mint_daily_counters under another name","floor","no","yes: duplicate of another family","no","yes","already a rollup","both","P, D"),
'persist_probe':("Reads before writes in the writer: dedup and existence checks","partly","no","yes","no","the guard is","partly","application","A"),
'slot_ledger':("Counts trades per block window for the ingest ledger","no: uses the slot key","no","every 300 s","no","yes","n/a","none","inherent: the one reader the slot key serves"),
'chart_1m':("Bars for one token and a window, 1 minute","no: 68 of 78,471 granules","no","partly","no","yes","no","none","inherent"),
}
rows=list(csv.DictReader(open('evidence/phase2/families_6d.tsv'),delimiter='\t'))
tot=sum(float(x['gb_d']) for x in rows)
out=["| # | Family | Lane | GB/day | CPU s/day | What causes the read cost | Reads rows it does not need? | Reads columns it does not need? | Repeats earlier work? | Rebuilds state from history? | Is the result needed? | Could it be maintained incrementally? | Problem is in | Class |","|---:|---|---|---:|---:|---|---|---|---|---|---|---|---|---|"]
cov=0;n=0
for i,x in enumerate(rows,1):
    r=R.get(x['family'])
    if not r: continue
    n+=1; cov+=float(x['gb_d'])
    out.append(f"| {i} | `{x['family']}` | {x['lane'] or 'none'} | {float(x['gb_d']):,.0f} | {float(x['cpu_s_d']):,.0f} | "+" | ".join(r)+" |")
open('evidence/phase3/family_root_cause_fragment.md','w').write('\n'.join(out)+'\n')
# class totals
cl={}
for x in rows:
    r=R.get(x['family'])
    if r:
        for c in r[8].replace('(trades part)','').replace('(rollup part)','').replace('after completion','').split(','):
            c=c.strip().split(' ')[0].split(':')[0]
            if c: cl[c]=cl.get(c,0)+float(x['gb_d'])
print(n,'families classified;',f"{cov:,.0f} of {tot:,.0f} GB/day = {100*cov/tot:.1f}%")
print({k:f"{v:,.0f} GB ({100*v/tot:.0f}%)" for k,v in sorted(cl.items(),key=lambda kv:-kv[1])})
miss=[(x['family'],x['gb_d']) for x in rows[:70] if x['family'] not in R]; print('unclassified in top 70:',miss)
