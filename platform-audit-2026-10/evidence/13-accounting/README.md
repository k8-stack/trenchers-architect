# evidence/13-accounting

Working tables for `13-event-accounting.md`. Window W1 = 2026-10-26 17:30Z .. 2026-10-29 17:30Z (72 h), instant queries
evaluated `@ 1793295000`. Cluster `franktrench-production`, namespace `trenchers`. Collected 2026-10-29 ~18:20Z..19:10Z via the
`trenchers-ops` MCP (`prom_query`, `ch_query`). `trenchers-ops-ro` MCP was down (401). Nothing was written anywhere.

- `ledger-trades.tsv`   trade-row ledger (frames -> ClickHouse), values and residuals
- `ledger-delivery.tsv` publish -> ws -> browser, signals -> botd, bot facts
- `funnel-by-venue.tsv` decode funnel per venue, with dust and the stored-minus-sent decomposition
- `queries.md`          every PromQL / SQL used, with the value it returned
