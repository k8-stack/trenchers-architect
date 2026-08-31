# pg_stat_statements snapshot — captured immediately BEFORE reset

Window: 2026-06-15 21:06:25 UTC -> 2026-08-31 20:2x UTC (76d 23h)
Captured by the Postgres production hardening investigation so the 77 days
of history survives `pg_stat_statements_reset()`.

## Top 20 by total execution time

| queryid | calls | total_ms | mean_ms | max_ms | rows | temp_blks_w | query |
|---|---|---|---|---|---|---|---|
| -5611912226045370007 | 2,815,286 | 1,076,563,604 | 382.40 | 18,714 | 111,258,862 | 0 | twt WHERE user_id+mint ORDER BY detected_at (INDEXED 08-25; mean is a ghost, live=1.81ms) |
| 427581266926911800 | 3,932,009 | 53,895,131 | 13.71 | 8,313 | 3,932,009 | 0 | FREE_BALANCE |
| -4593418169203324925 | 21,345 | 48,267,033 | 2,261.28 | 89,829 | 317,243 | 0 | bot_notif unread count per bot (FIXED -> 83.9ms) |
| 339844614694416662 | 112,337,056 | 47,972,130 | 0.43 | 61,369 | 103,286,352 | 0 | INSERT wallet_balances upsert |
| 7547229552556441776 | 396,259 | 40,641,131 | 102.56 | 10,119 | 776,185,786 | **3,979,927** | twt WHERE user_id+wallet ORDER BY detected_at ASC (no LIMIT) |
| -5655468596261949374 | 42,512 | 31,876,859 | 749.83 | 52,444 | 42,512 | 0 | bot_notif unread count total (FIXED -> 85.4ms) |
| 3572763343536535654 | 13,228 | 13,939,279 | 1,053.77 | 19,712 | 24,893 | 0 | bot_notif capped unread |
| -1813317479973695293 | 1,516 | 10,694,634 | 7,054.51 | 22,394 | 25,734 | 0 | DISTINCT ON (mint) token identity (FIXED -> 0.468ms) |
| 8294601323778677967 | 1,475,620 | 9,659,414 | 6.55 | 3,582 | 1,475,620 | 0 | FREE_BALANCE variant 2 |
| -7632375310612992249 | 64,487,367 | 8,768,517 | 0.14 | **91,335** | 64,487,367 | 0 | INSERT bot_gate_stats upsert |
| -5543958677293241240 | 1,965,891 | 8,389,805 | 4.27 | 2,115 | 2,502,461 | 0 | INSERT tracked_wallet_trades |
| 3292384372260134208 | 29,498 | 6,466,290 | 219.21 | 8,759 | 547,933 | 0 | FREE_BALANCE fleet variant |
| -984247459217985463 | 175,762 | 6,007,111 | 34.18 | 33,318 | 175,762 | 0 | bot_trades count+pnl per bot |
| 8423449082473391252 | 112,199,860 | 5,884,526 | 0.05 | 14,751 | 12,776,369 | 0 | UPDATE tracked_wallets last_active_at |
| 9033337708569090525 | 16,344 | 5,368,094 | 328.44 | 28,308 | 2,358,792 | 0 | bot_notifications list |
| -8248153114265964650 | 17,915 | 4,759,601 | 265.68 | **118,990** | 2,416,259 | 0 | bot_notifications list variant |
| -2397517491322043028 | 131,185 | 4,415,751 | 33.66 | 4,864 | 95,339,795 | **3,267,541** | bot_trades list w/ joins, ORDER BY created_at DESC LIMIT |
| -4363089574590384470 | 1,379,194 | 3,992,648 | 2.89 | 3,784 | 1,379,188 | 0 | INSERT bot_trades |
| -2459910819980583274 | 2,199,044 | 3,875,766 | 1.76 | 1,206 | 365,947,708 | 0 | tracked_wallets + balances join |
| -4151396916113957780 | **275,509,704** | 3,118,237 | 0.01 | 47 | **0** | 0 | SELECT ... FROM alerts WHERE alert_type=$1 AND enabled=$2 -- RETURNS ZERO ROWS, ALWAYS |

## Temp-file spill attribution (the 59 GB) — full ranking

| queryid | temp GB | calls | KB/call | query |
|---|---|---|---|---|
| 7547229552556441776 | **30.36** | 396,259 | 80 | twt user_id+wallet ORDER BY detected_at ASC, **no LIMIT** |
| -2397517491322043028 | **24.93** | 131,180 | 199 | bot_trades + 3 joins, ORDER BY created_at DESC LIMIT $2 |
| 1768051175894322625 | **2.86** | 21,981 | 137 | bot_trades + 3 joins (variant, no venue col) |
| (14 one-off analyst/migration queries) | ~1.0 | 1 each | - | CREATE INDEX CONCURRENTLY, dedupe audits, my own EXPLAINs |

**58.15 GB of 59 GB = three recurring production queries.** Not background jobs,
not analytics. `log_temp_files` is NOT required to attribute this.

## Notable

- `DISCARD ALL`: 2,243 calls, mean 711 ms, **max 67,180 ms** — PgBouncer session reset.
- `INSERT bot_gate_stats`: max **91,335 ms** on a 0.14 ms mean upsert.
- `bot_notifications list`: max **118,990 ms**.
- `alerts` poll: **275.5 M calls returning 0 rows every time** (~31 q/s of pure waste).
