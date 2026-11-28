# SOLANA LESSONS

| Field | Value |
|---|---|
| Purpose | The Solana ClickHouse lessons (phases 01 to 03d, wallet tracker audit) in the form Base needs |
| Summary | 24 lessons from the Solana audit of 2026-11-23 with number, evidence file, rule, and what it means for Base. Solana numbers are MEASURED on production ClickHouse 24.8.14.39 unless labelled |
| Status | COMPLETE |
| Owner session | main orchestrator (step zero agent) |
| Last updated | 2026-11-25 |
| Sources | `robinhood-schema-design/` files `01`, `01a`, `02`, `02a`, `03`, `03a` to `03d`, `wallet-tracker/00` to `07`, `CLICKHOUSE_SCHEMA_ENGINEERING_PLAYBOOK.md` sections 4, 5, 8; evidence in `evidence/phase1` to `phase3` |
| Open questions | Which Solana numbers apply to a 2 s block, EVM log chain? Almost none directly (section 3) |
| Next actions | Use TRANSFERABILITY_MATRIX.md rows S1 to S24 |

Reading depth: the playbook sections 4, 5, 8 in full; `01`, `02`, `03`, `03a`, `03b`, `03c`, `03d` and wallet-tracker `00`, `04` to `07` first sections only; appendices `01a`, `02a` and raw TSV not read.

## 1. The answer first

Solana read 41.3 TB a day (MEASURED, 2026-11-17 to 11-22), and 5.5 TB of it served a user. The causes were not mainly the schema. In order of bytes: state rebuilt from history (53 percent), sort key and part floor (76 percent together), repeated work (42 percent), raw archive reread (22 percent), wide columns (12 percent). Classes overlap, so the shares add to more than 100.

Two corrections of our own matter for Base: token-sorted copy reads 41 to 158 times fewer rows, not 1,100 (a `count()` is answered from the index), and "82 percent repeated work" is a classification; the measured range is 28 to about 94 percent.

## 2. The lessons

| # | Lesson | Evidence (file, number) | Rule | For Base |
|---|---|---|---|---|
| S1 | Sort key chosen for the writer is paid by every reader. `pulse.trades` ORDER BY `(slot, signature, event_index)`, 91.7 percent of bytes filter by token | `01`, playbook 4.2; 2.93 B rows, 522.3 GiB, 54 columns, 1,828 parts | List readers first, weight by bytes | Same rule. Base trades are read by token too (to be measured) |
| S2 | Token-sorted copy: 41 to 158 times fewer rows (MEASURED, 7 tokens); 14 to 250 times (REHEARSAL, 17 shapes); 38.5 percent smaller; block-range readers 33 to 53 times worse | `03`, `03d`, `evidence/phase3/explain_estimate_mints_v2.tsv` | Measure every reader including the system's own jobs | Robinhood chose token-first. Base must check its own block-range readers (reorg repair, gap check) |
| S3 | Read floor = parts x granule rows. A count returning one number read 61,105 rows 173,928 times a day | `wallet-tracker/06`; `EXPLAIN indexes = 1`: granules read equals parts read | Choose part count and granule at creation | Same, with Base volume it decides whether month partitions can merge to one part |
| S4 | Day partitions merge 5 times inserted bytes; month or none 8 to 27 times; many tiny inserts worst (`wallet_card` 150 times) | playbook 4.6; `evidence/phase3/merge_cost_6d.tsv` | Partition width trades floor against merge work | Re-measure on Base: bytes per day decide everything |
| S5 | Materialized views: 17 views on each `trades` insert, 3.9 extra rows per trade, four 1-second candle views are 80 percent of view time; plain copy is 6.0 ms per insert | `03d`; `evidence/phase3/mv_cost_1122.tsv` | Budget views by measured cost, aggregations at fine grain are the expensive ones | Base trade rate is higher: cost per insert must be measured before any view |
| S6 | State is rebuilt from history when the live path did not see a change: 22,010 GB a day. Precedent: keeping exact state cut counters from 25.39 to 1.19 TB a day (OCTOBER) | `03`, `wallet-tracker/04` | Store state with the position it is valid for; every correction gets a bounded replay | Base fold writes `as_of_block` rows (Robinhood design) |
| S7 | Thirteen facts live in 5 to 12 stores; they disagree 3.2 to 8.6 percent on a 471-token sample | `03b`, `evidence/phase3/duplicate_fact_consistency_sample.txt` | One owner per fact; decide the owner before the table | Applies |
| S8 | Zero used for "not reported": reserves stored 0 for three venue types; 187.6 SOL shown against 511 lamports | `03b` | Unknown is a flag | Applies, see L7 |
| S9 | A maximum or a sum cannot be corrected downward: one bad bar raised an all-time high to 21 to 35 SOL against a true 0.0012; a repeated no-op replaced the graduation row of 523 tokens in 7 days | `03b` | Running state must be correctable both ways | Applies to ATH on Base |
| S10 | Guards implemented as reads are a workload: 1.77 M summary head reads a day (4,497 GB), 347,843 counts before reads (1,108 GB), `version_probe` 1,291 GB for 24 cache hits | `wallet-tracker/04`, playbook 5.4 | ClickHouse has no compare and swap; use one writer and position on the row | Applies |
| S11 | The incremental path almost never completed: 22,571 of 4.5 M summary writes (0.5 percent) | `wallet-tracker/00` | Counters need reason labels, not only outcomes | Applies to any Base wallet feature (not in scope of v1) |
| S12 | Every correction costs a full pass: 99,513 gap-fill jobs in 6 days each queued a rebuild | `wallet-tracker/04` | Keep checkpoint history; replay from the newest checkpoint at or before the change | Applies if Base adds wallet state; Robinhood did not |
| S13 | Raw archive in the query layout: `raw_tx` 597 GiB, 85.6 percent one JSON column, one reader, 273 MB per 1,000 rows returned | `wallet-tracker/05` | Keep raw apart from queried tables | Base raw tables in `base_raw`, own layout |
| S14 | Identifiers as text: signatures 605 GiB, 34 percent of disk | `01` | Store identifiers as bytes | Base uses `FixedString(20)` and `(32)`, as Robinhood |
| S15 | 1,736 of 1,903 columns had no codec; sort order is the strongest codec (token column ratio 219.8 against 5.7) | playbook 4.8 | Codec on every column; sorted leading key | Applies |
| S16 | 128-bit columns holding 64-bit values: 311 GiB uncompressed | playbook 4.8 | Check value ranges on one part | Base amounts need UInt256 for tokens; native amounts may fit 128 bits; check |
| S17 | One-row-per-key tables read 40,000 to 320,000 rows; granule 8,192 to 256 took `cohorts` from 41,000 to 3,425 rows | `01`, playbook 4.9 | Granule 256 for point state tables | Applies |
| S18 | Rows moved to a cold Blob tier before merging were frozen: 869 parts under 1,000 rows | playbook 4.5, 9.12 | Merge to final shape before cold tiering | Applies if Base uses a cold disk |
| S19 | Merge cap of 16 GiB in one partition: part count grows with table size | `wallet-tracker/06` | A cap chosen small stays small | Base tables will be large: choose cap on purpose |
| S20 | Concentration: top 10 wallets hold 57.9 percent of rows (largest 190 M rows); median wallet 18,295 rows | `wallet-tracker/00` | Benchmark by rank, plus a synthetic worst key | Base token distribution unknown: MEASURE |
| S21 | Query families by stable tag; rank by bytes, CPU, p95 and failures separately | `02`, `02a` | Tag every statement (`log_comment`) | Do it on Base from day 1 |
| S22 | Own mistakes: "1,100 times", "82 percent", "each page read twice", a 145.75 GiB audit query | playbook 3.3, 13.6 | Label every number, re-check earlier numbers | Applies to this program |
| S23 | A flag can switch a built path off in production (`CH_TRADES_MINT_ORDERED=0`, three repair jobs off) | `03` | Read flags from running pods | Check Base pods before trusting any doc |
| S24 | Old tables left over from re-layouts: 59 GiB, nobody dropped | `01` | Deprecate in steps; do not drop without owner | Base `pulse_evm` stays untouched (PROMPT rule) |

## 3. What does not transfer from Solana

| Solana fact | Why not for Base |
|---|---|
| Wallet tracker, PnL, lots, 600 GiB `raw_tx` | Not in Base v1 (Robinhood product decision 2); no wallet page |
| `slot`, `signature`, transaction as one event | EVM identity is `(block_number, log_index)` |
| 4 CPU, 24 GiB production server with Blob tier | Base has its own ClickHouse; server unknown |
| All numbers in tables above (TB a day, rows) | Different chain, different product traffic; use as method, not target |
| Solana SOL/USD price flows (9 stores) | Base prices come from on-chain pools (WETH/USDC) |
| Yellowstone `processed` commitment | Base sequencer feed differs, see TRANSFERABILITY_MATRIX |
