# Independent ClickHouse query-workload forensics — prod `clickhouse-0` (24.8.14.39)

Measured 2026-09-30 14:00-16:30 UTC via the read-only ops MCP `ch_query` (user `ops_mcp_ro`). No numbers were copied from the 09-30 audit; every figure below has its SQL and window. `system.query_log` on the box spans `2026-09-24 00:00:00` .. `2026-09-30 14:00:54` (24,350,816 rows at 14:00Z), so "7 d" is 6.6 days.

Windows used throughout:
- **24 h** = `event_time >= '2026-09-29 14:00:00' AND event_time < '2026-09-30 14:00:00'`
- **7 d** = `event_date >= '2026-09-24'` (09-24 00:00 .. 09-30 14:00; 09-30 is a partial day of 14 h)

Caveats that apply to every number:
- `quantile()` in ClickHouse is reservoir-sampled (approximate); repeated runs on the same window differ by a few % at p95 (e.g. SELECT p95 came back 136 ms and 122 ms in two runs). Where it matters I say which.
- Bytes are raw decimal from `read_bytes` (uncompressed bytes as ClickHouse counts them); 1 TiB = 1.0995e12. I quote TB (decimal) and TiB side by side where comparing to the audit.
- `written_rows` on an INSERT includes materialized-view fan-out (see Part 5: trades inserts write exactly 6x the trade rows).

---

## PART 1 — Workload overview

### 1.1 24 h by type and kind

```sql
SELECT type, query_kind, count() AS n, sum(read_rows) AS rr, sum(read_bytes) AS rb, sum(result_rows) AS res_r,
       sum(result_bytes) AS res_b, sum(written_rows) AS wr,
       quantile(0.5)(query_duration_ms) AS p50, quantile(0.95)(query_duration_ms) AS p95, quantile(0.99)(query_duration_ms) AS p99,
       quantile(0.95)(memory_usage) AS mem_p95, max(memory_usage) AS mem_max
FROM system.query_log
WHERE event_time >= '2026-09-29 14:00:00' AND event_time < '2026-09-30 14:00:00'
  AND type IN ('QueryFinish','ExceptionWhileProcessing','ExceptionBeforeStart')
GROUP BY type, query_kind ORDER BY type, n DESC
```

| type | kind | count | read_rows | read_bytes | result_rows | result_bytes | written_rows | p50 / p95 / p99 ms | mem p95 / max |
|---|---|---|---|---|---|---|---|---|---|
| QueryFinish | Select | **1,473,863** (17.1/s) | **668.89 G** | **51.30 TB = 46.66 TiB** | **147.09 M** | 23.54 GB | 0 | 7 / 136 / 987 | 9.5 MB / 2.47 GB |
| QueryFinish | Insert | 284,644 (3.3/s) | 6.78 G | 1.51 TB | 1,263.25 M | 300.6 GB | **1,263,254,512** | 2 / 69 / 99 | 10.2 MB / 703 MB |
| QueryFinish | Alter | 6,432 | 0 | 0 | | | | 21 / 950 / 1,162 | 4.4 MB / 4.5 MB |
| QueryFinish | Create | 451 | | | | | | 0 / 14 / 56 | |
| QueryFinish | Delete (lightweight) | 102 | | | | | | 5,123 / 8,835 / 10,148 | |
| QueryFinish | Drop | 12 | | | | | | 0 / 7 / 10 | |
| QueryFinish | Explain / Describe | 4 / 1 | | | | | | | |
| ExceptionBeforeStart | Select | 7,411 | 0 | 0 | | | | | |
| ExceptionWhileProcessing | Select | **2,917** | 126.65 G | **15.69 TB = 14.27 TiB** | 0 | 0 | | 15,001 / 60,026 / 60,118 | 155 MB / 888 MB |

Derived: whole-workload SELECT amplification = 668.89 G / 147.09 M = **4,547 rows read per result row**; bytes 51.30 TB / 23.54 GB = **2,179x**. Killed SELECTs read 15.69 TB = 23.4 % of all SELECT bytes (finished + killed = 66.99 TB); i.e. **for every 4 bytes read, 1 byte was read by a query that then died**.

`query_kind='Delete'` is ClickHouse's kind for lightweight `DELETE FROM`; a text check (`query ILIKE 'DELETE FROM%'`) gives the same 102 in this window (see Part 6).

### 1.2 7 d by day (QueryFinish only, user-agnostic)

```sql
SELECT event_date, query_kind, count() AS n, sum(read_rows) AS rr, sum(read_bytes) AS rb, sum(result_rows) AS res_r,
       sum(result_bytes) AS res_b, sum(written_rows) AS wr,
       quantile(0.5)(query_duration_ms) AS p50, quantile(0.95)(query_duration_ms) AS p95, quantile(0.99)(query_duration_ms) AS p99,
       quantile(0.95)(memory_usage) AS mem_p95, max(memory_usage) AS mem_max
FROM system.query_log WHERE event_date >= '2026-09-24' AND type = 'QueryFinish'
  AND query_kind IN ('Select','Insert','Alter','Delete') GROUP BY event_date, query_kind ORDER BY event_date, query_kind
```

SELECT:

| day | count | read_rows | read_bytes (TB / TiB) | result_rows | p50 / p95 / p99 ms | mem max |
|---|---|---|---|---|---|---|
| 09-24 | 1,672,151 | 1,080.4 G | 61.70 / 56.1 | 21.16 M | 5 / 68 / 668 | 2.23 GB |
| 09-25 | 1,958,448 | 1,157.0 G | 71.77 / 65.3 | 83.80 M | 6 / 109 / 720 | 2.61 GB |
| 09-26 | 1,630,893 | 1,002.1 G | 62.68 / 57.0 | 118.17 M | 5 / 114 / 758 | 3.44 GB |
| 09-27 | 1,607,105 | 848.4 G | 66.37 / 60.4 | 63.29 M | 5 / 90 / 822 | 2.59 GB |
| 09-28 | 1,305,374 | 1,468.0 G | **107.39 / 97.7** | 31.06 M | 8 / **619** / 1,108 | 1.90 GB |
| 09-29 | 1,334,385 | 1,294.2 G | **95.32 / 86.7** | 146.60 M | 8 / **509** / 1,061 | 2.15 GB |
| 09-30 (14 h) | 832,860 | 231.1 G | 18.98 / 17.3 | 13.31 M | 6 / 56 / 722 | 2.47 GB |

Note the 09-30 half-day: 18.98 TB in 14 h = 32.5 TB/day pace, i.e. **the read volume dropped ~3x vs 09-28/29 and ~2x vs 09-24..27** (Part 7 shows why: the candles_1m re-seed and the Blob-heavy families stopped around 09-30 00:00-02:00 UTC).

INSERT / ALTER / DELETE:

| day | inserts | written_rows | ins p50/p95/p99 ms | alters | alter p50/p95 ms | lightweight deletes | delete p50/p95 ms |
|---|---|---|---|---|---|---|---|
| 09-24 | 209,331 | 106.4 M | 2/35/49 | 0 | | 0 | |
| 09-25 | 214,996 | 114.7 M | 2/41/64 | 276 | 6/14 | 0 | |
| 09-26 | 257,691 | **1,226.4 M** | 2/49/73 | 3,379 | 10/44 | 0 | |
| 09-27 | 310,109 | 185.8 M | 2/62/90 | 5,623 | 22/770 | 530 | 4,245/7,692 |
| 09-28 | 322,770 | 151.4 M | 3/75/111 | 5,641 | 41/976 | 748 | 4,410/8,043 |
| 09-29 | 316,507 | **1,283.1 M** | 3/74/111 | 5,909 | 34/993 | 508 | 4,784/8,871 |
| 09-30 (14 h) | 154,305 | 56.8 M | 2/62/79 | 3,676 | 19/929 | 0 | |

`written_rows` swings 10x day to day (106 M .. 1,283 M) while insert count only moves 1.5x. That is the `INSERT INTO candles_1m_backfill_null SELECT` re-seed (Part 5) whose `written_rows` counts the MV fan-out of a whole day's trades; it ran on 09-26 and 09-29 but not 09-24/25/27/28/30 in this log. The audit's "1.26 G written rows/day" is therefore a re-seed-day number, not a steady state (steady state is ~110-190 M/day).

### 1.3 By user (24 h)

```sql
SELECT user, query_kind, type, count() AS n, sum(read_rows) AS rr, sum(read_bytes) AS rb, sum(result_rows) AS res_r,
       quantile(0.5)(query_duration_ms) AS p50, quantile(0.95)(query_duration_ms) AS p95
FROM system.query_log WHERE event_time >= '2026-09-29 14:00:00' AND event_time < '2026-09-30 14:00:00'
  AND type IN ('QueryFinish','ExceptionWhileProcessing','ExceptionBeforeStart') GROUP BY user, query_kind, type ORDER BY n DESC LIMIT 40
```

Only two users exist in the log: `trenchers` (the app) and `ops_mcp_ro` (this MCP).

| user | kind / type | n | read_bytes | read_rows | result_rows | p50 / p95 |
|---|---|---|---|---|---|---|
| trenchers | Select finished | 1,473,616 | 51.07 TB | 665.34 G | 147.09 M | 7 / 138 |
| trenchers | Select killed (ExceptionWhileProcessing) | 2,915 | 15.59 TB | 124.98 G | 0 | 15,001 / 60,026 |
| trenchers | Select rejected (ExceptionBeforeStart) | 7,373 | 0 | | | |
| trenchers | Insert | 284,644 | 1.51 TB | | | 2 / 68 |
| trenchers | Alter | 6,432 | | | | 21 / 950 |
| trenchers | Delete | 102 | | | | 5,123 / 8,835 |
| trenchers | Create | 451 | | | | |
| ops_mcp_ro | Select finished | 247 | 0.228 TB | 3.55 G | 4,943 | 17 / 3,665 |
| ops_mcp_ro | Select killed | 2 | 0.096 TB | 1.67 G | | 30,067 |
| ops_mcp_ro | Select rejected | 38 | | | | |
| ops_mcp_ro | Explain / Describe | 4 / 1 | | | | |

ops_mcp_ro = 0.017 % of SELECT calls and **0.63 % of SELECT bytes** (0.324 TB of 51.3 TB incl. its 2 timeouts) in this window; see Part 9.

### 1.4 By `log_comment` (24 h)

```sql
SELECT extract(log_comment, 'lane=([a-z_]+)') AS lane, extract(log_comment, 'writer=([a-z_]+)') AS writer, log_comment = '' AS empty_lc,
       count() AS n, sum(read_rows) AS rr, sum(read_bytes) AS rb, sum(result_rows) AS res_r,
       quantile(0.5)(query_duration_ms) AS p50, quantile(0.95)(query_duration_ms) AS p95, sum(ProfileEvents['ReadBufferFromAzureBytes']) AS azure_b
FROM system.query_log WHERE event_time >= '2026-09-29 14:00:00' AND event_time < '2026-09-30 14:00:00'
  AND type = 'QueryFinish' AND query_kind = 'Select' GROUP BY lane, writer, empty_lc ORDER BY rb DESC LIMIT 40
```

Result: **one row**. `empty_lc = 1`, n = 1,473,863, i.e. **100 % of finished SELECTs have an empty `log_comment`**. There are no lane=/writer=/shape-id tags on any read. The "lane" column in `ops.ch_query_shapes_hourly` (and in the audit's lane table) is therefore not from `log_comment`; it must be derived from the settings profile (see 1.5), which is what I use below.

Only INSERTs carry a log_comment (`st-indexer writer=live table=trades lane=live rows=N`, see Part 5); 246,022 of 284,644 inserts (86 %) have an empty one too.

### 1.5 By lane, derived from the settings profile (no log_comment exists)

Lane rule used everywhere below: `Settings['priority']='10'` = **background** (st_background profile: max_threads 1), `Settings['priority']='1'` = **interactive** (st_interactive: max_threads 4), no priority = **unlaned** (default profile, max_execution_time 600).

```sql
SELECT multiIf(Settings['priority']='10','background', Settings['priority']='1','interactive', 'unlaned') AS lane, type,
       count() AS n, sum(read_rows) AS rr, sum(read_bytes) AS rb, sum(result_rows) AS res_r,
       sum(ProfileEvents['ReadBufferFromAzureBytes']) AS azure_b, sum(ProfileEvents['AzureGetObject']) AS azure_get,
       sum(ProfileEvents['OSCPUVirtualTimeMicroseconds']) AS cpu_us,
       quantile(0.5)(query_duration_ms) AS p50, quantile(0.95)(query_duration_ms) AS p95, quantile(0.99)(query_duration_ms) AS p99
FROM system.query_log WHERE event_time >= '2026-09-29 14:00:00' AND event_time < '2026-09-30 14:00:00'
  AND type IN ('QueryFinish','ExceptionWhileProcessing','ExceptionBeforeStart') AND query_kind = 'Select' AND user='trenchers'
GROUP BY lane, type ORDER BY lane, type
```

24 h (user trenchers):

| lane | outcome | calls | read_rows | read_bytes | result_rows | Azure bytes | AzureGetObject | CPU (core-s) | p50 / p95 / p99 ms |
|---|---|---|---|---|---|---|---|---|---|
| background | finished | 1,090,824 | 586.0 G | 43.24 TB (**84.7 % of finished bytes**) | 135.9 M | 443.2 GB | 361,805 | 56,591 | 8 / 206 / 1,031 |
| background | killed | 2,803 | 122.5 G | 15.15 TB | 0 | **2,079 GB** | 834,206 | 20,662 | 15,001 / 60,030 / 60,121 |
| background | rejected | 95 | | | | | | | |
| interactive | finished | 327,517 | 64.6 G | 6.97 TB (13.7 %) | 9.3 M | 41.7 MB | 299 | 7,551 | 4 / 41 / 144 |
| interactive | killed | 110 | 2.5 G | 0.44 TB | 0 | 0.33 GB | 157 | 486 | 5,001 / 8,022 / 8,033 |
| interactive | rejected | 79 | | | | | | | |
| unlaned | finished | 55,275 | 14.7 G | 0.86 TB (1.7 %) | 1.85 M | 0 | 0 | 1,277 | 6 / 85 / 270 |
| unlaned | rejected | **7,199** | | | | | | | |
| unlaned | killed | 2 | | | | | | | |

Same query with `event_date >= '2026-09-24'` (7 d):

| lane | outcome | calls | read_rows | read_bytes | result_rows | Azure bytes | CPU (core-s) |
|---|---|---|---|---|---|---|---|
| background | finished | 7,832,915 | 6,355.9 G | 429.97 TB (391.1 TiB) | 393.4 M | 2,175 GB | 489,600 |
| background | killed | 14,461 | 628.5 G | 65.16 TB | 0 | **7,347 GB** | 95,019 |
| background | rejected | 383 | | | | | |
| interactive | finished | 1,808,991 | 331.2 G | 30.39 TB | 44.7 M | 2.0 GB | 35,710 |
| interactive | killed | 582 | 15.2 G | 2.83 TB | 0 | 3.0 GB | 2,948 |
| interactive | rejected | 375 | | | | | |
| unlaned | finished | 699,175 | 357.7 G | 22.18 TB | 39.3 M | 0.53 GB | 24,995 |
| unlaned | rejected | 8,523 | | | | | |
| unlaned | killed | 67 | | | | | |

Derived (7 d): background finished + killed = 495.1 TB of 550.5 TB total SELECT bytes = **89.9 %** (finished-only: 430.0 / 482.5 = 89.1 %). Azure bytes: killed background queries pulled 7,347 GB vs 2,175 GB for all finished background = **77.1 % of all Azure bytes belong to queries that were then killed**. Interactive touched Azure for 2.0 GB finished + 3.0 GB killed over 7 d (= 0.05 % of Azure traffic, 0.007 % of interactive bytes): not literally never, but negligible. CPU: background = 584.6 k core-s of 648.3 k (90.2 %); the killed background queries alone burnt 95 k core-s = 14.7 % of all SELECT CPU.

Exact SELECT latency (24 h, user trenchers, QueryFinish):

```sql
SELECT quantileExact(0.5)(query_duration_ms) AS p50, quantileExact(0.95)(query_duration_ms) AS p95, quantileExact(0.99)(query_duration_ms) AS p99,
       quantileExact(0.999)(query_duration_ms) AS p999, sum(query_duration_ms)/1000 AS sum_s, count() AS n
FROM system.query_log WHERE event_time >= '2026-09-29 14:00:00' AND event_time < '2026-09-30 14:00:00' AND type = 'QueryFinish' AND query_kind = 'Select' AND user='trenchers'
```

p50 **7 ms**, p95 **129 ms**, p99 **948 ms**, p99.9 9,313 ms; total wall 98,702 s (1.14 core-days) over 1,473,616 calls.

### 1.6 By client / interface / HTTP method

```sql
SELECT interface, http_method, http_user_agent, client_name, Settings['max_execution_time'] AS met, Settings['priority'] AS prio, Settings['max_threads'] AS mt, Settings['max_rows_to_read'] AS mrr,
       count() AS n, sum(read_bytes) AS rb, sum(read_rows) AS rr, sum(result_rows) AS res_r, quantile(0.5)(query_duration_ms) AS p50, quantile(0.95)(query_duration_ms) AS p95, sum(ProfileEvents['ReadBufferFromAzureBytes']) AS azure_b
FROM system.query_log WHERE event_time >= '2026-09-29 14:00:00' AND event_time < '2026-09-30 14:00:00' AND type = 'QueryFinish' AND query_kind = 'Select'
GROUP BY ALL ORDER BY n DESC LIMIT 40
```

- `interface` = 2 (HTTP) for 100 % of SELECTs; `client_name` is empty for all. `http_user_agent` is `clickhouse-rs/0.13.3 (lv:rust/1.73.0, os:linux)` for every app query; the ops MCP shows an empty UA.
- `http_method` 1 (GET) carries 1,459,371 app SELECTs; method 2 (POST) carries ~14.5 k (the `IN [...]` long-list shapes). This matters for (c) in Part 8: the Code-164 rejections are the POSTed statements.
- The per-call `max_execution_time` is set by the caller and is the real "deadline" signal. Top buckets (24 h finished SELECTs):

| profile (met s / prio / threads / max_rows) | calls | read_bytes | result_rows | p50 / p95 ms | Azure bytes |
|---|---|---|---|---|---|
| 60 / bg / 1 / - | 531,859 | 20.82 TB | 113.2 M | 5 / 177 | 216.9 GB |
| 5 / bg / 1 / - | 283,856 | 6.26 TB | 0.93 M | 8 / 84 | 12 MB |
| 60 / int / 4 / - | 236,454 | 0.96 TB | 65 k | 4 / 8 | 0 |
| 10 / bg / 1 / - | 169,173 | 0.40 TB | 2.66 M | 10 / 44 | 53 MB |
| 5 / int / 4 / 20 M | 64,784 | 1.12 TB | 2.33 M | 9 / 55 | 0 |
| 600 / default / - / - | 41,364 | 0.15 TB | 167 k | 6 / 58 | 0 |
| 5 / bg / 1 / 4 M | 40,113 | 0.11 TB | 40 k | 6 / 13 | 0 |
| **15 / bg / 1 / -** | 24,585 | **6.14 TB** | 356 k | 176 / 1,687 | 159.5 GB |
| 300 / bg / 1 / - | 1,193 | 5.40 TB | 1.42 M | 736 / 35,244 | 0 |
| 5 / int / 4 / - | 2,636 | 2.74 TB | 456 k | 70 / 2,118 | 0 |
| 8 / int / 4 / - | 2,467 | 1.36 TB | 6.31 M | 83 / 978 | 42 MB |
| 60 / bg / 1 / 50 M | 2,034 | 1.08 TB | 2,034 | 647 / 3,660 | 2.9 GB |
| 600 / bg / 1 / - | 681 | 0.40 TB | 10.3 M | 11 / 15,295 | 60.6 GB |
| 14, 13, 12, 11, 9, 8, 7, 6 / bg / 1 (the counter-rebuild deadline ladder) | 556, 415, 297, 281, 174, 151, 150, 133 | 0.56, 0.43, 0.29, 0.29, 0.11, 0.12, 0.10, 0.09 TB | = calls (1 row each) | p95 3.7-8.6 s | 0.07-0.9 GB each |

Two observations: (1) the counter-rebuild family runs with a **descending per-call deadline (15 s, 14, 13 ... 3 s)** — a retry ladder where each retry re-reads the same mint with a shorter deadline and 1 result row; (2) the profile with `max_execution_time=300` (1,193 calls, 5.40 TB, p95 35 s) is the mint-classification scan.

### 1.7 Exception histogram, 7 d by day

```sql
SELECT event_date, exception_code, type, count() AS n, sum(read_bytes) AS rb, sum(read_rows) AS rr, sum(ProfileEvents['ReadBufferFromAzureBytes']) AS azure_b, quantile(0.5)(query_duration_ms) AS p50
FROM system.query_log WHERE event_date >= '2026-09-24' AND type IN ('ExceptionWhileProcessing','ExceptionBeforeStart')
GROUP BY event_date, exception_code, type ORDER BY event_date, n DESC
```

Code 159 = TIMEOUT_EXCEEDED, 164 = READONLY, 158 = TOO_MANY_ROWS, 307 = TOO_MANY_BYTES, 241 = MEMORY_LIMIT_EXCEEDED, 394 = QUERY_WAS_CANCELLED, 210 = NETWORK_ERROR, 47 = UNKNOWN_IDENTIFIER, 62 = SYNTAX_ERROR, 60 = UNKNOWN_TABLE, 184/181/386/43/1 = misc (illegal aggregation, illegal type, etc.). Codes 202 (too many simultaneous) and 252 (too many parts) did **not occur at all** in the 7 days.

| day | 159 timeout (n / TB read / Azure GB / p50 s) | 164 readonly | 158 rows | 307 bytes (n / TB) | 241 memory (n / TB) | 394 cancelled | 210 network | 47 / 62 / 60 |
|---|---|---|---|---|---|---|---|---|
| 09-24 | 1,670 / 6.97 / 340 / 11.0 | 0 | 28 | 6 / 0.006 | 39 / 0.058 | 11 | 9 | 57 / 1 / 0 |
| 09-25 | 1,902 / 8.17 / 567 / 12.0 | 246 | 64 | 22 / 0.024 | 136 / 0.199 | 11 | 2 | 18 / 2 / 2 |
| 09-26 | 2,142 / 9.74 / 669 / 15.0 | 544 | 228 | 49 / 0.088 | 223 / 0.334 | 17 | 4 | 18 / 5 / 1 |
| 09-27 | 2,346 / 10.13 / 1,154 / 15.0 | 505 | 153 | 75 / 0.134 | 50 / 0.076 | 16 | 7 | 7 / 5 / 1 |
| 09-28 | 2,091 / 10.30 / 1,637 / 15.0 | 0 | 75 | 46 / 0.076 | 0 | 21 | 52 | 7 / 3 / 1 |
| 09-29 | 2,445 / 13.23 / 1,854 / 15.0 | 2,160 | 156 | 79 / 0.133 | 2 / 0.001 | 34 | 2 | 12 / 0 / 0 |
| 09-30 (14 h) | 1,578 / 8.51 / 1,096 / 15.0 | **5,051** | 51 | 35 / 0.057 | 0 | 6 | 1 | 21 / 0 / 0 |
| **7 d total** | **14,174 / 67.06 TB / 7,317 GB** | **8,506** | 755 | 312 / 0.52 TB | 450 / 0.67 TB | 116 | 77 | 140 / 16 / 5 |

Killed-work totals over 7 d (ExceptionWhileProcessing, all codes): **68.3 TB read and discarded** (67.06 TB of it by the 159 timeouts), and **7.32 TB of Azure Blob egress** was pulled by queries that then died. The timeout p50 moved from 11 s (09-24) to 12 s (09-25) to 15 s (09-26 onward): the caller's deadline was raised, not the query made cheaper. Code 164 is bursty (0 on 09-24 and 09-28; 5,051 in the first 14 h of 09-30), see Part 8 (c).

Code 158/307 rows are all `ExceptionBeforeStart` for 158 (the estimator rejects on index analysis, i.e. no bytes read) and `ExceptionWhileProcessing` for 307 (bytes limit hit mid-read, 0.06-0.13 TB/day).

---

## PART 2 — Top query families

All family tables use `normalized_query_hash` (24 h window unless stated), `type IN ('QueryFinish','ExceptionWhileProcessing')` so killed calls are inside the family totals (a separate finished/killed split is in 2.6). Column key: calls; rr = sum read_rows; rb = sum read_bytes; res_r = sum result_rows; avg / p95 in ms; mem = sum(memory_usage) / max; CPU = sum ProfileEvents['OSCPUVirtualTimeMicroseconds'] in core-seconds; parts/marks = sum ProfileEvents['SelectedParts'] / ['SelectedMarks']; Azure = sum ProfileEvents['ReadBufferFromAzureBytes']; errs = calls not QueryFinish; lane from priority (bg = 10, int = 1, none = unlaned). `users` was `['trenchers']` for every family listed; `log_comment` distinct values = `['']` for every family (see 1.4), so those two columns are omitted.

Base query (ORDER BY varied per ranking):

```sql
SELECT normalized_query_hash AS h, substring(any(query),1,300) AS q, count() AS calls, sum(read_rows) AS rr, sum(read_bytes) AS rb,
       sum(result_rows) AS res_r, sum(result_bytes) AS res_b, round(avg(query_duration_ms)) AS avg_ms, quantile(0.95)(query_duration_ms) AS p95,
       sum(memory_usage) AS mem_sum, max(memory_usage) AS mem_max, sum(ProfileEvents['OSCPUVirtualTimeMicroseconds']) AS cpu_us,
       sum(ProfileEvents['SelectedParts']) AS parts, sum(ProfileEvents['SelectedRanges']) AS ranges, sum(ProfileEvents['SelectedMarks']) AS marks,
       sum(ProfileEvents['ReadBufferFromAzureBytes']) AS azure_b, sum(ProfileEvents['AzureGetObject']) AS azure_get,
       countIf(type != 'QueryFinish') AS errs, any(arrayElement(tables,1)) AS t1, groupUniqArray(Settings['priority']) AS prios, groupUniqArray(user) AS users
FROM system.query_log
WHERE event_time >= '2026-09-29 14:00:00' AND event_time < '2026-09-30 14:00:00'
  AND type IN ('QueryFinish','ExceptionWhileProcessing') AND query_kind = 'Select'
GROUP BY h ORDER BY rb DESC LIMIT 25
```

### 2.1 Top 25 by read_bytes (24 h)

| # | hash | shape (first chars of any(query)) | table | lane | calls | rr | rb | res_r | rows/call | avg / p95 ms | CPU core-s | parts (avg/call) | marks | Azure | errs |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 1980060604353290175 | `SELECT toUInt64(count()) AS tx_count, countIf(side='buy')…, sum(sol_amount_lamports)…, sum(multiIf(fee_lamports > …)) FROM trades WHERE mint=? [AND slot>=?]` (counter rebuild) | trades | bg | 17,596 | 153.07 G | **19.45 TB** | 15,394 | 8.70 M | 3,102 / 15,004 | 23,508 | 771 k (44) | 109.1 M | **1,565 GB** | **2,202** |
| 2 | 9599371870107165099 | same counters, 2nd text variant | trades | bg | 4,646 | 95.83 G | 6.61 TB | 4,249 | 20.6 M | 2,961 / 14,005 | 6,719 | 1.11 M (238) | 26.3 M | 276 GB | 397 |
| 3 | 4173943633693313223 | `sum(network_fee+counted_tip+router_fee…) AS exec_fee_lamports FROM trades WHERE mint=?` | trades | bg | 5,982 | 102.78 G | 5.70 TB | 5,976 | 17.2 M | 1,007 / 1,315 | 4,292 | 1.35 M (226) | 13.2 M | 36 GB | 6 |
| 4 | 6915726780342715240 | `SELECT mint, count(), countIf(buy)… FROM (… price from reserves …) GROUP BY mint` (classifier) | trades | bg | 396 | 21.82 G | 4.84 TB | 12,640 | 55.1 M | 29,134 / 39,005 | 9,705 | 11.5 k (29) | 2.78 M | 0 | 1 |
| 5 | 6421796252461947740 | `min(slot), max(slot), count() FROM trades WHERE mint=?` | trades | bg | 4,868 | 80.24 G | 4.24 TB | 4,861 | 16.5 M | 888 / 1,200 | 3,109 | 1.09 M (223) | 10.2 M | 2 MB | 7 |
| 6 | 11405674566686903450 | exec-fee sum with slot bound | trades | bg | 20,882 | 36.94 G | 3.96 TB | 20,791 | 1.77 M | 580 / 401 | 4,948 | 142 k (7) | 6.66 M | 373 GB | 91 |
| 7 | 9667143818541094294 | trade tape page `signature, ts, side_is_buy, trader… FROM (… trades WHERE mint=? …)` | trades | int | 441 | 15.56 G | 2.48 TB | 66,784 | 35.3 M | 1,689 / 3,774 | 2,170 | 13.5 k (31) | 2.01 M | 0 | 15 |
| 8 | 2047730818414740887 | `min(slot) FROM trades WHERE mint=?` | trades | bg | 2,453 | 40.30 G | 2.13 TB | 2,453 | 16.4 M | 1,112 / 1,886 | 1,626 | 549 k (224) | 5.13 M | 1 MB | 0 |
| 9 | 1791188618526584210 | `mint, slot, venue FROM creates FINAL WHERE block_time window AND (slot,mint) > ? ORDER BY slot, mint LIMIT 200` | creates | bg | 7,195 | 29.96 G | 2.08 TB | 1.44 M | 4.16 M | 789 / 1,127 | 4,729 | 92.9 k (12.9) | 3.72 M | 0 | 0 |
| 10 | 11105056517820972097 | buyers `groupUniqArrayIf(trader…) FROM (trades WHERE mint=? AND slot BETWEEN UNION ALL trades_unpriced …)` | trades | bg | 19,115 | 24.45 G | 1.70 TB | 343,544 | 1.28 M | 284 / 789 | 3,136 | 2.04 M (107) | 3.90 M | 143 GB | 0 |
| 11 | 15715532394523269787 | ATH `maxIf(price…) FROM trades WHERE mint=?` | trades | bg | 2,026 | 20.09 G | 1.14 TB | 1,978 | 9.9 M | 1,095 / 4,285 | 1,209 | 191 k (94) | 2.58 M | 3.6 GB | 48 |
| 12 | 12387632361329935540 | wallet PnL `trader, sumIf(...) … FROM trades WHERE trader=?…` | trades | int | 1,278 | 5.87 G | 0.92 TB | 3.18 M | 4.59 M | 556 / 2,568 | 915 | 38.6 k (30) | 972 k | 0 | 38 |
| 13 | 9357563112033748167 | `birth_slot, have_from, have_to, reached_birth FROM coverage WHERE mint=? ORDER BY updated_at DESC LIMIT 1` | coverage | int | **225,699** | 12.31 G | 0.68 TB | 46,366 | 54.5 k | 4 / 7 | 1,427 | 1.87 M (8.3) | 1.87 M | 0 | 0 |
| 14 | 16343612425245415784 | `min(min_slot), max(max_slot), sum(trades) FROM mint_daily WHERE mint=?` | mint_daily | bg | 78,898 | 12.41 G | 0.67 TB | 78,894 | 157 k | 20 / 30 | 1,130 | 3.23 M (40.9) | 3.23 M | 0 | 4 |
| 15 | 16256084089101632651 | `DISTINCT mint FROM token_card WHERE chain='solana' AND mint > ? ORDER BY mint LIMIT 2000` | token_card | bg | 9,364 | 9.62 G | 0.52 TB | 18.71 M | 1.03 M | 176 / 327 | 1,311 | 95.4 k (10.2) | 11.36 M | 0 | 0 |
| 16 | 4606877484984550836 | `block_time, slot FROM creates WHERE mint=? LIMIT 1` | creates | bg | 126,880 | 8.68 G | 0.46 TB | 10,481 | 68.4 k | 7 / 11 | 667 | 1.41 M (11.1) | 1.41 M | 0 | 0 |
| 17 | 5121043846851595349 | `count() FROM trades WHERE mint IN (…) AND toYYYYMMDD(block_time)=?` | trades | bg | 395 | 7.26 G | 0.44 TB | 395 | 18.4 M | 771 / 951 | 276 | 3,440 (8.7) | 925 k | 0 | 0 |
| 18 | 10649137807794576389 | wallet PnL variant 2 | trades | int | 194 | 4.39 G | 0.42 TB | 1.26 M | 22.7 M | 949 / 2,482 | 349 | 45.5 k (235) | 560 k | 0.37 GB | 1 |
| 19 | 13466350975193384584 | `sum(trades), sum(buys)… max(max_slot) FROM mint_daily WHERE mint=?` | mint_daily | bg | 44,383 | 6.99 G | 0.40 TB | 44,382 | 157 k | 23 / 41 | 720 | 1.82 M (40.9) | 1.82 M | 0 | 1 |
| 20 | 2513582771200687015 | trade tape page, variant 2 | trades | int | 2,205 | 2.24 G | 0.36 TB | 389,482 | 1.01 M | 73 / 150 | 308 | 12.0 k (5.5) | 289 k | 0 | 0 |
| 21 | 13144923561936856657 | `… FROM holder_book_meta WHERE mint IN (?) ORDER BY mint, ver DESC LIMIT 1 BY mint` | holder_book_meta | bg | 127,976 | 5.44 G | 0.31 TB | 75,317 | 42.5 k | 15 / 15 | 814 | 1.11 M (8.7) | 1.11 M | 0 | 5 |
| 22 | 4017208419281903905 | mint classification per day `multiIf(post_price_sol…) GROUP BY mint` | trades | bg | 335 | 1.41 G | 0.31 TB | 4.87 M | 4.2 M | 3,145 / 17,471 | 599 | 1,428 (4.3) | 178 k | 60.6 GB | 0 |
| 23 | 11641764741932642024 | wallet PnL variant 3 | trades | int | 1,036 | 1.57 G | 0.31 TB | 1.88 M | 1.52 M | 106 / 288 | 241 | 7,783 (7.5) | 260 k | 0 | 2 |
| 24 | 5490166259359471156 | `argMax(tuple(boot_epoch,balance_raw),ver) … FROM holder_state WHERE mint IN (…)` owners | holder_state | bg | 2,842 | 4.65 G | 0.28 TB | 190,703 | 1.63 M | 159 / 298 | 235 | 45.4 k (16) | 574 k | 0 | 5 |
| 25 | 8780282388546297646 | 1 s bucket counts `bucket_ts, kind, count()… FROM (trades …)` | trades | int | 3,218 | 2.32 G | 0.27 TB | 527 | 721 k | 39 / 79 | 214 | 14.0 k (4.3) | 309 k | 0 | 16 |

Top-25 sum = 60.4 TB of 66.99 TB total SELECT bytes (finished + killed) = 90 %. Trades families 1-8, 10, 11, 17 (the "one mint on a slot-sorted table" class) sum to **51.9 TB = 77 %** of all SELECT bytes in the 24 h.

### 2.2 Top 25 by calls (24 h)

| # | hash | shape | table | lane | calls | rows/call | rb | res_r (per call) | avg / p95 ms | parts/call | CPU core-s |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 9357563112033748167 | coverage point read (LIMIT 1) | coverage | int | 225,699 | 54.5 k | 0.68 TB | 46,366 (0.21) | 4 / 7 | 8.3 | 1,427 |
| 2 | 6412803169857033964 | `mint, ver, name, symbol, uri… FROM token_card WHERE …` | token_card | bg | 136,265 | 8.5 k | 0.086 TB | 54,218 (0.40) | 19 / 31 | 10.1 | 1,455 |
| 3 | 13144923561936856657 | holder_book_meta LIMIT 1 BY mint | holder_book_meta | bg | 127,976 | 42.5 k | 0.31 TB | 75,317 (0.59) | 15 / 15 | 8.7 | 814 |
| 4 | 4606877484984550836 | creates `WHERE mint=? LIMIT 1` | creates | bg | 126,880 | 68.4 k | 0.46 TB | 10,481 (0.08) | 7 / 11 | 11.1 | 667 |
| 5 | 18301733352434587862 | `min(block_time) FROM graduations WHERE mint=?` | graduations | bg | 118,766 | 34.6 k | 0.22 TB | 118,766 (1) | 4 / 8 | 5.2 | 411 |
| 6 | 16343612425245415784 | mint_daily min/max/sum | mint_daily | bg | 78,898 | 157 k | 0.67 TB | 78,894 (1) | 20 / 30 | 40.9 | 1,130 |
| 7 | 7518957546531772271 | `holders, top10_pct, dev_pct FROM holder_snapshots WHERE mint=? ORDER BY ts DESC LIMIT 1` | holder_snapshots | bg | 46,311 | 48.8 k | 0.12 TB | 6,800 (0.15) | 14 / 13 | 7.8 | 222 |
| 8 | 13466350975193384584 | mint_daily counters | mint_daily | bg | 44,383 | 157 k | 0.40 TB | 44,382 (1) | 23 / 41 | 40.9 | 720 |
| 9 | 4294519044218804057 | `max(ath_high), min(first_ts) FROM mint_price_summary WHERE mint=?` | mint_price_summary | bg | 40,113 | 51.3 k | 0.11 TB | 40,113 (1) | 8 / 13 | 8.8 | 226 |
| 10 | 15225728350556007402 | chart `argMinMerge(open), max(high)… FROM candles_1s …` | candles_1s | int | 37,612 | 20.3 k | 0.088 TB | 1.83 M (48.7) | 11 / 27 | 4.5 | 334 |
| 11 | 7148059315729177680 | `slot, signature, event_index FROM trades WHERE toYYYYMMDD(block_time)=? AND slot IN (?) AND mint IN (…)` | trades | bg | 28,035 | 1.1 k | 0.005 TB | 237,625 (8.5) | 16 / 19 | 1.2 | 215 |
| 12 | 13957654366702969828 | `min(slot) FROM graduations WHERE mint=?` | graduations | bg | 26,238 | 34.8 k | 0.049 TB | 26,238 (1) | 8 / 11 | 5.2 | 97 |
| 13 | 10408035028725610466 | `slot, creator FROM creates WHERE mint=? LIMIT 1` | creates | bg | 22,734 | 47.7 k | 0.061 TB | 10,577 (0.47) | 9 / 12 | 10.9 | 101 |
| 14 | 5746543909704258593 | cohorts `WHERE mint=? ORDER BY updated_at DESC LIMIT 1` | cohorts | bg | 22,404 | 36.9 k | 0.16 TB | 13,825 (0.62) | 41 / 95 | 11.9 | 358 |
| 15 | 12720331212694678937 | token_card row read, variant | token_card | bg | 21,365 | 37.2 k | 0.078 TB | 86,433 (4) | 77 / 373 | 10.6 | 613 |
| 16 | 11405674566686903450 | exec-fee slot-bounded | trades | bg | 20,882 | 1.77 M | 3.96 TB | 20,791 (1) | 580 / 401 | 6.8 | 4,948 |
| 17 | 15163968441040966627 | `min(slot),max(slot),count() FROM trades WHERE mint=? AND slot>=? AND block_time>=?` | trades | bg | 20,309 | 221 | 0.0002 TB | 20,309 (1) | 4 / 6 | 0.04 | 89 |
| 18 | 7829940261182563815 | `trader, slot FROM trades WHERE mint=? AND side='buy' AND slot BETWEEN (6-slot window)` | trades | bg | 19,696 | 9.7 k | 0.015 TB | 102,566 (5.2) | 40 / 97 | 1.2 | 402 |
| 19 | 11105056517820972097 | buyers union | trades | bg | 19,115 | 1.28 M | 1.70 TB | 343,544 (18) | 284 / 789 | 107 | 3,136 |
| 20 | 1980060604353290175 | counter rebuild | trades | bg | 17,596 | 8.70 M | 19.45 TB | 15,394 (0.87) | 3,102 / 15,004 | 44 | 23,508 |
| 21 | 6548562085056628663 | `mint, argMax(supply_raw, ver) FROM holder_book_meta WHERE mint IN (…) GROUP BY mint` | holder_book_meta | unlaned | 17,519 | 107 k | 0.099 TB | 721 (0.04) | 8 / 15 | 9.1 | 176 |
| 22 | 3210727734544270959 | same, single-mint | holder_book_meta | unlaned | 14,551 | 42.8 k | 0.033 TB | 165 (0.01) | 6 / 10 | 8.7 | 101 |
| 23 | 11046772637843894870 | `count() FROM wallet_links WHERE wallet=? AND funded_lamports IS NOT NULL` | wallet_links | bg | 12,674 | 61.2 k | 0.041 TB | 12,661 (1) | 16 / 23 | 10.1 | 85 |
| 24 | 18155510452545523578 | coverage `have_from … LIMIT 1` | coverage | bg | 11,573 | 53.8 k | 0.035 TB | 7,502 (0.65) | 8 / 15 | 8.4 | 62 |
| 25 | 9421138780635998006 | `… FROM wt.token_identity WHERE mint IN (?) … LIMIT 1 BY mint` | wt.token_identity | int | 9,794 | 4.8 k | 0.003 TB | 6,209 (0.63) | 5 / 10 | 5.5 | 55 |

The point-lookup class (rows 1-9, 12-15, 21-24) is ~1.02 M calls/day = 69 % of all SELECTs, returning 0.08-1 row each while reading 8.5 k-157 k rows per call. Their bytes (~3.2 TB) are 5 % of the total but their `parts/call` (5-41) says each call opens every part of the table: the floor is parts x 8192 rows.

Note family 17 (h15163968441040966627): the **same** `min(slot),max(slot),count()` shape as family 5 in 2.1 but with `slot >= ? AND block_time >= ?` bounds reads 221 rows/call in 4 ms vs 16.5 M rows/call in 888 ms unbounded. Same information, 75,000x cheaper when bounded to the mint's first slot.

### 2.3 Top by CPU (24 h, `sum(OSCPUVirtualTimeMicroseconds)`)

| # | hash | shape | CPU core-s | calls | CPU ms/call |
|---|---|---|---|---|---|
| 1 | 1980060604353290175 | counter rebuild | 23,508 | 17,596 | 1,336 |
| 2 | 6915726780342715240 | classifier GROUP BY mint | 9,705 | 396 | 24,507 |
| 3 | 9599371870107165099 | counter rebuild v2 | 6,719 | 4,646 | 1,446 |
| 4 | 11405674566686903450 | exec-fee slot-bounded | 4,948 | 20,882 | 237 |
| 5 | 1791188618526584210 | creates FINAL window page | 4,729 | 7,195 | 657 |
| 6 | 4173943633693313223 | exec-fee unbounded | 4,292 | 5,982 | 717 |
| 7 | 11105056517820972097 | buyers union | 3,136 | 19,115 | 164 |
| 8 | 6421796252461947740 | min/max slot count | 3,109 | 4,868 | 639 |
| 9 | 9667143818541094294 | trade tape | 2,170 | 441 | 4,920 |
| 10 | 2047730818414740887 | min(slot) | 1,626 | 2,453 | 663 |
| 11 | 6412803169857033964 | token_card row | 1,455 | 136,265 | 11 |
| 12 | 9357563112033748167 | coverage point | 1,427 | 225,699 | 6 |
| 13 | 16256084089101632651 | token_card DISTINCT page | 1,311 | 9,364 | 140 |
| 14 | 15715532394523269787 | ATH raw | 1,209 | 2,026 | 597 |
| 15 | 16343612425245415784 | mint_daily min/max | 1,130 | 78,898 | 14 |
| 16 | 12387632361329935540 | wallet PnL | 915 | 1,278 | 716 |
| 17 | 13144923561936856657 | holder_book_meta | 814 | 127,976 | 6 |
| 18 | 13466350975193384584 | mint_daily counters | 720 | 44,383 | 16 |
| 19 | 4606877484984550836 | creates LIMIT 1 | 667 | 126,880 | 5 |
| 20 | 12720331212694678937 | token_card variant | 613 | 21,365 | 29 |
| 21 | 4017208419281903905 | classifier per day | 599 | 335 | 1,789 |
| 22 | 2274781702963511153 | `from_owner, to_owner FROM transfers WHERE mint=? AND kind='transfer' ORDER BY slot, event_index LIMIT 20000` | 533 | 581 | 918 (avg wall **10.5 s**, p95 15.5 s) |
| 23 | 3284519430078045384 | `trader FROM (… trader_pnl_daily …)` leaderboard | 518 | 7 | 73,951 (avg wall **109.5 s**, max mem 1.44 GB) |
| 24 | 18301733352434587862 | graduations min(block_time) | 411 | 118,766 | 3 |
| 25 | 7829940261182563815 | buy-window trader lookup | 402 | 19,696 | 20 |

Total SELECT CPU in the 24 h (from 1.5): 86.6 k core-s (~1.0 core continuously). The counter-rebuild pair = 30.2 k = 35 %; the top 10 = 64.0 k = 74 %.

### 2.4 Top by memory (sum of `memory_usage`, 24 h)

| # | hash | shape | mem sum | mem max | avg/call | calls |
|---|---|---|---|---|---|---|
| 1 | 16256084089101632651 | token_card DISTINCT mint page | 2.10 TB | 350 MB | **225 MB** | 9,364 |
| 2 | 9357563112033748167 | coverage point | 0.77 TB | 4.3 MB | 3.4 MB | 225,699 |
| 3 | 6412803169857033964 | token_card row | 0.50 TB | 8.9 MB | 3.7 MB | 136,265 |
| 4 | 13144923561936856657 | holder_book_meta | 0.40 TB | 3.2 MB | 3.1 MB | 127,976 |
| 5 | 4606877484984550836 | creates LIMIT 1 | 0.40 TB | 3.2 MB | 3.1 MB | 126,880 |
| 6 | 18301733352434587862 | graduations | 0.37 TB | 3.2 MB | 3.1 MB | 118,766 |
| 7 | 1980060604353290175 | counter rebuild | 0.37 TB | 490 MB | 20.8 MB | 17,596 |
| 8 | 16343612425245415784 | mint_daily | 0.25 TB | 3.2 MB | 3.2 MB | 78,898 |
| 9 | 11105056517820972097 | buyers union | 0.24 TB | 133 MB | 12.5 MB | 19,115 |
| 10 | 5746543909704258593 | cohorts | 0.23 TB | 99 MB | 10.1 MB | 22,404 |
| 11 | 1791188618526584210 | creates FINAL | 0.20 TB | 30.6 MB | 27.3 MB | 7,195 |
| 12 | 15225728350556007402 | candles_1s chart | 0.17 TB | 36 MB | 4.5 MB | 37,612 |
| 13 | 11405674566686903450 | exec-fee bounded | 0.17 TB | 324 MB | 8.0 MB | 20,882 |
| 14 | 7518957546531772271 | holder_snapshots | 0.15 TB | 12 MB | 3.3 MB | 46,311 |
| 15 | 13466350975193384584 | mint_daily counters | 0.14 TB | 7.4 MB | 3.2 MB | 44,383 |
| 16 | 6915726780342715240 | classifier | 0.14 TB | 510 MB | **353 MB** | 396 |
| 17-25 | mint_price_summary, token_card variant, counters v2, slot/mint lookup, buy-window lookup, graduations min(slot), token_card page 2, creates slot/creator, bounded min/max | 0.06-0.13 TB | 3-412 MB | 3-20 MB | |

Memory is not a pressure point per query (the 3.1 MB floor on point lookups is the reader buffer). The only per-call heavy shapes are the token_card DISTINCT page (225 MB avg, because `DISTINCT` + `ORDER BY` on 2.5 M rows with `max_threads=1`) and the classifier (353 MB avg, capped by the 400 MB background limit: this is the family that dies with Code 241 when it grows).

### 2.5 Top by p95 duration (24 h, families with >= 100 calls)

| # | hash | shape | calls | p50 / p95 / p99 / max ms | errs |
|---|---|---|---|---|---|
| 1 | 6915726780342715240 | classifier GROUP BY mint | 396 | 27,632 / 39,005 / 44,599 / 52,434 | 1 |
| 2 | 4017208419281903905 | classifier per day | 335 | 11 / 17,471 / 22,032 / 32,560 | 0 |
| 3 | 2274781702963511153 | transfers from/to owners per mint | 581 | 9,907 / 15,475 / 28,161 / 34,489 | 0 |
| 4 | 1980060604353290175 | counter rebuild | 17,596 | 20 / 15,008 / 60,004 / 60,408 | 2,202 |
| 5 | 9599371870107165099 | counter rebuild v2 | 4,646 | 1,010 / 14,005 / 60,001 / 60,331 | 397 |
| 6 | 2664981656471057576 | `trader, mint, sumIf(...) FROM trades …` (unlaned) | 148 | 1,554 / 4,886 / 6,583 / 7,758 | 0 |
| 7 | 15715532394523269787 | ATH raw | 2,026 | 662 / 4,285 / 6,583 / 10,895 | 48 |
| 8 | 9667143818541094294 | trade tape | 441 | 1,987 / 3,774 / 5,014 / 5,077 | 15 |
| 9 | 12387632361329935540 | wallet PnL | 1,278 | 98 / 2,568 / 8,006 / 8,031 | 38 |
| 10 | 10649137807794576389 | wallet PnL v2 | 194 | 648 / 2,482 / 4,307 / 8,238 | 1 |
| 11 | 4431972729542195367 | counters v3 | 151 | 1,080 / 2,315 / 5,830 / 60,000 | 1 |
| 12 | 2047730818414740887 | min(slot) | 2,453 | 977 / 1,886 / 3,060 / 9,015 | 0 |
| 13 | 16066498914085751815 | `creator, count(DISTINCT mint)… FROM creates` | 185 | 707 / 1,381 / 2,151 / 2,373 | 0 |
| 14-25 | holder_state owners-per-mint (5 text variants, 104-215 calls each, p95 0.9-1.35 s), exec-fee unbounded (p95 1.31 s), min/max slot (1.20 s), creates FINAL page (1.13 s), buyers (1.0 s), mint IN count (0.95 s) | | | |

The counter-rebuild p50 of **20 ms** vs p95 of 15,008 ms says the family is bimodal: most calls hit a young mint in today's partition and finish in tens of ms; the tail is old mints that walk the whole table until the deadline.

### 2.6 Worst amplification (read_rows / result_rows, finished calls, >= 100 calls, 24 h)

```sql
SELECT normalized_query_hash AS h, substring(any(query),1,160) AS q, count() AS calls, sum(read_rows) AS rr, sum(read_bytes) AS rb, sum(result_rows) AS res_r, sum(result_bytes) AS res_b,
       round(sum(read_rows)/greatest(sum(result_rows),1)) AS amp_rows, round(sum(read_bytes)/greatest(sum(result_bytes),1)) AS amp_bytes,
       round(sum(read_rows)/count()) AS rows_per_call, round(sum(result_rows)/count(),2) AS res_per_call, any(arrayElement(tables,1)) AS t1
FROM system.query_log WHERE event_time >= '2026-09-29 14:00:00' AND event_time < '2026-09-30 14:00:00' AND type = 'QueryFinish' AND query_kind = 'Select'
GROUP BY h HAVING calls >= 100 ORDER BY amp_rows DESC LIMIT 25
```

| # | hash | shape | calls | rows/call | result/call | rows read per result row | bytes read per result byte |
|---|---|---|---|---|---|---|---|
| 1 | 12305379732810599397 | `mint, argMax(price_sol, ord_pos), argMax(liq_sol…), sumIf(sol_amount, ts >= now()-300)… FROM trades` | 141 | 5.15 M | **0** | inf (726 M rows for 0 results) | inf |
| 2 | 14942936759486392289 | `DISTINCT signature FROM trades WHERE mint IN (?) AND signature IN (…)` | 274 | 2.45 M | 0 | inf (671 M rows, 0 results) | inf |
| 3 | 4647615219723036125 | 1 s bucket trades page (variant) | 586 | 354 k | 0 | inf | inf |
| 4 | 7791099215206535251 | 1 s bucket counts (variant) | 586 | 354 k | 0 | inf | inf |
| 5 | 9136628122401711069 | `SELECT 1 FROM trades WHERE mint=? AND block_time BETWEEN …` (existence probe) | 7,304 | 356 k | 0.005 | 72.1 M | 29.9 M |
| 6 | 9599371870107165099 | counters v2 (finished only) | 4,249 | 18.6 M | 1 | 18.6 M | 1.66 M |
| 7 | 5121043846851595349 | `count() WHERE mint IN (…) AND day=?` | 395 | 18.4 M | 1 | 18.4 M | 8.2 M |
| 8 | 4431972729542195367 | counters v3 | 150 | 18.0 M | 1 | 18.0 M | 0.89 M |
| 9 | 4173943633693313223 | exec-fee unbounded | 5,976 | 17.1 M | 1 | 17.1 M | 2.46 M |
| 10 | 6421796252461947740 | min/max slot count | 4,861 | 16.5 M | 1 | 16.5 M | 2.14 M |
| 11 | 2047730818414740887 | min(slot) | 2,453 | 16.4 M | 1 | 16.4 M | 6.39 M |
| 12 | 15715532394523269787 | ATH raw | 1,978 | 9.34 M | 1 | 9.34 M | 3.86 M |
| 13 | 15435501349613599077 | `count(), uniqExact(trader), min/max(block_time)… FROM trades WHERE mint=?` | 247 | 6.73 M | 1 | 6.73 M | 0.51 M |
| 14 | 11102882128295992961 | `(SELECT uniqExact(mint) FROM creates WHERE block_time >= …) AS launches, …` dashboard | 132 | 4.49 M | 1 | 4.49 M | 69 k |
| 15 | 8780282388546297646 | 1 s bucket counts | 3,202 | 693 k | 0.16 | 4.21 M | 2.42 M |
| 16 | 1980060604353290175 | counter rebuild (finished only) | 15,394 | 3.87 M | 1 | 3.87 M | 0.70 M |
| 17 | 3210727734544270959 | holder_book_meta supply | 14,551 | 42.8 k | 0.01 | 3.77 M | 219 k |
| 18 | 566562728274620874 | 60 s bucket page | 3,202 | 693 k | 0.19 | 3.66 M | 0.58 M |
| 19 | 7329249755956618876 | `toStartOfHour(block_time), count() FROM trades WHERE mint=?` | 330 | 2.22 M | 0.61 | 3.66 M | 0.60 M |
| 20 | 3404678076372586916 | `… FROM txs_undecodable FINAL WHERE redrive_outcome LIKE 'cl…'` | 289 | 11.4 k | 0 | inf | inf |
| 21-25 | trades day summary (3.24 M:1), holder_book_meta supply IN-list (2.59 M:1), trades activity count (1.73 M:1), classifier (1.72 M:1, 55 M rows/call for 32 results), exec-fee bounded (1.31 M:1) | | | | | |

Two families in this list return **zero rows for every call** and still scan millions: h12305379732810599397 (141 calls, 726 M rows, a "latest price + 5 min volume per mint" shape) and h14942936759486392289 (274 calls, 671 M rows, `DISTINCT signature … WHERE signature IN (…)` = a dedup probe that never finds anything). Both are candidates for removal or for a bounded rewrite.

### 2.7 Finished vs killed inside the top trades families (24 h)

```sql
SELECT normalized_query_hash AS h, type, exception_code, count() AS calls, sum(read_rows) AS rr, sum(read_bytes) AS rb, sum(ProfileEvents['ReadBufferFromAzureBytes']) AS azure_b, sum(ProfileEvents['SelectedParts']) AS parts, quantile(0.5)(query_duration_ms) AS p50, quantile(0.95)(query_duration_ms) AS p95
FROM system.query_log WHERE event_time >= '2026-09-29 14:00:00' AND event_time < '2026-09-30 14:00:00' AND type IN ('QueryFinish','ExceptionWhileProcessing') AND query_kind = 'Select'
  AND normalized_query_hash IN (1980060604353290175, 9599371870107165099, 4173943633693313223, 11405674566686903450, 6915726780342715240, 6421796252461947740, 2047730818414740887, 15715532394523269787, 9667143818541094294, 11105056517820972097, 12387632361329935540, 4017208419281903905)
GROUP BY h, type, exception_code ORDER BY h, type
```

| family | finished calls / rb / Azure / parts | killed calls (code) / rb / Azure / parts | share of family bytes wasted |
|---|---|---|---|
| 1980060604353290175 counter rebuild | 15,394 / 7.38 TB / 53 GB / 178.6 k | 2,202 (159) / **12.07 TB** / **1,512 GB** / 592.7 k | **62 %** of bytes, 97 % of its Azure bytes, 77 % of its parts |
| 9599371870107165099 counters v2 | 4,249 / 4.80 TB / 13 GB | 397 (159) / 1.81 TB / 263 GB | 27 % |
| 11405674566686903450 exec-fee bounded | 20,791 / 2.88 TB / 90 GB | 91 (159) / 1.09 TB / 283 GB | 27 % (0.4 % of calls) |
| 4173943633693313223 exec-fee unbounded | 5,976 / 5.64 TB / 17 GB | 6 (159) / 0.05 TB / 19 GB | 1 % |
| 6421796252461947740 min/max slot | 4,861 / 4.24 TB | 6 (159) + 1 (241) / 0.003 TB | 0 |
| 15715532394523269787 ATH raw | 1,978 / 1.04 TB | 48 (307) / 0.10 TB | 9 % |
| 12387632361329935540 wallet PnL | 1,240 / 0.65 TB | 37 (159) + 1 (210) / 0.28 TB | 30 % |
| 9667143818541094294 tape | 426 / 2.38 TB | 15 (159) / 0.10 TB | 4 % |
| 6915726780342715240 classifier | 395 / 4.83 TB | 1 (394) / 0.01 TB | 0 |
| others (2047…, 4017…, 11105…) | all finished | 0 | 0 |

The killed part of the counter-rebuild family is 12.07 TB/day: on its own it would be the #2 family. Its killed calls average 269 parts and 5.5 GB each; its finished calls average 11.6 parts and 0.48 GB. **The family is not uniformly slow: 12.5 % of its calls (old mints spanning hundreds of Blob parts) cost 62 % of its bytes and 97 % of its Azure traffic, and none of those calls returns anything.**

### 2.8 Top 25 by read_bytes, 7 d (`event_date >= '2026-09-24'`, same base query)

| # | hash | shape | lane | calls (7 d) | rr | rb | res_r | avg / p95 ms | CPU core-s | Azure | errs | mem max |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 6421796252461947740 | min/max slot count per mint | bg | **138,657** | 2,190.9 G | **115.89 TB** | 138,553 | 713 / 954 | 79,595 | 4 MB | 104 | 25 MB |
| 2 | 6915726780342715240 | classifier GROUP BY mint | bg | 6,543 | 327.7 G | 72.62 TB | 202,364 | 25,260 / 36,274 | 143,889 | 0 | 2 | 526 MB |
| 3 | 9599371870107165099 | counters v2 | bg | 47,584 | 952.8 G | 64.46 TB | 44,109 | 2,755 / 14,003 | 65,186 | 2,520 GB | 3,475 | 468 MB |
| 4 | 4173943633693313223 | exec-fee unbounded | bg | 61,737 | 1,047.1 G | 57.85 TB | 61,651 | 983 / 1,221 | 43,744 | 427 GB | 86 | 359 MB |
| 5 | 9906199482245854305 | counters v3 (a third text variant) | bg | 57,471 | 345.7 G | 35.22 TB | 52,337 | 2,075 / 15,001 | 51,507 | 1,909 GB | **5,134** | **4.0 GB** |
| 6 | 12665515239544762077 | `max(price from reserves…) FROM trades WHERE mint=?` (ATH, older text) | bg | 19,775 | 468.9 G | 29.31 TB | 17,920 | 2,732 / 12,118 | 30,501 | 232 GB | 1,855 | 78 MB |
| 7 | 1980060604353290175 | counter rebuild (current text) | bg | 27,539 | 220.5 G | 27.41 TB | 24,495 | 3,033 / 15,006 | 34,280 | 2,430 GB | 3,044 | 592 MB |
| 8 | 11405674566686903450 | exec-fee bounded | bg | 124,089 | 158.1 G | 16.49 TB | 123,911 | 330 / 192 | 19,486 | 805 GB | 178 | 658 MB |
| 9 | 1129802049035356567 | `mint, argMax(symbol,block_time), argMax(name,…) FROM creates WHERE mint IN (…)` | **unlaned** | 364,614 | 250.6 G | 14.92 TB | 10.27 M | 36 / 108 | 15,438 | 0 | 2 | 146 MB |
| 10 | 2047730818414740887 | min(slot) | bg | 14,742 | 236.0 G | 12.48 TB | 14,741 | 993 / 1,704 | 9,087 | 2 MB | 1 | 24 MB |
| 11 | 11105056517820972097 | buyers union | bg | 97,292 | 117.7 G | 8.15 TB | 1.66 M | 271 / 704 | 14,781 | 669 GB | 7 | 136 MB |
| 12 | 5121043846851595349 | mint IN count per day | bg | 6,542 | 117.7 G | 7.15 TB | 6,542 | 743 / 926 | 4,447 | 0 | 0 | 8 MB |
| 13 | 4606877484984550836 | creates LIMIT 1 | bg | 1,705,764 | 109.5 G | 5.80 TB | 72,569 | 6 / 10 | 8,688 | 0 | 0 | 3 MB |
| 14 | 10649137807794576389 | wallet PnL v2 | int | 4,509 | 81.3 G | 5.54 TB | 9.78 M | 556 / 1,058 | 4,798 | 4.7 GB | 23 | 133 MB |
| 15 | 1639384800865220833 | `max(high), min(ts) FROM candles_1s WHERE mint=?` | bg | 93,390 | 98.9 G | 5.28 TB | 93,390 | 65 / 100 | 4,771 | 0 | 0 | 8 MB |
| 16 | 9667143818541094294 | trade tape | int | 2,677 | 29.7 G | 5.22 TB | 453,518 | 637 / 3,021 | 4,539 | 0 | 52 | 192 MB |
| 17 | 16343612425245415784 | mint_daily min/max | bg | 503,871 | 76.5 G | 4.13 TB | 503,840 | 18 / 28 | 7,126 | 0 | 31 | 3 MB |
| 18 | 10144202887536180337 | trade tape (older text, no quote cols) | int | 4,373 | 18.2 G | 4.00 TB | 754,394 | 306 / 2,689 | 3,095 | 0 | 98 | 119 MB |
| 19 | 12387632361329935540 | wallet PnL | int | 6,571 | 26.1 G | 3.83 TB | 13.65 M | 454 / 1,787 | 3,805 | 0 | 179 | 124 MB |
| 20 | 9357563112033748167 | coverage point | int | 1,165,103 | 53.7 G | 2.98 TB | 237,629 | 4 / 7 | 6,992 | 0 | 0 | 4 MB |
| 21 | 15715532394523269787 | ATH raw (current text) | bg | 5,209 | 51.9 G | 2.94 TB | 5,101 | 1,117 / 4,372 | 3,108 | 10 GB | 108 | 32 MB |
| 22 | 18301733352434587862 | graduations min(block_time) | bg | 1,633,364 | 49.6 G | 2.63 TB | 1.63 M | 4 / 6 | 5,291 | 0 | 0 | 3 MB |
| 23 | 13466350975193384584 | mint_daily counters | bg | 296,616 | 45.1 G | 2.59 TB | 296,615 | 21 / 34 | 4,711 | 0 | 1 | 7 MB |
| 24 | 12938346354197947470 | creates argMax(symbol) IN-list, variant | unlaned | 6,335 | 25.8 G | 2.21 TB | 15.42 M | 266 / 410 | 2,497 | 0 | 0 | 162 MB |
| 25 | 1791188618526584210 | creates FINAL window page | bg | 7,230 | 30.1 G | 2.09 TB | 1.45 M | 789 / 1,128 | 4,752 | 0 | 0 | 31 MB |

Three families that dominate the week are (near-)absent from the last 24 h: h6421796252461947740 ran 133 k of its 138 k calls before 09-29 14:00; h9906199482245854305 (counters v3, 57 k calls, 5,134 kills, and the only family that reached the 4 GB memory cap) and h12665515239544762077 (older ATH text, 19.8 k calls, 1,855 kills) do not appear in the 24 h top 25 at all. Part 8 (e) has their per-day counts: the query *text* was changed mid-week (new hashes 1980…/15715…), which is why a 24 h family list understates the week.

7 d top by calls (same query, `ORDER BY calls DESC`): creates LIMIT 1 1,705,764; graduations min(block_time) 1,633,364; coverage point 1,165,103; holder_book_meta 708,963; mint_daily min/max 503,871; creates argMax(symbol) IN-list 364,614 (unlaned); token_card row 353,183; mint_daily counters 296,616; holder_snapshots 284,588; trades day/slot/mint-IN lookup 226,164; candles_1s chart 197,776; mint_price_summary 182,122; creates argMax variant 179,019; graduations min(slot) 153,657; creates slot/creator 142,176; min/max slot count 138,657; buy-window lookup 124,296; exec-fee bounded 124,089; cohorts 112,556; buyers union 97,292; candles_1s max(high) 93,390; coverage have_from 77,225; exec-fee unbounded 61,737; wt.token_identity 58,187; counters v3 57,471.


---

## PART 3 — Filter analysis (which key columns the WHERE clauses carry)

Window: 24 h, `type IN ('QueryFinish','ExceptionWhileProcessing')`, `query_kind='Select'`, `user='trenchers'`, first table = `pulse.trades` (`arrayElement(tables,1) = 'pulse.trades'`). Flags are regexes over `any(query)` per `normalized_query_hash`, so a flag is true when the text of the family matches anywhere (including subqueries). Two regexes are noisy and I say so where it matters: `LIMIT 1 BY` fires on the `LIMIT 1 BY signature, event_index` dedup subquery that most counter/fee shapes carry (not a "latest row per mint" shape), and `ORDER BY .*DESC.*LIMIT` fires on any DESC ordering anywhere in the text.

```sql
SELECT has_mint, has_slot_bound, has_time_bound, has_trader, has_signature, uses_final, limit_by, tape, group_by_mint, union_unpriced,
  count() AS families, sum(calls) AS calls, sum(rb) AS rb, sum(rr) AS rr, sum(res_r) AS res_r, sum(killed) AS killed
FROM (
  SELECT normalized_query_hash AS h, any(query) AS q, count() AS calls, sum(read_bytes) AS rb, sum(read_rows) AS rr, sum(result_rows) AS res_r, countIf(type != 'QueryFinish') AS killed,
    match(q, 'mint\\s*(=|IN)') AS has_mint,
    match(q, 'slot\\s*(>=|>|BETWEEN|<=|<)') AS has_slot_bound,
    (match(q, 'block_time\\s*(>=|>|BETWEEN|<)') OR match(q, 'toYYYYMMDD\\(block_time\\)')) AS has_time_bound,
    match(q, 'trader\\s*(=|IN)') AS has_trader, match(q, 'signature\\s*(=|IN)') AS has_signature,
    match(q, 'FROM pulse\\.trades FINAL') AS uses_final, match(q, 'LIMIT 1 BY') AS limit_by,
    match(q, 'ORDER BY .*DESC.*LIMIT') AS tape, match(q, 'GROUP BY mint') AS group_by_mint, match(q, 'trades_unpriced') AS union_unpriced
  FROM system.query_log
  WHERE event_time >= '2026-09-29 14:00:00' AND event_time < '2026-09-30 14:00:00'
    AND type IN ('QueryFinish','ExceptionWhileProcessing') AND query_kind = 'Select' AND user = 'trenchers'
    AND arrayElement(tables,1) = 'pulse.trades'
  GROUP BY h)
GROUP BY ALL ORDER BY rb DESC
```

### 3.1 pulse.trades: per flag combination (30 combinations, 24 h)

Flag order: mint / slot / time / trader / sig / FINAL / limit-by / tape / group-by-mint / unpriced-union.

| flags (m s t tr sig fin lb tape gbm unp) | families | calls | read_bytes | read_rows | result_rows | killed | what it is |
|---|---|---|---|---|---|---|---|
| 1 1 1 0 0 0 1 0 0 0 | 9 | 18,833 | **19.94 TB** | 157.5 G | 1.89 M | **2,205** | counter rebuild (h1980…) + counters v3 + 7 small; mint AND slot>= AND block_time>= AND slot<= |
| 1 1 0 0 0 0 1 0 0 0 | 1 | 4,646 | 6.61 TB | 95.8 G | 4,249 | 397 | counters v2 (h9599…): mint + slot bound only |
| 1 0 0 0 0 0 0 0 0 0 | 2 | 7,321 | 6.38 TB | 120.5 G | 7,314 | 7 | `min/max(slot),count()` (h6421…) and `min(slot)` (h2047…): mint only, no bound |
| 1 0 0 0 0 0 1 1 0 0 | 1 | 5,982 | 5.70 TB | 102.8 G | 5,976 | 6 | exec-fee unbounded (h4173…): mint only (`tape` flag is a DESC subquery, not a tape) |
| 1 0 1 0 0 1 1 0 1 0 | 1 | 396 | 4.84 TB | 21.8 G | 12,640 | 1 | classifier GROUP BY mint (h6915…): `FROM pulse.trades FINAL`, mint IN + time |
| 1 1 1 0 0 0 1 1 0 0 | 1 | 20,882 | 3.96 TB | 36.9 G | 20,791 | 91 | exec-fee slot-bounded (h11405…) |
| 1 0 1 1 0 0 1 1 0 0 | 10 | 9,773 | 3.38 TB | 22.3 G | 482 k | 15 | trade tape pages (h9667…, h2513…) + 1 s / 60 s bucket pages: mint + time + optional trader |
| 1 1 0 0 0 0 0 0 0 1 | 2 | 19,696 | 1.75 TB | 25.2 G | 350 k | 0 | buyers union with trades_unpriced (h11105…, h13254…) |
| 1 1 1 0 0 0 0 0 0 0 | 5 | 22,437 | 1.18 TB | 20.8 G | 22,389 | 48 | ATH raw (h15715…) + bounded min/max (h15163…) + 3 small |
| 1 0 1 0 0 0 1 0 0 0 | 4 | 1,344 | 0.94 TB | 6.05 G | 3.18 M | 38 | per-mint trader PnL 7-day (h12387…) + variants |
| 1 0 1 0 0 0 0 0 0 0 | 8 | 38,652 | 0.69 TB | 11.6 G | 285 k | 0 | `SELECT 1 … mint AND block_time BETWEEN` probe (h9136…, 7,304 calls), `count() mint IN + day` (h5121…), day/slot lookup (h7148…, 28 k calls) |
| 1 0 1 1 0 0 1 0 0 0 | 7 | 7,166 | 0.57 TB | 4.77 G | 20.9 k | 42 | 1 s bucket count pages (h8780…, h2967…) |
| 1 0 0 0 0 0 1 0 0 0 | 2 | 196 | 0.42 TB | 4.43 G | 1.26 M | 1 | trader PnL v2 (h10649…): mint only |
| 0 0 1 0 0 1 0 0 1 0 | 2 | 337 | 0.32 TB | 1.45 G | 5.03 M | 0 | classifier per day (h4017…): no mint, `FINAL`, GROUP BY mint |
| 0 0 1 1 0 0 0 0 0 0 | 1 | 148 | 0.156 TB | 1.34 G | 236 k | 0 | **the only true wallet-PnL shape** (h2664…): `WHERE trader = ?` no mint, unlaned |
| 0 0 1 0 0 0 0 0 0 0 | 6 | 302 | 0.142 TB | 3.88 G | 1.52 M | 0 | time-only scans (`DISTINCT trader … block_time >= now()-28d` h1308…, 7 calls, 128 GB) |
| 1 0 1 0 0 0 1 0 1 0 | 2 | 292 | 0.075 TB | 1.22 G | 151 | 0 | latest price/liq per mint (h1230… returns 0 rows) |
| 1 0 1 0 1 0 0 0 0 0 | 2 | 278 | 0.048 TB | 0.69 G | 4 | 0 | `DISTINCT signature … signature IN` probe (h1494…) |
| 1 0 1 0 0 0 0 1 0 0 | 1 | 330 | 0.041 TB | 0.73 G | 200 | 0 | hourly count per mint (h7329…) |
| 1 0 1 0 0 0 0 0 1 0 | 1 | 1,441 | 0.032 TB | 0.54 G | 25.8 k | 0 | `max(block_time) … mint IN … GROUP BY mint` (h2046…) |
| 0 1 0 0 0 0 0 0 0 0 | 6 | 5,885 | 0.028 TB | 0.32 G | 4.73 M | 1 | slot-window only (landed-per-slot h5491…, 1,150 calls) |
| 0 0 1 0 0 0 0 1 1 0 | 1 | 2 | 0.028 TB | 0.25 G | 14 | 0 | ad-hoc harm-per-day |
| 1 1 1 0 0 0 1 0 1 0 | 3 | 342 | 0.026 TB | 0.37 G | 311 | 6 | bounded price/liq per mint (h1254…) |
| 1 1 0 0 0 0 0 0 0 0 | 1 | 19,696 | 0.015 TB | 0.19 G | 103 k | 0 | buy-window trader lookup (h7829…): mint + 6-slot BETWEEN |
| 0 1 1 0 0 0 0 0 0 0 | 3 | 68 | 0.011 TB | 0.06 G | 58.6 M | 0 | slot+time exports (58.6 M result rows from 68 calls) |
| 1 0 1 0 0 0 1 1 0 0 | 1 | 15 | 0.006 TB | | 300 | 0 | tape variant |
| 0 1 0 0 1 1 0 0 0 0 | 2 | 2,992 | 0.006 TB | 0.05 G | 2,797 | 0 | `FINAL … slot … signature IN` (dedup probe) |
| 0 0 1 0 0 1 0 0 0 0 | 1 | 2 | 0.004 TB | | 2 | 0 | |
| 0 1 0 0 0 0 1 1 0 0 | 2 | 17 | 0.15 GB | | 402 k | 0 | |
| 0 0 0 0 0 0 0 0 0 0 | 1 | 27 | 1.8 MB | 45 k | 27 | 0 | no filter at all (27 calls, negligible) |

Per-family flags for the 40 largest trades families (`GROUP BY normalized_query_hash ORDER BY sum(read_bytes) DESC LIMIT 40`, same window) confirm the mapping above; the full text of the two most important families:

- h1980060604353290175 (counter rebuild): `… FROM (SELECT side, sol_amount_lamports, fee_lamports, creator_fee_lamports, venue FROM pulse.trades WHERE mint = '…' AND slot >= 451231852 AND block_time >= toDateTime64(1790574547, 3, 'UTC') AND slot <= 451919645 ORDER BY slot, signature, event_index LIMIT 1 BY signature, event_index) SETTINGS max_threads = 1, … priority = 10, read_from_filesystem_cache_if_exists_otherwise_bypass_cache = 1, cancel_http_readonly_queries_on_client_close = 1, max_execution_time = 15, optimize_aggregation_in_order = 1, optimize_read_in_order = 0`. **It is fully bounded** (mint + slot range + block_time floor) and still reads 8.7 M rows/call on average and 12.5 % of its calls die at 15 s; the bound does not help because the slot range of an old mint spans hundreds of parts on a slot-ordered table (Part 4).
- h12387632361329935540 (labelled "wallet PnL" in Part 2): `SELECT trader, sumIf(…) … FROM (SELECT … FROM pulse.trades WHERE mint = '…' AND trader != '' AND block_time >= now() - INTERVAL 7 DAY LIMIT 1 BY signature, event_index) GROUP BY trader SETTINGS max_threads = 4, … priority = 1, max_execution_time = 8`. It is a **per-mint top-traders** shape (mint filter, GROUP BY trader), not a wallet lookup. Correction to Part 2: the only true wallet-PnL family (`WHERE trader = ?`, no mint) is h2664981656471057576, 148 calls/24 h, 0.156 TB, 1.05 GB and 9.0 M rows per call, unlaned.

### 3.2 pulse.trades headline shares (24 h)

```sql
-- same inner query; outer: has_mint, has_bound = (slot OR block_time OR toYYYYMMDD(block_time)), has_trader
SELECT has_mint, has_bound, has_trader, count() AS families, sum(calls), sum(rb), sum(rr), sum(res_r), sum(killed) … GROUP BY ALL
```

| class | families | calls | % calls | read_bytes | % bytes | read_rows | result_rows | killed |
|---|---|---|---|---|---|---|---|---|
| mint + bound (slot and/or time), no trader | 42 | 149,280 | 78.78 | 40.16 TB | **70.09** | 379.6 G | 5.89 M | 2,786 |
| mint only, no bound | 5 | 13,499 | 7.12 | 12.50 TB | **21.81** | 227.8 G | 1.27 M | 14 |
| mint + bound + trader | 17 | 16,939 | 8.94 | 3.95 TB | 6.90 | 27.1 G | 503 k | 57 |
| bound only, no mint | 23 | 9,605 | 5.07 | 0.54 TB | 0.94 | 6.05 G | 70.3 M | 1 |
| trader + bound, no mint (wallet PnL) | 1 | 148 | 0.08 | 0.156 TB | 0.27 | 1.34 G | 236 k | 0 |
| no filter | 1 | 27 | 0.01 | 1.8 MB | 0.00 | | 27 | 0 |
| **total trades SELECTs** | 89 | **189,498** | 100 | **57.31 TB** | 100 | 642 G | 78.2 M | 2,858 |

Headline: **94.8 % of trades SELECT calls and 98.8 % of trades read_bytes carry a mint filter** (`mint =` or `mint IN`). 5.2 % of calls / 1.2 % of bytes are slot/time-bounded with no mint. 0.01 % have no bound at all. 9.0 % of calls / 7.2 % of bytes carry a `trader` predicate, but almost all of those also carry a mint (tape pages with an optional trader filter); the pure wallet lookup is 0.08 % of calls.

The important split inside the mint-filtered class: **mint-filtered AND bounded = 70 % of bytes, mint-filtered with NO bound = 22 %.** So "add a slot bound" is worth at most 22 % of trades bytes; the remaining 70 % is already bounded and is expensive because of the table's sort order, not because of missing predicates. Trades SELECT bytes (57.31 TB) are 85.5 % of all 66.99 TB SELECT bytes in the window (Part 1.1).

### 3.3 Other tables: which key columns appear in WHERE (24 h, same window, `arrayElement(tables,1) != 'pulse.trades'`)

Flags for this table: mint = `mint\s*(=|IN|>)`; slot = `slot\s*(=|>=|>|BETWEEN|<=|<|IN)`; time = `(block_time|ts|updated_at|bucket|day|hour)\s*(=|>=|>|BETWEEN|<|IN)` or `toYYYYMMDD(block_time)`; wallet = `(trader|wallet|owner|from_owner|to_owner|creator)\s*(=|IN)`; FINAL = ` FINAL`; lb = `LIMIT 1 BY`; gbm = `GROUP BY mint`. p95 = average of per-family p95 (approximate; per-family p95 is in Part 2).

| table | flags (mint/slot/time/wallet/FINAL/lb/gbm) | families | calls | read_bytes | read_rows | rows/call | result_rows | killed | note |
|---|---|---|---|---|---|---|---|---|---|
| coverage | mint | 1 | 225,699 | 0.681 TB | 12.31 G | 54.5 k | 46,366 | 0 | point read, `ORDER BY updated_at DESC LIMIT 1` |
| coverage | mint + slot | 2 | 17,887 | 0.054 TB | 0.96 G | 53.9 k | 13,816 | 0 | |
| creates | mint | 8 | 152,498 | 0.708 TB | 13.25 G | 86.9 k | 587 k | 0 | `WHERE mint=? LIMIT 1` + `mint IN (…)` |
| creates | mint + gbm | 6 | 17,865 | 0.198 TB | 3.32 G | 186 k | 746 k | 0 | `argMax(symbol…) … mint IN GROUP BY mint` |
| creates | mint + wallet + lb + gbm | 1 | 9,364 | 0.048 TB | 0.79 G | 84 k | 1,148 | 0 | |
| creates | time + FINAL (no mint) | 1 | 7,195 | **2.084 TB** | 29.96 G | 4.16 M | 1.44 M | 0 | h1791…: `creates FINAL WHERE block_time window AND (slot,mint) > ? LIMIT 200` |
| creates | wallet only (creator) | 14 | 1,068 | 0.144 TB | 1.26 G | 1.18 M | 67.7 k | 0 | creator history: no mint, no time |
| creates | wallet + lb | 1 | 777 | 0.226 TB | 3.23 G | 4.15 M | 9,684 | 0 | |
| creates | mint + wallet | 13 | 289 | 0.134 TB | 1.30 G | 4.48 M | 42.9 k | 0 | |
| creates | time only / none / gbm only | 4 | 144 | 0.008 TB | 0.65 G | | 26.5 M | 0 | dashboards + 8 exports returning 26 M rows |
| graduations | mint | 4 | 146,641 | 0.269 TB | 5.08 G | 34.6 k | 146,641 | 0 | |
| graduations | time + gbm | 1 | 132 | 0.0005 TB | | | 2,640 | 0 | |
| holder_book_meta | mint + lb | 2 | 130,857 | 0.440 TB | 7.70 G | 58.8 k | 166,704 | 15 | |
| holder_book_meta | mint + gbm | 2 | 32,070 | 0.132 TB | 2.49 G | 77.6 k | 886 | 0 | supply lookups (0.03 rows/call) |
| holder_book_meta | none | 1 | 7 | 0.0001 TB | | | 7 | 0 | |
| holder_snapshots | mint | 1 | 46,311 | 0.121 TB | 2.26 G | 48.8 k | 6,800 | 0 | |
| holder_snapshots | mint + gbm | 1 | 311 | 0.0007 TB | | | 201 | 0 | |
| holder_state | mint + gbm | 2 | 2,846 | 0.280 TB | 4.65 G | 1.63 M | 190.7 k | 5 | owners per mint (`mint IN`) |
| holder_state | gbm, **no mint** | 30 | 2,838 | **0.457 TB** | 4.27 G | 1.50 M | 40.2 k | 5 | 30 text variants of owners-per-mint that put the mint list somewhere the regex does not see (`WHERE (mint, …) IN` / `has(…)`), p95 ~0.7 s |
| holder_state | none | 1 | 7 | 0.009 TB | 1.11 G | 158 M | 7 | full-table count |
| mint_daily | mint | 4 | 132,189 | **1.173 TB** | 20.81 G | 157 k | 132,179 | 10 | `WHERE mint=?` with no day bound: reads the whole mint history, 157 k rows/call |
| mint_daily | mint + time + gbm | 1 | 495 | 0.002 TB | | | 316 | 0 | |
| mint_daily | FINAL, no mint | 1 | 323 | 0.021 TB | 2.11 G | 6.5 M | 160 k | 0 | ledger scan |
| mint_price_summary | mint | 2 | 40,608 | 0.115 TB | 2.08 G | 51.3 k | 40,608 | 0 | |
| token_card | mint + lb | 3 | 157,635 | 0.164 TB | 1.95 G | 12.4 k | 140.7 k | 1 | |
| token_card | mint (`mint > ?` page) | 1 | 9,364 | **0.519 TB** | 9.62 G | 1.03 M | 18.7 M | 0 | h16256…: DISTINCT mint page, 225 MB/call |
| token_card | mint + wallet + lb | 1 | 9,364 | 0.040 TB | 0.10 G | | 330 k | 0 | |
| token_card | mint + FINAL | 1 | 495 | 0.002 TB | | | 317 | 0 | |
| token_card | none / lb only | 4 | 20 | 0.003 TB | | | 5.3 M | 0 | 4 calls returning 5.3 M rows (export) |
| candles_1s | mint + time | 5 | 41,033 | 0.106 TB | 0.95 G | 23.2 k | 2.06 M | 0 | chart reads |
| candles_1s | mint + time + gbm | 1 | 198 | 0.004 TB | | | 6,336 | 0 | |
| candles_1s | time, no mint | 1 | 2 | 0.006 TB | 0.10 G | 50.8 M | 14 | 0 | ad hoc |
| candles_1m | mint + time | 4 | 10,740 | **0.309 TB** | 4.01 G | 373 k | 472 k | 0 | chart reads: 373 k rows/call for 44 result rows/call |
| candles_1m | time + gbm, no mint | 1 | 337 | 0.004 TB | 0.06 G | 184 k | 5.03 M | 0 | |
| candles_1m | mint + time + gbm | 1 | 198 | 0.001 TB | | | 6,336 | 0 | |
| cohorts | mint | 3 | 25,250 | 0.167 TB | 0.93 G | 36.9 k | 14,372 | 0 | |
| transfers | mint | 1 | 581 | 0.243 TB | 4.41 G | **7.6 M** | 333.6 k | 0 | h2274…: `WHERE mint=? AND kind='transfer' ORDER BY slot LIMIT 20000`, p95 15.5 s |
| trader_pnl_daily | time + gbm, no wallet | 1 | 7 | 0.079 TB | 0.56 G | 80 M | 275 k | 0 | leaderboard, p95 132 s |
| wallet_links | wallet | 1 | 12,674 | 0.041 TB | 0.78 G | 61.2 k | 12,661 | 13 | |
| wallet_links | wallet + lb | 2 | 1,609 | 0.230 TB | 3.20 G | 1.99 M | 93 k | 6 | |
| wallet_links | FINAL, none | 1 | 4 | 0.002 TB | | | 200 k | 0 | |
| pools | mint + gbm | 1 | 718 | 0.059 TB | 0.65 G | 906 k | 9,264 | 0 | p95 0.8 s |
| trades_unpriced | slot/time, no mint | 3 | 1,279 | 0.007 TB | 0.20 G | | 320 k | 0 | |
| candle_repair_queue | mixed | 6 | 1,411 | 0.006 TB | 0.11 G | | 11.3 k | 0 | |
| ingest_breaks / watermark / txs_undecodable / *_ledger / shed_ranges / candle_day_trust / candle_repair_owner | FINAL, no key | 30 | 20,000 | 0.028 TB | | | | 0 | control tables, all `FINAL` |
| system.parts / system.tables / system.processes / system.databases | none | 25 | 7,689 | 0.0004 TB | | | | 0 | app self-inspection (4,290 system.parts reads/day) |
| ops.query_burn_hourly / resource_pressure_hourly / ch_query_shapes_hourly | time | 9 | 846 | 0.0002 TB | | | | 0 | ops dashboards |
| dex_orders, holder_book, creator_launch_history, slot_expected, slot_shortfall | mint / wallet / slot | 7 | 4,073 | 0.002 TB | | | | 0 | |

Reading of 3.3: every point-lookup table (coverage, creates, graduations, holder_book_meta, holder_snapshots, mint_price_summary, token_card, cohorts) is queried by mint and only by mint. `mint_daily` is queried by mint with **no day bound** in 132 k calls (157 k rows/call for 1 result row): the rollup is read as a whole-history scan. `creates` has one no-mint family (h1791…, `FINAL` window page) that alone is 2.08 TB = 60 % of all creates bytes. `holder_state` has 30 text variants of the same owners-per-mint query (each a different IN-list length), which is why it appears as 30 families.

### 3.4 `wt.*` tables (database `wt` is not listable by the ops user; this is what query_log shows)

```sql
SELECT arrayElement(tables,1) AS t1, user, normalized_query_hash AS h, substring(any(query),1,200) AS q, count() AS calls, sum(read_bytes) AS rb, sum(read_rows) AS rr, sum(result_rows) AS res_r, countIf(type != 'QueryFinish') AS errs, quantile(0.95)(query_duration_ms) AS p95, groupUniqArray(Settings['priority']) AS prios
FROM system.query_log WHERE event_date >= '2026-09-24' AND type IN ('QueryFinish','ExceptionWhileProcessing','ExceptionBeforeStart') AND query_kind = 'Select' AND arrayElement(tables,1) LIKE 'wt.%'
GROUP BY t1, user, h ORDER BY calls DESC LIMIT 30
```

7 d, all `user='trenchers'` (no other user touches `wt.*`):

| table | hash | shape | lane | calls (7 d) | read_bytes | read_rows | result_rows | errs | p95 ms |
|---|---|---|---|---|---|---|---|---|---|
| wt.token_identity | 9421138780635998006 | `mint, name, symbol, json_uri, image_uri FROM wt.token_identity WHERE mint IN (1) ORDER BY mint, ver DESC LIMIT 1 BY mint` | int | 58,363 | 18.8 GB | 265 M | 33,388 | 0 | 9 |
| wt.token_identity | 1304163293069688974 | same, 2-mint IN list | int | 10,995 | 9.7 GB | 129 M | 19,322 | 0 | 12 |
| wt.token_identity | 8633830126121060552 | `mint, symbol, name, image_uri, json_uri, decimals, decimals_known, supply_raw, supply_known, token_program, src, fetched_at … WHERE mint IN (…)` | unlaned | 6,553 | **264.9 GB** | 2.45 G | 1.09 M | 65 | 415 |
| wt.wallet_coverage | 4178555504698608338 | `rev, covered_from_slot, covered_to_slot, walk_complete, … WHERE wallet = ?` | unlaned | 789 | 37 MB | 245 k | 487 | 0 | 13 |
| wt.fills | 13754324892284895354 | `slot, signature, leg_index, side, mint, token_raw, … FROM wt.fills WHERE wallet = ? …` | unlaned | 247 | 43.7 GB | 378 M | 8.84 M | 0 | 2,457 |
| wt.token_identity | 587057417043173276 / 1161536806816428682 | `mint, symbol, name, image_uri … LIMIT 1 BY mint` (older text) | int | 9 | 5 MB | | 0 | 0 | 11-31 |

24 h (from 3.3): wt.token_identity 3 families / 12,348 calls / 29.1 GB / 281 M rows / 2 killed; wt.fills 1 family / 21 calls / 3.5 GB / 728 k result rows / p95 2.4 s; wt.wallet_coverage 56 calls. `wt.*` is 0.9 % of SELECT calls and 0.05 % of SELECT bytes in the 24 h. The point reads return 0.57 rows per call (most mints asked for are not in the table); the unlaned 12-column variant reads 374 k rows per call (2.45 G rows for 6.5 k calls) = a full-table scan per call, not a keyed lookup, and it is the family that carries all 65 of the wt errors.

---

## PART 4 — Partition / part touch

### 4.1 Parts, marks and ranges per call for the top trades families (24 h, finished vs killed)

```sql
SELECT normalized_query_hash AS h, if(type='QueryFinish','finished','killed') AS outcome, count() AS calls,
  round(avg(ProfileEvents['SelectedParts']),1) AS parts_avg, quantile(0.95)(ProfileEvents['SelectedParts']) AS parts_p95,
  round(avg(ProfileEvents['SelectedMarks'])) AS marks_avg, quantile(0.95)(ProfileEvents['SelectedMarks']) AS marks_p95,
  round(avg(ProfileEvents['SelectedRanges']),1) AS ranges_avg, quantile(0.95)(ProfileEvents['SelectedRanges']) AS ranges_p95,
  round(avg(read_rows)) AS rr_avg, round(avg(read_bytes)) AS rb_avg, round(avg(ProfileEvents['ReadBufferFromAzureBytes'])) AS azure_avg,
  quantile(0.5)(query_duration_ms) AS p50, quantile(0.95)(query_duration_ms) AS p95
FROM system.query_log
WHERE event_time >= '2026-09-29 14:00:00' AND event_time < '2026-09-30 14:00:00' AND type IN ('QueryFinish','ExceptionWhileProcessing') AND query_kind='Select'
  AND normalized_query_hash IN (1980060604353290175, 9599371870107165099, 4173943633693313223, 6915726780342715240, 6421796252461947740, 11405674566686903450, 9667143818541094294, 2047730818414740887, 11105056517820972097, 15715532394523269787, 12387632361329935540, 5121043846851595349, 7148059315729177680, 15163968441040966627, 7829940261182563815, 5491468106347246724)
GROUP BY h, outcome ORDER BY h, outcome
```

| family | outcome | calls | parts avg / p95 | marks avg / p95 | ranges avg / p95 | read_rows/call | read_bytes/call | Azure/call | p50 / p95 ms |
|---|---|---|---|---|---|---|---|---|---|
| 1980… counter rebuild (mint+slot range+time) | finished | 15,394 | 11.6 / 57 | 493 / 3,541 | 45.7 / 291 | 3.87 M | 479 MB | 3.5 MB | 16 / 4,961 |
| | **killed** | 2,202 | **269 / 609** | **46,081 / 162,865** | 2,814 / 7,808 | 42.5 M | 5.48 GB | **687 MB** | 15,001 / 60,021 |
| 9599… counters v2 (mint+slot) | finished | 4,249 | 227 / 247 | 2,364 / 3,702 | 548 / 636 | 18.6 M | 1.13 GB | 3.1 MB | 990 / 4,195 |
| | killed | 397 | 357 / 602 | 41,029 / 161,806 | 2,953 / 7,386 | 42.4 M | 4.57 GB | 663 MB | 14,013 / 60,026 |
| 4173… exec-fee unbounded (mint only) | finished | 5,976 | **226 / 244** | 2,175 / 2,374 | 535 / 590 | 17.1 M | 944 MB | 2.8 MB | 718 / 1,309 |
| | killed | 6 | 363 / 484 | 34,655 / 79,919 | 3,517 / 5,404 | 100 M | 8.92 GB | 3.09 GB | 60,005 |
| 6421… min/max slot count (mint only) | finished | 4,861 | 224 / 241 | 2,098 / 2,318 | 528 / 583 | 16.5 M | 873 MB | 0 | 850 / 1,195 |
| | killed | 7 | 222 / 234 | 2,252 / 3,204 | 515 / 549 | 7.7 M | 415 MB | 0 | 5,010 |
| 2047… min(slot) (mint only) | finished | 2,453 | 224 / 241 | 2,089 / 2,309 | 526 / 581 | 16.4 M | 869 MB | 0 | 977 / 1,886 |
| 15715… ATH raw (mint+slot+time) | finished | 1,978 | 93 / 184 | 1,179 / 3,030 | 273 / 627 | 9.3 M | 525 MB | 1.5 MB | 644 / 3,697 |
| | killed (307) | 48 | 151 / 247 | 5,106 / 6,149 | 917 / 1,273 | 33.9 M | 2.15 GB | 14 MB | 4,883 / 8,897 |
| 11405… exec-fee slot-bounded | finished | 20,791 | 5.5 / 18 | 168 / 365 | 21 / 46 | 1.31 M | 138 MB | 4.3 MB | 9 / 293 |
| | killed | 91 | **300 / 439** | 34,886 / 68,026 | 3,371 / 6,453 | 106 M | 11.9 GB | **3.11 GB** | 60,015 |
| 11105… buyers union (mint+slot BETWEEN, + trades_unpriced) | finished | 19,115 | 107 / 114 | 204 / 336 | 172 / 183 | 1.28 M | 89 MB | 7.5 MB | 182 / 770 |
| 6915… classifier (mint IN + time, FINAL) | finished | 395 | 29 / 30 | 7,031 / 7,142 | 30 / 33 | 55.1 M | 12.2 GB | 0 | 27,640 / 39,012 |
| 9667… tape (mint+time) | finished | 426 | 30 / 41 | 4,478 / 7,248 | 105 / 173 | 35.1 M | 5.58 GB | 0 | 1,982 / 2,985 |
| | killed | 15 | 38 / 40 | 6,943 / 7,246 | 138 / 178 | 40.5 M | 6.57 GB | 0 | 5,006 |
| 12387… per-mint trader PnL 7 d | finished | 1,240 | 29 / 36 | 452 / 1,293 | 50 / 66 | 3.5 M | 520 MB | 0 | 96 / 1,151 |
| | killed | 38 | 58 / 70 | 10,852 / 16,244 | 178 / 479 | 39.7 M | 7.31 GB | 0 | 8,004 |
| 5121… count() mint IN + day | finished | 395 | 8.7 / 12 | 2,342 / 2,407 | 8.7 / 12 | 18.4 M | 1.12 GB | 0 | 735 / 951 |
| **7148… day + slot IN + mint IN** (slot-window) | finished | 28,035 | **1.2 / 2** | **1 / 2** | 1.2 / 2 | 1,138 | 183 KB | 0 | 8 / 19 |
| **15163… min/max/count mint + slot>= + block_time>=** | finished | 20,309 | **0 / 0** | 0 / 0 | 0 / 0 | 221 | 12 KB | 0 | 4 / 6 |
| 7829… buy-window (mint + 6-slot BETWEEN) | finished | 19,696 | 1.2 / 3 | 1 / 3 | 1.2 / 3 | 9.7 k | 762 KB | 97 KB | 23 / 96 |
| 5491… landed-per-slot (slot range, no mint) | finished | 1,150 | 2.4 / 4 | 26 / 49 | 2.4 / 4 | 203 k | 21 MB | 0 | 62 / 194 |

Reading:
- The **mint-only** families (4173…, 6421…, 2047…) touch **224-227 parts per call, p95 241-247**, i.e. every active part of `pulse.trades` (the table has ~240 parts; a `WHERE mint = ?` on a slot-ordered table cannot prune any of them; the sparse index then keeps ~2,100 marks = 17 M rows per call).
- The counter rebuild is bimodal exactly along the parts axis: finished calls average 11.6 parts (young mints, few days of partitions), killed calls average **269 parts and 46 k marks (377 M rows selected) with p95 609 parts** — more parts than the table has active parts today, which means these calls span the Blob-tier partitions where parts are more numerous and each part is a remote GET (687 MB Azure per killed call).
- The families the audit called "slot-window" are on the opposite end: **h7148… = 1.2 parts and 1 mark per call**, h15163… = **0 parts** (the `slot >= ? AND block_time >= ?` bound lands entirely on the primary key and the query is answered from the index without touching a granule). Same table, same mint predicate; the difference is whether the bound is tight enough to fall inside one or two parts.

### 4.2 Same, by predicate class (all 89 trades families, 24 h)

```sql
SELECT cls, outcome, count() AS calls, uniq(h) AS families, round(avg(parts),1), quantile(0.95)(parts), round(avg(marks)), quantile(0.95)(marks), round(avg(ranges),1), quantile(0.95)(ranges), round(avg(read_rows)), sum(read_bytes), quantile(0.5)(d), quantile(0.95)(d)
FROM (SELECT normalized_query_hash AS h, if(type='QueryFinish','finished','killed') AS outcome, ProfileEvents['SelectedParts'] AS parts, ProfileEvents['SelectedMarks'] AS marks, ProfileEvents['SelectedRanges'] AS ranges, read_rows, read_bytes, query_duration_ms AS d,
    match(query,'mint\\s*(=|IN)') AS m, match(query,'slot\\s*(>=|>|BETWEEN|<=|<)') AS s, (match(query,'block_time\\s*(>=|>|BETWEEN|<)') OR match(query,'toYYYYMMDD\\(block_time\\)')) AS t,
    multiIf(m AND NOT s AND NOT t, 'mint_only', m AND s, 'mint_plus_slot', m, 'mint_plus_time_only', s OR match(query,'slot\\s*(IN|=)'), 'slot_window_no_mint', 'other') AS cls
  FROM system.query_log WHERE event_time >= '2026-09-29 14:00:00' AND event_time < '2026-09-30 14:00:00' AND type IN ('QueryFinish','ExceptionWhileProcessing') AND query_kind='Select' AND user='trenchers' AND arrayElement(tables,1) = 'pulse.trades')
GROUP BY cls, outcome ORDER BY cls, outcome
```

| class | outcome | calls | families | parts avg / p95 | marks avg / p95 | ranges avg / p95 | rows/call | read_bytes | p50 / p95 ms |
|---|---|---|---|---|---|---|---|---|---|
| mint only (no bound) | finished | 13,485 | 5 | **224.6 / 242** | 2,142 / 2,349 | 531 / 585 | 16.8 M | 12.43 TB | 850 / 1,417 |
| mint only | killed | 14 | 3 | 286 / 439 | 16,472 / 53,980 | 1,873 / 4,984 | 50.5 M | 0.06 TB | 7,103 / 60,030 |
| mint + slot bound | finished | 103,785 | 22 | 34.9 / 160 | 272 / 2,029 | 73 / 475 | 2.07 M | 18.39 TB | 19 / 1,046 |
| mint + slot bound | **killed** | 2,747 | 7 | **280 / 603** | **44,143 / 162,144** | 2,812 / 7,602 | 44.3 M | **15.10 TB** | 15,001 / 60,030 |
| mint + time bound only | finished | 59,591 | 37 | 4.2 / 20 | 145 / 327 | 7.4 / 36 | 1.13 M | 10.19 TB | 10 / 130 |
| mint + time bound only | killed | 96 | 8 | 35.5 / 67 | 6,030 / 15,859 | 105 / 340 | 25.3 M | 0.43 TB | 5,004 / 8,021 |
| slot window, no mint | finished | 9,123 | 16 | **2.0 / 4** | 6 / 33 | 2.0 / 4 | 47.8 k | 0.045 TB | 30 / 116 |
| slot window, no mint | killed | 1 | 1 | 4 | 4 | 4 | 23.6 k | | 2,267 |
| other (time only / none) | finished | 656 | 9 | 8.6 / 15 | 1,349 / 2,496 | 8.6 / 15 | 10.6 M | 0.65 TB | 107 / 15,638 |

The "mint + slot bound" class is where the killed bytes live: 2,747 killed calls read 15.10 TB (26 % of all trades bytes) at 280 parts and 44 k marks each, versus 35 parts / 272 marks for the 103,785 finished calls of the same class. A slot bound on a slot-ordered table is only cheap when the bound is narrow (h7148…, h7829…: 1-2 parts); a mint's whole lifetime as a slot range (`slot >= first_slot AND slot <= now`) prunes nothing for a mint that has traded for weeks.

### 4.3 Age of partitions read (ops.ch_partition_age_reads_hourly, 7 d)

Schema: `ops.ch_partition_age_reads_hourly (hour DateTime, table LowCardinality(String), age_bucket LowCardinality(String), partition_reads UInt64, queries UInt64) ENGINE = MergeTree PARTITION BY toYYYYMM(hour) ORDER BY (hour, table, age_bucket) TTL hour + 400 d`; `ops.v_ch_partition_age_daily` is `SELECT toDate(hour) AS day, table, age_bucket, sum(partition_reads) AS reads, round(100*sum(partition_reads)/sum(sum(partition_reads)) OVER (PARTITION BY day, table),1) AS pct … GROUP BY day, table, age_bucket`. Only two tables are tracked: `trades` and `transfers`. "partition_reads" = partitions touched summed over queries (a query touching 30 partitions counts 30); "queries" = number of queries touching that bucket.

```sql
SELECT `table`, age_bucket, sum(partition_reads) AS reads, sum(queries) AS queries, round(100*sum(partition_reads)/sum(sum(partition_reads)) OVER (PARTITION BY `table`),1) AS pct, min(hour), max(hour)
FROM ops.ch_partition_age_reads_hourly WHERE hour >= '2026-09-24 00:00:00' GROUP BY `table`, age_bucket ORDER BY `table`, age_bucket
```

| table | age bucket | partition reads (7 d) | queries touching | % of partition reads |
|---|---|---|---|---|
| trades | 0-1 d | 1,193,225 | 888,080 | 3.8 |
| trades | 2-7 d | 1,995,923 | 372,445 | 6.4 |
| trades | 8-30 d | 7,153,216 | 407,258 | 22.9 |
| trades | 31-60 d | 8,889,178 | 407,880 | **28.5** |
| trades | 61-180 d | 11,245,946 | 331,406 | **36.0** |
| trades | >180 d | 718,674 | 243,669 | 2.3 |
| transfers | 0-1 d | 6,495 | 3,425 | 0.3 |
| transfers | 2-7 d | 14,257 | 3,358 | 0.7 |
| transfers | 8-30 d | 54,701 | 3,751 | 2.7 |
| transfers | 31-60 d | 110,705 | 3,955 | 5.6 |
| transfers | 61-180 d | 414,741 | 3,945 | 20.8 |
| transfers | >180 d | 1,389,414 | 3,926 | **69.8** |

**89.7 % of trades partition touches are on partitions older than 7 days; 66.8 % are older than 30 days.** 888 k queries touch today's partition but only 1.34 partition-reads each; the 331 k queries that reach the 61-180 d bucket touch 34 partitions each on average. Per day (`ops.v_ch_partition_age_daily`, table='trades'): the split is flat across 09-24..09-29 (0-1 d 3.2-5.5 %, 8-30 d 21.6-24.5 %, 31-60 d 28.0-29.4 %, 61-180 d 33.8-38.5 %, >180 d 2.2-2.4 %); on 09-30 (14 h) the 0-1 d share rose to 10.9 % and 61-180 d fell to 30.0 % because the old-mint families slowed (Part 7). Transfers is the extreme case: 69.8 % of its partition touches are on >180 d partitions from only ~3.9 k queries/week, the `WHERE mint=? AND kind='transfer' ORDER BY slot LIMIT 20000` family (h2274…) walking 350+ partitions per call (p95 15.5 s in Part 2.5).

---

## PART 5 — Inserts

### 5.1 24 h per table (`type='QueryFinish' AND query_kind='Insert'`, table = `extract(query, 'INSERT INTO ([a-z_.0-9]+)')`)

```sql
SELECT extract(query, 'INSERT INTO ([a-z_.0-9]+)') AS tbl, count() AS inserts, sum(written_rows) AS wr, round(avg(written_rows)) AS wr_avg, quantile(0.5)(written_rows) AS wr_p50, max(written_rows) AS wr_max, sum(written_bytes) AS wb, sum(read_rows) AS rr,
  quantile(0.5)(query_duration_ms) AS p50, quantile(0.95)(query_duration_ms) AS p95, quantile(0.99)(query_duration_ms) AS p99, max(query_duration_ms) AS mx, countIf(query LIKE '%SELECT%') AS insert_select
FROM system.query_log WHERE event_time >= '2026-09-29 14:00:00' AND event_time < '2026-09-30 14:00:00' AND type='QueryFinish' AND query_kind='Insert' GROUP BY tbl ORDER BY inserts DESC
```

Note: the indexer writes `INSERT INTO trades …` (no `pulse.` prefix, default database), while other writers use `pulse.x`; the table column below is as extracted. 52 target tables; the ones that matter:

| table | inserts/24 h | written_rows (sum) | rows/insert avg / p50 / max | written_bytes | p50 / p95 / p99 / max ms | INSERT…SELECT |
|---|---|---|---|---|---|---|
| **trades** | **38,412** | **55.63 M** (incl. MV fan-out) | 1,448 / 716 / 6,300 | 14.66 GB | **64 / 106 / 149 / 636** | 0 |
| transfers | 17,947 | 6.72 M | 374 / 254 / 25,000 | 1.85 GB | 3 / 8 / 14 / 140 | 0 |
| trades_unpriced | 17,878 | 1.08 M | 60 / 54 / 715 | 0.40 GB | 3 / 8 / 12 | 0 |
| quote_price_log | 17,878 | 0.82 M | 46 / 40 / 535 | 94 MB | 2 / 2 / 5 | 0 |
| holder_book_meta | 17,872 | 0.63 M | 35 / 26 / 794 | 70 MB | 1 / 2 / 5 | 0 |
| token_card | 17,789 | 0.26 M | 15 / 10 / 162 | 114 MB | 3 / 6 / 11 | 0 |
| holder_state | 17,565 | 38.96 M | 2,218 / 231 / 76,727 | 5.25 GB | 2 / 13 / 37 / 827 | 0 |
| pulse.pools | 17,449 | 5.06 M | 290 / 284 / 500 | 0.90 GB | 2 / 7 / 12 | 0 |
| slot_expected | 17,252 | 0.32 M | 19 / 19 / 88 | 9 MB | 1 / 2 / 5 | 0 |
| creates | 16,965 | 60 k | 4 / 3 / 29 | 20 MB | 3 / 7 / 11 | 0 |
| cohorts | 12,364 | 161 k | 13 / 7 / 549 | 1.80 GB | 1 / 4 / 9 | 0 |
| fee_claims | 9,572 | 39 k | 4 | 10 MB | 2 / 4 / 12 | 0 |
| pulse.watermark + watermark | 8,669 + 7,848 | 16.8 k | 1 | 0.8 MB | 1 / 2 / 6 | 0 |
| wallet_links | 6,016 | 73 k | 12 | 9 MB | 1 / 2 / 5 | 0 |
| coverage | 5,974 | 44 k | 7 / 2 / 123 | 4 MB | 1 / 2 / 6 | 0 |
| exec_fee_inflated | 5,528 | 27 k | 5 | 2 MB | 1 / 2 / 6 | 0 |
| wt.token_identity | 5,006 | 10 k | 2 / 1 / 1,899 | 3 MB | 2 / 5 / 12 | 0 |
| graduations | 4,667 | 5.4 k | 1 | 1 MB | 1 / 2 / 4 | 0 |
| shed_ranges / pulse.ingest_breaks / dex_checked / holder_snapshots / txs_undecodable / programs_undecoded | 4,316 / 3,754 / 3,699 / 2,068 / 1,441 / 1,439 | 15 k / 24 k / 14 k / 4.8 k / 3 k / 363 k | 1-256 | < 110 MB each | 1-2 / 2-4 / 3-9 | 0 |
| pulse.candles_1m_backfill_ledger / venue_reconciler_price_events / holder_book / trade_key_breaks / wt.fills / candle_day_trust | 976 / 973 / 878 / 460 / 355 / 334 | 1 k / 1 k / 1.28 M / 8 k / 230 k / 334 | | | 1-14 / 2-37 | 0 |
| **pulse.candles_1m_backfill_null** | **324** | **1,146.5 M** | 3.54 M / 779 / 28.4 M | 274 GB | **61 / 49,694 / 57,626 / 66,777** | 324 (all) |
| pulse.candles_1s (INSERT SELECT repair) | 52 | 4.90 M | 94 k / 105 k / 122 k | 0.63 GB | 33,047 / 43,940 / 47,170 / 47,853 | 52 |
| pulse.candle_repair_queue | 40 | 5.2 k | | | 2 / 101 / 7,701 / 11,432 | 2 |
| ops.ch_query_shapes_hourly, ops.ch_server_snapshot, ops.ch_parts_hourly, ops.ch_storage_snapshot, ops.ch_partition_age_reads_hourly, ops.query_burn_hourly, ops.resource_pressure_hourly, ops.ch_query_shapes | 24 each | 0.3-6.7 k | | | 2-552 / 4-829 | 24 each (hourly ops collector) |
| 12 tables with < 300 inserts (creator_launch_history, dex_orders, wallet_transfers, token_boosts, wt.wallet_coverage, candle_repair_owner, creates_provisional, mint_daily_confirmed, ingest_pins, schema_fingerprint, …) | 1-285 | | | | | |

Reading: the "big" written_rows number is the candles_1m re-seed (324 INSERT…SELECT wrote 1,146 M rows, i.e. 90 % of all 1,263 M written rows in the window). The trades insert is the only OLTP-style insert with a material per-call cost (p50 64 ms vs 1-3 ms elsewhere) because each one fans out into 5 materialized views (5.4). ~17.5 k-18 k inserts/day on ten different tables share the same count as trades_unpriced/quote_price_log/holder_book_meta/token_card/holder_state/pools/slot_expected/creates (17.2 k-17.9 k): those are one INSERT per table per indexer flush (one flush = up to ~10 statements).

### 5.2 pulse.trades inserts by lane (`log_comment`)

```sql
SELECT extract(log_comment,'lane=([a-z_]+)') AS lane, extract(log_comment,'writer=([a-z_]+)') AS writer, count() AS inserts, sum(written_rows) AS wr, round(avg(written_rows)), quantile(0.5)(written_rows), max(written_rows),
  quantile(0.5)(query_duration_ms) AS p50, quantile(0.95)(query_duration_ms) AS p95, quantile(0.99)(query_duration_ms) AS p99, sum(toUInt64OrZero(extract(log_comment,'rows=([0-9]+)'))) AS lc_rows, any(substring(log_comment,1,120))
FROM system.query_log WHERE event_time >= '2026-09-29 14:00:00' AND event_time < '2026-09-30 14:00:00' AND type='QueryFinish' AND query_kind='Insert' AND query LIKE 'INSERT INTO trades%' GROUP BY lane, writer ORDER BY inserts DESC
```

(`LIKE 'INSERT INTO trades%'` also matches `trades_unpriced` (17,878 rows with empty log_comment, 60 rows/insert, p50 3 ms); they are excluded from the table below.)

| lane / writer | inserts | written_rows (incl. MV) | trade rows (`rows=` in log_comment) | rows/insert avg / p50 / max | p50 / p95 / p99 ms | log_comment sample |
|---|---|---|---|---|---|---|
| live / live | **37,908** (98.7 %) | 55.17 M | **19.42 M** | 1,455 / 626 / 6,058 | 64 / 106 / 153 | `st-indexer writer=live table=trades lane=live rows=955` |
| mixed / live | 481 | 0.44 M | 141 k | 906 / 408 / 4,525 | 65 / 135 / 324 | `… lane=mixed lanes=live:90,gap_heal:2 rows=92` |
| gap_heal / old_partition | 15 | 13 k | 3.7 k | 877 / 187 / 4,941 | 57 / 83 / 103 | `… writer=old_partition table=trades lane=gap_heal rows=1462` |
| restart_replay / live | 4 | 16 k | 6.1 k | 4,124 / 4,198 / 6,300 | 368 / 577 / 592 | |
| catch_up / old_partition, catch_up / live, gap_heal / live | 2, 1, 1 | 22, 6, 12 | 7, 1, 2 | | 54-78 | |
| **total trades** | **38,412** | **55.63 M** | **19.57 M** | | | |

**Fan-out correction to Part 1's "6x":** 19.57 M trade rows/day produce 55.63 M `written_rows` = **2.84x** (trades 19.57 M + candles_1s_mv 7.39 M + candles_1m_mv 4.60 M + mint_price_summary_mv 3.92 M + mint_daily_mv 3.92 M + trader_pnl_daily_mv 16.85 M, from 5.4). Six targets, but the MV outputs are pre-aggregated so the multiplier is 2.84, not 6.

### 5.3 Trades insert cadence

(b) Inter-insert gap, last 2 h at measurement time (12:25-14:25 UTC, 09-30):

```sql
SELECT count() AS n, quantiles(0.1,0.25,0.5,0.75,0.9,0.99)(gap_ms), min(gap_ms), max(gap_ms), round(avg(gap_ms)), min(t), max(t)
FROM (SELECT t, dateDiff('millisecond', lagInFrame(t) OVER (ORDER BY t), t) AS gap_ms, row_number() OVER (ORDER BY t) AS rn
      FROM (SELECT event_time_microseconds AS t FROM system.query_log WHERE event_time >= now() - INTERVAL 2 HOUR AND type='QueryFinish' AND query_kind='Insert' AND match(query, '^INSERT INTO trades[ (]')))
WHERE rn > 1
```

n = 1,740 gaps; **p10 1.34 s, p25 3.56 s, p50 4.99 s, p75 5.01 s, p90 5.02 s, p99 5.14 s**; min 69 ms, max 5.78 s, mean 4.13 s. The live writer flushes on a 5 s timer; the sub-5 s gaps are the mixed/heal lanes interleaving.

(c) Per hour, 7 d (`match(query, '^INSERT INTO trades[ (]')`, QueryFinish):

```sql
SELECT toStartOfHour(event_time) AS h, count() AS inserts, round(3600/count(),2) AS mean_gap_s, sum(written_rows), quantile(0.5)(query_duration_ms), quantile(0.95)(query_duration_ms)
FROM system.query_log WHERE event_date >= '2026-09-24' AND type='QueryFinish' AND query_kind='Insert' AND match(query, '^INSERT INTO trades[ (]') GROUP BY h ORDER BY h
```

| period (UTC) | inserts/hour | mean gap | insert p50 / p95 ms | written_rows/hour |
|---|---|---|---|---|
| 09-24 00:00 → 09-25 12:59 | 726-740 (823-825 at the 05:00 hour both days) | **4.9 s** | 35-38 / 47-74 | 1.4-2.8 M |
| 09-25 13:00 → 09-26 12:59 | 811-909 | **4.27 s** | 45-52 / 67-164 | 1.4-2.3 M |
| 09-26 13:00 (transition) | 1,364 | 2.64 s | 50 / 94 | |
| 09-26 14:00, 15:00 | 2,287, 2,850 | 1.57 s, 1.26 s | | |
| **09-26 16:00 → 09-29 20:59** | 2,675-3,543 | **1.0-1.35 s** | 42-65 / 56-130 | 1.6-3.1 M |
| 09-29 21:00, 22:00, 23:00 (transition back) | 1,854, 1,548, 919 | 1.94 s, 2.33 s, 3.92 s | 66-70 / 114-138 | |
| **09-30 00:00 → 13:59** | 803-894 | **4.0-4.5 s** | 63-68 / 82-106 | 1.8-2.6 M |

Dating: the cadence went from ~5 s to ~1 s between **09-26 13:00 and 16:00 UTC** and returned to ~4.2-5 s between **09-29 21:00 and 23:00 UTC** (a 3-hour ramp in both directions, which reads like a rolling change across writers rather than a single restart). It was never exactly "1 s vs 5 s": 4.9 s / 4.27 s / 1.0-1.35 s / 4.0-4.5 s. The insert p50 rose from 36 ms (09-24) to 64 ms (09-30) independent of cadence (the per-insert batch grew from ~1,450 to ~2,500 written rows/insert at the slower cadence, and the MV chain got heavier: candles_1s_mv p50 12 → 18 ms).

### 5.4 `system.query_views_log`

```sql
SELECT view_name, view_type, any(view_target), count() AS n, sum(written_rows) AS wr, sum(read_rows) AS rr, sum(written_bytes), quantile(0.5)(view_duration_ms), quantile(0.95)(view_duration_ms), max(view_duration_ms), countIf(exception_code != 0), groupUniqArrayIf(exception_code, exception_code != 0), uniq(initial_query_id)
FROM system.query_views_log WHERE event_time >= '2026-09-29 14:00:00' AND event_time < '2026-09-30 14:00:00' GROUP BY view_name, view_type ORDER BY n DESC
```

24 h (all `Materialized`):

| view | target | fires | written_rows | read_rows | written_bytes | p50 / p95 / max ms | exceptions |
|---|---|---|---|---|---|---|---|
| pulse.candles_1s_mv | candles_1s | 38,412 | 7.39 M | 19.57 M | 0.95 GB | **18 / 32 / 236** | 0 |
| pulse.mint_daily_mv | mint_daily | 38,412 | 3.92 M | 19.57 M | 0.53 GB | 4 / 12 / 111 | 0 |
| pulse.trader_pnl_daily_mv | trader_pnl_daily | 38,412 | **16.85 M** | 19.57 M | 2.76 GB | 2 / 9 / 170 | 0 |
| pulse.candles_1m_mv | candles_1m | 38,464 | 4.60 M | 11.68 M | 0.59 GB | 2 / 12 / 186 | 0 |
| pulse.mint_price_summary_mv | mint_price_summary | 38,464 | 3.92 M | 11.68 M | 0.27 GB | 0 / 5 / 88 | 0 |
| pulse.candles_1m_backfill_mv | candles_1m | 324 | 52.74 M | 1,093.7 M | 6.80 GB | 19 / **15,566** / 20,365 | 0 |

`candles_1m_mv` and `mint_price_summary_mv` fire 38,464 = 38,412 trades inserts + 52 `INSERT INTO pulse.candles_1s SELECT` repairs, and read 11.68 M rows (not 19.57 M): they are **chained off candles_1s**, not off trades (trades → candles_1s_mv → candles_1s → {candles_1m_mv, mint_price_summary_mv}). candles_1s_mv is the slowest link (p50 18 ms of the 64 ms insert). The `trader_pnl_daily_mv` writes 0.86 rows per trade row (16.85 M / 19.57 M): the (trader, mint, day) key is nearly as fine as the trade itself, which is why trader_pnl_daily is the largest MV target by written bytes (2.76 GB/day).

7 d (`event_date >= '2026-09-24'`): candles_1s_mv 158,521 fires, 19.41 M written, p50 12 / p95 28 / max 299 ms; mint_daily_mv 158,521, 10.71 M, 4 / 12 / 258; trader_pnl_daily_mv 158,521, 42.67 M, 2 / 12 / 390; candles_1m_mv 159,149, 17.66 M, 3 / 14 / 343; mint_price_summary_mv 159,149, 10.73 M, 0 / 7 / 354; candles_1m_backfill_mv 331 fires, 53.97 M written, 1,114 M read, 19 / 15,647 / 20,365 ms. **Zero exceptions in any view in 7 d.**

### 5.5 Backfill INSERT … SELECT per day (7 d)

```sql
SELECT event_date, extract(query, 'INSERT INTO (pulse\\.[a-z_0-9]+)') AS tbl, count() AS n, sum(read_rows), sum(written_rows), sum(read_bytes), quantile(0.5)(query_duration_ms), quantile(0.95)(query_duration_ms), max(query_duration_ms), sum(query_duration_ms)/1000 AS wall_s, countIf(type != 'QueryFinish'), sum(ProfileEvents['ReadBufferFromAzureBytes'])
FROM system.query_log WHERE event_date >= '2026-09-24' AND type IN ('QueryFinish','ExceptionWhileProcessing') AND query_kind='Insert' AND query LIKE 'INSERT INTO pulse.%backfill_null%SELECT%' GROUP BY event_date, tbl ORDER BY event_date, tbl
```

| day | table | runs | read_rows | written_rows | read_bytes | p50 / p95 / max ms | wall s | Azure bytes | errs |
|---|---|---|---|---|---|---|---|---|---|
| 09-26 | pulse.candles_1m_backfill_null | 208 | 2.20 G | **1,100.4 M** | 488 GB | 31 / 29,327 / 139,508 | 1,670 | 69 GB | 0 |
| 09-27 | pulse.candles_1m_backfill_null | 130 | 84 M | 44.4 M | 18.6 GB | 27 / 39 / 29,367 | 62 | 0 | 0 |
| 09-29 | pulse.candles_1m_backfill_null | 87 | 3.46 G | **1,146.3 M** | 810 GB | 39,140 / 57,107 / 66,777 | 2,744 | 121 GB | 0 |
| 09-30 (14 h) | pulse.candles_1m_backfill_null | 243 | 61 M | 21.7 M | 14.6 GB | 58 / 80 / 53,962 | 70 | 0.3 MB | 0 |
| any day | **pulse.mint_daily_backfill_null** | **0** | | | | | | | |

`INSERT INTO pulse.mint_daily_backfill_null SELECT` **does not occur in the 7 d log** (the `mint_daily_backfill_mv` is created and dropped on 09-26/27/30, see Part 6.4, but never fed). The two candles_1m re-seed days (09-26, 09-29) are the 1.1 G written-row spikes of Part 1.2; each re-seed reads a day of trades (2.2-3.5 G rows, 0.5-0.8 TB) in ~90-200 INSERT SELECTs of 40-67 s each, pulling 69-121 GB from Blob.

### 5.6 Insert failures

```sql
SELECT event_date, type, exception_code, extract(query, 'INSERT INTO ([a-z_.0-9]+)') AS tbl, count() … FROM system.query_log WHERE event_date >= '2026-09-24' AND type IN ('ExceptionWhileProcessing','ExceptionBeforeStart') AND query_kind='Insert' GROUP BY …
-- 0 rows
SELECT … FROM system.query_log WHERE event_date >= '2026-09-24' AND exception_code = 27 GROUP BY event_date, type, query_kind, user
-- 0 rows
SELECT count() FROM system.query_log WHERE event_date >= '2026-09-24' AND exception_code != 0 AND query ILIKE 'INSERT%'
-- 0   (all exception rows in 7 d: 24,701; kinds with exceptions: Select and None only)
SELECT … FROM system.text_log WHERE event_date >= '2026-09-24' AND level <= 'Error' AND (message LIKE '%Code: 27.%' OR message LIKE '%CANNOT_PARSE_INPUT_ASSERTION_FAILED%')
-- 0 rows
SELECT event, value FROM system.events WHERE event IN ('FailedInsertQuery','FailedQuery','FailedSelectQuery','InsertQuery','RejectedInserts')
-- FailedInsertQuery 6,362 ; FailedQuery 116,544 ; FailedSelectQuery 110,144 ; InsertQuery 12,036,847 ; RejectedInserts 3   (cumulative since server start; uptime() = 3,050,903 s = 35.3 d, i.e. since 2026-08-26 ~07:00 UTC)
```

**Zero failed INSERTs of any code reach `system.query_log` in the 7 d window, and no Code 27 message reaches `system.text_log`.** The server-level counter says 6,362 inserts failed in 35.3 days (~180/day) and 3 blocks were rejected for too-many-parts, so the failures are real but are not logged as query_log rows (they fail before the query is registered: input-format parsing of the POST body, which is where `CANNOT_PARSE_INPUT_ASSERTION_FAILED` (27) is raised). Source table/statement of those failures = **UNKNOWN from ClickHouse's side**; the only observable is the counter. `FailedSelectQuery` 110,144 / 35.3 d = 3,120/day is consistent with the 24,701 exception rows in the 6.6 d log (3,740/day), so the SELECT side is fully logged.

---

## PART 6 — Mutations, partition ops and schema churn (7 d)

```sql
SELECT event_date, multiIf(match(query,'(?i)ALTER TABLE \\S+ UPDATE'),'ALTER UPDATE', match(query,'(?i)ALTER TABLE \\S+ DELETE'),'ALTER DELETE', match(query,'(?i)DROP PARTITION'),'DROP PARTITION', match(query,'(?i)DETACH PARTITION'),'DETACH PARTITION', match(query,'(?i)ATTACH PARTITION'),'ATTACH PARTITION', match(query,'(?i)REPLACE PARTITION'),'REPLACE PARTITION', match(query,'(?i)MOVE PARTITION'),'MOVE PARTITION', match(query,'(?i)MODIFY QUERY'),'MODIFY QUERY', match(query,'(?i)MODIFY (TTL|SETTING)'),'MODIFY TTL/SETTING', match(query,'(?i)(ADD|DROP|MODIFY) COLUMN'),'COLUMN DDL', match(query,'(?i)MATERIALIZE'),'MATERIALIZE', 'other alter') AS kind,
  extract(query, '(?i)ALTER TABLE ([a-z_.0-9]+)') AS tbl, count() AS n, quantile(0.5)(query_duration_ms) AS p50, quantile(0.95)(query_duration_ms) AS p95, max(query_duration_ms), countIf(type != 'QueryFinish'), substring(any(query),1,150), uniq(normalized_query_hash)
FROM system.query_log WHERE event_date >= '2026-09-24' AND type IN ('QueryFinish','ExceptionWhileProcessing','ExceptionBeforeStart') AND query_kind='Alter' GROUP BY kind, tbl / GROUP BY event_date, kind
```

### 6.1 ALTER UPDATE (mutations)

Only one table receives `ALTER … UPDATE`: **pulse.txs_undecodable**, 23,196 statements in 7 d, 2 shapes, 0 errors, p50 24 ms, p95 916 ms, max 2,751 ms. Text: `ALTER TABLE pulse.txs_undecodable UPDATE redriven_at = now64(3), redrive_outcome = 'claimed:<uuid>' WHERE venue = '…' AND …` — a claim/lease written as a mutation.

| day | ALTER UPDATE | p50 / p95 ms |
|---|---|---|
| 09-24 | 0 | |
| 09-25 | 0 | |
| 09-26 | 2,869 | 18 / 48 |
| 09-27 | 5,416 | 26 / 778 |
| 09-28 | 5,641 | 41 / 976 |
| 09-29 | 5,736 | 48 / 997 |
| 09-30 (14 h) | 3,534 (= 6,058/day pace) | 46 / 950 |

The mutation p95 grew from 48 ms to ~1 s over four days as the table's part count grew. Server counters since 08-26: `MutationTotalParts` 1,146,868, `MutationUntouchedParts` 1,123,409 (**98.0 % of parts a mutation touched were skipped by the predicate**), `MutatedRows` 587.7 M.

### 6.2 Partition operations

| kind | table | 7 d count | by day (24 / 25 / 26 / 27 / 28 / 29 / 30) | p50 / p95 ms |
|---|---|---|---|---|
| DROP PARTITION | pulse.candles_1m (only) | 668 | 0 / 0 / 207 / 130 / 0 / 87 / 244 | 2 / 9 (max 74) |
| DETACH / ATTACH / REPLACE / MOVE PARTITION | any | **0** | | |

`ALTER TABLE pulse.candles_1m DROP PARTITION 2026MMDD`: the re-seed drops a day partition before re-inserting it. 668 / 6.6 d = 101/day on average, 0-244 on any given day.

### 6.3 Lightweight DELETE (`query_kind='Delete'`)

```sql
SELECT event_date, extract(query, '(?i)DELETE FROM ([a-z_.0-9]+)') AS tbl, count(), quantile(0.5)(query_duration_ms), quantile(0.95)(query_duration_ms), max(query_duration_ms), sum(query_duration_ms)/1000, countIf(type != 'QueryFinish'), substring(any(query),1,200), uniq(normalized_query_hash)
FROM system.query_log WHERE event_date >= '2026-09-24' AND type IN ('QueryFinish','ExceptionWhileProcessing','ExceptionBeforeStart') AND query_kind='Delete' GROUP BY event_date, tbl
```

| day | table | deletes | p50 / p95 / max ms | wall s | shape |
|---|---|---|---|---|---|
| 09-27 | pulse.candles_1m | 265 | 5,163 / 8,422 / 10,305 | 1,381 | `DELETE FROM pulse.candles_1m WHERE mint IN ('8Vte25…', '8dd3Ah…', … )` (IN-list of mints) |
| 09-27 | pulse.candles_1s | 265 | 3,559 / 5,768 / 6,766 | 903 | same list against candles_1s |
| 09-28 | pulse.candles_1m | 374 | 5,543 / 8,816 / 11,103 | 2,117 | |
| 09-28 | pulse.candles_1s | 374 | 3,508 / 5,787 / 7,018 | 1,259 | |
| 09-29 | pulse.candles_1m | 254 | 6,074 / 9,473 / 12,174 | 1,579 | |
| 09-29 | pulse.candles_1s | 254 | 3,971 / 5,724 / 7,497 | 940 | |
| 09-24, 25, 26, 30 | | **0** | | | |

1,786 lightweight DELETEs in 7 d (**271/day average; 508-748/day on the three days they ran**), always in candles_1m + candles_1s pairs, 3.5-6 s each, 0 errors; 56 minutes of DELETE wall time on 09-28. Hourly (Part 7): they ran continuously at 24-38/h from 09-27 07:00 to 09-29 17:59 UTC and then stopped.

### 6.4 OPTIMIZE, SYSTEM, schema DDL

```sql
SELECT event_date, query_kind, multiIf(match(query,'(?i)^CREATE MATERIALIZED VIEW'),'CREATE MV', match(query,'(?i)^CREATE (OR REPLACE )?VIEW'),'CREATE VIEW', match(query,'(?i)^CREATE TABLE'),'CREATE TABLE', match(query,'(?i)^CREATE DATABASE'),'CREATE DATABASE', match(query,'(?i)^OPTIMIZE'),'OPTIMIZE', match(query,'(?i)^SYSTEM'),…, match(query,'(?i)^DROP'),'DROP', …) AS stmt, count(), countIf(type != 'QueryFinish'), …
FROM system.query_log WHERE event_date >= '2026-09-24' AND type IN ('QueryFinish','ExceptionWhileProcessing','ExceptionBeforeStart') AND query_kind NOT IN ('Select','Insert','Alter','Delete') GROUP BY event_date, query_kind, stmt
```

- **OPTIMIZE: 0. SYSTEM …: 0. KILL: 0. TRUNCATE: 0** in the 7 d log.
- Per day (24 / 25 / 26 / 27 / 28 / 29 / 30-14h):
  - `CREATE TABLE IF NOT EXISTS pulse.…` (boot-time schema apply): 0 / 236 / 277 / 74 / 0 / 93 / 6
  - `CREATE MATERIALIZED VIEW IF NOT EXISTS pulse.candles_1s_mv …` and siblings: 0 / 32 / 34 / 9 / 0 / 15 / 2
  - `ALTER TABLE … MODIFY QUERY` (candles_1s_mv 53 with **8 distinct query texts** in 7 d, mint_daily_mv 10): 0 / 24 / 24 / 6 / 0 / 9 / 0
  - `ADD/DROP/MODIFY COLUMN` (all `IF NOT EXISTS`): 0 / 156 / 183 / 47 / 0 / 53 / 1 — e.g. `ALTER TABLE pulse.trades ADD COLUMN IF NOT EXISTS token_decimals …` 109 times (14 shapes), `wt.* ADD COLUMN IF NOT EXISTS chain` 10 times per table
  - `MODIFY TTL / MODIFY SETTING`: 0 / 80 / 80 / 20 / 0 / 20 / 0 (ttl_only_drop_parts, storage_policy = 'hot_cold', max_suspicious_broken_parts = 1000, non_replicated_deduplication_window = 1000, `candles_1m MODIFY TTL ts + 365 DAY`)
  - `ADD INDEX IF NOT EXISTS` (bloom filters on trades.mint, creates.lower(symbol)): 0 / 16 / 16 / 4 / 0 / 4 / 0
  - `DROP TABLE IF EXISTS pulse.candles_1m_backfill_mv` / `mint_daily_backfill_mv`: 0 / 8 / 6 / 6 / 0 / 12 / 3
  - `CREATE VIEW pulse.trades_ohlc`: 09-29 2
- Every boot re-applies the whole schema idempotently: the count of a once-per-boot statement (`ALTER TABLE wt.token_identity ADD COLUMN IF NOT EXISTS chain`, 10 in 7 d) says **~10 service boots** in the week, 5 of them on 09-25/26 (the 236/277 CREATE TABLE days), 0 on 09-24 and 09-28.
- **Ops collector churn**: `CREATE DATABASE IF NOT EXISTS ops` + 12 x `CREATE OR REPLACE VIEW ops.v_ch_*` + `CREATE TABLE IF NOT EXISTS ops.*` run **every hour** (24/day each, 15 in the 14 h of 09-30): ~336 DDL statements/day come from the hourly ops job itself, not from the app. All are `IF NOT EXISTS` / `OR REPLACE` and take 0-20 ms; harmless but they are 75 % of the 451 `Create` statements/day in Part 1.1.

---

## PART 7 — Latency impact windows (per hour, 7 d)

```sql
SELECT toStartOfHour(event_time) AS h,
  quantileIf(0.95)(query_duration_ms, type='QueryFinish' AND query_kind='Select' AND user='trenchers') AS sel_p95,
  quantileIf(0.5)(query_duration_ms, type='QueryFinish' AND query_kind='Select' AND user='trenchers') AS sel_p50,
  countIf(type='QueryFinish' AND query_kind='Select') AS selects, countIf(query_kind='Delete') AS lw_deletes,
  countIf(query_kind='Alter' AND match(query,'(?i)ALTER TABLE \\S+ UPDATE')) AS alter_updates,
  countIf(query_kind='Insert' AND query LIKE 'INSERT INTO pulse.%backfill_null%SELECT%') AS backfill_ins, sumIf(read_bytes, query_kind='Insert' AND query LIKE 'INSERT INTO pulse.%backfill_null%SELECT%') AS backfill_rb,
  sum(ProfileEvents['ReadBufferFromAzureBytes']) AS azure_b, countIf(exception_code=159) AS killed159, sumIf(read_bytes, query_kind='Select') AS sel_rb,
  countIf(query_kind='Alter' AND match(query,'(?i)DROP PARTITION')) AS drop_parts
FROM system.query_log WHERE event_date >= '2026-09-24' AND type IN ('QueryFinish','ExceptionWhileProcessing') GROUP BY h ORDER BY h
```

159 hourly rows; condensed by regime (all values are per hour; p95 is reservoir-sampled):

| window (UTC) | SELECT p50 / p95 ms | selects/h | lw DELETE/h | ALTER UPDATE/h | backfill INSERT SELECT/h (GB read) | Azure GB/h | killed 159/h | SELECT TB/h |
|---|---|---|---|---|---|---|---|---|
| 09-24 00 → 09-25 12 | 5 / **60-119** | 59-81 k | 0 | 0 | 0 | 14-46 | 40-88 | 2.1-3.6 |
| 09-25 13 → 09-25 20 (deploy + traffic bump) | 6-8 / 80-188 | 74-119 k | 0 | 0 | 0 | 32-103 | 68-235 | 3.1-5.1 |
| 09-25 21 → 09-26 09 | 5-8 / 63-398 (01:00 222, 03:00 398, 07:00 182) | 45-86 k | 0 | 0 | 0 | 18-37 | 44-96 | 2.7-4.0 |
| 09-26 10 → 09-26 13 (**re-seed #1**) | 5-7 / 137-241 | 49-67 k | 0 | 56-179 | 5-14 (42-105 GB) | 37-104 | 95-190 | 3.1-3.9 |
| 09-26 14 → 09-27 06 | 4-5 / **38-166** | 52-83 k | 0 | 203-257 | 16-17 (0-132 GB, tail of re-seed) | 20-120 | 86-116 | 2.1-3.0 |
| 09-27 07 → 09-28 00 (**DELETEs start 07:00**) | 5-9 / 51-143 | 45-80 k | 20-50 | 181-252 | 0 | 20-165 | 76-142 | 2.6-4.0 |
| **09-28 01 → 09-29 17 (the plateau)** | **7-10 / 432-791** | 42-68 k | 24-38 | 197-295 | 0 | 53-113 | 60-124 | **4.1-5.5** |
| 09-29 18 → 09-29 23 (**re-seed #2, DELETEs stop 18:00**) | 7-8 / 86-221 | 70-82 k | 0 | 224-281 | 13-16 (30-219 GB) | 107-243 | 107-153 | 2.6-3.5 |
| 09-30 00 → 09-30 13 | 5-6 / **37-128** | 54-77 k | 0 | 220-268 | 17 (0 GB; ledger no-ops) | 69-120 | 80-143 | 1.6-3.3 |

The 6 worst hours by SELECT p95 (all inside the plateau):

| hour (UTC) | p50 / p95 ms | selects | lw DELETE | ALTER UPDATE | backfill | Azure GB | killed 159 | SELECT TB | what else ran |
|---|---|---|---|---|---|---|---|---|---|
| 09-29 07:00 | 8 / **791** | 46,128 | 32 | 225 | 0 | 72 | 78 | 5.09 | counters v2 (h9599…) + exec-fee unbounded (h4173…) ~2,500 calls/h, 4-5 TB/h |
| 09-29 16:00 | 9 / 788 | 51,947 | 26 | 254 | 0 | 76 | 90 | 5.39 | h4173… 1,632 calls / 1.61 TB; h9599… 1,232 calls / 1.70 TB / 89 killed |
| 09-28 11:00 | 8 / 766 | 50,638 | 30 | 232 | 0 | 108 | 113 | 4.95 | same pair |
| 09-29 00:00 | 9 / 765 | 43,583 | 30 | 250 | 0 | 83 | 73 | 5.18 | same pair |
| 09-29 17:00 | 10 / 752 | 46,471 | 26 | 273 | 0 | 88 | 104 | 5.03 | h4173… 1,525 / 1.42 TB; h9599… 1,193 / 1.67 TB / 101 killed (last hour of the pair) |
| 09-29 14:00 / 09-28 07:00 | 10 / 750, 8 / 750 | 51,914 / 47,981 | 24 / 33 | 263 / 216 | 0 | 71 / 113 | 100 / 103 | 5.29 / 4.80 | same pair |

What the plateau is, and is not:

- It is **not** the lightweight DELETEs: they started 09-27 07:00 (p95 stayed 51-143 ms for the next 18 hours with 20-50 DELETEs/h) and were still running at the same rate inside the plateau.
- It is **not** the ALTER UPDATE mutations: ~200-290/h in every regime since 09-26 14:00, including the quiet 09-30 hours (p95 37-128 ms).
- It is **not** the re-seed: no backfill INSERT SELECT ran between 09-27 17:00 and 09-29 17:59.
- It **is** a query-text swap. Hourly counts of the five counter/fee hashes (same query_log, `GROUP BY toStartOfHour(event_time), normalized_query_hash`):

| hour | h1980… counter rebuild (bounded) | h11405… exec-fee bounded | h6421… min/max slot | h9599… counters v2 (mint+slot only) | h4173… exec-fee **unbounded** (mint only) |
|---|---|---|---|---|---|
| 09-27 23:00 | 1,282 (76 killed) | 1,658 | 854 | 0 | 0 |
| 09-28 00:00 | 962 (64) | 1,204 | 134 | 0 | 0 |
| **09-28 01:00** | 232 (19) | 217 | 65 | **1,002 (50 killed), 1.21 TB** | **1,239, 1.19 TB** |
| 09-28 02:00 | 0 | 0 | 76 | 1,150 (68), 1.43 TB | 1,399, 1.35 TB |
| … (plateau) | 0 | 0 | 4-80 | ~1,100-1,230/h, 1.5-1.7 TB/h, 89-108 killed/h | ~1,300-1,630/h, 1.3-1.6 TB/h |
| 09-29 17:00 | 0 | 0 | 9 | 1,193 (101), 1.67 TB | 1,525, 1.42 TB |
| **09-29 18:00** | **650 (123 killed)** | **247** | 13 | 2 (2 killed) | 0 |
| 09-29 20:00 | 1,311 (122) | 1,814 | 339 | 0 | 0 |

At 09-28 01:00 UTC the bounded pair (h1980… `mint + slot >= + block_time >= + slot <=`, h11405… `mint + slot bound`) was replaced by a pair without the time floor / without any bound (h9599…, h4173…), each reading 17-19 M rows and ~225 parts per call (Part 4.1); SELECT bytes rose from ~3 to ~5 TB/h and p95 from ~60-140 ms to 540-790 ms. At 09-29 18:00 the bounded pair came back and p95 returned to 40-130 ms within the hour (the 18:00-23:00 hours are 86-221 ms because re-seed #2 ran then). The killed-per-hour count barely moved (60-124/h in every regime) because the deadline ladder caps each family's kills; what moved was the *finished* calls' cost. Part 8 (e) has the per-day view of the same swap (h4173… and h9599… exist only on 09-28/29; h1980… had 8,637 calls on 09-27, 1,194 on 09-28, 11,913 on 09-30).

---

## PART 8 — Verify / refute: MEASURED vs CLAIMED

Windows as in Parts 1-7 (24 h = 09-29 14:00 → 09-30 14:00; 7 d = `event_date >= '2026-09-24'`, 6.6 days). "Claimed" = the 09-30 audit's figure.

| # | claim | measured | verdict |
|---|---|---|---|
| (a) | 1,457,337 SELECT/day; 49.12 TiB; 704.7 G rows; 147 M result rows; 4,794x | 24 h (user trenchers): **1,473,616 finished + 2,915 killed**; finished 51.07 TB = **46.4 TiB** (finished + killed 66.99 TB = 60.9 TiB); 665.3 G rows finished (790 G incl. killed); **147.09 M** result rows; **4,523x** rows/result-row (finished). 7 d: 10.37 M finished SELECTs = 1.57 M/day, 483.6 TB = 66.6 TiB/day average, day range 56-98 TiB (Part 1.2) | **Verified** within 5 % on calls, rows, results and amplification; bytes are day-dependent (46-98 TiB) and 49 TiB sits inside the range |
| (b) | 2,915 killed/day reading 14.24 TiB | ExceptionWhileProcessing, user trenchers, 24 h: **2,915 calls, 15.59 TB = 14.18 TiB** (Part 1.3) | **Verified** exactly |
| (c) | Code 164 family | 8,506 rows in 7 d, **100 % user trenchers, http_method 2 (POST), ExceptionBeforeStart**, message `Cannot modify 'max_threads' setting in readonly mode. (READONLY)`; `Settings['readonly']='1'` on every one; every statement carries an inline `SETTINGS max_threads = …` clause. Three shapes: h10634008637419313476 `SELECT asset, pool, anchor, last_fill_slot FROM (SELECT mint AS asset, pool, argMax(quote_mint, ver) … )` 246 / 544 / 505 on 09-25/26/27 then gone; **h754838915031798598 `SELECT mint FROM pulse.mint_daily WHERE mint IN ['…', …]` 2,156 on 09-29 and 5,080 on 09-30 (14 h)**; h3021752495012904019 (`argMax(pool, …) FROM pulse.trades WHERE mint IN`) 4 on 09-29. The h754838… counts per day are identical to the creates-FINAL page family h1791188618526584210 (2,156 / 5,080), i.e. every page of the creates walker issues one POSTed mint_daily probe that fails 100 % of the time | **Verified + new**: the POST path runs with `readonly=1`, so any statement with inline SETTINGS is rejected before start; a walker step has been silently failing on every call since 09-29 ~18:00 |
| (d) | 286,894 INSERT/day, 1.26 G written rows | 24 h: 284,644 inserts, 1,263.3 M written rows — but 1,146 M of those are the 324 candles_1m re-seed INSERT SELECTs; steady-state days write 106-186 M/day (Part 1.2). Trades proper: **38,412 inserts/day, 19.57 M trade rows, 55.6 M written rows incl. MV fan-out (2.84x, not 6x)** | Count verified; **written-rows figure is a re-seed-day artefact**, steady state is ~8x lower |
| (e) | §D.3 families 1-20 | per-day calls / read_bytes for the 21 hashes, 7 d (`GROUP BY normalized_query_hash, event_date`): see table 8.1 below | see 8.1: 4 of the 21 hashes exist only on 2 of the 7 days (text swaps), 3 more only from 09-27 on |
| (f) | 95 % of trades bytes filtered by mint | 24 h: **98.8 % of trades read_bytes and 94.8 % of trades SELECT calls carry `mint =`/`mint IN`**; of the mint-filtered bytes, 70.1 % already have a slot/time bound and 21.8 % have none (Part 3.2) | **Verified** (higher than claimed); the actionable part is that adding bounds can only address the 22 % |
| (g) | background = 86 % of bytes; interactive never touches Blob | background 84.7 % of finished bytes (24 h), 89.9 % of all SELECT bytes incl. killed (7 d); interactive Azure bytes = 41.7 MB finished + 0.33 GB killed in 24 h, 5.0 GB in 7 d = 0.05 % of Azure traffic (Part 1.5) | **Verified** (86 % is between the two measures; "never" = 0.05 %) |
| (h) | 73 k Code 159 in 7 d; 75 % of Azure bytes belong to killed queries | Code 159 rows in the 6.6 d log: **14,174** (1,578-2,445/day). `system.events.FailedSelectQuery` = 110,144 since the server started 35.3 d ago (3,120/day, all codes), so 73 k is not a 7 d figure from this log (a 35 d since-boot counter would give ~74 k at the 159 share). Azure: 7,383 GB pulled by killed SELECTs of 9,772 GB total in 7 d = **75.6 %** (77.1 % within the background lane) | **Refuted on the 159 count** (5x lower in 7 d; matches only as a since-boot counter); **verified on the 75 %** |
| (i) | 5,990 ALTER UPDATE/day on txs_undecodable; 164 DELETE/day; 308 DROP PARTITION/day | ALTER UPDATE: **5,416 / 5,641 / 5,736** on 09-27/28/29, 6,058/day pace on 09-30, txs_undecodable only (Part 6.1). Lightweight DELETE: **0 on 4 of 7 days, 530 / 748 / 508 on 09-27/28/29**, 1,786 in 7 d = 271/day average. DROP PARTITION: **668 in 7 d = 101/day average**, 0-244 on any day, candles_1m only | UPDATE **verified**; DELETE **refuted** as a daily rate (it is 0 or 500-750); DROP PARTITION **refuted** (3x lower) |
| (j) | p50/p95/p99 = 7 / 132 / 879 ms | 24 h exact quantiles (user trenchers, finished): **7 / 129 / 948**; reservoir: 7 / 136 / 987 (Part 1.5). Day-level p95 varies 56-619 ms (Part 1.2) | **Verified** for the 24 h window; not a stable weekly number |
| (k) | coverage 219 k calls @ 54.5 k rows; creates 124 k @ 67.7 k; holder_book_meta 127 k @ 42.5 k; mint_daily 122 k @ 158 k | 24 h: coverage h9357… **225,699 @ 54.5 k**; creates h4606… **126,880 @ 68.4 k**; holder_book_meta h13144… **127,976 @ 42.5 k**; mint_daily h16343… + h13466… **123,281 @ 157 k** (Part 2.2) | **Verified** (all within 3 %) |
| (l) | chart reads candles_1m ~20 k rows/call | 24 h chart families (Part 8.2 below): candles_1s chart h15225… 37,612 calls @ **20.3 k rows/call**, 48.7 result rows, p95 27 ms; candles_1m chart h7168… 4,555 calls @ **664 k rows/call**, 31 result rows, p95 97 ms, 100 parts/call; h9548… 3,246 @ 134 k, 89 rows, p95 124 ms; h16745… 2,363 @ 70 k, 16 rows, p95 130 ms; h7659… 576 @ 662 k, 5.9 rows, p95 842 ms | **Partly refuted**: 20 k rows/call is the candles_1s figure; candles_1m chart reads are 70 k-664 k rows/call (21,000x amplification on the 1m table) |
| (m) | tape 431 calls @ 36 M rows/call | h9667… **441 calls @ 35.3 M rows/call**, 151 result rows/call, p95 3.8 s; variant h2513… 2,205 calls @ 1.0 M | **Verified** |
| (n) | wallet PnL 4.5 M rows/call | h12387… = **4.59 M rows/call** (1,278 calls) but it is `WHERE mint = ? … GROUP BY trader` (per-mint top traders, Part 3.1); the true wallet lookup `WHERE trader = ?` is h2664… at **9.0 M rows/call**, 148 calls, unlaned | Number **verified**, label **wrong**: the wallet-keyed family is 2x heavier and 9x rarer |

### 8.1 §D.3 hashes per day (7 d): calls / read_bytes (TB) / errors

```sql
SELECT normalized_query_hash AS h, event_date, count() AS calls, sum(read_bytes) AS rb, countIf(type != 'QueryFinish') AS errs
FROM system.query_log WHERE event_date >= '2026-09-24' AND type IN ('QueryFinish','ExceptionWhileProcessing') AND query_kind='Select'
  AND normalized_query_hash IN (1980060604353290175, 9599371870107165099, 4173943633693313223, 6915726780342715240, 11405674566686903450, 6421796252461947740, 9667143818541094294, 2047730818414740887, 1791188618526584210, 11105056517820972097, 15715532394523269787, 12387632361329935540, 16343612425245415784, 13466350975193384584, 9357563112033748167, 5121043846851595349, 16256084089101632651, 4606877484984550836, 13144923561936856657, 4017208419281903905, 5490166259359471156)
GROUP BY h, event_date ORDER BY h, event_date
```

| hash (shape) | 09-24 | 09-25 | 09-26 | 09-27 | 09-28 | 09-29 | 09-30 (14 h) |
|---|---|---|---|---|---|---|---|
| 1980… counter rebuild (bounded) | - | - | - | 8,637 / 6.88 / 749 | 1,194 / 1.00 / 83 | 6,265 / 6.80 / 709 | **11,913 / 13.17 / 1,535** |
| 9599… counters v2 (no time floor) | - | - | - | - | **27,036 / 35.63 / 1,901** | 20,548 / 28.83 / 1,574 | - |
| 4173… exec-fee unbounded | - | - | - | - | **34,618 / 32.23 / 51** | 27,119 / 25.62 / 35 | - |
| 6915… classifier GROUP BY mint | - | - | - | 1,875 / 20.41 / 1 | 2,764 / 29.91 / 0 | 1,904 / 22.30 / 1 | - |
| 11405… exec-fee bounded | 25,430 / 2.98 / 28 | 24,839 / 3.10 / 12 | 23,626 / 3.50 / 14 | 27,732 / 2.64 / 29 | 1,421 / 0.29 / 4 | 7,651 / 1.97 / 44 | 13,969 / 2.18 / 49 |
| 6421… min/max slot count | **39,829 / 32.75 / 14** | 31,022 / 25.75 / 13 | 34,980 / 29.42 / 61 | 26,226 / 22.21 / 8 | 996 / 0.87 / 0 | 4,128 / 3.60 / 7 | 1,502 / 1.31 / 2 |
| 9667… trade tape | - | - | 1,505 / 2.63 / 31 | 546 / 0.07 / 4 | 171 / 0.04 / 1 | 131 / 0.45 / 8 | 325 / 2.03 / 8 |
| 2047… min(slot) | 2,166 / 1.78 | 2,264 / 1.88 | 2,337 / 1.96 / 1 | 1,815 / 1.54 | 2,441 / 2.09 | 2,506 / 2.17 | 1,285 / 1.12 |
| 1791… creates FINAL window page | - | - | - | - | - | 2,156 / 0.62 | 5,080 / 1.47 |
| 11105… buyers union | - | 11,690 / 0.89 | 20,109 / 1.68 / 7 | 20,065 / 1.65 | 16,917 / 1.38 | 19,473 / 1.77 | 9,426 / 0.83 |
| 15715… ATH raw (current text) | - | - | - | 754 / 0.44 / 25 | 1,528 / 0.86 / 24 | 1,778 / 1.00 / 41 | 1,187 / 0.66 / 18 |
| 12387… per-mint trader PnL | 481 / 0.19 / 16 | 817 / 0.59 / 30 | 720 / 0.53 / 37 | 1,193 / 0.49 / 25 | 1,645 / 0.70 / 23 | 1,197 / 0.97 / 37 | 526 / 0.37 / 11 |
| 16343… mint_daily min/max | 82,736 / 0.66 / 5 | 79,918 / 0.62 / 12 | 80,417 / 0.65 / 4 | 79,025 / 0.68 / 6 | 64,761 / 0.52 | 68,268 / 0.58 | 50,250 / 0.43 / 4 |
| 13466… mint_daily counters | 34,770 / 0.30 | 40,213 / 0.33 | 42,362 / 0.37 | 43,002 / 0.39 | 57,793 / 0.48 | 54,765 / 0.49 / 1 | 24,618 / 0.22 |
| 9357… coverage point | 184,569 / 0.42 | 191,488 / 0.49 | 230,404 / 0.52 | 178,926 / 0.44 | 109,368 / 0.30 | 125,189 / 0.37 | 150,001 / 0.45 |
| 5121… count() mint IN + day | - | - | - | 1,876 / 2.00 | 2,763 / 2.99 | 1,903 / 2.16 | - |
| 16256… token_card DISTINCT page | - | 2,433 / 0.12 | 6,132 / 0.30 | 2,142 / 0.11 | - | 9,364 / 0.52 | 1,060 / 0.07 |
| 4606… creates LIMIT 1 | **381,045 / 1.30** | 390,504 / 1.55 | 288,314 / 0.89 | 315,124 / 0.94 | 131,148 / 0.43 | 112,552 / 0.37 | 87,869 / 0.33 |
| 13144… holder_book_meta | 101,451 / 0.22 / 5 | 101,950 / 0.23 / 2 | 110,969 / 0.29 | 99,284 / 0.19 / 4 | 113,616 / 0.26 / 7 | 117,252 / 0.29 / 9 | 66,593 / 0.17 / 1 |
| 4017… classifier per day | - | - | - | - | - | 89 / 0.28 | 254 / 0.04 |
| 5490… holder_state owners | 2,877 / 0.19 | 2,816 / 0.22 / 4 | 2,838 / 0.25 | 2,874 / 0.29 | 2,858 / 0.29 / 1 | 2,859 / 0.27 / 8 | 1,714 / 0.17 |

Three facts the per-day view adds: (1) the min/max-slot family h6421… (116 TB in 7 d, the week's #1) ran 26-40 k calls/day on 09-24..27 and dropped to 1-4 k/day from 09-28 — it was replaced, not fixed, by the counters-v2/exec-fee-unbounded pair on 09-28 01:00 and then by the bounded pair on 09-29 18:00 (Part 7); (2) the classifier (h6915…, 20-30 TB/day) and the mint-IN count (h5121…) exist only 09-27..29 and are absent on 09-30, so 09-30's 3x lower read volume is the removal of those two plus the v2 pair; (3) the point-lookup families (creates LIMIT 1, coverage, holder_book_meta, mint_daily) are stable at 100-390 k calls/day all week — that layer did not change.

### 8.2 Candle chart families (24 h, user trenchers, `arrayElement(tables,1) IN ('pulse.candles_1m','pulse.candles_1s')`)

```sql
SELECT arrayElement(tables,1) AS t1, normalized_query_hash AS h, substring(any(query),1,160), groupUniqArray(Settings['priority']), count() AS calls, round(sum(read_rows)/count()) AS rows_per_call, round(sum(result_rows)/count(),1) AS res_per_call, sum(read_bytes), quantile(0.5)(query_duration_ms), quantile(0.95)(query_duration_ms), max(query_duration_ms), round(avg(ProfileEvents['SelectedParts']),1), countIf(type != 'QueryFinish')
FROM system.query_log WHERE event_time >= '2026-09-29 14:00:00' AND event_time < '2026-09-30 14:00:00' AND type IN ('QueryFinish','ExceptionWhileProcessing') AND query_kind='Select' AND user='trenchers' AND arrayElement(tables,1) IN ('pulse.candles_1m','pulse.candles_1s') GROUP BY t1, h ORDER BY calls DESC
```

| table | hash | shape | lane | calls | rows/call | result rows/call | read_bytes | p50 / p95 / max ms | parts/call |
|---|---|---|---|---|---|---|---|---|---|
| candles_1s | 15225728350556007402 | `ts, argMinMerge(open), max(high), min(low), argMaxMerge(close), sum(vol_sol)… GROUP BY bucket` | int | 37,612 | **20,267** | 48.7 | 88 GB | 8 / 27 / 356 | 4.5 |
| candles_1m | 7168775833690818087 | same shape on candles_1m | int | 4,555 | **664,250** | 31.2 | 210 GB | 33 / 97 / 1,195 | **99.7** |
| candles_1m | 9548390536826921640 | same, 2nd text | int | 3,246 | 133,544 | 88.8 | 46 GB | 19 / 124 / 403 | 21.2 |
| candles_1m | 16745203135735940840 | same, bg | bg | 2,363 | 70,214 | 16.3 | 15 GB | 40 / 130 / 794 | 8.9 |
| candles_1s | 12646629466134077980 | same, bg | bg | 2,363 | 22,219 | 70.2 | 8 GB | 25 / 83 / 516 | 2.8 |
| candles_1s | 9882478586833010901 | same, 3rd text | int | 849 | 145,874 | 72.9 | 9 GB | 15 / 52 / 174 | 17.9 |
| candles_1m | 7659685684398315443 | same, 4th text | int | 576 | 662,103 | **5.9** | 39 GB | 103 / **842** / 1,212 | 99.1 |
| candles_1m | 2900323469238221676 | `mint, sum(trades) FROM candles_1m WHERE ts window GROUP BY mint` | bg | 337 | 183,574 | 14,927 | 4 GB | 3 / 129 / 966 | 1.8 |
| candles_1s / candles_1m | 6144467632307505305 / 13252277886704199028 | `mint, sum(trades), sum(buys)… WHERE mint IN (…) GROUP BY mint` | bg | 198 / 198 | 548,412 / 105,476 | 32 / 32 | 4.4 / 1.0 GB | 25 / 44, 11 / 19 | 6 |
| candles_1s | 17074473421313147822 | `sum(trades), sum(buys), … max(high) WHERE mint=? AND ts window` | bg | 200 | 12,739 | 1 | 0.2 GB | 8 / 19 / 128 | 1.5 |
| candles_1s | 5415429392694475383 | carry-close lookup `argMaxMerge(close) … WHERE mint=? AND high > 0 AND ts IN (…)` | int | 9 | 1,066,627 | 0.9 | 0.5 GB | 63 / 83 | **129** |

The 1-minute chart reads the whole 1m history of the mint (100 parts per call, 664 k rows) to return ~30 buckets: the 1m table is sorted so that a mint's rows are spread over every part, while the 1s table (4.5 parts/call, 20 k rows) is not. The candles_1m family h7659… returns 5.9 rows per 662 k read (p95 0.84 s) and is the worst chart shape by amplification (112,000x).

---

## PART 9 — Non-app users and the ad-hoc long tail

### 9.1 By user, 7 d (`event_date >= '2026-09-24'`, all types)

```sql
SELECT user, query_kind, type, count() AS n, sum(read_rows), sum(read_bytes), sum(result_rows), quantile(0.5)(query_duration_ms), quantile(0.95)(query_duration_ms), max(query_duration_ms), sum(ProfileEvents['OSCPUVirtualTimeMicroseconds'])/1e6, max(memory_usage), sum(ProfileEvents['ReadBufferFromAzureBytes']), uniq(normalized_query_hash)
FROM system.query_log WHERE event_date >= '2026-09-24' AND type IN ('QueryFinish','ExceptionWhileProcessing','ExceptionBeforeStart') GROUP BY user, query_kind, type
```

| user | kind / outcome | calls (7 d) | read_bytes | read_rows | result_rows | p50 / p95 / max ms | CPU core-s | max mem | Azure bytes | families |
|---|---|---|---|---|---|---|---|---|---|---|
| trenchers | Select finished | 10,374,961 | 483.61 TB | 7,058 G | 505.6 M | 6 / 163 / 323,771 | 551,809 | 3.44 GB | 2,197 GB | 492 |
| trenchers | Select killed | 15,153 | 68.25 TB | 645.6 G | 0 | 15,000 / 60,014 / 65,248 | 98,297 | 4.00 GB | 7,383 GB | 60 |
| trenchers | Select rejected before start | 9,303 | 0 | | | | | | | 21 |
| trenchers | Insert | 1,790,997 | 11.46 TB | 52.1 G | | 2 / 64 / 139,508 | 42,053 | 0.98 GB | 190 GB | 68 |
| trenchers | Alter / Delete / Create / Drop | 24,631 / 1,786 / 3,052 / 35 | | | | 18 / 874; 4,482 / 8,158; 0 / 11; 0 / 3 | 38 / 48 / 3 / 0 | | | 85 / 4 / 103 / 3 |
| **ops_mcp_ro** | Select finished | **2,303** | **2.04 TB** | 38.5 G | 30,413 | 50 / 4,525 / 44,970 | 2,920 | 2.96 GB | 3.37 GB | **1,956** |
| ops_mcp_ro | Select killed | 23 | 0.41 TB | 5.7 G | 0 | 30,020 / 45,693 / 60,255 | 764 | **4.00 GB** | 2.35 GB | 21 |
| ops_mcp_ro | Select rejected / parse errors | 206 / 17 | 0 | | | | | | | 171 / 17 |
| ops_mcp_ro | Explain / Describe / Show | 8 / 2 / 1 | 91 MB | | | | | | | |

ops_mcp_ro share of SELECT work, 7 d: calls 2,326 of 10.39 M = **0.022 %**; read_bytes 2.45 TB of 554.3 TB = **0.44 %**; CPU 3,684 of 653,790 core-s = 0.56 %; Azure 5.7 GB of 9,782 GB = 0.06 %. 24 h (Part 1.3): 249 calls, 0.324 TB = 0.48 % of bytes. Its 23 timeouts (30-60 s each) and one query that hit the 4 GB memory cap are this audit's own unbounded probes. There is no third user in the log.

### 9.2 Long tail by family size (`GROUP BY user, normalized_query_hash`, then bucket by calls)

```sql
SELECT user, bucket, count() AS families, sum(calls), sum(rb), sum(rr), sum(res_r), round(sum(cpu_s)), max(mx), sum(errs)
FROM (SELECT user, normalized_query_hash AS h, count() AS calls, sum(read_bytes) AS rb, sum(read_rows) AS rr, sum(result_rows) AS res_r, sum(ProfileEvents['OSCPUVirtualTimeMicroseconds'])/1e6 AS cpu_s, max(query_duration_ms) AS mx, countIf(type != 'QueryFinish') AS errs,
        multiIf(count() < 5, 'a <5 calls', count() < 100, 'b 5-99', count() < 10000, 'c 100-9999', 'd >=10000') AS bucket
      FROM system.query_log WHERE <window> AND type IN ('QueryFinish','ExceptionWhileProcessing') AND query_kind='Select' GROUP BY user, h)
GROUP BY user, bucket ORDER BY user, bucket
```

24 h:

| user | families by calls | families | calls | read_bytes | % of SELECT bytes | read_rows | result_rows | CPU core-s | max ms | errs |
|---|---|---|---|---|---|---|---|---|---|---|
| trenchers | **< 5 calls** | 72 | 205 | 86 GB | 0.13 | 0.87 G | 32.9 M | 145 | 20,936 | 0 |
| trenchers | 5-99 | 82 | 2,263 | 503 GB | 0.75 | 8.67 G | 61.8 M | 1,113 | 133,097 | 0 |
| trenchers | 100-9,999 | 147 | 216,469 | **37.23 TB** | **55.6** | 502.4 G | 49.2 M | 44,009 | 60,331 | 598 |
| trenchers | >= 10,000 | 24 | 1,257,594 | 28.84 TB | 43.1 | 278.4 G | 3.2 M | 41,299 | 60,408 | 2,317 |
| ops_mcp_ro | < 5 calls | 208 | 213 | 324 GB | 0.48 | 5.2 G | 4.6 k | 373 | 30,133 | 2 |
| ops_mcp_ro | 5-99 | 4 | 36 | 34 MB | 0.00 | | 318 | 0 | 18 | 0 |

7 d:

| user | families by calls | families | calls | read_bytes | % of SELECT bytes | read_rows | result_rows | CPU core-s | max ms | errs |
|---|---|---|---|---|---|---|---|---|---|---|
| trenchers | < 5 calls | 122 | 186 | 80 GB | 0.01 | 0.85 G | 355 k | 101 | 17,165 | 0 |
| trenchers | 5-99 | 131 | 3,077 | 2.98 TB | 0.54 | 54.4 G | 62.2 M | 5,305 | **323,771** | 26 |
| trenchers | 100-9,999 | 178 | 398,000 | **126.27 TB** | 22.8 | 977.6 G | 297.7 M | 201,345 | 95,625 | 827 |
| trenchers | >= 10,000 | 61 | 9,989,349 | **422.54 TB** | 76.2 | 6,671 G | 145.5 M | 443,374 | 65,248 | 14,300 |
| ops_mcp_ro | < 5 calls | 1,972 | 2,042 | 2.45 TB | 0.44 | 44.1 G | 27.3 k | 3,657 | 60,255 | 23 |
| ops_mcp_ro | 5-99 / 100-9,999 | 8 / 2 | 77 / 214 | 14.8 GB / 0.3 MB | 0.00 | | | 49 / 0 | 10,328 / 20 | 0 |

The app's ad-hoc long tail (families with < 5 calls) is 72 families and **0.13 % of bytes** in 24 h (0.01 % over 7 d): there is no meaningful ad-hoc SELECT load from the app. The 5-99 bucket holds the exports and dashboards (62 M result rows from 3 k calls; the 324 s max is the trader_pnl_daily leaderboard, Part 2.3). Everything that costs money is in the 100-9,999 bucket (147 families, 55.6 % of bytes in 24 h: the per-mint counter/fee/ATH/classifier shapes) and the >= 10 k bucket (24 families, 43 %: the point lookups plus the counter rebuild). ops_mcp_ro's 1,972 one-off families over 7 d (2.45 TB, 0.44 %) are this audit and the previous one.

---

## Summary of verified / refuted / new findings (Parts 3-9)

Filters and parts (Parts 3-4)
1. 94.8 % of pulse.trades SELECT calls and 98.8 % of trades read_bytes (57.31 TB/24 h) carry a mint filter; only 27 calls/day have no predicate at all. Trades = 85.5 % of all SELECT bytes.
2. Of the mint-filtered trades bytes, 70.1 % are ALREADY bounded by slot and/or block_time and 21.8 % are unbounded (5 families: min/max slot, min(slot), exec-fee unbounded, trader-PnL v2). Adding bounds can address at most 22 % of trades bytes.
3. The counter rebuild (h1980…) is fully bounded (`mint = ? AND slot >= ? AND block_time >= ? AND slot <= ?`) and still reads 8.7 M rows/call, kills 12.5 % of its calls at 15 s: finished calls touch 11.6 parts, killed calls touch 269 parts (p95 609) and 46 k marks, 687 MB of Azure each.
4. Mint-only families touch 224-227 parts per call (p95 241-247) = every part of the table; the sparse index cannot prune a `mint =` predicate on a slot-ordered table.
5. Slot-window families h7148… and h15163… touch 1.2 and 0 parts per call (221 rows, 4 ms). Same table, same mint; the bound is narrow enough to land in one part.
6. Predicate class "mint + slot bound" holds the killed bytes: 2,747 killed calls read 15.10 TB at 280 parts each vs 35 parts for its 103,785 finished calls.
7. 89.7 % of trades partition touches (7 d) are on partitions older than 7 days, 66.8 % older than 30 days; transfers: 69.8 % on > 180 d partitions from ~3.9 k queries/week (h2274…, p95 15.5 s).
8. Correction to Part 2: h12387… ("wallet PnL", 4.59 M rows/call) is a per-mint top-traders query; the only true `WHERE trader = ?` family is h2664…, 148 calls/day, 9.0 M rows/call, unlaned.
9. mint_daily is read by mint with no day bound in 132 k calls/day (157 k rows/call for 1 result row); creates has one no-mint family (h1791…, FINAL window page) = 2.08 TB/day = 60 % of creates bytes; holder_state has 30 text variants of one owners-per-mint query.
10. wt.*: 3 tables, all user trenchers; wt.token_identity point reads 58 k + 11 k calls/7 d at 9-12 ms returning 0.57 rows/call; one unlaned 12-column variant reads 374 k rows/call (2.45 G rows/7 d, 265 GB) and carries all 65 wt errors; wt.fills 247 calls/7 d at p95 2.5 s.

Inserts (Part 5)
11. Trades: 38,412 inserts/day, 19.57 M trade rows/day (log_comment `rows=`), 98.7 % lane=live; insert p50/p95 64/106 ms vs 1-3 ms on every other table (MV chain).
12. MV fan-out is 2.84x (55.6 M written for 19.57 M trade rows), not 6x; candles_1m_mv and mint_price_summary_mv are chained off candles_1s (fire 38,464 = trades inserts + 52 candles_1s repairs); candles_1s_mv is the slowest link (p50 18 ms); trader_pnl_daily_mv writes 0.86 rows per trade. Zero MV exceptions in 7 d.
13. Insert cadence measured: 4.9 s (09-24 → 09-25 12:59), 4.27 s (→ 09-26 12:59), ramp 09-26 13:00-16:00 to 1.0-1.35 s, held until 09-29 20:59, ramp back 21:00-23:00 to 4.0-4.5 s; last-2 h gap p50 4.99 s (p10 1.34 s, p99 5.14 s).
14. candles_1m re-seed: 208 INSERT SELECTs on 09-26 (1,100 M written rows, 488 GB read, 69 GB Azure, p95 29 s, max 140 s) and 87 on 09-29 (1,146 M, 810 GB, 121 GB Azure, p50 39 s, p95 57 s, 46 min wall). These are the 1.2-1.3 G written-row days. `INSERT INTO pulse.mint_daily_backfill_null SELECT`: 0 in 7 d (its MV is created/dropped but never fed).
15. Failed INSERTs: 0 rows of any kind in query_log (7 d), 0 Code 27 anywhere in query_log or text_log; `system.events.FailedInsertQuery` = 6,362 over 35.3 d uptime (~180/day) and RejectedInserts = 3. The failures happen before query registration; their table/statement is UNKNOWN from ClickHouse.

Mutations and DDL (Part 6)
16. ALTER UPDATE: txs_undecodable only, 5,416 / 5,641 / 5,736 per day (6,058/day pace on 09-30), claim-by-mutation (`UPDATE redriven_at, redrive_outcome = 'claimed:<uuid>' WHERE …`), p95 grew 48 → 997 ms in 4 days; 98.0 % of mutation-touched parts are skipped by predicate (MutationUntouchedParts 1,123,409 / 1,146,868).
17. Lightweight DELETE: 0 on 09-24/25/26/30; 530 / 748 / 508 on 09-27/28/29 (candles_1m + candles_1s pairs, `WHERE mint IN (list)`, 3.5-6 s each, 56 min wall on 09-28). The "164/day" figure does not reproduce (7 d average 271, actual days 508-748).
18. DROP PARTITION: 668 in 7 d, candles_1m only (0 / 0 / 207 / 130 / 0 / 87 / 244) = 101/day average; "308/day" refuted. DETACH/ATTACH/REPLACE/MOVE: 0. OPTIMIZE: 0. SYSTEM: 0.
19. Schema churn: ~10 service boots in 7 d each re-applying the full schema (CREATE TABLE IF NOT EXISTS 236 / 277 / 74 / 93 on 09-25/26/27/29; candles_1s_mv MODIFY QUERY 53 times with 8 distinct texts); plus the hourly ops collector itself issues ~14 DDL statements/hour (CREATE DATABASE + 12 CREATE OR REPLACE VIEW ops.v_* + CREATE TABLE) = 336/day = 75 % of the 451 Create statements/day.

Latency windows (Part 7)
20. SELECT p95 plateau 432-791 ms from 09-28 01:00 to 09-29 17:59 UTC (baseline 37-140 ms before and after). Six worst hours: 09-29 07:00 (791 ms), 09-29 16:00 (788), 09-28 11:00 (766), 09-29 00:00 (765), 09-29 17:00 (752), 09-29 14:00 / 09-28 07:00 (750).
21. The plateau is NOT the lightweight DELETEs (started 09-27 07:00 with no p95 change; still running at the same 24-38/h rate after), NOT the mutations (200-290/h in every regime), NOT the re-seed (none ran in the plateau). It coincides exactly with a query-text swap: at 09-28 01:00 h1980…/h11405… (bounded) were replaced by h9599… (mint + slot, no time floor) and h4173… (mint only); at 09-29 18:00 the bounded pair returned and p95 fell back within the hour. SELECT bytes were 4.1-5.5 TB/h during the swap vs 1.6-3.5 TB/h outside it.
22. The two re-seeds cost about +100-150 ms of p95 while running (09-26 10:00-13:00: 137-241 ms; 09-29 18:00-23:00: 86-221 ms).

Verify / refute (Part 8)
23. (a) Verified: 1,473,616 finished SELECT/24 h, 46.4 TiB finished (60.9 TiB incl. killed), 665 G rows, 147.09 M result rows, 4,523x; day range 56-98 TiB.
24. (b) Verified exactly: 2,915 killed/24 h reading 14.18 TiB.
25. (c) Code 164 = POSTed statements running with `readonly=1` that carry inline `SETTINGS max_threads`; 8,506 in 7 d, all trenchers/POST/ExceptionBeforeStart. Since 09-29 ~18:00 the shape `SELECT mint FROM pulse.mint_daily WHERE mint IN [...]` fails on 100 % of its 2,156 + 5,080 calls, one per creates-FINAL page (h1791…): a walker step is silently broken.
26. (d) 284,644 inserts/day verified; 1.26 G written rows is a re-seed-day number (steady state 106-186 M/day; trades proper 55.6 M written for 19.57 M trade rows).
27. (e) Per-day table for the 21 §D.3 hashes: h6421… (116 TB/7 d) ran 26-40 k calls/day only until 09-27; h9599…/h4173… exist only 09-28/29; h6915…/h5121… only 09-27..29; the point-lookup families are flat all week.
28. (f) Verified and sharpened: 98.8 % of trades bytes are mint-filtered, but 70 % of them are already bounded.
29. (g) Verified: background 84.7 % (24 h finished) / 89.9 % (7 d incl. killed); interactive Azure = 0.05 % of Azure bytes.
30. (h) Refuted on the count: 14,174 Code 159 in the 6.6 d log (73 k only matches a 35 d since-boot counter: FailedSelectQuery 110,144); verified on the share: 75.6 % of Azure bytes belong to killed SELECTs.
31. (i) ALTER UPDATE 5,416-5,736/day verified; DELETE 164/day refuted (0 or 508-748); DROP PARTITION 308/day refuted (101/day avg, max 244).
32. (j) p50/p95/p99 7 / 129 / 948 ms exact for the 24 h window, verified; not stable week over week (day p95 56-619 ms).
33. (k) coverage 225,699 @ 54.5 k, creates 126,880 @ 68.4 k, holder_book_meta 127,976 @ 42.5 k, mint_daily 123,281 @ 157 k rows/call: all verified within 3 %.
34. (l) Partly refuted: "20 k rows/call" is the candles_1s chart (37,612 calls, 48.7 result rows, p95 27 ms); candles_1m chart reads are 70 k-664 k rows/call, 100 parts/call, 5.9-89 result rows, p95 97-842 ms.
35. (m) Tape verified: 441 calls @ 35.3 M rows/call (151 result rows), p95 3.8 s.
36. (n) 4.59 M rows/call verified, but that family is per-mint trader PnL; the wallet-keyed family is 9.0 M rows/call at 148 calls/day.

Users and long tail (Part 9)
37. Only two users exist. ops_mcp_ro = 0.022 % of SELECT calls, 0.44 % of bytes (2.45 TB), 0.56 % of CPU over 7 d; 1,972 one-off families; 23 timeouts and one 4 GB-cap hit are the audits' own probes.
38. The app's ad-hoc tail (< 5 calls per family) is 72 families and 0.13 % of bytes in 24 h; the 5-99 bucket is 0.75 % (exports/dashboards, max 324 s). 147 families in the 100-9,999 bucket carry 55.6 % of bytes and 24 families >= 10 k calls carry 43 %.
39. The 24 h bytes reconcile: 86 GB + 503 GB + 37.23 TB + 28.84 TB (trenchers) + 0.324 TB (ops) = 66.99 TB = Part 1.1's finished + killed total.
