step 10 users for 120.0 s ...
  2,282 requests, 0 errors, 18.9 requests/s
step 50 users for 120.0 s ...
  11,658 requests, 0 errors, 96.6 requests/s
step 100 users for 120.0 s ...
  23,460 requests, 0 errors, 194.3 requests/s
step 200 users for 120.0 s ...
  46,859 requests, 0 errors, 388.0 requests/s
wrote /tmp/report.md and /tmp/report.json
# Robinhood read API load test

Started 2026-11-28 21:38:13 UTC. Every figure below was measured by this run. `none` and `unknown` mean no value was measured, never zero.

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
| 10 | 2,282 | 18.9 | 0 | 0.0 | 3,983 | 292,044,878 | 23.4 GiB | 191.4 MiB |
| 50 | 11,658 | 96.6 | 0 | 0.0 | 12,713 | 856,183,819 | 65.3 GiB | 191.4 MiB |
| 100 | 23,460 | 194.3 | 0 | 0.0 | 19,938 | 1,202,788,373 | 93.0 GiB | 194.1 MiB |
| 200 | 46,859 | 388.0 | 0 | 0.0 | 30,995 | 1,534,261,510 | 119.4 GiB | 191.4 MiB |

## 10 users, 120.69 s

Latency is the time to the full response body, for every request that got an HTTP answer (errors included). A request with no answer has no latency and is counted under Errors.

| Route | Requests | Requests/s | p50 ms | p95 ms | p99 ms | max ms | Errors |
|---|---|---|---|---|---|---|---|
| board | 242 | 2.0 | 0.8 | 67.5 | 88.6 | 164.5 | 0 |
| candles | 323 | 2.7 | 24.1 | 30.8 | 31.6 | 76.3 | 0 |
| holders | 137 | 1.1 | 44.3 | 111.3 | 138.7 | 313.2 | 0 |
| open | 155 | 1.3 | 42.2 | 109.0 | 309.8 | 323.1 | 0 |
| overview | 194 | 1.6 | 29.6 | 33.6 | 39.5 | 42.6 | 0 |
| pulse | 345 | 2.9 | 2.2 | 76.3 | 102.6 | 143.0 | 0 |
| search | 149 | 1.2 | 82.9 | 112.2 | 116.9 | 117.7 | 0 |
| status | 126 | 1.0 | 15.8 | 17.6 | 18.6 | 21.6 | 0 |
| tokens | 232 | 1.9 | 15.6 | 22.7 | 28.5 | 33.5 | 0 |
| top-traders | 121 | 1.0 | 36.5 | 96.3 | 122.7 | 283.2 | 0 |
| trades | 258 | 2.1 | 16.4 | 27.1 | 35.5 | 65.7 | 0 |

ClickHouse, statements of the read API that started in this step (server clock 1795901893 to 1795902015):

| Statements | Failed | Rows read | Bytes read | Peak memory of one statement | Sum of statement memory | Statement p50 ms | p95 ms | p99 ms | max ms |
|---|---|---|---|---|---|---|---|---|---|
| 3,983 | 0 | 292,044,878 | 23.4 GiB | 191.4 MiB | 49.3 GiB | 12 | 57 | 79 | 113 |

The statements that read the most bytes:

| Tables | Statement starts with | Count | Failed | Rows read | Bytes read | Peak memory | p50 ms | p99 ms |
|---|---|---|---|---|---|---|---|---|
| robinhood.token_meta robinhood.tokens | `SELECT hex(m.token) AS j_token, m.name AS j_name, m.symbol AS j_symbol, m.image_uri` | 99 | 0 | 184,954,271 | 7.4 GiB | 22.8 MiB | 74 | 100 |
| robinhood.token_trader_stats | `SELECT hex(trader) AS j_trader, toString(sum(buys)) AS j_buys, toString(sum(sells)) AS j_s` | 251 | 0 | 34,730,954 | 7.3 GiB | 191.4 MiB | 26 | 91 |
| robinhood.token_board | `SELECT multiIf(graduated = 1, 'migrated', progress_bps >= 5000 AND progres` | 51 | 0 | 2,691,878 | 2.0 GiB | 59.6 MiB | 61 | 76 |
| robinhood.token_board | `SELECT 'recent' AS stage, hex(token) AS j_token, toString(version) AS j_version, t` | 46 | 0 | 2,420,116 | 1.8 GiB | 59.6 MiB | 46 | 60 |
| robinhood.balances robinhood.pools_by_token robinhood.tokens | `SELECT hex(holder) AS j_holder, toString(sum(delta_raw)) AS j_balance_raw FROM balances WH` | 267 | 0 | 27,706,542 | 1.8 GiB | 151.5 MiB | 13 | 64 |
| robinhood.token_trader_stats | `SELECT hex(trader) AS j_trader, toString(sum(buys)) AS j_buys, toString(sum(sells)) AS j_s` | 62 | 0 | 11,670,220 | 920.6 MiB | 4.5 MiB | 23 | 31 |
| robinhood.token_trader_stats | `SELECT hex(trader) AS j_trader, toString(sum(buys)) AS j_buys, toString(sum(sells)) AS j_s` | 82 | 0 | 11,214,500 | 670.9 MiB | 4.4 MiB | 16 | 31 |
| robinhood.trades | `SELECT toString(block_number) AS j_block, log_index, toUnixTimestamp(block_time) AS j_time` | 413 | 0 | 2,288,920 | 502.0 MiB | 73.1 MiB | 8 | 17 |
| robinhood.token_state | `SELECT hex(token) AS j_token, toString(version) AS j_version, toString(as_of_block) AS j_a` | 1,057 | 0 | 1,051,861 | 223.1 MiB | 8.1 MiB | 14 | 16 |
| robinhood.candles_1h | `SELECT intDiv(toUnixTimestamp(bucket), 86400) * 86400 AS ts, argMinMerge(open) AS o` | 126 | 0 | 1,366,149 | 178.4 MiB | 4.2 MiB | 9 | 10 |
| robinhood.cohort_members | `SELECT hex(wallet) AS j_wallet, toString(cohort) AS j_cohort FROM cohort_members FINAL WHE` | 453 | 0 | 3,581,748 | 170.8 MiB | 8.3 MiB | 3 | 12 |
| robinhood.candles_1m | `SELECT toString(sumIf(trades, bucket >= now() - INTERVAL 1 MINUTE)) AS trades_1m, ` | 317 | 0 | 1,008,725 | 154.0 MiB | 4.2 MiB | 13 | 18 |

Everything else on the server in the same window (the fold, other clients): 4,285 statements, 11.4 GiB read, 14.9 MiB written, peak statement memory 185.7 MiB.

## 50 users, 120.65 s

Latency is the time to the full response body, for every request that got an HTTP answer (errors included). A request with no answer has no latency and is counted under Errors.

| Route | Requests | Requests/s | p50 ms | p95 ms | p99 ms | max ms | Errors |
|---|---|---|---|---|---|---|---|
| board | 1,173 | 9.7 | 0.7 | 52.3 | 66.3 | 245.8 | 0 |
| candles | 1,735 | 14.4 | 12.6 | 30.3 | 40.9 | 237.5 | 0 |
| holders | 723 | 6.0 | 28.8 | 95.2 | 128.2 | 534.0 | 0 |
| open | 951 | 7.9 | 29.8 | 96.7 | 269.1 | 546.0 | 0 |
| overview | 920 | 7.6 | 16.2 | 33.3 | 44.9 | 208.4 | 0 |
| pulse | 1,803 | 14.9 | 2.1 | 45.7 | 75.4 | 244.2 | 0 |
| search | 703 | 5.8 | 8.2 | 109.7 | 125.4 | 267.6 | 0 |
| status | 595 | 4.9 | 0.3 | 17.6 | 25.1 | 91.0 | 0 |
| tokens | 1,152 | 9.6 | 0.3 | 17.6 | 23.6 | 179.6 | 0 |
| top-traders | 551 | 4.6 | 20.3 | 86.7 | 110.6 | 512.0 | 0 |
| trades | 1,352 | 11.2 | 13.6 | 25.3 | 38.8 | 193.4 | 0 |

ClickHouse, statements of the read API that started in this step (server clock 1795902044 to 1795902166):

| Statements | Failed | Rows read | Bytes read | Peak memory of one statement | Sum of statement memory | Statement p50 ms | p95 ms | p99 ms | max ms |
|---|---|---|---|---|---|---|---|---|---|
| 12,713 | 0 | 856,183,819 | 65.3 GiB | 191.4 MiB | 160.4 GiB | 10 | 52 | 80 | 174 |

The statements that read the most bytes:

| Tables | Statement starts with | Count | Failed | Rows read | Bytes read | Peak memory | p50 ms | p99 ms |
|---|---|---|---|---|---|---|---|---|
| robinhood.token_trader_stats | `SELECT hex(trader) AS j_trader, toString(sum(buys)) AS j_buys, toString(sum(sells)) AS j_s` | 947 | 0 | 107,855,055 | 22.7 GiB | 191.4 MiB | 10 | 90 |
| robinhood.token_meta robinhood.tokens | `SELECT hex(m.token) AS j_token, m.name AS j_name, m.symbol AS j_symbol, m.image_uri` | 267 | 0 | 508,084,264 | 20.3 GiB | 25.1 MiB | 75 | 140 |
| robinhood.balances robinhood.pools_by_token robinhood.tokens | `SELECT hex(holder) AS j_holder, toString(sum(delta_raw)) AS j_balance_raw FROM balances WH` | 1,027 | 0 | 103,520,723 | 6.7 GiB | 147.5 MiB | 14 | 66 |
| robinhood.token_trader_stats | `SELECT hex(trader) AS j_trader, toString(sum(buys)) AS j_buys, toString(sum(sells)) AS j_s` | 235 | 0 | 45,227,766 | 3.4 GiB | 4.6 MiB | 23 | 34 |
| robinhood.trades | `SELECT toString(block_number) AS j_block, log_index, toUnixTimestamp(block_time) AS j_time` | 2,303 | 0 | 11,304,368 | 2.4 GiB | 73.1 MiB | 7 | 25 |
| robinhood.token_board | `SELECT multiIf(graduated = 1, 'migrated', progress_bps >= 5000 AND progres` | 57 | 0 | 3,012,101 | 2.3 GiB | 59.7 MiB | 60 | 73 |
| robinhood.token_board | `SELECT 'recent' AS stage, hex(token) AS j_token, toString(version) AS j_version, t` | 56 | 0 | 2,957,749 | 2.2 GiB | 64.5 MiB | 44 | 97 |
| robinhood.token_trader_stats | `SELECT hex(trader) AS j_trader, toString(sum(buys)) AS j_buys, toString(sum(sells)) AS j_s` | 287 | 0 | 35,984,046 | 2.2 GiB | 4.4 MiB | 16 | 40 |
| robinhood.candles_1h | `SELECT intDiv(toUnixTimestamp(bucket), 86400) * 86400 AS ts, argMinMerge(open) AS o` | 700 | 0 | 6,904,348 | 910.2 MiB | 4.3 MiB | 8 | 20 |
| robinhood.candles_1m | `SELECT toString(sumIf(trades, bucket >= now() - INTERVAL 1 MINUTE)) AS trades_1m, ` | 1,201 | 0 | 3,761,505 | 582.5 MiB | 4.2 MiB | 13 | 21 |
| robinhood.candles_1m | `SELECT intDiv(toUnixTimestamp(bucket), 60) * 60 AS ts, argMinMerge(open) AS o, ` | 1,035 | 0 | 3,888,909 | 551.9 MiB | 4.2 MiB | 7 | 13 |
| robinhood.token_state | `SELECT hex(token) AS j_token, toString(version) AS j_version, toString(as_of_block) AS j_a` | 2,386 | 0 | 2,395,372 | 470.9 MiB | 8.1 MiB | 14 | 19 |

Everything else on the server in the same window (the fold, other clients): 4,433 statements, 8.5 GiB read, 19.1 MiB written, peak statement memory 272.4 MiB.

## 100 users, 120.73 s

Latency is the time to the full response body, for every request that got an HTTP answer (errors included). A request with no answer has no latency and is counted under Errors.

| Route | Requests | Requests/s | p50 ms | p95 ms | p99 ms | max ms | Errors |
|---|---|---|---|---|---|---|---|
| board | 2,344 | 19.4 | 0.7 | 18.0 | 71.3 | 272.4 | 0 |
| candles | 3,505 | 29.0 | 11.7 | 29.5 | 38.0 | 232.7 | 0 |
| holders | 1,352 | 11.2 | 21.8 | 91.8 | 269.0 | 592.3 | 0 |
| open | 1,911 | 15.8 | 22.8 | 89.6 | 136.4 | 568.1 | 0 |
| overview | 1,940 | 16.1 | 14.2 | 32.6 | 40.9 | 179.6 | 0 |
| pulse | 3,481 | 28.8 | 2.1 | 23.2 | 79.2 | 315.6 | 0 |
| search | 1,429 | 11.8 | 7.5 | 108.6 | 120.4 | 317.9 | 0 |
| status | 1,189 | 9.8 | 0.3 | 17.4 | 25.2 | 143.8 | 0 |
| tokens | 2,333 | 19.3 | 0.3 | 17.9 | 25.6 | 201.7 | 0 |
| top-traders | 1,211 | 10.0 | 12.7 | 83.1 | 252.4 | 562.4 | 0 |
| trades | 2,765 | 22.9 | 12.5 | 25.5 | 39.1 | 231.6 | 0 |

ClickHouse, statements of the read API that started in this step (server clock 1795902195 to 1795902316):

| Statements | Failed | Rows read | Bytes read | Peak memory of one statement | Sum of statement memory | Statement p50 ms | p95 ms | p99 ms | max ms |
|---|---|---|---|---|---|---|---|---|---|
| 19,938 | 0 | 1,202,788,373 | 93.0 GiB | 194.1 MiB | 260.3 GiB | 10 | 51 | 82 | 269 |

The statements that read the most bytes:

| Tables | Statement starts with | Count | Failed | Rows read | Bytes read | Peak memory | p50 ms | p99 ms |
|---|---|---|---|---|---|---|---|---|
| robinhood.token_trader_stats | `SELECT hex(trader) AS j_trader, toString(sum(buys)) AS j_buys, toString(sum(sells)) AS j_s` | 1,447 | 0 | 159,130,348 | 33.5 GiB | 194.1 MiB | 10 | 95 |
| robinhood.token_meta robinhood.tokens | `SELECT hex(m.token) AS j_token, m.name AS j_name, m.symbol AS j_symbol, m.image_uri` | 364 | 0 | 706,873,221 | 28.3 GiB | 23.0 MiB | 76 | 119 |
| robinhood.balances robinhood.pools_by_token robinhood.tokens | `SELECT hex(holder) AS j_holder, toString(sum(delta_raw)) AS j_balance_raw FROM balances WH` | 1,479 | 0 | 141,667,199 | 9.1 GiB | 147.7 MiB | 15 | 78 |
| robinhood.trades | `SELECT toString(block_number) AS j_block, log_index, toUnixTimestamp(block_time) AS j_time` | 4,676 | 0 | 23,961,925 | 5.1 GiB | 74.0 MiB | 8 | 29 |
| robinhood.token_trader_stats | `SELECT hex(trader) AS j_trader, toString(sum(buys)) AS j_buys, toString(sum(sells)) AS j_s` | 310 | 0 | 57,812,053 | 4.4 GiB | 4.6 MiB | 23 | 43 |
| robinhood.token_trader_stats | `SELECT hex(trader) AS j_trader, toString(sum(buys)) AS j_buys, toString(sum(sells)) AS j_s` | 410 | 0 | 51,526,235 | 3.1 GiB | 4.5 MiB | 17 | 41 |
| robinhood.token_board | `SELECT multiIf(graduated = 1, 'migrated', progress_bps >= 5000 AND progres` | 58 | 0 | 3,015,017 | 2.3 GiB | 59.5 MiB | 60 | 166 |
| robinhood.token_board | `SELECT 'recent' AS stage, hex(token) AS j_token, toString(version) AS j_version, t` | 57 | 0 | 2,975,394 | 2.2 GiB | 62.9 MiB | 44 | 131 |
| robinhood.candles_1h | `SELECT intDiv(toUnixTimestamp(bucket), 86400) * 86400 AS ts, argMinMerge(open) AS o` | 1,368 | 0 | 13,315,510 | 1.7 GiB | 4.4 MiB | 9 | 23 |
| robinhood.candles_1m | `SELECT intDiv(toUnixTimestamp(bucket), 60) * 60 AS ts, argMinMerge(open) AS o, ` | 2,137 | 0 | 7,026,846 | 984.9 MiB | 4.2 MiB | 7 | 14 |
| robinhood.candles_1m | `SELECT toString(sumIf(trades, bucket >= now() - INTERVAL 1 MINUTE)) AS trades_1m, ` | 1,809 | 0 | 5,163,459 | 780.7 MiB | 4.2 MiB | 14 | 23 |
| robinhood.token_state | `SELECT hex(token) AS j_token, toString(version) AS j_version, toString(as_of_block) AS j_a` | 2,886 | 0 | 2,888,427 | 559.7 MiB | 8.1 MiB | 14 | 60 |

Everything else on the server in the same window (the fold, other clients): 4,140 statements, 10.7 GiB read, 17.0 MiB written, peak statement memory 528.1 MiB.

## 200 users, 120.77 s

Latency is the time to the full response body, for every request that got an HTTP answer (errors included). A request with no answer has no latency and is counted under Errors.

| Route | Requests | Requests/s | p50 ms | p95 ms | p99 ms | max ms | Errors |
|---|---|---|---|---|---|---|---|
| board | 4,575 | 37.9 | 0.7 | 9.5 | 65.1 | 375.7 | 0 |
| candles | 6,935 | 57.4 | 12.2 | 28.9 | 42.1 | 615.3 | 0 |
| holders | 2,840 | 23.5 | 2.0 | 82.9 | 123.0 | 651.0 | 0 |
| open | 3,723 | 30.8 | 18.7 | 81.3 | 126.2 | 698.0 | 0 |
| overview | 3,787 | 31.4 | 0.8 | 27.6 | 39.3 | 603.1 | 0 |
| pulse | 7,002 | 58.0 | 2.1 | 12.6 | 73.5 | 364.1 | 0 |
| search | 2,822 | 23.4 | 0.8 | 103.9 | 125.3 | 635.7 | 0 |
| status | 2,371 | 19.6 | 0.3 | 17.3 | 24.7 | 156.4 | 0 |
| tokens | 4,637 | 38.4 | 0.3 | 17.7 | 27.6 | 468.8 | 0 |
| top-traders | 2,401 | 19.9 | 2.3 | 72.2 | 102.0 | 664.9 | 0 |
| trades | 5,766 | 47.7 | 12.8 | 28.4 | 44.6 | 448.0 | 0 |

ClickHouse, statements of the read API that started in this step (server clock 1795902346 to 1795902467):

| Statements | Failed | Rows read | Bytes read | Peak memory of one statement | Sum of statement memory | Statement p50 ms | p95 ms | p99 ms | max ms |
|---|---|---|---|---|---|---|---|---|---|
| 30,995 | 0 | 1,534,261,510 | 119.4 GiB | 191.4 MiB | 402.4 GiB | 9 | 44 | 82 | 265 |

The statements that read the most bytes:

| Tables | Statement starts with | Count | Failed | Rows read | Bytes read | Peak memory | p50 ms | p99 ms |
|---|---|---|---|---|---|---|---|---|
| robinhood.token_trader_stats | `SELECT hex(trader) AS j_trader, toString(sum(buys)) AS j_buys, toString(sum(sells)) AS j_s` | 1,885 | 0 | 194,227,363 | 40.8 GiB | 191.4 MiB | 11 | 105 |
| robinhood.token_meta robinhood.tokens | `SELECT hex(m.token) AS j_token, m.name AS j_name, m.symbol AS j_symbol, m.image_uri` | 462 | 0 | 898,156,575 | 35.8 GiB | 19.0 MiB | 78 | 198 |
| robinhood.balances robinhood.pools_by_token robinhood.tokens | `SELECT hex(holder) AS j_holder, toString(sum(delta_raw)) AS j_balance_raw FROM balances WH` | 1,953 | 0 | 171,331,817 | 11.0 GiB | 147.5 MiB | 16 | 84 |
| robinhood.trades | `SELECT toString(block_number) AS j_block, log_index, toUnixTimestamp(block_time) AS j_time` | 9,489 | 0 | 46,536,152 | 9.9 GiB | 74.1 MiB | 8 | 31 |
| robinhood.token_trader_stats | `SELECT hex(trader) AS j_trader, toString(sum(buys)) AS j_buys, toString(sum(sells)) AS j_s` | 412 | 0 | 74,438,420 | 5.7 GiB | 4.7 MiB | 24 | 53 |
| robinhood.token_trader_stats | `SELECT hex(trader) AS j_trader, toString(sum(buys)) AS j_buys, toString(sum(sells)) AS j_s` | 480 | 0 | 58,975,371 | 3.6 GiB | 4.5 MiB | 18 | 56 |
| robinhood.candles_1h | `SELECT intDiv(toUnixTimestamp(bucket), 3600) * 3600 AS ts, argMinMerge(open) AS o, ` | 2,809 | 0 | 27,633,270 | 3.5 GiB | 4.3 MiB | 9 | 22 |
| robinhood.token_board | `SELECT multiIf(graduated = 1, 'migrated', progress_bps >= 5000 AND progres` | 58 | 0 | 3,023,561 | 2.3 GiB | 59.5 MiB | 61 | 203 |
| robinhood.token_board | `SELECT 'recent' AS stage, hex(token) AS j_token, toString(version) AS j_version, t` | 58 | 0 | 3,016,182 | 2.3 GiB | 59.7 MiB | 45 | 191 |
| robinhood.candles_1m | `SELECT intDiv(toUnixTimestamp(bucket), 60) * 60 AS ts, argMinMerge(open) AS o, ` | 4,126 | 0 | 13,931,606 | 1.9 GiB | 4.5 MiB | 8 | 19 |
| robinhood.candles_1m | `SELECT toString(sumIf(trades, bucket >= now() - INTERVAL 1 MINUTE)) AS trades_1m, ` | 2,363 | 0 | 6,428,334 | 960.3 MiB | 4.3 MiB | 14 | 32 |
| robinhood.token_state | `SELECT hex(token) AS j_token, toString(version) AS j_version, toString(as_of_block) AS j_a` | 3,209 | 0 | 3,221,941 | 616.3 MiB | 8.1 MiB | 14 | 42 |

Everything else on the server in the same window (the fold, other clients): 4,290 statements, 9.4 GiB read, 14.9 MiB written, peak statement memory 279.0 MiB.

## How to read this

* The route and token weights are assumptions, not recorded traffic.
* The users are closed-loop: each waits for its answer, then thinks, then asks again. When the API slows down the request rate falls with it.
* Latency includes the network between this machine and the target.
* The ClickHouse figures cover every client of the read API in the window, not only this tool. A cached answer costs no statement, so statements are fewer than requests.
* The cost cannot be split by route: the API does not tag its statements. The statement table groups by statement shape instead.
