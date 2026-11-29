#!/usr/bin/env python3
"""Builds ../../../04g-query-design-and-mapping.md from queries.py."""
import os
from queries import Q, SERVED
HERE = os.path.dirname(os.path.abspath(__file__))

HEAD = """# Phase 4g: query design and mapping

The exact statement for every feature, what it replaces, and how much it is expected to read.

This file is generated from `evidence/phase4/queries/queries.py`. The same file feeds the checker, so the SQL printed here is the SQL that was checked.

**Checked.** __CHECKED__

**Run on real data (2026-11-25, task Q01).** Every statement the code runs, and the design statements of this file, were run on the test ClickHouse (25.3.8, database `robinhood`, 403.9 million trades): 300 statement and token combinations, 900 runs, 0 failed; 13 were over 100 ms warm or read a whole large table. The measured times and rows are in `review/Q01-statements-on-real-clickhouse.md` of the design folder, and the fixes of the slow ones in `review/FIX9-slow-queries.md`. Every "expected read" printed below is still the ESTIMATE made before any data was loaded; it was not replaced by the measured figure. The formula is the one measured on Solana (wallet tracker audit 06):

> rows read = (parts that hold the key) x (rows per granule) + (the key's own rows)

**Design form and served form.** The SQL printed for a statement is the design form: plain columns and a `robinhood.` prefix. The code sends the same statement without a database prefix (the client names the database: `ST_EVM_API_DB_V3` for the API, `ST_EVM_FOLD_DB` for the fold), with fixed bytes as `hex()`, 64-bit and 256-bit integers as `toString()` and times as `toUnixTimestamp()`. The row "Served by the code" of each statement names the function that holds the text and lists every other difference (columns, order, limits). It was written from the code at commit `2da6d7be2b` of `feat/hood-v3` (2026-11-28). The code is the truth; where this file and the code differ, the code wins.

**Placeholders.** `{token}`, `{quote}`, `{creator}`, `{wallet}` are 20-byte values. `{pool}` is 32 bytes. `{tokens}`, `{wallets}` and `{excluded}` are lists of 20-byte values. `{from}`, `{to}` are times. `{b}`, `{l}` are a block number and a log index. `{prefix}` is a lower-case string. `{bucket_secs}` is a whole number of seconds. `{epoch}` is a fork epoch (a small whole number). The API holds addresses as bytes and converts to hex only in its responses.

**Scaling to display units.** Prices and amounts come back raw. The API multiplies a price by `10^(token decimals - quote decimals)` and divides an amount by `10^decimals`. Decimals come from `token_meta` (query B2) and `quote_assets`, both cached. This is one multiplication per value in the API, not a join in the database.

---

## 1. Feature to statement map

| Feature | Statements | Today (CODE) | Proposed |
|---|---|---|---|
"""

MAP = [
    ("Board", "B1 (+B2 on cache miss)", "1 statement, 6 table scans, 7 days of all trades", "1 statement on the active set"),
    ("Token page: first paint", "T1, T2, H2, TP1, HO1, HO2, TT1, CM1", "17 to 19 statements", "8 statements"),
    ("Token page header: fee percent", "F1 (cached with the header)", "Two aggregates inside the header statement, over the token's whole history", "1 statement, two bounded reads from the end of the token's trades"),
    ("Token page: 4-second poll", "T2, H2, TP1", "5 statements, each over the token's history or 8 days", "3 statements, each bounded"),
    ("Token page: 15-second poll", "HO1, HO2, TT1", "10 to 12 statements", "3 statements"),
    ("Token page: 60-second poll", "D1, D2", "about 7 to 9 statements; three scan every token", "2 statements"),
    ("Chart", "C2U (dollars, the default) or C1, C2, C3 (quote asset); M1", "2 to 4 statements, two code paths, quote asset only", "1 statement per request. Market cap view is the same bars times supply, multiplied in the API"),
    ("Early buyers tab (new)", "EB1, then HO2, EB2, CM1", "Does not exist", "1 bounded read of the token's first buys, plus lookups for those wallets"),
    ("Search", "S1 then S3, or S2 then S3", "1 statement aggregating every token", "1 statement on narrow columns (or a point read), then 1 batched read of launch fields and graduation for at most 20 hits"),
    ("Trading path", "T1, P3, P2, P1", "Point reads; one scans all pools; 'graduated' never true", "4 point reads"),
    ("Dollar rates", "QR1", "Two in-memory refreshers", "1 small read a minute"),
    ("Restart", "K1, K6, K7, K8, K2, K9, K10, then T2 and K3 on demand", "19 kinds of read, then replay of transfers from each token's launch", "7 reads (two of them whole-table registry scans), then one read per token on first touch"),
]

FOOT = r"""
---

## 3. Per open token tab, per minute

Counting statements the frontend's poll intervals cause, before API caches (CODE for the intervals):

| | Today | Proposed |
|---|---|---|
| 4-second poll (15 times a minute) | 5 statements each = 75 | 3 each = 45 |
| 15-second poll (4 times a minute) | 10 to 12 each = 44 | 3 each = 12 |
| 60-second poll | 7 to 9 | 2 |
| Total a minute | about 125 | about 59 |
| Largest single read | The token's whole trade history, several times | The token's holders or traders, once each per 15 s |

The count roughly halves. The bigger change is what each statement reads: a bounded number of rows that does not grow with the token's age.

---

## 4. Write statements

The fold issues these once per 20-block window. Each INSERT carries its own token.

```sql
-- settings on every insert of the fold
SET insert_deduplication_token = 'trades:121480000-121480019:0'; -- '<table>:<window start>-<window end>:<fork epoch>'
SET deduplicate_blocks_in_dependent_materialized_views = 1;

INSERT INTO robinhood.blocks            (number, block_time, hash, tx_count, log_count, gas_used, base_fee_wei, l1_block_number) VALUES ...;
INSERT INTO robinhood.raw_transactions  (...) VALUES ...;
INSERT INTO robinhood.raw_logs          (...) VALUES ...;
INSERT INTO robinhood.tokens            (...) VALUES ...;      -- only launches in the window
INSERT INTO robinhood.pools             (...) VALUES ...;      -- only pools created in the window
INSERT INTO robinhood.quote_prices_1m   (...) VALUES ...;      -- minutes that closed in the window
INSERT INTO robinhood.token_events      (...) VALUES ...;
INSERT INTO robinhood.trades            (...) VALUES ...;      -- feeds candles_1m, candles_1h, token_trader_stats
INSERT INTO robinhood.balances          (token, holder, delta_raw, last_block, transfers) VALUES ...;   -- one row per (token, holder) touched
INSERT INTO robinhood.token_state       (...) VALUES ...;      -- one row per token touched; feeds token_board
INSERT INTO robinhood.ingest_log        (window_start, window_end, fork_epoch, table_name, rows, written_at) VALUES ...;
INSERT INTO robinhood.checkpoints       (lane, seq, block_number, block_hash, fork_epoch, written_at) VALUES ('ingest', 121480019, 121480019, ..., 0, now64(3));
```

Twelve inserts per window, about 6 a second. For comparison, the Solana wallet tracker alone makes 88,395 inserts a day into one table (MEASURED): about 1 a second.

---

## 5. Repair and maintenance statements

None of these runs in normal operation. They are listed so that every correction has a written, bounded statement (04c sections 6 and 7).

### 5.1 Reorganisation from block W (window start)

```sql
-- 1. balances: insert the opposite of what the removed windows added (the column is signed)
INSERT INTO robinhood.balances (token, holder, delta_raw, last_block, transfers)
SELECT token, holder, -delta, 0, 0 FROM <deltas recomputed by the fold from raw_logs WHERE block_number >= W>;

-- 2. bars: remove the buckets the removed trades touched
ALTER TABLE robinhood.candles_1m DELETE WHERE token IN (<tokens traded at or after W>) AND bucket >= toStartOfMinute(<time of W>);
ALTER TABLE robinhood.candles_1h DELETE WHERE token IN (<same>) AND bucket >= toStartOfHour(<time of W>);
-- trader totals: remove the affected tokens whole; they are refilled from trades in step 6
ALTER TABLE robinhood.token_trader_stats DELETE WHERE token IN (<same>);

-- 3. events and raw
DELETE FROM robinhood.trades           WHERE block_number >= W;
DELETE FROM robinhood.token_events     WHERE block_number >= W;
DELETE FROM robinhood.raw_logs         WHERE block_number >= W;
DELETE FROM robinhood.raw_transactions WHERE block_number >= W;
DELETE FROM robinhood.blocks           WHERE number >= W;

-- 4. the fold re-reads from W with fork_epoch + 1; views refill bars and totals
-- 5. bars of the affected tokens for the part of the first bucket before W
INSERT INTO robinhood.candles_1m <the view's SELECT> WHERE token IN (<tokens>) AND block_time >= toStartOfMinute(<time of W>) AND block_number < W;
-- 6. trader totals of the affected tokens, from their trades below W (rows at or after W arrive through the view)
INSERT INTO robinhood.token_trader_stats <the view's SELECT> WHERE token IN (<tokens>) AND block_number < W;
```

Step 6 reads the whole trade history of the tokens that traded in the removed blocks. That is the cost of a reorganisation, paid only by those tokens.

### 5.2 Rebuild the bars or totals of one token

```sql
ALTER TABLE robinhood.candles_1m DELETE WHERE token = {token};
INSERT INTO robinhood.candles_1m <the view's SELECT with: WHERE token = {token}>;
```

Reads one token's trades. Never the table.

### 5.3 Close a month

```sql
OPTIMIZE TABLE robinhood.trades     PARTITION 202610 FINAL;   -- once, a few days after the month ends
OPTIMIZE TABLE robinhood.candles_1m PARTITION 202610 FINAL;
```

This is what keeps a closed month at one part. It rewrites one month once (about 6 to 10 GB for `trades`, ESTIMATE).

### 5.4 Export a raw folder, then drop it

```sql
INSERT INTO FUNCTION azureBlobStorage('<connection>', 'hood-backfill', 'v1/logs/121/part-0.parquet', 'Parquet')
SELECT * FROM robinhood.raw_logs WHERE intDiv(block_number, 1000000) = 121 ORDER BY block_number, log_index;

-- verify: count and checksum from the file must equal the table's
SELECT count(), sum(cityHash64(block_number, log_index)) FROM azureBlobStorage('<connection>', 'hood-backfill', 'v1/logs/121/*.parquet', 'Parquet');
SELECT count(), sum(cityHash64(block_number, log_index)) FROM robinhood.raw_logs WHERE intDiv(block_number, 1000000) = 121;

INSERT INTO robinhood.archive_exports VALUES (121, 'logs', <rows>, <bytes>, <checksum>, 1, now());
ALTER TABLE robinhood.raw_logs DROP PARTITION 121;      -- only after verified = 1
```

The column mapping to the archive's existing layout (big-endian binary values) is the reverse of the handoff's conversion rules and is an implementation detail.

### 5.5 History load

Not SQL. The fold reads the archive in block order and issues the section 4 inserts with 100,000-block windows (04c section 8). `blocks` alone is loaded directly:

```sql
INSERT INTO robinhood.blocks
SELECT number, toDateTime(reinterpretAsUInt64(reverse(timestamp))), hash, 0, 0,
       reinterpretAsUInt64(reverse(gas_used)), reinterpretAsUInt64(reverse(base_fee_per_gas)), 0
FROM azureBlobStorage('<connection>', 'hood-backfill', 'v1/blocks/*/*.parquet', 'Parquet');
```

(`tx_count`, `log_count` and `l1_block_number` are not in the archive's block files. They are filled by the fold for new blocks and left 0 for history unless counted from the transaction and log files.)
"""

def checked_text():
    """Which statements went through the server checkers, as printed. Derived, never typed."""
    done = [q["id"] for q in Q if q.get("server_checked", True)]
    todo = [q["id"] for q in Q if not q.get("server_checked", True)]
    text = (f"{len(done)} of the {len(Q)} statements were type-checked and executed against empty typed inputs on the "
            "production server's ClickHouse (24.8.14.39), read-only, nothing created "
            "(`evidence/phase4/validation/query_typecheck.txt`, `query_execute_empty.txt`), on 2026-11-24, in the form printed here.")
    if todo:
        text += (f" The other {len(todo)} ({', '.join(todo)}) were added or changed after that run (roadmap phase 8, task T08, and tasks Z07 and W3 for B1r, QA1 and K1). "
                 "They have passed only the offline check, which needs no server "
                 "(`evidence/phase4/validation/check_queries_offline.py`, result in `query_offline_check.txt`): placeholders, "
                 "brackets, table names, and every column name against the schema. It does not check expression types or that a "
                 "statement runs. Each of them says so in its own table below. Run `check_queries.py` and `execute_empty.py` "
                 "against a test server before the API port relies on them.")
    return text


def main():
    out = [HEAD.replace("__CHECKED__", checked_text())]
    for r in MAP:
        out.append("| " + " | ".join(r) + " |")
    out.append("\n---\n\n## 2. Every read statement\n")
    for q in Q:
        out.append(f"### {q['id']}. {q['feature']}\n")
        out.append("| | |\n|---|---|")
        out.append(f"| Reads | {', '.join('`' + t + '`' for t in q['tables'])} |")
        out.append(f"| Replaces | {q['replaces']} |")
        out.append(f"| Expected read (ESTIMATE) | {q['reads']} |")
        if q["notes"]:
            out.append(f"| Notes | {q['notes']} |")
        if SERVED.get(q["id"]):
            out.append(f"| Served by the code | {SERVED[q['id']]} |")
        if not q.get("server_checked", True):
            out.append("| Checked | Offline only (names, tables, placeholders). NOT yet type-checked or run on a server |")
        out.append("\n```sql\n" + q["sql"] + "\n```\n")
    out.append(FOOT)
    with open(os.path.join(HERE, "..", "..", "..", "04g-query-design-and-mapping.md"), "w") as f:
        f.write("\n".join(out))
    print(len(Q), "queries")

main()
