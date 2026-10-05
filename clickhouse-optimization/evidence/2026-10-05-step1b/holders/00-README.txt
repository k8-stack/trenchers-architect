Holder data, Step 1 workload map. Window 2026-10-04 08:00 -> 2026-10-05 08:00 UTC (image c26c8d42). Collected 2026-10-05 09:40-09:50 UTC. Read-only.
 01-shapes-by-table.txt       ops.ch_query_shapes_hourly, holder shapes by hash (first attempt errored; second is the result)
 02-indexer-env.txt           st-indexerd env (HOLDER_DURABLE_TRUST=shadow; HOLDER_HYDRATE unset = default on)
 03-hash-samples.txt          one sample SQL per normalized hash, 10-05 06:00-07:00
 04-prom-lanes.txt            lane gauges, durable verdicts, count divergence, dev fills, hydration outcomes, book-read, snapshot-hydrate, downgrades (24h)
 05-prom-7d.txt               same over 7d / 30d; Helius RPC by holder lane
 06-prom-holder-metric-names.txt
 07-cost-table.txt            per-arm cost table from system.query_log (the table quoted in the report)
 08-repeat-ask.txt            per-mint repeat-ask distribution per arm (first attempt errored)
 09-table-sizes.txt           system.parts / system.tables / insert volume for the four holder tables
 10-7d-shapes.txt             every reader/writer of the four tables over 7 d; daily and post-deploy hourly rates
 11-prom-post-deploy.txt      hydration outcomes in 10-minute buckets across the 08:21 rolling deploy; deploy strategy
 12-hydrate-sample-asks.txt   first hydrate meta lookups of the new pod (start 08:24:07)
 13-meta-history-sample.txt   EXPLAIN ESTIMATE (212k rows) + point read of 4 mints in holder_book_meta (history already merged away)
 14-prom-misc.txt             client-side per-shape counts
 15-code-refs.txt             code references
 16-frontend-consumer-trace.txt  consumer-side trace summary (delegated sub-agent; trenchers_fe 456f2638, backend af9b3b44b)
