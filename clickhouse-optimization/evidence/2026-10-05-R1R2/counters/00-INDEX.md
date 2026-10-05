# Evidence index: counters (R1), 2026-10-05

Code: solana-terminal @ af9b3b44b05186db2997391a9e24e7b6ce1b4baf (st-indexerd and st-api image tag, read 2026-10-05 12:07 UTC).
Read from a `git archive` export of that commit (no checkout). Frontend: trenchers_fe @ 456f2638 (main).
Measurement window unless stated: 2026-10-04 08:00 -> 2026-10-05 08:00 UTC (image c26c8d42); PromQL evaluated at 2026-10-05T08:00:00Z.
All ClickHouse reads: `--readonly 1`, system tables / ops tables / small ledgers / one 1.0 M-row read of pulse.mint_daily (EXPLAIN ESTIMATE in G15).
One EXPLAIN ESTIMATE (G20) came back at 21.2 M rows, above the 20 M limit, and the query was NOT run.

| File | Content |
|---|---|
| A-fields-consumers-livepath.md | (code) counter fields, consumers, increment sites, in-memory dedup, adoption, eviction |
| BD-stream-forks-gaps.md | (code) commitment, slot status, slot ledger, fork twins, phantoms, duplicate delivery, gaps, restart |
| C-durable-copies-guards.md | (code) Redis snapshot, pulse.token_card, pulse.mint_daily + MVs, dedup token, key doors, repair, day gate |
| EF-rebuild-verify.md | (code) rebuild_counters, raw SQL, compare, apply, written-recently stamps, what the writer returns, per-(mint, day) verify |
| G00-metric-names.txt | all st_indexer_* metric names in prod Prometheus |
| G01-prom-counters-24h-window.txt | 24 h increases: evictions, re-adoptions, rebuilds, rollup answers, verify outcomes, heal rows, duplicates, forks, phantoms, gaps |
| G02-prom-gauges.txt | gauges (cards, cap, gate, ledgers) and 7-day averages |
| G03-prom-followups.txt | verify outcomes by check, writer row outcomes, duplicate lane pairs, re-adoption by prior state |
| G04-prom-stream-fork.txt | late frames, resubscribes, handovers, restart gaps, break ledger sizes, catch-up walks |
| G10-ch-schema.txt | DDL from system.tables: trades, mint_daily, both MVs, token_card, slot_expected, ingest_breaks, watermark, coverage |
| G11-ch-parts-partlog.txt | mint_daily / token_card parts, partitions, column sizes; DDL of the mint_daily ledgers |
| G12-ch-partlog-ledgers.txt | part_log for the window (inserts, merges), pulse.mint_daily_confirmed (66 days), backfill ledger, watermark, ingest_breaks by kind |
| G13-ch-shapes.txt | counters_rebuild by hour incl. after the 08:21 deploy; related shapes for the window |
| G14-trade-key-breaks.txt | pulse.trade_key_breaks DDL and fork_reinclusion rows per day |
| G15-day-identity.txt | per closed day: sum(mint_daily.trades) = active rows in the pulse.trades partition (10 of 10 days exact) |
| G20-fork-twin-spotcheck.txt | EXPLAIN ESTIMATE only (over the limit, not run) |
| pq.sh, chq.sh | helpers |

Spot checks of agent-reported code lines done by the lead: trade_backfill.rs 4170-4206, 1223-1242, 4710-4760, 7648-7656, 8085-8142;
registry/mod.rs 15768-15815, 35040-35075; rollup_repair.rs 297-345, 2252-2298, 2370-2398, 2504-2545; laser.rs 1016-1020;
persistence/clickhouse.rs 16803-16870; recount.rs 36-45; consistency_jobs.rs 1120-1131; mint_daily.rs 956-990.
