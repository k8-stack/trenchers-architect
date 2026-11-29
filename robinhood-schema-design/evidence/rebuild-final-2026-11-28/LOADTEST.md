step 10 users for 120.0 s ...
  1,504 requests, 0 errors, 12.4 requests/s
step 50 users for 120.0 s ...
  7,519 requests, 0 errors, 61.6 requests/s
step 100 users for 120.0 s ...
  15,055 requests, 0 errors, 123.1 requests/s
step 200 users for 120.0 s ...
  30,034 requests, 0 errors, 246.1 requests/s
wrote /tmp/report.md and /tmp/report.json
# Robinhood read API load test

Started 2026-11-28 19:52:01 UTC. Every figure below was measured by this run. `none` and `unknown` mean no value was measured, never zero.

## Setup

| Item | Value |
|---|---|
| Target | `http://evm-api`, chain `robinhood` |
| Steps (virtual users) | 10, 50, 100, 200 |
| Seconds per step | 120.0, then 20.0 s pause |
| Think time per user | 500 ms mean (uniform 50 to 150 percent) |
| Request timeout | 15 s |
| Route weights | board 10, candles 15, holders 6, open 8, overview 8, pulse 15, search 6, status 5, tokens 10, top-traders 5, trades 12 |
| Token weights | busiest 50, median 20, p99 30 |
| ClickHouse cost source | `system.query_log` over HTTP |

Tokens were picked from `robinhood.token_state`: 1,816,751 tokens with a trade, median 6 trades, 99th percentile 2,912, busiest 7,435,766.

| Token class | Tokens | Lifetime trades (lowest to highest) |
|---|---|---|
| busiest | 20 | 965,766 to 7,435,768 |
| p99 | 20 | 2,912 to 2,915 |
| median | 20 | 6 to 6 |

## Summary

| Users | Requests | Requests/s | Errors | Error % | API statements in ClickHouse | Rows read | Bytes read | Peak statement memory |
|---|---|---|---|---|---|---|---|---|
| 10 | 1,504 | 12.4 | 0 | 0.0 | 2,920 | 102,065,653 | 12.5 GiB | 187.4 MiB |
| 50 | 7,519 | 61.6 | 0 | 0.0 | 9,540 | 386,280,327 | 38.7 GiB | 191.4 MiB |
| 100 | 15,055 | 123.1 | 0 | 0.0 | 15,059 | 601,782,896 | 59.9 GiB | 191.4 MiB |
| 200 | 30,034 | 246.1 | 0 | 0.0 | 23,370 | 821,196,720 | 79.6 GiB | 191.4 MiB |

## 10 users, 121.74 s

Latency is the time to the full response body, for every request that got an HTTP answer (errors included). A request with no answer has no latency and is counted under Errors.

| Route | Requests | Requests/s | p50 ms | p95 ms | p99 ms | max ms | Errors |
|---|---|---|---|---|---|---|---|
| board | 161 | 1.3 | 0.9 | 63.6 | 76.9 | 111.3 | 0 |
| candles | 210 | 1.7 | 25.8 | 37.1 | 50.4 | 69.4 | 0 |
| holders | 89 | 0.7 | 1,548.0 | 1,639.5 | 1,813.4 | 1,813.4 | 0 |
| open | 110 | 0.9 | 1,543.4 | 1,629.7 | 1,739.5 | 1,743.7 | 0 |
| overview | 123 | 1.0 | 31.1 | 41.3 | 48.6 | 62.3 | 0 |
| pulse | 224 | 1.8 | 2.2 | 75.7 | 84.2 | 106.1 | 0 |
| search | 98 | 0.8 | 67.6 | 95.9 | 110.9 | 110.9 | 0 |
| status | 87 | 0.7 | 15.9 | 23.9 | 62.1 | 62.1 | 0 |
| tokens | 150 | 1.2 | 16.0 | 24.3 | 35.7 | 44.6 | 0 |
| top-traders | 71 | 0.6 | 1,545.1 | 1,613.9 | 1,678.8 | 1,678.8 | 0 |
| trades | 181 | 1.5 | 16.9 | 30.8 | 237.8 | 240.3 | 0 |

ClickHouse, statements of the read API that started in this step (server clock 1795895521 to 1795895644):

| Statements | Failed | Rows read | Bytes read | Peak memory of one statement | Sum of statement memory | Statement p50 ms | p95 ms | p99 ms | max ms |
|---|---|---|---|---|---|---|---|---|---|
| 2,920 | 0 | 102,065,653 | 12.5 GiB | 187.4 MiB | 40.0 GiB | 12 | 56 | 82 | 238 |

The statements that read the most bytes:

| Tables | Statement starts with | Count | Failed | Rows read | Bytes read | Peak memory | p50 ms | p99 ms |
|---|---|---|---|---|---|---|---|---|
| robinhood.token_trader_stats | `SELECT hex(trader) AS j_trader, toString(sum(buys)) AS j_buys, toString(sum(sells)) AS j_s` | 163 | 0 | 23,584,487 | 5.0 GiB | 187.4 MiB | 27 | 202 |
| robinhood.token_board | `SELECT multiIf(graduated = 1, 'migrated', progress_bps >= 5000 AND progres` | 47 | 0 | 2,466,004 | 1.8 GiB | 50.8 MiB | 58 | 65 |
| robinhood.token_board | `SELECT 'recent' AS stage, hex(token) AS j_token, toString(version) AS j_version, t` | 44 | 0 | 2,316,675 | 1.7 GiB | 49.8 MiB | 41 | 47 |
| robinhood.balances robinhood.pools_by_token robinhood.tokens | `SELECT hex(holder) AS j_holder, toString(sum(delta_raw)) AS j_balance_raw FROM balances WH` | 177 | 0 | 17,384,806 | 1.1 GiB | 135.5 MiB | 14 | 79 |
| robinhood.token_meta robinhood.tokens | `SELECT hex(m.token) AS j_token, m.name AS j_name, m.symbol AS j_symbol, m.image_uri` | 66 | 0 | 31,336,362 | 1,007.6 MiB | 114.6 MiB | 57 | 84 |
| robinhood.token_trader_stats | `SELECT hex(trader) AS j_trader, toString(sum(buys)) AS j_buys, toString(sum(sells)) AS j_s` | 34 | 0 | 6,105,174 | 489.7 MiB | 6.4 MiB | 25 | 126 |
| robinhood.token_trader_stats | `SELECT hex(trader) AS j_trader, toString(sum(buys)) AS j_buys, toString(sum(sells)) AS j_s` | 53 | 0 | 7,793,220 | 463.9 MiB | 4.4 MiB | 16 | 29 |
| robinhood.trades | `SELECT toString(block_number) AS j_block, log_index, toUnixTimestamp(block_time) AS j_time` | 291 | 0 | 1,805,601 | 402.8 MiB | 72.5 MiB | 8 | 221 |
| robinhood.token_state | `SELECT hex(token) AS j_token, toString(version) AS j_version, toString(as_of_block) AS j_a` | 788 | 0 | 783,692 | 167.1 MiB | 8.3 MiB | 14 | 25 |
| robinhood.cohort_members | `SELECT hex(wallet) AS j_wallet, toString(cohort) AS j_cohort FROM cohort_members FINAL WHE` | 336 | 0 | 2,609,749 | 123.2 MiB | 8.3 MiB | 3 | 12 |
| robinhood.candles_1h | `SELECT intDiv(toUnixTimestamp(bucket), 86400) * 86400 AS ts, argMinMerge(open) AS o` | 85 | 0 | 884,193 | 109.9 MiB | 12.1 MiB | 9 | 40 |
| robinhood.candles_1m | `SELECT toString(sumIf(trades, bucket >= now() - INTERVAL 1 MINUTE)) AS trades_1m, ` | 221 | 0 | 649,194 | 97.8 MiB | 4.3 MiB | 14 | 28 |

Everything else on the server in the same window (the fold, other clients): 14,645 statements, 10.3 GiB read, 86.9 MiB written, peak statement memory 513.9 MiB.

## 50 users, 122.02 s

Latency is the time to the full response body, for every request that got an HTTP answer (errors included). A request with no answer has no latency and is counted under Errors.

| Route | Requests | Requests/s | p50 ms | p95 ms | p99 ms | max ms | Errors |
|---|---|---|---|---|---|---|---|
| board | 743 | 6.1 | 0.8 | 59.3 | 75.8 | 239.1 | 0 |
| candles | 1,141 | 9.3 | 14.6 | 31.0 | 39.5 | 307.5 | 0 |
| holders | 463 | 3.8 | 1,539.2 | 1,605.2 | 1,635.8 | 1,842.6 | 0 |
| open | 592 | 4.8 | 1,537.3 | 1,603.5 | 1,785.1 | 1,854.4 | 0 |
| overview | 603 | 4.9 | 16.8 | 35.2 | 46.2 | 303.3 | 0 |
| pulse | 1,190 | 9.8 | 2.2 | 65.7 | 78.9 | 309.9 | 0 |
| search | 442 | 3.6 | 16.2 | 98.6 | 299.3 | 352.7 | 0 |
| status | 380 | 3.1 | 0.4 | 17.8 | 27.2 | 83.6 | 0 |
| tokens | 754 | 6.2 | 0.3 | 18.8 | 25.2 | 308.2 | 0 |
| top-traders | 372 | 3.0 | 1,530.5 | 1,594.0 | 1,615.6 | 1,811.8 | 0 |
| trades | 839 | 6.9 | 15.5 | 25.6 | 35.9 | 304.7 | 0 |

ClickHouse, statements of the read API that started in this step (server clock 1795895673 to 1795895796):

| Statements | Failed | Rows read | Bytes read | Peak memory of one statement | Sum of statement memory | Statement p50 ms | p95 ms | p99 ms | max ms |
|---|---|---|---|---|---|---|---|---|---|
| 9,540 | 0 | 386,280,327 | 38.7 GiB | 191.4 MiB | 120.0 GiB | 11 | 55 | 82 | 263 |

The statements that read the most bytes:

| Tables | Statement starts with | Count | Failed | Rows read | Bytes read | Peak memory | p50 ms | p99 ms |
|---|---|---|---|---|---|---|---|---|
| robinhood.token_trader_stats | `SELECT hex(trader) AS j_trader, toString(sum(buys)) AS j_buys, toString(sum(sells)) AS j_s` | 698 | 0 | 83,581,864 | 17.6 GiB | 191.4 MiB | 10 | 111 |
| robinhood.balances robinhood.pools_by_token robinhood.tokens | `SELECT hex(holder) AS j_holder, toString(sum(delta_raw)) AS j_balance_raw FROM balances WH` | 753 | 0 | 77,293,484 | 5.0 GiB | 139.7 MiB | 14 | 106 |
| robinhood.token_meta robinhood.tokens | `SELECT hex(m.token) AS j_token, m.name AS j_name, m.symbol AS j_symbol, m.image_uri` | 210 | 0 | 122,333,916 | 3.9 GiB | 6.9 MiB | 66 | 160 |
| robinhood.token_trader_stats | `SELECT hex(trader) AS j_trader, toString(sum(buys)) AS j_buys, toString(sum(sells)) AS j_s` | 175 | 0 | 34,147,513 | 2.5 GiB | 4.5 MiB | 24 | 40 |
| robinhood.token_board | `SELECT multiIf(graduated = 1, 'migrated', progress_bps >= 5000 AND progres` | 55 | 0 | 2,879,663 | 2.1 GiB | 57.4 MiB | 58 | 92 |
| robinhood.token_board | `SELECT 'recent' AS stage, hex(token) AS j_token, toString(version) AS j_version, t` | 54 | 0 | 2,820,207 | 2.0 GiB | 55.3 MiB | 41 | 68 |
| robinhood.token_trader_stats | `SELECT hex(trader) AS j_trader, toString(sum(buys)) AS j_buys, toString(sum(sells)) AS j_s` | 221 | 0 | 27,755,351 | 1.7 GiB | 4.4 MiB | 16 | 48 |
| robinhood.trades | `SELECT toString(block_number) AS j_block, log_index, toUnixTimestamp(block_time) AS j_time` | 1,431 | 0 | 7,630,063 | 1.6 GiB | 73.4 MiB | 8 | 39 |
| robinhood.candles_1h | `SELECT intDiv(toUnixTimestamp(bucket), 86400) * 86400 AS ts, argMinMerge(open) AS o` | 450 | 0 | 4,119,558 | 519.6 MiB | 4.3 MiB | 9 | 46 |
| robinhood.token_state | `SELECT hex(token) AS j_token, toString(version) AS j_version, toString(as_of_block) AS j_a` | 2,039 | 0 | 2,052,765 | 411.6 MiB | 8.2 MiB | 14 | 23 |
| robinhood.candles_1m | `SELECT toString(sumIf(trades, bucket >= now() - INTERVAL 1 MINUTE)) AS trades_1m, ` | 859 | 0 | 2,511,701 | 381.7 MiB | 4.2 MiB | 13 | 37 |
| robinhood.candles_1m | `SELECT intDiv(toUnixTimestamp(bucket), 60) * 60 AS ts, argMinMerge(open) AS o, ` | 691 | 0 | 2,341,561 | 325.3 MiB | 4.2 MiB | 7 | 14 |

Everything else on the server in the same window (the fold, other clients): 13,910 statements, 10.7 GiB read, 67.8 MiB written, peak statement memory 527.7 MiB.

## 100 users, 122.28 s

Latency is the time to the full response body, for every request that got an HTTP answer (errors included). A request with no answer has no latency and is counted under Errors.

| Route | Requests | Requests/s | p50 ms | p95 ms | p99 ms | max ms | Errors |
|---|---|---|---|---|---|---|---|
| board | 1,519 | 12.4 | 0.8 | 53.5 | 74.3 | 322.3 | 0 |
| candles | 2,232 | 18.2 | 12.8 | 30.7 | 38.5 | 366.2 | 0 |
| holders | 863 | 7.1 | 1,527.2 | 1,591.6 | 1,650.1 | 1,924.4 | 0 |
| open | 1,232 | 10.1 | 1,523.9 | 1,596.0 | 1,622.4 | 1,890.1 | 0 |
| overview | 1,223 | 10.0 | 15.7 | 34.7 | 45.6 | 327.2 | 0 |
| pulse | 2,263 | 18.5 | 2.2 | 29.7 | 85.3 | 327.1 | 0 |
| search | 917 | 7.5 | 8.2 | 96.7 | 109.7 | 356.8 | 0 |
| status | 777 | 6.3 | 0.3 | 18.5 | 33.0 | 314.1 | 0 |
| tokens | 1,477 | 12.1 | 0.3 | 18.8 | 30.9 | 346.8 | 0 |
| top-traders | 786 | 6.4 | 1,518.5 | 1,583.9 | 1,638.7 | 1,873.7 | 0 |
| trades | 1,766 | 14.4 | 13.5 | 27.1 | 42.0 | 343.9 | 0 |

ClickHouse, statements of the read API that started in this step (server clock 1795895826 to 1795895949):

| Statements | Failed | Rows read | Bytes read | Peak memory of one statement | Sum of statement memory | Statement p50 ms | p95 ms | p99 ms | max ms |
|---|---|---|---|---|---|---|---|---|---|
| 15,059 | 0 | 601,782,896 | 59.9 GiB | 191.4 MiB | 198.1 GiB | 10 | 53 | 81 | 288 |

The statements that read the most bytes:

| Tables | Statement starts with | Count | Failed | Rows read | Bytes read | Peak memory | p50 ms | p99 ms |
|---|---|---|---|---|---|---|---|---|
| robinhood.token_trader_stats | `SELECT hex(trader) AS j_trader, toString(sum(buys)) AS j_buys, toString(sum(sells)) AS j_s` | 1,152 | 0 | 134,887,691 | 28.4 GiB | 191.4 MiB | 10 | 99 |
| robinhood.balances robinhood.pools_by_token robinhood.tokens | `SELECT hex(holder) AS j_holder, toString(sum(delta_raw)) AS j_balance_raw FROM balances WH` | 1,156 | 0 | 112,989,856 | 7.3 GiB | 143.8 MiB | 15 | 83 |
| robinhood.token_meta robinhood.tokens | `SELECT hex(m.token) AS j_token, m.name AS j_name, m.symbol AS j_symbol, m.image_uri` | 298 | 0 | 200,009,422 | 6.5 GiB | 7.7 MiB | 68 | 97 |
| robinhood.trades | `SELECT toString(block_number) AS j_block, log_index, toUnixTimestamp(block_time) AS j_time` | 2,998 | 0 | 17,673,461 | 3.8 GiB | 74.5 MiB | 8 | 31 |
| robinhood.token_trader_stats | `SELECT hex(trader) AS j_trader, toString(sum(buys)) AS j_buys, toString(sum(sells)) AS j_s` | 245 | 0 | 44,074,422 | 3.4 GiB | 4.5 MiB | 24 | 43 |
| robinhood.token_trader_stats | `SELECT hex(trader) AS j_trader, toString(sum(buys)) AS j_buys, toString(sum(sells)) AS j_s` | 342 | 0 | 44,292,480 | 2.6 GiB | 4.4 MiB | 16 | 36 |
| robinhood.token_board | `SELECT 'recent' AS stage, hex(token) AS j_token, toString(version) AS j_version, t` | 57 | 0 | 2,989,671 | 2.2 GiB | 58.1 MiB | 41 | 154 |
| robinhood.token_board | `SELECT multiIf(graduated = 1, 'migrated', progress_bps >= 5000 AND progres` | 57 | 0 | 2,968,954 | 2.1 GiB | 61.3 MiB | 58 | 160 |
| robinhood.candles_1h | `SELECT intDiv(toUnixTimestamp(bucket), 86400) * 86400 AS ts, argMinMerge(open) AS o` | 858 | 0 | 8,063,582 | 1,012.7 MiB | 4.3 MiB | 9 | 20 |
| robinhood.candles_1m | `SELECT intDiv(toUnixTimestamp(bucket), 60) * 60 AS ts, argMinMerge(open) AS o, ` | 1,374 | 0 | 4,425,612 | 629.4 MiB | 4.3 MiB | 7 | 15 |
| robinhood.candles_1m | `SELECT toString(sumIf(trades, bucket >= now() - INTERVAL 1 MINUTE)) AS trades_1m, ` | 1,397 | 0 | 4,005,711 | 607.8 MiB | 4.2 MiB | 14 | 25 |
| robinhood.token_state | `SELECT hex(token) AS j_token, toString(version) AS j_version, toString(as_of_block) AS j_a` | 2,591 | 0 | 2,641,473 | 529.4 MiB | 8.2 MiB | 14 | 75 |

Everything else on the server in the same window (the fold, other clients): 13,745 statements, 9.8 GiB read, 55.8 MiB written, peak statement memory 285.1 MiB.

## 200 users, 122.05 s

Latency is the time to the full response body, for every request that got an HTTP answer (errors included). A request with no answer has no latency and is counted under Errors.

| Route | Requests | Requests/s | p50 ms | p95 ms | p99 ms | max ms | Errors |
|---|---|---|---|---|---|---|---|
| board | 2,946 | 24.1 | 0.8 | 15.2 | 64.8 | 792.9 | 0 |
| candles | 4,376 | 35.9 | 12.4 | 31.1 | 52.1 | 740.6 | 0 |
| holders | 1,822 | 14.9 | 1,518.3 | 1,588.5 | 1,613.2 | 2,375.0 | 0 |
| open | 2,409 | 19.7 | 1,508.6 | 1,589.0 | 1,619.9 | 2,344.3 | 0 |
| overview | 2,439 | 20.0 | 6.1 | 33.7 | 47.3 | 749.5 | 0 |
| pulse | 4,454 | 36.5 | 2.3 | 11.4 | 76.8 | 532.2 | 0 |
| search | 1,819 | 14.9 | 2.5 | 93.1 | 109.5 | 732.3 | 0 |
| status | 1,548 | 12.7 | 0.3 | 18.6 | 34.5 | 613.4 | 0 |
| tokens | 2,998 | 24.6 | 0.3 | 18.6 | 30.3 | 715.9 | 0 |
| top-traders | 1,535 | 12.6 | 1,512.9 | 1,579.1 | 1,610.1 | 2,361.2 | 0 |
| trades | 3,688 | 30.2 | 13.3 | 27.6 | 55.8 | 775.5 | 0 |

ClickHouse, statements of the read API that started in this step (server clock 1795895978 to 1795896101):

| Statements | Failed | Rows read | Bytes read | Peak memory of one statement | Sum of statement memory | Statement p50 ms | p95 ms | p99 ms | max ms |
|---|---|---|---|---|---|---|---|---|---|
| 23,370 | 0 | 821,196,720 | 79.6 GiB | 191.4 MiB | 297.7 GiB | 9 | 52 | 85 | 505 |

The statements that read the most bytes:

| Tables | Statement starts with | Count | Failed | Rows read | Bytes read | Peak memory | p50 ms | p99 ms |
|---|---|---|---|---|---|---|---|---|
| robinhood.token_trader_stats | `SELECT hex(trader) AS j_trader, toString(sum(buys)) AS j_buys, toString(sum(sells)) AS j_s` | 1,597 | 0 | 169,017,230 | 35.5 GiB | 191.4 MiB | 10 | 111 |
| robinhood.balances robinhood.pools_by_token robinhood.tokens | `SELECT hex(holder) AS j_holder, toString(sum(delta_raw)) AS j_balance_raw FROM balances WH` | 1,684 | 0 | 148,574,841 | 9.5 GiB | 143.8 MiB | 15 | 121 |
| robinhood.token_meta robinhood.tokens | `SELECT hex(m.token) AS j_token, m.name AS j_name, m.symbol AS j_symbol, m.image_uri` | 409 | 0 | 284,862,334 | 9.4 GiB | 10.4 MiB | 69 | 204 |
| robinhood.trades | `SELECT toString(block_number) AS j_block, log_index, toUnixTimestamp(block_time) AS j_time` | 6,097 | 0 | 32,962,687 | 7.1 GiB | 75.7 MiB | 8 | 34 |
| robinhood.token_trader_stats | `SELECT hex(trader) AS j_trader, toString(sum(buys)) AS j_buys, toString(sum(sells)) AS j_s` | 359 | 0 | 64,398,227 | 4.9 GiB | 4.6 MiB | 23 | 72 |
| robinhood.token_trader_stats | `SELECT hex(trader) AS j_trader, toString(sum(buys)) AS j_buys, toString(sum(sells)) AS j_s` | 427 | 0 | 53,204,607 | 3.2 GiB | 4.4 MiB | 17 | 86 |
| robinhood.token_board | `SELECT multiIf(graduated = 1, 'migrated', progress_bps >= 5000 AND progres` | 58 | 0 | 3,017,339 | 2.2 GiB | 54.2 MiB | 58 | 132 |
| robinhood.token_board | `SELECT 'recent' AS stage, hex(token) AS j_token, toString(version) AS j_version, t` | 57 | 0 | 2,954,505 | 2.1 GiB | 54.6 MiB | 41 | 145 |
| robinhood.candles_1h | `SELECT intDiv(toUnixTimestamp(bucket), 3600) * 3600 AS ts, argMinMerge(open) AS o, ` | 1,762 | 0 | 15,864,596 | 1.9 GiB | 4.3 MiB | 9 | 22 |
| robinhood.candles_1m | `SELECT intDiv(toUnixTimestamp(bucket), 60) * 60 AS ts, argMinMerge(open) AS o, ` | 2,614 | 0 | 8,548,355 | 1.2 GiB | 4.2 MiB | 8 | 21 |
| robinhood.candles_1m | `SELECT toString(sumIf(trades, bucket >= now() - INTERVAL 1 MINUTE)) AS trades_1m, ` | 2,015 | 0 | 5,416,239 | 802.5 MiB | 4.2 MiB | 14 | 34 |
| robinhood.token_state | `SELECT hex(token) AS j_token, toString(version) AS j_version, toString(as_of_block) AS j_a` | 3,003 | 0 | 3,008,851 | 574.3 MiB | 8.1 MiB | 14 | 77 |

Everything else on the server in the same window (the fold, other clients): 5,393 statements, 2.8 GiB read, 26.4 MiB written, peak statement memory 518.6 MiB.

## How to read this

* The route and token weights are assumptions, not recorded traffic.
* The users are closed-loop: each waits for its answer, then thinks, then asks again. When the API slows down the request rate falls with it.
* Latency includes the network between this machine and the target.
* The ClickHouse figures cover every client of the read API in the window, not only this tool. A cached answer costs no statement, so statements are fewer than requests.
* The cost cannot be split by route: the API does not tag its statements. The statement table groups by statement shape instead.
