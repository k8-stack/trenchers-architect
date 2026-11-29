"""Builds 01a-table-and-column-inventory.md and evidence/phase1/inventory_fragment.md from the TSV files.
Run from the folder robinhood-schema-design:  python3 -I evidence/phase1/build_docs.py"""
import csv
from collections import defaultdict
csv.field_size_limit(10**9)
E='evidence/phase1/'
def rd(f): return list(csv.DictReader(open(E+f),delimiter='\t'))
T=rd('tables.tsv'); P={(r['database'],r['table']):r for r in rd('parts.tsv')}
C=defaultdict(list)
for r in rd('columns.tsv'): C[(r['database'],r['table'])].append(r)
I={(r['database'],r['table']):r for r in rd('inserts_6d.tsv')}
R={r['tbl']:r for r in rd('reads_by_table_6d.tsv')}
S=defaultdict(list)
for r in rd('skip_indices.tsv'): S[(r['database'],r['table'])].append(r)
def sz(b,d1=2):
    b=int(b)
    for u,d in(('GiB',2**30),('MiB',2**20),('KiB',2**10)):
        if b>=d: return f"{b/d:.{d1}f} {u}"
    return f"{b} B"
def n(x):
    x=float(x)
    if x>=1e9: return f"{x/1e9:.2f} B"
    if x>=1e6: return f"{x/1e6:.1f} M"
    if x>=1e3: return f"{x/1e3:.1f} K"
    return f"{x:.0f}"
def esc(s): return s.replace("\\'","'").replace('|','\\|')
def codec(s): return s[6:-1] if s.startswith('CODEC(') else (s or 'default')

# ---------- appendix: every table and column
out=["# Appendix to the Solana audit: every table and every column","",
"Generated from production `system.tables`, `system.parts`, `system.columns`, `system.part_log` and `system.query_log` on 2026-11-23 (server 24.8.14.39). Raw files and the script are in `evidence/phase1/`.","",
"- Sizes are active parts on disk. Ratio is uncompressed bytes divided by compressed bytes.",
"- Inserts and reads are per-day averages over the 6 full days the logs hold: 2026-11-17 to 2026-11-22.",
"- Reads count a query once for each table it touches.",
"- \"default\" codec means the server default, which is LZ4 on this server.",
"- Views and materialized views have no columns of their own. They are listed in `01-solana-database-audit.md` section 5.",""]
order=sorted([r for r in T if r['engine'] not in('View','MaterializedView')], key=lambda r:(['pulse','wallet_tracker','wt','ops'].index(r['database']), -int(P.get((r['database'],r['name']),{}).get('disk_bytes',0))))
cur=None
for r in order:
    k=(r['database'],r['name']); p=P.get(k)
    if r['database']!=cur:
        cur=r['database']; out+=[f"## Database `{cur}`",""]
    out+=[f"### `{k[0]}.{k[1]}`",""]
    out+=["| Property | Value |","|---|---|",f"| Engine | {r['engine']} |",
          f"| PARTITION BY | `{esc(r['partition_key']) or 'none'}` |",f"| ORDER BY | `{esc(r['sorting_key']) or 'none'}` |",
          f"| PRIMARY KEY | `{esc(r['primary_key']) or 'none'}` |",f"| Index granularity | {r['gran'] or 'n/a'} |",
          f"| TTL | `{esc(r['ttl']) or 'none'}` |",f"| Storage policy | {r['storage_policy'] or 'n/a'} |"]
    if p:
        out+=[f"| Rows | {int(p['n_rows']):,} |",f"| Size on disk | {sz(p['disk_bytes'])} (ratio {int(p['raw_bytes'])/max(int(p['disk_bytes']),1):.1f}) |",
              f"| Parts / partitions | {int(p['n_parts']):,} / {int(p['n_partitions']):,} ({int(p['tiny_parts']):,} parts under 1,000 rows) |",f"| Disks | {p['disks']} |"]
    else: out+=["| Rows | 0 (no active parts) |"]
    i=I.get(k)
    out+=[f"| Inserts per day | {int(float(i['rows_per_day'])):,} rows in {int(float(i['new_parts_per_day'])):,} new parts ({int(float(i['rows_per_insert'])):,} rows per part) |" if i else "| Inserts per day | none in the 6 days |"]
    q=R.get(k[0]+'.'+k[1])
    out+=[f"| Reads per day | {int(float(q['calls_per_day'])):,} queries, {float(q['gb_per_day']):,.1f} GB read, {int(float(q['avg_rows'])):,} rows read per query, {q['avg_result_rows']} rows returned per query, p95 {int(float(q['p95_ms'])):,} ms |" if q else "| Reads per day | none in the 6 days |"]
    for s in S.get(k,[]): out+=[f"| Skip index | `{s['name']}` {esc(s['type_full'])} on `{esc(s['expr'])}`, granularity {s['granularity']}, {sz(s['data_compressed_bytes'])} |"]
    out+=["","| # | Column | Type | Codec | Compressed | Share | Ratio | Key |","|---:|---|---|---|---:|---:|---:|---|"]
    cols=C[k]; tot=sum(int(c['data_compressed_bytes']) for c in cols) or 1
    for c in cols:
        cb=int(c['data_compressed_bytes']); ub=int(c['data_uncompressed_bytes'])
        key=', '.join(x for x,f in(('partition','is_in_partition_key'),('sort','is_in_sorting_key'),('primary','is_in_primary_key')) if c[f]=='1')
        dk=f" ({c['default_kind'].lower()})" if c['default_kind'] in('MATERIALIZED','ALIAS') else ''
        out+=[f"| {c['position']} | `{c['name']}`{dk} | `{esc(c['type'])}` | {codec(esc(c['compression_codec']))} | {sz(cb)} | {100*cb/tot:.1f}% | {ub/max(cb,1):.1f} | {key} |"]
    out+=[""]
open('01a-table-and-column-inventory.md','w').write('\n'.join(out))

# ---------- compact inventory for the main audit
PUR={
'pulse.trades':'Every decoded trade, one row per fill. The source for all trade data.',
'pulse.trades_marks':'Token-first copy of 20 trade columns, kept 30 days. Serves chart trade markers.',
'pulse.transfers':'Token transfers (token, from, to, amount). Feeds holder books and holder flows.',
'pulse.transfers_v2':'Older copy of `transfers` in the day-partition layout. No inserts and no reads in 6 days (INFERRED: left over from the rebuild).',
'pulse.trader_pnl_daily':'Buy and sell sums per (token, trader, day). Serves top traders and PnL.',
'pulse.holder_state':'Current balance per (token, owner).',
'pulse.candles_1s':'SOL-priced OHLCV per token per second.',
'pulse.candles_1m':'SOL-priced OHLCV per token per minute.',
'pulse.candles_usd_1s':'USD-priced OHLCV per token per second.',
'pulse.candles_usd_1m':'USD-priced OHLCV per token per minute.',
'pulse.candles_q_1s':'OHLCV per (token, quote asset) per second, for non-SOL quotes.',
'pulse.candles_q_1m':'OHLCV per (token, quote asset) per minute.',
'pulse.pool_candles_1s':'OHLCV per (token, pool) per second.',
'pulse.pool_candles_1m':'OHLCV per (token, pool) per minute.',
'pulse.candles_1m_prev_day8192':'Old copy of `candles_1m` from before its re-layout.',
'pulse.candles_1m_day_high':'Highest price per (token, day). Serves all-time-high.',
'pulse.candles_1m_last_close':'Last close price per token.',
'pulse.mint_price_summary':'Price summary per token, folded from `candles_1s`.',
'pulse.cohorts':'Launch cohort lists per token: snipers, bundlers, insiders.',
'pulse.trades_unpriced':'Quarantine for trades that could not be priced.',
'pulse.mint_daily':'Counters per (token, day): trades, buys, sells, volume, fees, first and last signature.',
'pulse.trader_pnl_fp':'Fingerprints used to verify the `trader_pnl_daily` rebuild. 3-day TTL.',
'pulse.creates':'Token creation events.',
'pulse.token_card':'Current token card: identity, metadata, flags.',
'pulse.quote_price_log':'Price observations for quote assets.',
'pulse.programs_undecoded':'Programs seen but not decoded. Diagnostic.',
'pulse.holder_snapshots':'Periodic holder count and top-10 snapshot per token.',
'pulse.holder_snapshots_prev_g8192':'Old copy of `holder_snapshots` from before its re-layout.',
'pulse.wallet_links_prev_g8192':'Old copy of `wallet_links` from before its re-layout.',
'pulse.pools':'Pool registry per token: venue, pool, vaults, reserves.',
'pulse.wallet_links':'Wallet to funder link. Serves the insider graph.',
'pulse.slot_expected':'Expected row counts per slot. Ingest completeness ledger.',
'pulse.fee_claims':'Creator fee claim events.',
'pulse.holder_book_meta':"State of each token's holder book.",
'pulse.coverage':'Trade-history coverage ledger per token.',
'pulse.graduations':'Token graduation events.',
'pulse.token_completeness':'Completeness state per (token, facet).',
'pulse.dex_checked':'DEX-paid badge checks.',
'pulse.axiom_users':'Wallet labels (INFERRED from the name and columns).',
'pulse.holder_book':'Short-lived snapshot of very large holder books.',
'pulse.mint_first_fill':'Time of the first fill per token.',
'pulse.liquidity_events':'Add and remove liquidity events.',
'pulse.creates_mint_genesis':'Creation facts for tokens whose create event was not seen.',
'pulse.creator_launch_history':'Launch history per creator.',
'pulse.wallet_transfers':'SOL transfers between wallets.',
'pulse.sol_usd_minute':'SOL/USD rate per minute.',
'pulse.dex_orders':'DEX paid orders.','pulse.token_boosts':'Token boosts.',
'pulse.mint_daily_backfill_null':'Null table: entry point for `mint_daily` backfills.',
'wallet_tracker.raw_tx':'Raw transaction body per tracked wallet. Source for re-deriving everything else.',
'wallet_tracker.wallet_tx':'One row per (wallet, transaction): balances, fees, class.',
'wallet_tracker.legs':"One row per asset movement inside a wallet's transaction.",
'wallet_tracker.pos_state':'Position state per (wallet, asset).',
'wallet_tracker.wallet_bucket':'PnL buckets per wallet.',
'wallet_tracker.pos_ckpt':'Position checkpoints.',
'wallet_tracker.wallet_card':'Summary card per wallet.',
'wallet_tracker.slot_log':'Slot status log.',
'wallet_tracker.copy_outbox':'Copy-trade outbox.',
'wallet_tracker.sol_usd_minute':'SOL/USD rate per minute (a second copy).',
'wt.fills':'Older wallet ledger fills.','wt.token_identity':'Token metadata for wallet views.','wt.wallet_coverage':'Coverage ledger for wallet backfill.',
}
out=[]
for db,title in(('pulse','`pulse` (Solana market data)'),('wallet_tracker','`wallet_tracker` (tracked-wallet ledger)'),('wt','`wt` (older wallet ledger)')):
    rows=[r for r in T if r['database']==db and r['engine'] not in('View','MaterializedView')]
    rows.sort(key=lambda r:-int(P.get((db,r['name']),{}).get('disk_bytes',0)))
    out+=[f"### {title}","","| Table | What it stores | Engine | PARTITION BY | ORDER BY | Granularity | Rows | Size | Rows inserted/day | Queries/day | GB read/day |","|---|---|---|---|---|---:|---:|---:|---:|---:|---:|"]
    small=[]
    for r in rows:
        k=(db,r['name']); p=P.get(k); full=db+'.'+r['name']
        if (not p or int(p['disk_bytes'])<5*2**20) and full not in PUR:
            small.append((r['name'], int(p['n_rows']) if p else 0)); continue
        i=I.get(k); q=R.get(full)
        pk=r['partition_key']
        out.append(f"| `{r['name']}` | {PUR.get(full,'Bookkeeping or state.')} | {r['engine'].replace('MergeTree','MT')} | {('`'+pk+'`') if pk and pk!='tuple()' else 'none'} | `{r['sorting_key']}` | {r['gran'] or ''} | {n(p['n_rows']) if p else '0'} | {sz(p['disk_bytes'],1) if p else '0'} | {n(i['rows_per_day']) if i else '0'} | {n(q['calls_per_day']) if q else '0'} | {float(q['gb_per_day']):,.1f} |" if q else f"| `{r['name']}` | {PUR.get(full,'Bookkeeping or state.')} | {r['engine'].replace('MergeTree','MT')} | {('`'+pk+'`') if pk and pk!='tuple()' else 'none'} | `{r['sorting_key']}` | {r['gran'] or ''} | {n(p['n_rows']) if p else '0'} | {sz(p['disk_bytes'],1) if p else '0'} | {n(i['rows_per_day']) if i else '0'} | 0 | 0 |")
    out+=["",f"Small bookkeeping and state tables under 5 MiB, not listed above ({len(small)}): "+', '.join(f"`{a}` ({n(b)} rows)" for a,b in small)+".",""]
open(E+'inventory_fragment.md','w').write('\n'.join(out))
print('appendix + fragment written')
