"""Builds 02a-query-family-inventory.md from evidence/phase2/families_6d.tsv.
Run from robinhood-schema-design:  python3 -I evidence/phase2/build_appendix.py"""
import csv
r=list(csv.DictReader(open('evidence/phase2/families_6d.tsv'),delimiter='\t'))
tot=sum(float(x['gb_d']) for x in r); tcpu=sum(float(x['cpu_s_d']) for x in r)
# cause class: S sort key, F parts-x-granule floor, R repeated work, W wide columns, A inherent analytical, M several tables
CL={
'wt:raw_tx_wallet':'R, W','ath_seed':'S, R','wt:card_heads':'R, W, F','wt:fold_wallet_tx_page':'R, F','wt:fold_legs_page':'R, F',
'terminal_pools':'S','wt:version_probe':'R','top_traders_rollup':'A','tape_page':'S','wt:fold_page_tx_rows':'R, F','coverage_lookup':'S, F',
'wt:fold_page_leg_rows':'R, F','counters_split':'S, R','wt:fold_wallet_tx_capped':'R, F','quote_price_pool':'R','chart_1s':'A',
'api_consistency_parity':'S, R','wt:fold_legs_capped':'R, F','wt:card_head_exists':'R, F','wt:fold_page_bounds':'R','token_card_lookup':'F, R',
'chart_trades_exist':'S, R','wt:fold_wallet_tx':'A, F','wt:card_positions':'W, F','candle_backfill':'S, R','terminal_marks':'M',
'ath_candle_floor':'R','candle_trust':'R','candle_repair':'S, R','wt:fold_legs':'A, F','rollup_repair':'S, R','api_identity_lookup':'F, M',
'dev_tokens':'S','consistency_jobs':'S, R','api_kol_day_chunk':'S','identity_lookup':'F, M','wt_token_identity':'F','card_base_bulk':'A',
'fold_confirm':'R','mint_daily_counters':'F','terminal_holder_flows':'A','pro_trader':'S','wt:card_position_vers':'R, F','token_completeness':'F',
'search_mint_in':'S, M','ai_pulse_window':'S','counters_reconcile':'R','ai_token_summary':'S','insider_graph':'F','wt:quoted_trades':'S',
'terminal_completeness':'F','stonkfun_backfill':'R','cohort_backfill':'F','graduations_lookup':'F','dex_checked_lookup':'F','holder_meta':'F',
'card_base':'F','chart_1m':'A','top_traders':'S','chart_from_trades':'S','trader_funders':'F','creates_lookup':'F','reserves_lookup':'S',
'counters_rebuild':'S, R','wt:span_audit_rows':'R',
}
def f(x,d=0): return f"{float(x):,.{d}f}"
out=["# Appendix to Phase 2: every query family, measured","",
"Source: `system.query_log` on production, SELECT statements only, 2026-11-17 to 2026-11-22 (6 full days). Per-day figures are the 6-day total divided by 6. Raw file: `evidence/phase2/families_6d.tsv`.","",
"- A family is the name the code puts in `log_comment`: `shape=<name>` for the indexer and the API, `wt:<name>` for the wallet tracker.",
"- Statements: how many different SQL texts the family has.",
"- Amplification: rows read divided by rows returned (returned is counted as at least 1).",
"- Parts and marks: average per call. A mark is one index granule.",
"- Cause: S = the sort key does not match the filter. F = the minimum read of one granule in every part. R = the same work is repeated. W = wide columns. A = the read is as large as the question. M = the answer needs several tables. Blank = not classified (small).",
f"- Totals: {f(tot/1000,1)} TB read per day, {f(tcpu)} CPU seconds per day, {len(r)} families.","",
"| # | Family | Lane | Tables | Statements | Calls/day | GB/day | Share | Rows read/call | Rows returned/call | Amplification | MB/call | p50 ms | p95 ms | p99 ms | CPU s/day | CPU ms/call | Mem MB avg | Mem MB max | Parts | Marks | Failed/day | Timeouts/day | Cause |",
"|---:|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|"]
for i,x in enumerate(r,1):
    amp=float(x['rows_call'])/max(float(x['res_call']),1)
    t=x['tbls'].replace('pulse.','').replace('wallet_tracker.','wallet_tracker.').replace(',',', ')
    out.append(f"| {i} | `{x['family']}` | {x['lane'] or 'none'} | {t} | {x['stmts']} | {f(x['calls_d'])} | {f(x['gb_d'],1)} | {100*float(x['gb_d'])/tot:.1f}% | {f(x['rows_call'])} | {f(x['res_call'],1)} | {f(amp)} | {x['mb_call']} | {f(x['p50'])} | {f(x['p95'])} | {f(x['p99'])} | {f(x['cpu_s_d'])} | {f(x['cpu_ms_call'])} | {x['mem_mb_avg']} | {f(x['mem_mb_max'])} | {x['parts']} | {f(x['marks'])} | {f(x['failed_d'])} | {f(x['timeout_d'])} | {CL.get(x['family'],'')} |")
open('02a-query-family-inventory.md','w').write('\n'.join(out)+'\n')
print(len(r),'families')
