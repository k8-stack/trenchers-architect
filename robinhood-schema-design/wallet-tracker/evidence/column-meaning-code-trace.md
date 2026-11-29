# Wallet tracker ClickHouse: column meaning traced from code

Scope: the 19 tables of `wallet_tracker` and the 15 tables of `wt` that the tracker or st-api touch. Read-only code research at commit `7541a10fc9` of `solana-terminal` (read through git objects only). No production access. Written 2026-11-23.

Inputs used: the production column list (`evidence/phase1/columns.tsv`, `ddl.tsv`, `01a-table-and-column-inventory.md`), the statement inventory (`evidence/phase2/code-query-inventory-wallet-tracker.md`), the real SQL samples (`evidence/phase2/wt_sql_samples.tsv`) and the code. Where the code and an input disagree, the section says so.

## 0. Conventions

### 0.1 Path aliases (all paths are relative to the repo root at 7541a10fc9)

| Alias | Path |
|---|---|
| `D1` .. `D12` | `crates/st-wallet-tracker/schema/clickhouse/0001_init.sql` .. `0012_wallet_card_pending.sql` |
| `ROWS` | `crates/st-wallet-tracker/src/service/store/rows.rs` |
| `CQ` | `crates/st-wallet-tracker/src/service/store/ch_queries.rs` |
| `CC` | `crates/st-wallet-tracker/src/service/store/card_ch.rs` |
| `CS` | `crates/st-wallet-tracker/src/service/store/card_store.rs` |
| `CH` | `crates/st-wallet-tracker/src/service/store/ch.rs` |
| `SCHEMA` | `crates/st-wallet-tracker/src/service/store/schema.rs` |
| `STORE` | `crates/st-wallet-tracker/src/service/store/mod.rs` |
| `MODEL` | `crates/st-wallet-tracker/src/core/model.rs` |
| `FLAGS` | `crates/st-wallet-tracker/src/core/flags.rs` |
| `DEC` | `crates/st-wallet-tracker/src/core/svm/decompose.rs` |
| `TX` | `crates/st-wallet-tracker/src/core/svm/tx.rs` |
| `FOLD/` | `crates/st-wallet-tracker/src/core/fold/` |
| `PIPE` | `crates/st-wallet-tracker/src/service/pipeline.rs` |
| `WR` | `crates/st-wallet-tracker/src/service/writer.rs` |
| `WALK` | `crates/st-wallet-tracker/src/service/history/walk.rs` |
| `REDER` | `crates/st-wallet-tracker/src/service/history/rederive.rs` |
| `API/` | `crates/st-wallet-tracker/src/service/api/` |
| `DOC` | `docs/architecture/st-wallet-tracker.md` |
| `SAAPI` | `crates/st-api/src/wallet_ledger/` |

### 0.2 Statement groups (names are the `log_comment` names, `wt:<name>`)

| Group | Statements | Definition |
|---|---|---|
| TXR | `fold_wallet_tx`, `fold_wallet_tx_capped`, `fold_wallet_tx_page`, `fold_wallet_tx_tail`, `activity_page`, `activity_page_after` | the six wallet_tx reads that share one SELECT list (44 output columns), `CQ:305,328,412,453,531,552` |
| TXF | `wallet_tx_full`, `tombstone_wallet_tx` | every column except `recorded_at`, `CQ:1066,1112` |
| TXFEED | `feed_page`, `feed_page_after` | TXR list plus `wallet`, minus `programs`, minus `transfer_counterparty`, `CQ:1270,1290` |
| LGR | `fold_legs`, `fold_legs_capped`, `fold_legs_page`, `fold_legs_tail`, `activity_legs` | the five legs reads that share one SELECT list (25 columns), `CQ:268,287,396,435,575` |
| LGF | `legs_full`, `tombstone_legs` | every column except `recorded_at`, `CQ:1050,1090` |
| LGFEED | `feed_legs` | LGR list plus `wallet`, `CQ:1313` |

Production confirms the text: the real SQL of `fold_wallet_tx`, `fold_wallet_tx_page`, `fold_wallet_tx_capped`, `activity_page_after`, `fold_legs`, `fold_legs_page`, `fold_legs_capped`, `activity_legs` and `raw_tx_wallet` matches the code constants (`wt_sql_samples.tsv`, `cols` field). Production `card_positions` is still the one-stage text (no PREWHERE), the code at 7541a10fc9 is the two-stage text (`CC:398`); the inventory notes this too.

### 0.3 Vocabulary of the "needed?" column

| Value | Meaning |
|---|---|
| yes | used in a WHERE, ORDER BY, key, guard, fold, version rule or other decision |
| output-only | selected and returned (API body, log, metric) but no decision reads it |
| carried | selected and deserialized into a row struct, but no consumer was found |
| never read | no SELECT lists it |

"Fold" means the code under `FOLD/` plus the read guards in `ROWS`. Every "not found" is a negative result of a grep over `crates/st-wallet-tracker/src` and `crates/st-api/src` outside tests at 7541a10fc9. A negative grep can miss a dynamic use; such claims are marked INFERRED only where I did not grep.

### 0.4 Facts that hold for every table

- Only one chain is enabled: the registry holds `solana`, `robinhood`, `base`, `hyperliquid` and only `solana` has `enabled: true` (`crates/st-wallet-tracker/src/core/chain.rs:96-129`). `chain` is therefore always `'solana'` in production data. The stored value is `ChainId::slug()` (`chain.rs:21`).
- Unknown is never a Nullable: a marker column or an empty string stands for unknown (amendment A7). DDL header, `D1:7-10`: "A7: no Nullable where a marker exists. legs.value_raw is 0 unless value_src is a measured source (none and unknown mean unknown), legs.pool_base_post and pool_quote_post are meaningful only with the LegFlags bit POOL_POST_KNOWN, and slot_log.parent is meaningful only with parent_known = 1. The fold and every wire map these markers back to null: unknown is never zero at any API edge." No `Nullable` appears in any of the 19 tables.
- The `ch_row!` macro (`ROWS:119-142`) makes the Rust row struct the wire contract: a RowBinary insert carries no types, so the field order and width of every struct must equal the DDL column order. `ROWS:1-20` states this. A row struct leaves out a column only when that column has a DEFAULT (for example `recorded_at`).
- Retry idempotency is a DDL-level concern. `D1:12-20`: "Every insert into gap_log, slot_log, armed_log, quarantine, legs and wallet_tx carries insert_deduplication_token, a SHA-256 of the rows it sends (service::store::ch_queries::content_token), and those tables keep the block ids of their last 1,000 inserts (non_replicated_deduplication_window)". The token is built in `CQ:92-140`. `raw_tx` and `sol_usd_minute` "replace by key and are read with FINAL" (`D1:19-20`).
- The `max_bytes_to_merge_at_max_space_in_pool = 17179869184` setting is NOT in any DDL file. The applier adds it to the three big tables at apply time: `SCHEMA:643-650` (`MERGE_CAP_BYTES`, `MERGE_CAPPED_TABLES` = wallet_tx, legs, raw_tx) and `SCHEMA:701-725` (`with_table_settings`), and for tables that already exist by `ALTER ... MODIFY SETTING` (`SCHEMA:606-621`). Production `ddl.tsv` shows the setting on exactly those three tables. The reason is stated at `SCHEMA:639-642`: "The 16 GiB merge cap: the largest merge one of the big tables may start, so one merge never needs more free disk than this on the shared server. Safe because every read of these tables is FINAL, argMax or LIMIT BY: a key whose versions sit in parts that never merge is still read as one row." (also `DOC:1607-1632`).
- The partition and sort key rationale is in the doc, not in DDL comments: `DOC:1565-1597` ("7.2 Partitioning and sort keys"): "A read of one wallet costs roughly 'for every part that might hold the wallet, at least one granule'." and "Rules: wallet right after chain in every wallet-read key; `PARTITION BY chain` only, never by time; reads use `FINAL` with `do_not_merge_across_partitions_select_final = 1` (safe: the partition is a function of the identity); no TTL on truth tables". The doc's size claim: "After (legs): PARTITION BY chain: ~10-50 parts x 1 granule (2,048 rows) + the wallet's own rows -> ~20k-100k + wallet rows (a median wallet has 26.5k legs)". The `index_granularity` values 2048 (wallet_tx, legs), 1024 (raw_tx), 256 (pos_ckpt) have no stated reason in the DDL files; `D11:19-25` gives none for 256 either. The doc gives the 2048 reason only by the sentence above (one granule per part per wallet).

### 0.5 The `ver` clock (used by wallet_tx, legs, raw_tx has none, sol_usd_minute and watermarks)

- `ver = (parser_version << 48) | seq48` (`MODEL:576-580`, `make_ver`). The top 16 bits are the parser version (`PARSER_VERSION` = 13, `MODEL:224`), read back by `ver_parser_version` (`MODEL:583`). A newer parser always wins in `ReplacingMergeTree`, within one parser the later write wins.
- `seq48 = max(last + 1, (unix_ms - VER_EPOCH_MS) << 8)` (`MODEL:600-630`): 40 bits of milliseconds since 2026-01-01T00:00:00Z (`VER_EPOCH_MS` = 1767225600000, `MODEL:570`) and an 8-bit counter; the clock refuses a time outside [2026-01-01, +2^40 ms) (about 34.8 years). The clock is shared by every role in a process (`MODEL:589-598`).
- A deliberate replacement (tombstone, rederive of an identity) uses `max(stored ver + 1, clock next)` (`MODEL:638-650`, called at `CH:777`).
- Writers draw `ver` at `PIPE:1426` (stream), `WALK:1372`, `WALK:1441` (walker), `CH:777` (tombstones). `watermarks.rev` uses the same clock's `next` (`CH:977-986`). `sol_usd_minute.ver` uses `(samples << 48) | seq48` (`PIPE:1795-1800`).

---

## 1. wallet_tracker.raw_tx

### 1.1 Grain, DDL, intent

- One row = one normalized transaction body archived for one tracked wallet. The same transaction is archived once per wallet it is processed for, so the key is (chain, wallet, height, signature).
- DDL `D1:78-84`. Engine `ReplacingMergeTree(norm_version)`, `PARTITION BY chain`, `ORDER BY (chain, wallet, height, signature)`, `index_granularity = 1024`. Production adds `max_bytes_to_merge_at_max_space_in_pool = 16 GiB` (section 0.4).
- DDL comment, exact (`D1:78`): "Input archive, wallet-keyed so a per-wallet re-derivation is one range read. body = serde JSON of SvmTx."
- The version column is `norm_version`, a shape version of the body, not a clock. `RPC_ITEM_NORM_VERSION` = 0 is below `NORM_VERSION` = 1 on purpose "so a normalized body of the same transaction replaces it under FINAL" (`REDER:95-101`; `TX:13-14`). Two writes of the same key at the same `norm_version` tie; which one a merge keeps is ClickHouse's tie rule (INFERRED: the card code states the "row written last wins" rule for ReplacingMergeTree at `CC:170-176`, and raw_tx uses the same engine).
- Why `index_granularity = 1024`: not stated in the DDL. The read comment at `CQ:1138-1152` explains the page size (128 rows per block) because a body is 3.5 to 10.8 KB per row on deep wallets.

### 1.2 Who writes

| Role | Code | Notes |
|---|---|---|
| writer (stream) | `WR:505-519` `raw_record`, pushed by `admit` at `WR:762-766` when `raw_archive` is on (default true, `BatchConfig::default`, `WR:182-197`) | one row per promoted (wallet, tx) pair, quarantined pairs included; flushed on the archive cadence (5 s, `WR:105-131`); insert `CH:1568`, `INSERT_RAW_TX` `CQ:1486-1490` with `Dedup::Off` |
| walker (backfill, heal) | `WALK:2983-3000` `raw_record`, pushed at `WALK:1413` only when `derive_tx` says the body is not pruned (`WALK:1405-1414`); `WALK:3008-3033` `raw_item_record` archives the raw RPC item with `norm_version` 0 when `normalize_json` refused it (`WALK:1398-1404`) | a reference-only pair (pruned by `core/svm/prune.rs:1-30`) is never archived |
| api | none | |

### 1.3 Who reads

One statement: `raw_tx_wallet` (`CQ:1153-1166`), through `ClickHouseStore::raw_txs` (`CH:1341-1372`), called only by the rederive loop (`REDER:470-560`, `read_body` `REDER:797-811`). `FINAL`, `ORDER BY height, signature`, `LIMIT {limit}`, `max_block_size = 128`, `max_execution_time = 60`. No other statement reads `raw_tx`.

### 1.4 Columns

| column | type | meaning | set by | read by | needed? | duplicated where |
|---|---|---|---|---|---|---|
| chain | LowCardinality(String) | chain slug, always `solana` (section 0.4). Partition key and first sort key | `ROWS:966` (`record.chain.slug()`) | raw_tx_wallet (WHERE) | yes | wallet_tx.chain, legs.chain, every table |
| wallet | String | base58 address of the tracked wallet W the body was processed for | `WR:508`, `WALK:2991` | raw_tx_wallet (WHERE) | yes | wallet_tx.wallet, legs.wallet |
| height | UInt64 | Solana slot of the transaction (`SvmTx.slot`) | `WR:509`, `WALK:2992` | raw_tx_wallet (WHERE, ORDER BY); `read_body` rejects a row whose `body.slot != height` (`REDER:811`) | yes | body.slot, wallet_tx.height, legs.height |
| signature | String | base58 transaction signature | `WR:510`, `WALK:2993` | raw_tx_wallet (ORDER BY); `read_body` checks `body.signature == signature` (`REDER:811`) | yes | body.signature, wallet_tx.signature, legs.signature |
| tx_index | UInt32, DEFAULT 4294967295 | index of the transaction inside its block; 4294967295 = unknown (`order.rs:11-15`). From the stream frame field 5 or the RPC `transactionIndex` (`TX:20`) | `WR:514` and `WALK:2994` (`tx_index_or_unknown`) | raw_tx_wallet selects it; `read_body` does not use it (it uses `body.tx_index`) | carried | body.tx_index (Option), wallet_tx.tx_index, legs.tx_index |
| block_time | DateTime64(3,'UTC') | unix milliseconds; 0 = unknown. Writer: the block time stamped on the promoted item (`WR:511`); walker: `tx.block_time_ms.unwrap_or(0)` (`WALK:2995`); raw RPC item: `blockTime * 1000` (`WALK:3017-3021`) | as left | raw_tx_wallet; used by `read_body` to fill `body.block_time_ms` when the body has none and the column is above 0 (`REDER:807-809`) | yes (rederive) | body.block_time_ms (None for a stream body, see `REDER:772-790`), wallet_tx.block_time, legs.block_time |
| source | Enum8 stream=1, backfill=2, heal=3 | which path wrote the input. `rederive` is refused (`ROWS:314-322`, "archives inputs: a rederive never writes one") | `WR:513` (`item.source()`), `WALK:2996` (`ctx.kind.row_source()`) | raw_tx_wallet selects it; no consumer in rederive (no `row.source` use) | carried | wallet_tx.source, legs.source (those two can read `rederive`) |
| norm_version | UInt16 | shape version of `body`: 1 = `NORM_VERSION` normalized `SvmTx` (`TX:14`); 0 = the provider's raw RPC item (`REDER:95-101`). Version column of the engine | `WR:515`, `WALK:2997`, `WALK:3030` | raw_tx_wallet; `read_body` branches on it and refuses a value above `NORM_VERSION` (`REDER:797-806`) | yes | none |
| body | String CODEC(ZSTD(6)) | JSON of struct `SvmTx` (`TX:18-44`) for norm_version 1; the raw RPC item JSON for norm_version 0. See 1.5 | `WR:506` (`serde_json::to_string(item.tx)`), `WALK:2998` | raw_tx_wallet (the only statement that selects it) | yes | pre/post lamports duplicate wallet_tx.native_pre/native_post; whole tx duplicated once per wallet |
| recorded_at | DateTime64(3,'UTC') DEFAULT now64(3) | server insert time | DEFAULT; the row struct does not send it (`ROWS:949-960`) | never selected | never read | none |

### 1.5 `body` JSON: struct `SvmTx` (`TX:18-44`)

| top-level field | type | meaning | used by the rederive decomposition |
|---|---|---|---|
| slot | u64 | the slot | yes (`REDER:811`, `decompose` height) |
| tx_index | Option<u32> | position in block, `null` = unknown | yes (`DEC:253`) |
| signature | String | base58 | yes |
| block_time_ms | Option<i64> | chain time in ms; absent for a stream tx (built with no time, `REDER:783-790`) | yes, replaced by the column when absent |
| failed, err | bool, Option<String> | on-chain failure and error text | yes (`DEC:120-135`) |
| num_signatures, num_required_signatures | u8, u8 | signature count (fee base) and signer count (signers are the first N keys, `TX:52-56`) | yes (`fees.rs:81-98`, signer test) |
| keys | Vec<String> | account keys: static, then lookup writable, then readonly | yes (index space of every other field) |
| pre_lamports, post_lamports | Vec<u64> | lamports per account key before and after | yes (`DEC:84-88`) |
| pre_tokens, post_tokens | Vec<TokenBal> | per token account: `account_index u16`, `mint`, `owner`, `program` (spl or t22), `amount u64` raw units, `decimals u8` (`TX:70-79`) | yes (`mint_drafts`, `DEC:1031-1100`) |
| fee | u64 | `meta.fee` in lamports | yes (`fees.rs:81`) |
| events | Vec<IxEvent> | decoded System, SPL Token, ATA and ComputeBudget instructions with positions: kinds `sys_transfer`, `sys_create_account`, `token_transfer`, `token_close_account`, `token_sync_native`, `token_mint_to`, `token_burn`, `ata_create`, `compute_unit_price`, `compute_unit_limit` (`TX:91-149`) | yes |
| calls | Vec<ProgramCall> | every other program call: `at`, `program` key index, `accounts` key indexes, `data_b58` (kept only for inner pump.fun and PumpSwap event-CPI calls and Meteora DLMM remove-liquidity calls, `TX:169-182`) | yes |

### 1.6 Never read / rarely read

- Never read by any SELECT: `recorded_at`.
- Selected by the one statement but not consumed: `tx_index`, `source` (and `chain`, `wallet` only as filters).
- The statement is rare: the walker's rederive sweep. Production calls per day are in the inventory (S25).

### 1.7 Duplication

- The signature, height, tx_index, wallet and chain also live in wallet_tx and legs. The code always reads raw_tx by key range and never joins it to wallet_tx; the only cross-check is `read_body` comparing `body.slot` and `body.signature` with the row key.
- `block_time` column versus `body.block_time_ms`: the column is the only carrier of the stream time (`REDER:783-790`).
- The body is stored once per tracked wallet that the transaction reached (key includes wallet), so a transaction touching two tracked wallets is two rows with the same body.

### 1.8 Type observations

- `height` u64 everywhere in the row structs; the card version packing later restricts heights to 40 bits (section 4).
- `tx_index` u32 with 4294967295 as the unknown value, also the DDL DEFAULT (`D1:80`, `order.rs:11`).
- `block_time` ms precision: the Rust field is i64 ms (`ROWS:955`), so DateTime64(3) is exactly the precision produced; 0 is the unknown sentinel and maps to 1970-01-01.
- `norm_version` is 0 or 1 in practice (`NORM_VERSION` = 1, `RPC_ITEM_NORM_VERSION` = 0).
- `body` is JSON text; all u128 values inside other tables travel as decimal strings via `model::dec`, but `SvmTx` holds only u64/u16/u8 integers (no u128).

---

## 2. wallet_tracker.wallet_tx

### 2.1 Grain, DDL, intent

- One row = what one transaction did to one wallet's native balance, plus its class. Key (chain, wallet, height, signature); one row per (wallet, tx).
- DDL `D1:29-52`, with `ALTER ... ADD COLUMN` in `D2:12` (`transfer_counterparty`) and `D3:15` (`created_mints`). Engine `ReplacingMergeTree(ver, is_deleted)`, `PARTITION BY chain`, `ORDER BY (chain, wallet, height, signature)`, `SETTINGS index_granularity = 2048, non_replicated_deduplication_window = 1000`; production adds the 16 GiB merge cap.
- DDL comments, exact: `D1:29` "Truth: one row per (wallet, tx). The lamport identity of section 6.2 holds on every row."; `D1:38` "-- taken inside the route: gross add-back only" (on `pf_ours_route`, `pf_other_route`); `D1:39` "-- stable fees, raw units of that mint" (on `pf_ours_quote`, `pf_other_quote`, `quote_fee_asset`); `D1:41` "-- a W-owned account closed to another key: outside the identity" (on `rent_closed_away`); `D1:42` "-- unexplained != 0: out of the headline"; `D1:43` "-- unattributed_value: 6.4 remainder, legs' value asset".
- `D2` comment: "transfer_counterparty: the one system-program peer of a SOL-only transfer (NativeDecomposition, PARSER_VERSION 5), the sender when the wallet received SOL and the recipient when it sent SOL. '' is unknown (A7, no Nullable): a row written before this file, a transaction that is not a SOL transfer, or zero or several peers." `D3` comment: "created_mints: the mints the wallet created in this transaction (LedgerTx::created_mints, PARSER_VERSION 6) ... [] is none".
- Identity versus key: the DDL comment on legs says identity is (chain, wallet, signature, asset) but the sort key (and so the ReplacingMergeTree identity) includes `height`. Two rows of one signature at two heights do not collapse. The writer's I7 guard exists for that case (`WR:419,745-760`: a `sig_height_conflict` goes to quarantine instead of writing).
- Delete: `is_deleted` UInt8 in the engine; a tombstone is the stored row sent again with `is_deleted = 1` and a higher `ver` (`ROWS:2232-2330`, `STORE:455-500`).

### 2.2 Who writes

| Role | Code |
|---|---|
| writer | `decompose` builds `LedgerTx` (`DEC:310-336`), `WalletTxRow::from_tx` maps it (`ROWS:613-668`), `BatchRows::from_batch` (`ROWS:1894`), insert `CH:1566`, `INSERT_WALLET_TX` `CQ:1467` (token dedup). Provenance from `PIPE:1424-1434`. Legs and wallet_tx go in one batch, legs first (`CH:1562-1566`, `DOC:1577-1595`) |
| walker | `WALK:1425-1450` (`derive_tx`: backfill, heal, rederive provenance with `WALK:1441` `ver`) |
| tombstones | `CH:1547-1551` via `tombstone_rows` (`ROWS:2266`), `INSERT_TX_TOMBSTONES` `CQ:1474` |
| api | none |

### 2.3 Who reads

TXR (fold and activity), TXF (`wallet_tx_full`, `tombstone_wallet_tx`), TXFEED (`feed_page`, `feed_page_after`), `version_probe` (`CQ:479`: `count()`, `max(recorded_at)`, `sum(leg_count)`), `fold_page_bounds` (`CQ:353`: `height`), `fold_page_tx_rows` (`CQ:369`: `count()` with `height` range), `span_audit_rows` (`CQ:500`: `uniqExact(signature)`, `height`, `is_deleted`), `wallet_created_mints` (`CQ:514`: `created_mints`, `block_time`, `is_deleted`). The SELECT list of TXR renames `programs` to `intent_programs = arrayFilter(p -> has({intent_programs}, p), programs)`, so the fold never receives the full list (`ROWS:733-747`, `CQ:305-326`).

### 2.4 Column table

Legend for "read by": TXR = the six fold/activity statements, TXF = the two full reads, TXFEED = the feed pair. "Fold use" cites the consumer. Meaning of a lamport column: raw lamports (1 SOL = 1e9), the Rust type is u128/i128 but every source value is u64 (`SvmTx` arrays are `Vec<u64>`, `TX:33-34,38`).

| column | type | meaning | set by | read by | needed? | duplicated where |
|---|---|---|---|---|---|---|
| chain | LowCardinality(String) | chain slug, `solana` | `DEC:311` (`SOLANA`), `ROWS:617` | all (WHERE) | yes | every table |
| wallet | String | base58 address of W | `DEC:312`, `ROWS:618` | all (WHERE); TXFEED outputs it | yes | legs.wallet, raw_tx.wallet |
| height | UInt64 | Solana slot of the tx (`tx.slot`) | `DEC:313` | TXR, TXF, TXFEED, `fold_page_bounds`, `fold_page_tx_rows`, `span_audit_rows` | yes (order key, page range, span audit) | legs.height, raw_tx.height, body.slot |
| tx_index | UInt32 DEFAULT 4294967295 | index in block, 4294967295 unknown; sorts last inside its height (`order.rs:7-12`) | `DEC:253,314` | TXR, TXF, TXFEED | yes (order key `OrderKey`, `order.rs:35-50`) | legs.tx_index, raw_tx.tx_index, body.tx_index |
| signature | String | base58 signature | `DEC:315` | TXR, TXF, `span_audit_rows` | yes | legs.signature, raw_tx.signature, body.signature |
| block_time | DateTime64(3,'UTC') | unix ms of the block; 0 when unknown. Decompose sets `tx.block_time_ms.unwrap_or(0)` (`DEC:247`); the stream pipeline stamps it later from blocks_meta, interpolation or receive time (`PIPE:463-476`, `stamp_block_time`) | `DEC:316`, `PIPE:473` | TXR, TXF, `wallet_created_mints` | yes (rates, windows, buckets: `FOLD/mod.rs:1389,1417,1487,1488,1511,1655,1661`) | legs.block_time, raw_tx.block_time, body.block_time_ms |
| block_time_src | Enum8 unknown=0, chain=1, interpolated=2 | where the time came from: `chain` = the tx carried a time (`DEC:248-252`), `interpolated` = derived from real blocks_meta anchors only (`MODEL:320-328`), `unknown` = no time | `DEC:317`, `PIPE:470` | TXR, TXF | output-only (activity `block_time_src`, `API/activity.rs:298`; st-api drops a feed row with `unknown`, `SAAPI/tracker_rows.rs:1216-1239`); the fold does not read it | flag TIME_INTERPOLATED (bit 8) when `interpolated` |
| failed | UInt8 | 1 = the tx failed on chain; a failed tx writes only a wallet_tx row (fee only, no legs, `DEC:120-135`) | `DEC:318` | TXR, TXF | yes (`FOLD/mod.rs:1499,1547`, `events.rs:639,812`, `intent.rs:182`) | class `failed`, flag FAILED_TX (bit 10) |
| err | LowCardinality(String) | error text of a failed tx, `''` = none (`ROWS:257-265`) | `DEC:319` | TXR, TXF | carried (no consumer found; activity does not output it) | body.err |
| is_fee_payer | UInt8 | 1 when W is account index 0 (`DEC:89`) | `DEC:320` | TXR, TXF | yes (`FOLD/mod.rs:2407` relayer stamp) | body.keys[0] |
| is_signer | UInt8 | 1 when W signed (`ctx.w_signed`) | `DEC:321` | TXR, TXF | yes (`FOLD/mod.rs:2407`, `intent.rs:207`) | body (first `num_required_signatures` keys) |
| native_pre | UInt128 | W's lamports before the tx; 0 when W is not an account key (`DEC:84-87`) | `DEC:101` | TXR, TXF | yes, one use: `UnreadBalances` decides whether the balances were read (`API/pnl.rs:386-394`) | body.pre_lamports |
| native_post | UInt128 | W's lamports after the tx; the fold books the tradeable SOL balance from it (`FOLD/mod.rs:2556-2558`, skipped for a PASSIVE_INFLOW row) | `DEC:102` | TXR, TXF | yes | body.post_lamports; wallet_card.native_balance_raw (last value) |
| native_delta | Int128 | `native_post - native_pre` (`DEC:88`) | `DEC:103` | TXR, TXF | yes, one use: `UnreadBalances` (`API/pnl.rs:388`); also lamport identity (`MODEL:742-780`) | derivable from native_pre, native_post |
| wrap_delta | Int128 | sum of the deltas of W's wSOL legs (role `wrap`), lamports (`DEC:94-97`) | `DEC:104` | TXR, TXF | carried (fold does not read it; only `core/invariants.rs:232` and the simulator) | sum of legs.delta_raw where role=wrap |
| fee_total | UInt128 | the tx fee when W is the fee payer, else 0 (`fees.rs:82-84`) | `DEC:105` | TXR, TXF | yes (`FOLD/fees.rs:26`, `events.rs:627`, `mod.rs:2388,2431`) | body.fee; fee_base + fee_priority |
| fee_base | UInt128 | `min(5,000 x num_signatures, fee)` lamports (`fees.rs:77-86`) | `DEC:106` | TXF only | never read by TXR (the fold SELECT omits it, `ROWS:733-747`) | fee_total - fee_priority |
| fee_priority | UInt128 | `fee_total - fee_base` (`fees.rs:87`) | `DEC:107` | TXF only | never read by TXR | fee_total - fee_base |
| fee_split_src | Enum8 none=0, sig_count=1, compute_budget=2 | how the split was found: `compute_budget` when the ComputeBudget price x limit gives exactly the priority (floor or ceil), else `sig_count`; `none` when W did not pay (`fees.rs:77-98`) | `DEC:108` | TXF only | never read by TXR | flag FEE_SPLIT (bit 2) is set whenever fee_total > 0 (`DEC:112-114`) |
| tip | UInt128 | lamports W paid as a tip (own fee outside the swap value; `fees.rs:119-137`) | `DEC:147` | TXR, TXF | yes (`FOLD/mod.rs:2389,2432`, `fees.rs:27`, `events.rs:628`) | none |
| pf_ours_wallet | UInt128 | lamports W paid to our platform treasury as a platform fee | `DEC:148` | TXR, TXF | yes (`FOLD/mod.rs:2394,2433`, `fees.rs:28`) | flags VIA_TRENCHERS_MANUAL/BOT label its rate |
| pf_other_wallet | UInt128 | lamports W paid to a third-party platform (listed fee wallets) | `DEC:149` | TXR, TXF | yes (`FOLD/mod.rs:2395,2434`) | none |
| venue_fee_wallet | UInt128 | lamports W paid as venue fees | `DEC:150` | TXR, TXF | yes (`FOLD/mod.rs:2435`, `fees.rs:30`) | none |
| pf_ours_route | UInt128 | route fee of ours taken inside the route from non-W accounts, gross add-back only (`D1:38`); set only for class trade or token_swap (`DEC:196`) | `DEC:196` | TXR, TXF | carried (fold does not read it; only `API/portfolio.rs:481`, a route with no caller found in st-api) | legs.route_fee_raw (per leg) |
| pf_other_route | UInt128 | the same for third parties | `DEC:197` | TXR, TXF | carried (as above, `API/portfolio.rs:482`) | legs.route_fee_raw |
| pf_ours_quote | UInt128 | stable platform fee of ours, raw units of `quote_fee_asset` (`D1:39`) | `DEC:325` | TXR, TXF | yes (`FOLD/mod.rs:2400,2452`, `fees.rs:40`, `events.rs:634`) | none |
| pf_other_quote | UInt128 | stable platform fee of others, same unit | `DEC:326` | TXR, TXF | yes (`FOLD/mod.rs:2401,2461`, `fees.rs:41`) | none |
| quote_fee_asset | String | the stable mint the quote fees are in, `''` none; never `native`, never empty for a stable (`ROWS:278-289`) | `DEC:324` | TXR, TXF | yes (`FOLD/mod.rs:2398,2453`, `events.rs:816,920`) | none |
| rent_paid_own | UInt128 | rent W funded for a W-owned token account kept by the tx: a balance (`rent_locked`), not PnL (`rent.rs:1-12`) | `DEC:153` | TXR, TXF | yes, through `rent_locked_delta()` (`MODEL:784-795`, called `FOLD/mod.rs:1533-1534`) | none |
| rent_refund_own | UInt128 | a W-owned token account that existed, closed to W | `DEC:154` | TXR, TXF | yes, through `rent_locked_delta()` | none |
| rent_paid_other | UInt128 | rent W funded for any other kept account (venue PDA, recipient ATA): a cost | `DEC:155` | TXR, TXF | yes (`FOLD/mod.rs:2436`, `fees.rs:31`) | none |
| rent_refund_other | UInt128 | rent returned to W from any other account: income reversing `rent_paid_other` | `DEC:156` | TXR, TXF | yes (`FOLD/mod.rs:188,2437`) | none |
| rent_gifted | UInt128 | a W-owned account kept, funded by another key: outside the identity, inside `rent_locked` | `DEC:157` | TXR, TXF | yes (`FOLD/mod.rs:189,1538-1540`) | none |
| rent_closed_away | UInt128 | a W-owned token account closed to another key: outside the identity, leaves `rent_locked` (`D1:41`, `MODEL:710-719`) | `DEC:158` | TXR, TXF | yes (`FOLD/mod.rs:1542-1544`) | none |
| swap_native | Int128 | the part of residual R attributed to a swap (class table, `DOC:899-916`); wallet perspective, negative = paid | `DEC:183` | TXR, TXF | yes (`FOLD/events.rs:643,696`, `mod.rs:184,201`, `intent.rs:185`) | none |
| transfer_native | Int128 | the part of R attributed to a transfer | `DEC:184` | TXR, TXF | yes (`FOLD/mod.rs:187,201`, `intent.rs:217,221`) | none |
| unexplained | Int128 | R that matched no class row; non-zero = out of the headline (`D1:42`) | `DEC:185` | TXR, TXF | yes (`FOLD/events.rs:741`) | flag UNEXPLAINED (bit 0) |
| unattributed_value | Int128 | swap value no position leg carries, in the legs' value asset (`D1:43`, `MODEL:843-847`) | `DEC:327` | TXR, TXF | yes (`FOLD/events.rs:692,750,897`, `quoted.rs:54`, `intent.rs:185`) | flag UNATTRIBUTED_VALUE (bit 12) |
| leg_count | UInt16 | number of legs rows of this tx; invariant I19 | `DEC:267,300-304,323` | TXR, TXF, `version_probe` (`sum(leg_count)`) | yes (fold guard `FOLD/mod.rs:2160-2164`, `torn_txs` `ROWS:2142-2185`) | count of legs rows of the same key |
| class | Enum8 | transaction class (`MODEL:341-354`): 0 unknown (`unexplained = R`), 1 trade (SOL or stable quoted buy/sell), 2 token_swap (position legs both ways), 3 transfer, 4 airdrop, 5 fee_only, 6 failed, 7 conversion (stables move opposite to R), 8 lp, 9 mint_burn. Table at `DOC:899-916` | `DEC:328` | TXR, TXF | yes (`FOLD/events.rs:643,677,958`, `intent.rs:216`, `quoted.rs:54`) | none |
| venue | LowCardinality(String) | one of 18 venue strings (`MODEL:493-559`, `VENUE_VOCAB`), else `unknown`; chosen by `tx_venue` (`DEC:2409-2434`) | `DEC:245,329` | TXR, TXF | yes (`FOLD/intent.rs:182`); output in activity (`API/activity.rs:300`) | none |
| programs | Array(LowCardinality(String)) | every program called, deduplicated in call order (`DEC:2437-2447`) | `DEC:246,330` | TXF only; TXR reads it only as the filtered alias `intent_programs` | the filtered list is used (`FOLD/intent.rs:179`); the full list is never read by TXR | body.calls[].program (indexes into keys) |
| flags | UInt64 | bit set, see 2.5 | `DEC:111-204,332` and `PIPE:472` | TXR, TXF | yes (bits listed in 2.5) | class, failed, etc. restate some bits |
| source | Enum8 stream=1, backfill=2, heal=3, rederive=4 | which path wrote the row (`MODEL:312-319`) | `PIPE:1427`, `WALK:1437` | TXR, TXF | carried (fold ignores it; the hot path reads `prov.source` on in-memory rows, `service/events/task.rs:564`) | raw_tx.source, legs.source |
| parser_version | UInt16 | decomposition rules version, `PARSER_VERSION` = 13 (`MODEL:224`) | `PIPE:1428`, `WALK:1438` | TXR, TXF | carried (guards use `ver >> 48`, `ROWS:2005-2020`) | `ver >> 48` |
| cfg_rev | UInt32 | revision of the decomposition config (hash of the config fields, `SvmConfig::compute_rev`, `core/svm/config.rs:4-5,245-262`) | `PIPE:1430`, `WALK:1439` | TXR, TXF | carried; copied to leg provenance by `LegCarried` (`ROWS:345-356`), no consumer found | body of the config is not stored |
| writer_epoch | UInt32 | epoch of the process that wrote it (`writer_epochs`), never part of `ver` (`epoch.rs:10-11`) | `PIPE:1431`, `WALK:1440` | TXR, TXF | carried; copied to leg provenance, no consumer found | gap_log.writer_epoch, armed_log.writer_epoch, watermarks.epoch |
| ver | UInt64 | version, see 0.5 | `PIPE:1426`, `WALK:1441` | TXR, TXF | yes (engine version; torn-write guard `ROWS:2142-2185`; dedupe in the fold `FOLD/mod.rs:1133-1146`; checkpoint rate revision `FOLD/checkpoint.rs:127-147`) | `(parser_version << 48) \| seq48` |
| is_deleted | UInt8 DEFAULT 0 | 1 = tombstone (R9) | `ROWS:660` (0), tombstones set 1 (`ROWS:2232-2330`) | `span_audit_rows`, `wallet_created_mints` (WHERE `is_deleted = 0`), TXF | yes | none |
| recorded_at | DateTime64(3,'UTC') DEFAULT now64(3) | server insert time | DEFAULT | `version_probe` only (`max(recorded_at)`) | yes, one use: ledger version (`LedgerVersion.max_recorded_at_ms`, `STORE:552-560`), also stored as `wallet_card.ledger_max_recorded_at_ms` | none |
| transfer_counterparty | String DEFAULT '' | the one system-program peer of a SOL-only transfer (sender if W received, recipient if W sent), or the program/outer signer when inferred (flag PEER_INFERRED), `''` unknown (`D2`, `DEC:187-195`) | `DEC:187-195`, `ROWS:663` | TXR, TXF | yes (`FOLD/mod.rs:197-203` funding sender, `intent.rs:221-222`); also activity feed | legs.counterparty on a transfer's money legs |
| created_mints | Array(String) DEFAULT [] | mints W created in this tx (Tier A launchpad creates, `D3`, `core/svm/create.rs`), sorted, each once | `DEC:81,331` | TXF; `wallet_created_mints` (`arrayJoin`, `notEmpty`) | yes for the created-mints route only; TXR never reads it | none |

### 2.5 `flags` UInt64 bits (`FLAGS:14-70`)

| bit | name | meaning (exact comment) | consumer |
|---|---|---|---|
| 0 | UNEXPLAINED | `unexplained != 0`: the lamport residual matched no class row | `FOLD/events.rs:741-743` (confidence) |
| 1 | RESIDUAL_SIGN | R had the wrong sign for every class row (class `unknown`) | `FOLD/events.rs:743` |
| 2 | FEE_SPLIT | The fee was split into base and priority parts | none found |
| 3 | MULTI_SPLIT | Several legs per side and no measured split | `FOLD/events.rs:747` |
| 4 | V_UNKNOWN | The swap value is unknown (no measurable hop) | `FOLD/events.rs:747`, cleared at `quoted.rs:193` |
| 5 | CFG_TREASURY_MISSING | `WT_TREASURY_SHARD_ADDRESSES` unset: our platform fees cannot be named | none (metric only) |
| 6 | AMOUNT_OVERFLOW | An amount did not fit the storage type (EVM only; quarantined) | `FOLD/events.rs:753` |
| 7 | DECIMALS_CONFLICT | Pre and post balances disagreed about a mint's decimals | `FOLD/events.rs:760` |
| 8 | TIME_INTERPOLATED | The block time was interpolated from a neighbouring `blocks_meta` | set at `PIPE:472`; no consumer found |
| 9 | LP_RECOGNIZED | A directory recognised an LP instruction (class `lp`) | none found |
| 10 | FAILED_TX | The transaction failed on chain (fee only) | none found (class and `failed` carry it) |
| 11 | PASSIVE_INFLOW | The wallet is not in the account keys: a passive inflow | `FOLD/mod.rs:2556`, `service/events/hot.rs:541` |
| 12 | UNATTRIBUTED_VALUE | Part of `swap_native` is carried by no leg | `FOLD/events.rs:750` |
| 13 | VIA_TRENCHERS_MANUAL | Our platform fee matches the manual rate (75 bps; convert rate 10 bps) | none (write-time metric `PIPE:1624-1645`) |
| 14 | VIA_TRENCHERS_BOT | Our platform fee matches the bot rate (95 bps) | none (metric) |
| 15 | FEE_RATE_MISMATCH | A fee reached our treasury but matches neither rate | none (metric) |
| 16 | FEE_ON_TYPED_AMOUNT | A buy's fee matched a rate only on a typed amount above the swap input | none (metric) |
| 17 | PEER_INFERRED | `transfer_counterparty` names the program that paid W's SOL, or the outer signer, because no system-program transfer moved it | `FOLD/mod.rs:198`, `intent.rs:218` |

Bits 18..63 are unnamed; `FLAGS:238-260` round-trips them as `bit_<n>`.

### 2.6 `ver` / bookkeeping encoding summary

| column | encoding |
|---|---|
| ver | `(parser_version << 48) \| seq48`, section 0.5 |
| parser_version | u16, equals `ver >> 48` for rows written by the same call (both set from one `Provenance`, `MODEL:561-568`) |
| source | Enum8 codes 1..4 (`MODEL:312-319`) |
| cfg_rev | u32 |
| writer_epoch | u32, from `writer_epochs` (section 14) |
| is_deleted | 0 live, 1 tombstone |

### 2.7 Never read / rarely read

- Never read by any statement: none (every column appears in TXF).
- Read only by TXF (`wallet_tx_full`: tests and round-trip; `tombstone_wallet_tx`: rederive insert): `fee_base`, `fee_priority`, `fee_split_src`, and the full `programs` array.
- Read only by `wallet_created_mints`: `created_mints` (besides TXF).
- Read only by `version_probe`: `recorded_at`.
- Selected by TXR but with no consumer found: `err`, `wrap_delta`, `pf_ours_route`, `pf_other_route`, `source`, `parser_version`, `cfg_rev`, `writer_epoch`; `block_time_src` has an output-only consumer.

### 2.8 Duplication

- height, signature, tx_index, wallet, chain, block_time: also on every legs row of the tx and on the raw_tx row. Code reads wallet_tx values for transaction-level logic and `legs.block_time` for leg-level events (`FOLD/events.rs:976`, `mod.rs:2573`); `stamp_block_time` writes both (`PIPE:473-476`).
- leg_count equals the count of legs rows; wrap_delta equals the sum of wrap legs' `delta_raw`; native_delta = native_post - native_pre; fee_total = fee_base + fee_priority; parser_version = ver >> 48.
- is_fee_payer, is_signer, native_pre, native_post, fee_total, tx_index, block_time are derivable from `raw_tx.body`.
- `wallet_card.native_balance_raw` is the last `native_post`; `wallet_card.last_tx_ms` is a `block_time`; `wallet_card.ledger_*` is the probe over this table.

### 2.9 Type observations

- Every lamport source is u64 (`TX:33-34,38`). The fold converts fee parts back with `u64::try_from` and refuses an overflow (`FOLD/mod.rs:2386-2410`, `FoldError::Overflow("fee stamp")`). UInt128/Int128 is therefore wider than any value the decomposition produces from a Solana transaction; the u128 type exists for the disabled EVM chains (`D1:35-47` carries no comment on why; `AMOUNT_OVERFLOW` flag comment says "EVM only").
- `swap_native`, `transfer_native`, `unexplained`, `unattributed_value`, `native_delta`, `wrap_delta` are signed (`i128`); residual arithmetic is checked and overflow is an error (`MODEL:742-780`).
- `height` is u64; the card version packs a card's applied height into 40 bits and refuses larger (`CC:253-290`, `HEIGHT_BITS` 40).
- `tx_index` u32 with 4294967295 unknown; the card version packs it in 32 bits unchanged.
- `block_time` is i64 ms (`ROWS:751`), DateTime64(3); 0 = unknown.
- `leg_count` u16: a decomposition with more than 65,535 legs is `Malformed` (`DEC:267-268`).
- `err`, `venue`, `quote_fee_asset`, `transfer_counterparty`: empty string is the None marker (`ROWS:257-276`); `quote_fee_asset` cannot be `''` or `native` for a stable (`ROWS:278-289`).
- `venue` is stored as a free string but read through `Venue::from_vocab_or_unknown` (`ROWS:723,846`), so a value outside the 18-entry vocabulary reads back as `unknown`.
- `class`, `source`, `block_time_src`, `fee_split_src` are Enum8 with codes pinned by a test against `D1` (`MODEL` tests, `code_enum!` `MODEL:233-308`).
- `programs` is `Array(LowCardinality(String))`, `created_mints` is `Array(String)`.
- Strings: wallet, signature, quote_fee_asset, transfer_counterparty are plain String holding base58 text.

---

## 3. wallet_tracker.legs

### 3.1 Grain, DDL, intent

- One row = one asset's balance change of one wallet in one transaction. Key (chain, wallet, height, signature, asset).
- DDL `D1:54-76`, `ALTER` adds `fills` (`D4:12`) and `lp_share_bps` (`D5:11`). Engine `ReplacingMergeTree(ver, is_deleted)`, `PARTITION BY chain`, `ORDER BY (chain, wallet, height, signature, asset)`, `SETTINGS index_granularity = 2048, non_replicated_deduplication_window = 1000`, plus the production 16 GiB merge cap.
- DDL comments, exact: `D1:54` "Truth: one row per (wallet, tx, asset). Identity (chain, wallet, signature, asset)." (the sort key adds `height`, so the engine identity includes height); `D1:66` "-- 'native' | stable mint | '' (no value side)" on `value_asset`; `D1:67` "-- wallet perspective (+ received); known only for a measured value_src" on `value_raw`; `D1:70` "-- vault posts: only with POOL_POST_KNOWN" on `pool_base_post`, `pool_quote_post`.
- `D4` comment: "fills: the pools a trade or swap side leg filled through (LedgerLeg::fills, contract K1 per leg): 1 for a direct swap, N for an N-pool split or multi-hop route. A window's fill counts (what Axiom shows as TXNS) sum it. 0 is not recorded: a leg that is no trade side, or a row written before this file".
- `D5` comment: "lp_share_bps: the share of the position a Meteora DLMM remove withdrew, in basis points (bps_to_remove, 10000 = all; LedgerLeg::lp_share_bps, TRE-7619), on each lp_out leg of that withdrawal. 0 is not recorded".
- A leg exists only for a mint whose W accounts changed, opened or closed (`DEC:1074-1076`: "a mint whose accounts only appear, unchanged and neither opened nor closed, is a reference and gets no leg"). A failed tx has no legs (`DEC:121-124`). An NFT leg (0 decimals, balance 1) outside an LP instruction is dropped (`DEC:163-176`, PARSER_VERSION 9, `MODEL:196-207`).

### 3.2 Who writes

Writer: `decompose` -> `LegDraft::into_leg` (`DEC:974-1023`) -> `LegRow::from_leg` (`ROWS:410-488`) -> insert `CH:1562`, `INSERT_LEGS` `CQ:1462` (token dedup). Legs go before wallet_tx in the same batch (`CH:1562-1566`). Walker: `WALK:1425-1450`. Tombstones: `INSERT_LEG_TOMBSTONES` `CQ:1481`, `CH:1564`. The DLMM native leg is added after the leg-value check by `book_dlmm_lp` (`DEC:300-306`, `DEC:424-455`).

### 3.3 Who reads

LGR (fold and activity: `fold_legs`, `fold_legs_capped`, `fold_legs_page`, `fold_legs_tail`, `activity_legs`), LGFEED (`feed_legs`), LGF (`legs_full`, `tombstone_legs`), `fold_page_leg_rows` (`CQ:382`, `count()` with a `height` range). The read guard (`ROWS:1985-2012`, `attach_legs`) drops a leg whose tx row was not read and a leg with `ver >> 48` below its tx row's parser version; `torn_txs` (`ROWS:2142-2185`) compares each leg's `ver` with its tx row's. The leg read row carries `LegCarried` (`cfg_rev`, `writer_epoch`) from the tx row because legs has neither column (`ROWS:340-357`).

### 3.4 Column table

LGR omits: chain, wallet (filters), token_program, accounts_opened, accounts_closed, pool, pool_base_post, pool_quote_post, is_deleted, recorded_at (`ROWS:860-868` comment: "Not read, so neutral in the LedgerLeg it becomes: token_program (none), accounts_opened, accounts_closed (0) and pool (None; flags keeps the stored POOL_POST_KNOWN bit)"). So in the fold `leg.pool` is always `None`.

| column | type | meaning | set by | read by | needed? | duplicated where |
|---|---|---|---|---|---|---|
| chain | LowCardinality(String) | `solana` | `DEC:993` | WHERE of all legs statements | yes | every table |
| wallet | String | base58 address of W | `DEC:994` | WHERE; LGFEED output | yes | wallet_tx.wallet |
| height | UInt64 | slot of the tx | `DEC:995` | LGR, LGF, `fold_page_leg_rows` | yes (order key, page range) | wallet_tx.height |
| tx_index | UInt32 DEFAULT 4294967295 | index in block, 4294967295 unknown | `DEC:996` | LGR, LGF | yes (order key) | wallet_tx.tx_index |
| signature | String | base58 tx signature | `DEC:997` | LGR, LGF | yes (join to tx in `attach_legs`, `ROWS:2005-2020`) | wallet_tx.signature |
| asset | String | token mint (base58) of the leg, or the literal `native` for a DLMM native-coin leg (`NATIVE_ASSET`, `MODEL:226`, `DEC:445`) | `DEC:998` | LGR, LGF | yes (key, `OrderKey`) | none |
| asset_kind | Enum8 fungible=1, native=2, perp=3 DEFAULT 'fungible' | `fungible` for every draft leg (`DEC:999`); `native` only the DLMM LP SOL leg (`DEC:445`); `perp` is reserved and never produced (`MODEL:357-365`) | `DEC:999,445` | LGR, LGF | yes (`FOLD/mod.rs:2565`, `lp_pool.rs:205`) | none |
| token_program | Enum8 none=0, spl=1, t22=2 | token program of W's accounts of the mint (Token or Token-2022) | `DEC:1000` | LGF only | never read by LGR; the read row sets `TokenProgram::None` (`ROWS:914`) | none |
| role | Enum8 position=1, quote=2, wrap=3 | position = an investment; quote = a stable (money); wrap = wSOL (money). Never a position for quote or wrap (`MODEL:375-384`) | `DEC:1001` (`DEC:1077-1081`) | LGR, LGF | yes (`FOLD/trades.rs:48`, `events.rs:647,656,684`, `mod.rs:2561-2575`, `intent.rs:191,231`) | none |
| kind | Enum8 (`MODEL:385-404`) unknown=0, buy=1, sell=2, swap_in=3, swap_out=4, transfer_in=5, transfer_out=6, airdrop=7, mint=8, burn=9, lp_in=10, lp_out=11, conversion=12 | the class table's kind of the leg. Comment: "airdrop and mint are costless, transfer_in is unbased (doc 8.2)" | `DEC:1002` (set by `classify`, `DOC:899-916`) | LGR, LGF | yes (`FOLD/trades.rs:51`, `events.rs:572,886`, `mod.rs:656,993`, `intent.rs:193`) | none |
| leg_index | UInt16 | dense index of the leg inside (tx, wallet), assets sorted by mint ascending (`MODEL:890` "feeds the copy wire"; `Decomposition::check_shape`, `MODEL:967`) | `DEC:1003` | LGR, LGF | output-only: activity sorts legs by it (`API/activity.rs:289`); hot checkpoint tie-break sort (`service/events/ckpt.rs:675`); the fold does not read it | position in the asset-sorted list |
| delta_raw | Int128 | W's net change of the mint in raw token units: `sum(post) - sum(pre)` over W's accounts of the mint (`DEC:1072-1073`); negative = sent | `DEC:1004` | LGR, LGF | yes (`FOLD/events.rs:570,648,833`, `intent.rs:194,211,244`) | derivable from pre/post observed |
| decimals | UInt8 | token decimals taken from the tx's own pre and post token balances; two different values in one tx quarantine the tx (`DEC:1063-1068`) | `DEC:1005` | LGR, LGF | yes (`FOLD/events.rs:657,981`, `mod.rs:1710,2571`) | none |
| decimals_src | Enum8 unknown=0, tx_meta=1, conflict=2, token_meta=3 | where the decimals came from. The writer sets `tx_meta` for every leg (`DEC:1006`); the other three values are never constructed in the writer path (no `DecimalsSrc::Conflict/Unknown/TokenMeta` construction found outside tests) | `DEC:1006` | LGR, LGF | yes (`FOLD/events.rs:765`, confidence reason; activity decides if decimals are shown `API/activity.rs:150,229`) | flag DECIMALS_CONFLICT (bit 3) |
| pre_observed_raw | UInt128 | sum of the pre-tx balances of W's accounts of the mint that the tx lists (accounts the tx did not touch are not counted) | `DEC:1007` | LGR, LGF | yes, two uses: `UnreadBalances` (`API/pnl.rs:386-394`) and the activity lifecycle (`API/activity.rs:83-100`) | none (aggregate of body.pre_tokens) |
| post_observed_raw | UInt128 | the same after the tx | `DEC:1008` | LGR, LGF | yes (`FOLD/mod.rs:2562,2572` wrapped and stable balances; `API/pnl.rs:393`; activity lifecycle) | body.post_tokens aggregate |
| accounts_opened | UInt8 | W's token accounts of the mint present post but not pre, clamped to 255 (`DEC:1009,1070`) | `DEC:1009` | LGF only | never read by LGR (read row sets 0) | none |
| accounts_closed | UInt8 | accounts present pre but not post, clamped to 255 (`DEC:1010,1071`) | `DEC:1010` | LGF only | never read by LGR | none |
| value_asset | LowCardinality(String) | unit of `value_raw` and `route_fee_raw`: `''` no value side, `native` lamports, or a stable mint (`D1:66`, `ROWS:278-289`; stables listed in `core/svm/config.rs:14-30`: USDC, USDT, USD1, wSOL) | `DEC:1011` | LGR, LGF | yes (`FOLD/events.rs:571,587,605,684,718`, `intent.rs:102`, `mod.rs:2446`) | repeated on every priced leg of a tx; `wallet_tx.quote_fee_asset` for fee side |
| value_raw | Int128 DEFAULT 0 | the leg's value in `value_asset` raw units from W's side, + received, - paid; meaningful only when `value_src` is measured, else 0 (`D1:67`, `ROWS:410-424`, `MODEL:946-952`) | `DEC:1012` | LGR, LGF | yes (via `leg.value()`: `FOLD/events.rs:571,649`, `intent.rs:104,195`) | none |
| value_src | Enum8 none=0, exact_single=1, route_flow=2, per_ix=3, unknown=4, market=5 | the value ladder rung (`MODEL:415-436`): none and unknown = value unknown (A7 marker); exact_single, route_flow, market = measured; `per_ix` is reserved and never produced (no producer found); market = a token-swap side priced by the other side's pool flow (TRE-7604) | `DEC:1013` | LGR, LGF | yes (`is_measured()` gates `value_raw`, `ROWS:411,526,926`; `FOLD/intent.rs:196`, `quoted.rs:63,190`); output in activity (`API/activity.rs:155`) | flag VALUE_UNKNOWN (bit 0) when unknown |
| route_fee_raw | UInt128 DEFAULT 0 | fee taken inside the route from non-W accounts, in `value_asset` units: gross add-back (`MODEL:907-908`) | `DEC:1014` | LGR, LGF | yes (`FOLD/mod.rs:2446-2449`, `events.rs:578-603,649`) | wallet_tx.pf_ours_route + pf_other_route (tx level) |
| counterparty | String | `''` none. For transfer legs the one owner that sent or received the mint (`DOC:918-925`); for a Meteora DLMM LP leg the pair (parser 12, `MODEL:215-218`) | `DEC:1015` | LGR, LGF | yes (`FOLD/mod.rs:994`, `events.rs:982`, `intent.rs:200,212`, `lp_pool.rs:251-255`); output in activity (`API/activity.rs:157`) | wallet_tx.transfer_counterparty for SOL transfers |
| pool | String | address of the counterparty pool group a `route_flow` leg was measured against, `''` none (`PoolObs.address`, `MODEL:799-803`) | `DEC:1016` | LGF only | never read by LGR (read row: `pool: None`); `lp_pool.rs:245-251` tests `leg.pool` and therefore sees `None` on a read leg | none |
| pool_base_post | UInt128 DEFAULT 0 | post-tx balance of the pool's base vault; meaningful only with flag POOL_POST_KNOWN (`D1:70`) | `DEC:1016` | LGF only | never read by LGR | none |
| pool_quote_post | UInt128 DEFAULT 0 | the quote vault, same rule | `DEC:1016` | LGF only | never read by LGR | none |
| flags | UInt32 | bits, see 3.5 | `DEC:1017` plus `ROWS:427-446` (POOL_POST_KNOWN is owned by the row: set exactly when pool posts exist) | LGR, LGF | yes for 2 bits (3.5) | none |
| source | Enum8 stream=1, backfill=2, heal=3, rederive=4 | writer path | `PIPE:1427`, `WALK:1437` | LGR, LGF | carried | wallet_tx.source (same `Provenance`) |
| parser_version | UInt16 | `PARSER_VERSION` of the decomposition | `PIPE:1428`, `WALK:1438` | LGR, LGF | carried (the guard uses `ver >> 48`) | `ver >> 48` |
| ver | UInt64 | version, section 0.5; equals the tx row's `ver` for one write ("Every write gives a transaction's row and legs one ver", `ROWS:2133-2141`) | `PIPE:1426`, `WALK:1441` | LGR, LGF | yes (engine version, read guard, torn check, checkpoint rev `FOLD/checkpoint.rs:127`) | wallet_tx.ver |
| is_deleted | UInt8 DEFAULT 0 | 1 = tombstone | `ROWS:487` (0); tombstones 1 | LGF only; ReplacingMergeTree drops deleted rows under FINAL | yes (engine) | none |
| block_time | DateTime64(3,'UTC') | unix ms of the tx; same value as wallet_tx.block_time (`DEC:1018` with `block_time_ms`, restamped by `stamp_block_time`, `PIPE:473-476`) | `DEC:1018` | LGR, LGF | yes (`FOLD/events.rs:976`, `mod.rs:2573`) | wallet_tx.block_time, raw_tx.block_time |
| recorded_at | DateTime64(3,'UTC') DEFAULT now64(3) | server insert time | DEFAULT | never selected | never read | none |
| fills | UInt16 DEFAULT 0 | pools filled through (D4 comment above); 0 = not recorded | `DEC:1020` | LGR, LGF | yes (`FOLD/trades.rs:232`, `events.rs:885`, `windows.rs:197`, `buckets.rs:335`) | none |
| lp_share_bps | UInt16 DEFAULT 0 | share of a DLMM position withdrawn, 0..10000 bps, on `lp_out` legs; 0 = none (`rows::lp_share_of`, `ROWS:360-362`) | `DEC:1021`, `book_dlmm_lp` | LGR, LGF | yes (`FOLD/lp_pool.rs:495`) | none |

### 3.5 `flags` UInt32 bits (`FLAGS:73-100`)

| bit | name | meaning (exact comment) | consumer |
|---|---|---|---|
| 0 | VALUE_UNKNOWN | The leg's value is unknown (stored `value_raw` is a 0 marker) | none found (value_src carries it) |
| 1 | STABLE_PARITY | A stable valued at $1.00 parity (ASSUMPTION, flagged) | none found |
| 2 | ROUTE_FEE | `route_fee_raw` is non-zero (gross add-back of a fee taken in the route) | none found |
| 3 | DECIMALS_CONFLICT | Pre and post balances disagreed about this mint's decimals | `FOLD/events.rs:763` |
| 4 | AMOUNT_OVERFLOW | An amount did not fit the storage type | `FOLD/events.rs:756`, `quoted.rs:63` |
| 5 | TOUCHED_ONLY | The account was touched but its amount did not change | none found |
| 6 | PER_SIDE_VALUE | A token-swap side valued from its own pool group | none found |
| 7 | POOL_POST_KNOWN | `pool_base_post` / `pool_quote_post` hold measured vault balances (amendment A7) | `ROWS:496-504` into_leg only (reads back `pool_base_post` into `PoolPost`; the fold read row has no pool columns) |

### 3.6 Never read / rarely read

- Never read by any statement: `recorded_at`.
- Read only by LGF (`legs_full`: tests and round trip; `tombstone_legs`: the rederive insert, to resend a stored row with `is_deleted = 1`): `token_program`, `accounts_opened`, `accounts_closed`, `pool`, `pool_base_post`, `pool_quote_post`, `is_deleted`.
- Selected by LGR with no decision consumer: `source`, `parser_version`; `leg_index` is output-only.

### 3.7 Duplication

- chain, wallet, height, tx_index, signature repeat wallet_tx's key; block_time, source, parser_version, ver repeat wallet_tx's values of the same write. The fold takes wallet_tx for transaction logic and legs for leg logic; `attach_legs` joins on `signature` only (`ROWS:2005-2020`).
- `pre_observed_raw`/`post_observed_raw`/`delta_raw` are one relation: `delta = post - pre` for the accounts listed (`DEC:1072-1073`).
- `wallet_tx.leg_count` is the count of these rows; `wallet_tx.wrap_delta` is the sum of `delta_raw` of role wrap legs.
- value_asset repeats across the position legs of one tx (`tx_value_asset`, `FOLD/events.rs:731`).

### 3.8 Type observations

- Source values are SPL amounts, u64 by protocol (`TX:76`); `pre/post_observed_raw` are sums over W's accounts of one mint (u128 in Rust), so they can exceed u64 only by summing many accounts; `delta_raw` is the difference as i128 (`DEC:1072-1073`, `i128::try_from(..).unwrap_or(i128::MAX)`).
- `value_raw` holds either lamports or stable raw units depending on `value_asset`; both fit i128; the fold converts with checked arithmetic.
- `leg_index` u16, assigned by enumerate with `u16::try_from(position).unwrap_or(u16::MAX)` (`DEC:261`); `leg_count` over 65,535 is `Malformed`.
- `accounts_opened`/`accounts_closed` clamp at 255 (`DEC:1009-1010`).
- `decimals` u8 (token decimals), 9 for the DLMM native leg (`LAMPORT_DECIMALS`, `DEC:344,455`).
- `asset` is base58 text (or `native`); `value_asset` is LowCardinality over a small set (`''`, `native`, 3 stable mints, wSOL); `counterparty` and `pool` are base58 text with `''` as None (`ROWS:257-276`, `ROWS:257-276,427-446`).
- `flags` uses 8 of 32 bits.
- `fills` is stamped only on trade-side legs; `lp_share_bps` only on DLMM `lp_out`.
- DateTime precision: ms, produced from i64 ms.

---

## 4. wallet_tracker.wallet_card

### 4.1 Grain, DDL, intent

- One row = one stored version of a card head for (chain, wallet, method). `method` is `wac` or `fifo` (`CostMethod::as_str`, `FOLD/mod.rs:217-222`). After merges one row per key; before, several versions.
- DDL `D6:28-40`; later `ADD COLUMN` in `D7:33` (`has_buckets`), `D9:14-15` (`aggregates_known`, `aggregates`), `D11:13-14` (`ckpt_known`, `ckpt`). Engine `ReplacingMergeTree(ver)`, `ORDER BY (chain, wallet, method)`, no partition, `SETTINGS non_replicated_deduplication_window = 1000` (production adds default `index_granularity = 8192`).
- DDL comments, exact (`D6:6-26`): "the stored wallet card (TRE-7946, until now Postgres wallet_card + pos_state) in ClickHouse, behind the CardStore trait". "There is no compare-and-set: the store reads the head FINAL, runs the same guards as Postgres (card_store::accepts, advances, mark_stale, folded_from_an_older_ledger) and writes only when the new row wins." "The version is one UInt256, ver, that the server computes from the two UInt128 halves the store writes (ver_hi * 2^128 + ver_lo; the client never sends a UInt256). ver_hi packs fold_version 16 bits, height 40, tx_index 32, ledger_txs 40; ver_lo packs writer 1, ledger_max_recorded_at_ms 43, ledger_rows 40, bump 44 (card_ch::Ver). Every write is strictly above the head it read (bump + 1, a stale row bump + 2), so an older revision or an older ledger never wins FINAL and a rewrite at one revision never reuses its ver." "a head names its position slot (0 or 1), the base (write_id of the whole card that started the set) and base_ver (that card's ver). A whole card writes all its positions into the OTHER slot under a new base, then the head; an advance writes its positions into the head's slot and base, then the head." "Coverage lives in its own table, so a coverage write never rewrites a head. Unknown is a marker, never a Nullable (A7). write_id names one write, so two distinct writes with equal rows never share an insert_deduplication_token, while a resend of one block does."
- `D9` comment: "The text rides in the head row, so it shares the head's version, slot and base: the head guards and fences decide it, no fence of its own." `D11` repeats this for `ckpt`.
- `CC:1-98` (module docs) gives the read rules: a card is served only when no row of its slot is newer than the head (own base) or at or above `base_ver` (another base).
- Why no partition, no TTL and a key without `slot`: `CC:365-371` ("`wallet_card` is a `ReplacingMergeTree(ver)` with no `is_deleted`, no TTL and no DELETE, so a row of the key exists exactly when a head does").

### 4.2 Who writes

`ChCardStore::write` (`CC:2278`) dispatches `write_full` (`CC:1237-1377`, whole card, other slot, new base), `write_advance` (`CC:1427`, same slot and base), `write_stale` (`CC:1219`, invalidation), `write_head` (`CC:1198`). Row built by `head_row` (`CC:869-927`); insert `INSERT_CARD_HEADS` (`CC:495`, token dedup). Roles: writer (hot advance, invalidate, seed), walker (whole card, rebuild lane), api (fold card, `CardSink` `API/card_summary.rs:860`).

### 4.3 Who reads

`card_heads` (`CC:349`): every column but `ver` (the server column; the halves are selected). `card_head_exists` (`CC:372`): `count()` by key, no FINAL. Reads call `stored_of` (`CC:801-855`) which maps a row to `CardHead`, `CardFigures`, slot, base, `base_ver`, `ver`, has_buckets, recorded_ms.

### 4.4 Column table

| column | type | meaning | set by | read by | needed? | duplicated where |
|---|---|---|---|---|---|---|
| chain | LowCardinality(String) | `solana` | `CC:876` | card_heads, card_head_exists (WHERE) | yes | all tables |
| wallet | String | base58 wallet | `CC:877` | same | yes | all tables |
| method | LowCardinality(String) | cost method `wac` or `fifo` | `CC:878` | same (`card_heads` with `method` `''` reads both) | yes | pos_state.method, wallet_bucket.method, pos_ckpt.method |
| fold_version | UInt16 | `FOLD_VERSION` of the fold that wrote the card (16 at 7541a10fc9, `FOLD/mod.rs:166`); top 16 bits of `ver_hi` | `CC:879` | card_heads | yes (`accepts` guard `CS:607-640`; read serves only the current fold version) | `ver_hi >> 112` |
| height | UInt64 | slot of the card's applied key: the newest applied tx (`CardHead.applied`, `CS:230-250`); 0 for an empty fold | `CC:880` | card_heads | yes (guard order, `ver_hi` bits 72..111) | `ver_hi`, ckpt JSON `applied_through` |
| tx_index | UInt32 | tx index of the applied key; 4294967295 unknown | `CC:881` | card_heads | yes | `ver_hi` bits 40..71, ckpt JSON |
| signature | String | signature of the applied key (not part of `ver`: two txs of one block with unknown index tie, `CC:233-236`) | `CC:882` | card_heads | yes (`CardKey` order) | ckpt JSON `applied_through` |
| ledger_txs | UInt64 | transactions the card folded; with the applied key, its revision (`FullCard.txs`, `CS:335`) | `CC:883` | card_heads | yes (`accepts`: at the same key the card with more txs wins) | `ver_hi` low 40 bits; `aggregates.txs` |
| writer | LowCardinality(String) | `fold` = an API process's read fold, `hot` = the writer's hot state (`CardWriter`, `CS:206-228`) | `CC:884` | card_heads; parsed by `stored_of` (`CC:802-803`) | yes (`accepts`: a hot write never replaces a fold card at the same count; top bit of `ver_lo`) | `ver_lo` bit 127 |
| stale | UInt8 | 1 = the head can no longer be vouched for (an invalidation) | `CC:885` | card_heads | yes (every read refuses a stale head) | none |
| floor_known | UInt8 | marker: 1 when the floor columns hold a value | `CC:886` | card_heads | yes | none |
| floor_height | UInt64 | while stale: height of the revision a whole card must reach to replace the head (`mark_stale`, `CS:671-680`) | `CC:887` | card_heads | yes | wallet_card_pending.floor_height (a separate concept: a pending tx floor) |
| floor_tx_index | UInt32 | tx index of that floor | `CC:888` | card_heads | yes | wallet_card_pending |
| floor_signature | String | signature of that floor | `CC:889` | card_heads | yes | wallet_card_pending |
| floor_txs | UInt64 | tx count of that floor | `CC:893` | card_heads | yes | wallet_card_pending |
| usd_final | UInt8 | "A fold with final rates: its USD is final" (`CardFigures`, `CS:309-311`) | `CC:894` | card_heads | yes (`CS:865-866`, `CC:1522`) | none |
| complete | UInt8 | `pnl_confidence` complete | `CC:895` | card_heads | output-only (`API/monitor.rs:446`) | `aggregates.confidence_complete` |
| native_balance_known | UInt8 | marker for `native_balance_raw` | `CC:896` | card_heads | yes (marker) | none |
| native_balance_raw | UInt128 | lamports: the card summary's native balance (the fold's last `native_post`, `CardSummary::native_balance_raw`) | `CC:897` | card_heads | output-only (`API/monitor.rs:456`) | wallet_tx.native_post (last), `aggregates.balances` |
| last_tx_known | UInt8 | marker for `last_tx_ms` | `CC:898` | card_heads | yes (marker) | none |
| last_tx_ms | Int64 | ms of the newest dated tx | `CC:899` | card_heads | yes (`CS:1482` max on advance, `API/card_read.rs:215`, monitor) | wallet_tx.block_time (max), ckpt JSON `last_tx_ms` |
| undated_txs | UInt32 | txs without a block time among the folded txs | `CC:900` | card_heads | output-only/yes (`API/pnl.rs:1724,1881` withholds when > 0; `API/monitor.rs:620`) | count of wallet_tx rows with block_time 0 |
| ledger_known | UInt8 | marker: 1 when the card was folded from a known ledger (a fold), 0 for a hot write | `CC:901` | card_heads | yes | none |
| ledger_rows | UInt64 | `version_probe.count()` at fold time (`LedgerVersion.rows`, `STORE:552-560`) | `CC:902` | card_heads | yes (`folded_from_an_older_ledger`, `CS:652-667`) | wallet_tx row count |
| ledger_max_recorded_at_ms | Int64 | `max(wallet_tx.recorded_at)` at fold time, ms; negative counts as 0 in the rank (`CC:253-290`) | `CC:903` | card_heads | yes (same guard, `ver_lo` bits 84..126) | wallet_tx.recorded_at (max) |
| ledger_legs | UInt64 | `sum(wallet_tx.leg_count)` at fold time (the probe's `n_legs`) | `CC:904` | card_heads | output-only (`as_of` in `API/monitor.rs:451`, `LedgerVersion.legs` sizes the fold permit, `STORE:556-559`) | legs row count |
| rate_known | UInt8 | marker for the rate epoch | `CC:905` | card_heads | yes | none |
| rate_boot | Int64 | which process computed the card's USD: pid and boot time mixed to 63 bits (`BOOT`, `CS:272-290`); -1 = `AT_WRITE`, a card whose USD the writer computed at write time from its own rate book, so every reader may serve it (`CS:286-296`) | `CC:906` | card_heads | yes (`CS:865-866`, `CC:1522`) | none |
| rate_generation | Int64 | the fold cache generation of that process (moved by every reprice) | `CC:907` | card_heads | yes (`API/pnl.rs:1869` `rate_book_version`) | none |
| rated | UInt8 | "The ledger has a stable-valued leg, whose native amounts the fold derived from a rate: another rate book changes those native amounts too. Never set by a hot write" (`CardFigures`, `CS:320-326`) | `CC:908` | card_heads | yes (`CS:869`) | none |
| slot | UInt8 | 0 or 1: the position slot the head names; a whole card writes the OTHER slot (`CC:1260`: `1 - stored.slot`) | `CC:909` | card_heads | yes (read rule 1 and 2) | pos_state.slot, wallet_bucket.slot, pos_ckpt.slot |
| base | UInt64 | `write_id` of the whole card that started the position set (`CC:1262-1268`) | `CC:910` | card_heads | yes | pos_state.base, wallet_bucket.base, pos_ckpt.base |
| base_ver_hi | UInt128 | high half of that whole card's version | `CC:911` | card_heads | yes (read rule 2: a row of another base at or above `base_ver` blocks the read, `CC:1041-1048`) | `ver_hi` of the base write |
| base_ver_lo | UInt128 | low half | `CC:912` | card_heads | yes | `ver_lo` of the base write |
| write_id | UInt64 | process-unique id of this write: boot nanos rotated and xored with the pid, plus a counter (`CC:304-317`); keeps the dedup token of two distinct writes apart | `CC:913` | card_heads selects it | carried (`stored_of` does not read it) | pos_state.write_id of the same write |
| ver_hi | UInt128 | high half of the version (bit layout in the DDL comment above and `CC:131-170`): fold_version 16, height 40, tx_index 32, ledger_txs 40 | `CC:914` | card_heads | yes (version; guard `Ver`) | fold_version, height, tx_index, ledger_txs |
| ver_lo | UInt128 | low half: writer 1, ledger_max_recorded_at_ms 43, ledger_rows 40, bump 44 | `CC:915` | card_heads | yes | writer, ledger_max_recorded_at_ms, ledger_rows |
| ver | UInt256 DEFAULT `ver_hi * 2^128 + ver_lo` | server-computed engine version column; the client never sends it | server DEFAULT (`D6:37`) | never selected (halves are); used by the engine and by `argMax(.., ver)` in pos_state statements, not here | yes (engine) | ver_hi, ver_lo |
| recorded_at | DateTime64(3,'UTC') | the card's `updated_at` in ms, sent by the row instead of the DEFAULT: the writer's clock when a whole card's fold STARTED (`FullCard.folded_at_ms`), the write's clock for an advance or a stale head (`ROWS:1648-1656`, `CC:916-918`) | `CC:918` | card_heads | yes (`recorded_ms` in `misses_pending`, `CC:857-863`) | none |
| has_buckets | UInt8 DEFAULT 0 | the head's lineage has `wallet_bucket` rows (`D7:20-22`; 0 for a seed card or a head written before the file) | `CC:919` | card_heads | yes (`CC:1508-1513,2543`) | none |
| aggregates_known | UInt8 DEFAULT 0 | 1 when `aggregates` holds the card's `CardAggregates`; 0 = unknown | `CC:920` | card_heads | yes (marker) | none |
| aggregates | String DEFAULT '' | JSON of `CardAggregates` (section 4.5), `''` when unknown | `CC:921` | card_heads | yes (`API/card_read.rs:443-451`, `FOLD/report.rs:735-900,3762-3964`) | totals partly repeated in pos_state rows and wallet_bucket |
| ckpt_known | UInt8 DEFAULT 0 | 1 = the head is a checkpoint lineage | `CC:922` | card_heads | yes (marker) | none |
| ckpt | String DEFAULT '' | JSON of `WalletCkpt` (section 4.6); a delta advance splices the touched asset rows under the key `store_delta` (`CC:735-741`, `CC:1834-1858`) | `CC:923` | card_heads | yes (`CC:1904-1960` wallet_ckpt_of, `service/events/ckpt.rs`) | `applied_through`, `last_tx_ms`, chain, wallet repeat head columns |

### 4.5 `aggregates` JSON: `CardAggregates` (`FOLD/report.rs:513-560`, `AGGREGATES_VERSION` 3)

| field | type | meaning | consumer |
|---|---|---|---|
| version | u16 | 3; another version reads as unknown and the endpoint folds (`CC:773-779`) | `report.rs:807,874,3762` |
| position_total | u32 | every position of the fold | `API/pnl.rs:2002`, `report.rs:842,3763` |
| open_positions | u32 | positions in state `Open` | `report.rs:831` |
| held_positions | u32 | positions that hold a unit; a read must value exactly this many rows | `API/card_read.rs:451`, `report.rs:757` |
| wins, losses, breakeven, unscored | u32 | closed episodes by outcome | `report.rs:827-830` |
| txs | u32 | transactions folded | `report.rs:832` |
| fees | FeeTotals | fee sums (network, tip, platform, venue, rent, route, quote) | `report.rs:834` |
| rent_locked_native | i128 (decimal string) | W-owned rent balance, never PnL | `report.rs:835` |
| confidence_complete, reasons | bool, Vec<ConfidenceReason> | confidence and why not | `report.rs:837-838` |
| rate_src | RateSrcCounts | rate source counts | `report.rs:839` |
| native_decimals | u8 | chain decimals used by valuations | `report.rs:768,890,3882` |
| wallet | WalletScalars | wallet-level scalars | `report.rs:772` (`acc.finish`) |
| closed | LinesAcc | sums of the mark-free positions | `report.rs:760` |
| balances | WalletBalances | tradeable native, wSOL, stables, funding source and time (v2) | `report.rs:3940` |
| txns | TxnCounts | transaction counts for the Axiom view (v3) | `report.rs:3941,3964` |

All top-level fields are consumed.

### 4.6 `ckpt` JSON: `WalletCkpt` (`FOLD/wallet_ckpt.rs:71-98`, `WALLET_CKPT_VERSION` 1)

Fields: `version`, `cfg` (FoldConfig), `parser_version`, `chain`, `wallet`, `applied_through` (OrderKey of the last applied tx), `last_tx_ms`, `recent_signatures` (newest 64 with heights, `CKPT_RECENT_SIGNATURES`), `handoffs` (open intent hand-offs, at most 256), `kept_undated` (bool), `open_basis` (running native basis total), `tally` (CardTally with the aggregates). Readers: `CC:1714-1726` (`CkptHeader`: version, chain, wallet), `CC:1904-1960`, `service/events/ckpt.rs` (step). A stale lineage text is kept as a record (`CC:1244`, TRE-9354).

### 4.7 Never read / rarely read

- Never selected: `ver` (the UInt256 is computed server side and used by the engine).
- Selected with no consumer: `write_id`.
- Rarely read: `card_head_exists` reads only `chain, wallet, method`.

### 4.8 Duplication

- Applied key (height, tx_index, signature) is also in `ckpt.applied_through`, and in the packed `ver_hi`; `fold_version`, `ledger_txs` also in `ver_hi`; `writer`, `ledger_max_recorded_at_ms`, `ledger_rows` also in `ver_lo`.
- `slot`, `base` repeat in every pos_state, pos_ckpt, wallet_bucket row of the lineage; `base_ver_*` equal `ver_*` of the base write.
- `native_balance_raw`, `last_tx_ms`, `undated_txs`, `complete` also appear inside `aggregates` / `ckpt` as part of the wallet scalars INFERRED from `WalletScalars` and `CardTally` (not traced field by field).
- `floor_*` here and in `wallet_card_pending` are different concepts with the same shape (stale floor versus pending tx floor).

### 4.9 Type observations (code guarantees)

- Version packing refuses an out-of-range value (`fits`, `CC:242-250`; `rank`, `CC:253-290`): height < 2^40 (about 13,900 years of 400 ms slots, `CC:131-170`), tx_index u32, ledger_txs < 2^40, ledger_rows < 2^40, `ledger_max_recorded_at_ms` < 2^43 (year 2248; negative counts as 0), fold_version u16, bump < 2^44 and carried into `ver_hi` past the top (`Ver::after`, `CC:223-239`).
- `FENCE_VER` = (u128::MAX, u128::MAX) for lineage fences (`CC:179-181`).
- `native_balance_raw` is u128 in Rust but the source is u64 lamports.
- `rate_boot` is a 63-bit non-negative integer or -1 (`CS:272-296`).
- `slot` is only ever 0 or 1 (`CC:1260`).
- `aggregates` and `ckpt` are JSON text; `aggregates` is a few KB per row (production avg 1.9 KB uncompressed from `columns.tsv`), `ckpt` smaller.

---

## 5. wallet_tracker.pos_state

### 5.1 Grain, DDL, intent

- One row = one position (asset) of one card version set: key (chain, wallet, method, slot, asset); the `base` and `ver` name which write produced it. Also holds lineage fence rows with `asset = '~fence:<base>'`.
- DDL `D6:42-49`. Engine `ReplacingMergeTree(ver)`, `ORDER BY (chain, wallet, method, slot, asset)`, `non_replicated_deduplication_window = 1000`; production `index_granularity = 8192`.
- Intent: `D6:18-27` (slot, base, torn-write rule, quoted in 4.1); `CC:30-98` (fences): "An invalidation fences the lineage of the head it read: with the stale head it writes ONE pos_state row on the head's (slot, base), asset `~fence:<base>` at the top version FENCE_VER. A version says only 'newer', never 'this lineage is wrong'". `D6:6-10` also: "one pos_state row per position of it".
- Report size: `CC:387-390` comment says `report` is "~3.4 KB a row, so a granule is ~10 MB" and explains the two-stage `card_positions` (`CC:382-397`).

### 5.2 Who writes / reads

Writes: `position_row` (`CC:936-957`) from `FullCard.positions` or `AdvanceCard.positions`; `fence_row` (`CC:1055-1070`); `INSERT_CARD_POSITIONS` (`CC:501`). Roles: writer, walker, api. Reads: `card_positions` (`CC:398`, FINAL, PREWHERE key set, `state`, `last_ms`, `report`), `card_position_vers` (`CC:447`, no FINAL: `argMax(ver_hi, ver)` etc.), `ckpt_torn_positions` (`CQ:1382`, no FINAL: `argMax(ver_hi, ver)`, `ver >`), and the in-memory assembly at `CC:2440-2490`.

### 5.3 Column table

| column | type | meaning | set by | read by | needed? | duplicated where |
|---|---|---|---|---|---|---|
| chain | LowCardinality(String) | `solana` | `CC:943` | card_positions, card_position_vers, ckpt_torn_positions (WHERE) | yes | all |
| wallet | String | base58 wallet | `CC:944` | all three | yes | wallet_card.wallet |
| method | LowCardinality(String) | `wac` or `fifo` | `CC:945` | all three | yes | wallet_card.method |
| slot | UInt8 | 0 or 1, the position slot | `CC:946` | all three | yes | wallet_card.slot |
| asset | String | mint base58, or `~fence:<base>` for a lineage fence (`CC:158-172`) | `CC:947` | card_positions (output, `NOT startsWith(asset,'~fence')`), card_position_vers, ckpt_torn_positions | yes | `report.asset` |
| state | LowCardinality(String) | `open`, `closed_exact`, `closed_dust`, `closed_transfer`, `closed_swapped` (`state_text`, `CS:1305-1313`), or `fence` for a fence row (`CC:177`) | `CC:948` | card_positions (WHERE `state = 'open'` and ORDER BY) | yes | `report.state` |
| last_ms | Int64 | ms of the position's last event (`PositionReport.last_ms`); 0 for a fence | `CC:949` | card_positions (WHERE `last_ms >= exited_since_ms`, ORDER BY) | yes | `report.last_ms` |
| report | String | JSON of `PositionReport` (5.4); `''` for a fence | `CC:950` | card_positions | yes (parsed at `CC:2480`) | state, last_ms, asset repeat inside |
| base | UInt64 | `write_id` of the whole card that started the set | `CC:951` | card_positions (set key), card_position_vers (GROUP BY), ckpt_torn_positions (WHERE) | yes | wallet_card.base |
| write_id | UInt64 | id of the write | `CC:952` | card_positions selects it | carried (not used at `CC:2468-2490`) | wallet_card.write_id |
| ver_hi | UInt128 | version high half of the head the row was written for | `CC:953` | card_positions, card_position_vers, ckpt_torn_positions | yes (rules 1 and 2) | wallet_card.ver_hi (same write) |
| ver_lo | UInt128 | low half | `CC:954` | same | yes | wallet_card.ver_lo |
| ver | UInt256 | engine version `ver_hi * 2^128 + ver_lo` | server DEFAULT (`D6:46`) | `card_position_vers` (`argMax(.., ver)`), `ckpt_torn_positions` (`ver >`), `FINAL` | yes | ver_hi, ver_lo |
| recorded_at | DateTime64(3,'UTC') DEFAULT now64(3) | server insert time | DEFAULT | never selected | never read | none |

### 5.4 `report` JSON: `PositionReport` (`FOLD/mod.rs:289-364`)

Top-level fields: `asset`, `decimals`, `qty` (QtyClasses: paid, costless, unbased quantities), `basis` (Removed: remaining basis, paid units only), `realized_gross`, `realized_net` (i128 decimal strings, native raw units), `realized_gross_usd_e6`, `realized_net_usd_e6` (Option, micro-dollars), `realized_unknown` (count of disposals with unknown realized), `costless_proceeds`, `uncovered_proceeds`, `transferred_out_cost`, `fees_native`, `episode_index`, `episode_opened_ms`, `state` (PositionStateTag), `first_ms`, `last_ms`, `buys`, `sells`, `fifo` (Option FifoView: `remaining_backed`, `close_reason`, `epoch`), `native_known`, `flows` (PositionFlows, A13 lifetime flows), `axiom_episodes` (Vec, per-episode Axiom columns), `lp_parked` (omitted when zero), `sale_groups` (Option, "so a card read stamps the Axiom calendar from the row; None is unknown", `FOLD/mod.rs:352-358`), `episode_tally` (Option). Readers: the card read path (`API/card_read.rs`, `FOLD/report.rs` valuations) consumes the whole report to value held positions at the read's marks (`lines_at_marks`); I did not trace each sub-field (not traced).

### 5.5 Never read / rarely read

Never read: `recorded_at`. Carried: `write_id`. `card_positions` reads `report` only for keys chosen by the inner stage.

### 5.6 Duplication

`state`, `last_ms`, `asset` also inside `report` (the columns exist for the SQL filter and ordering). `slot`, `base`, `ver_*` repeat per row of one set (one value per card write).

### 5.7 Type observations

`report` is JSON of 128-bit integers written as decimal strings (`model::dec`), `last_ms` Int64, `state` LowCardinality with 5 values plus `fence`. A fence row carries `report = ''`, `last_ms = 0`, `ver = FENCE_VER` (u128::MAX halves).

---

## 6. wallet_tracker.pos_ckpt

### 6.1 Grain, DDL, intent

- One row = the checkpoint of one (wallet, method, slot, asset) of a checkpoint lineage: the full position after its last tx.
- DDL `D11:26-33`. Engine `ReplacingMergeTree(ver)`, `ORDER BY (chain, wallet, method, slot, asset)`, `SETTINGS index_granularity = 256, non_replicated_deduplication_window = 1000`.
- DDL comment, exact (`D11:16-25`): "pos_ckpt: one row per (wallet, method, slot, asset) of a checkpoint lineage. ckpt is the JSON of core::fold::AssetCkpt (the full position after its last tx), ckpt_version its ASSET_CKPT_VERSION. The rows sit in the slot the head will name, under its base, at the head's version, and the head is written LAST: a lineage cut half way is never current. A read takes the head's slot, errors on any row above the head's version or from another base (store::ch_queries::CKPT_ASSETS). A replayed insert carries its block id (deduplication window), and a rewrite of the same key keeps the highest ver (ReplacingMergeTree), so writing one lineage twice never doubles a row. No TTL: a row lives while its lineage can be the head."
- Why `index_granularity = 256`: not stated. The reads are IN-list point reads of at most 256 assets (`CKPT_ASSETS_MAX`, `CQ:1330`) on one (wallet, slot).

### 6.2 Who writes / reads

Writes: `ckpt_asset_row` (`CC:1865-1881`) in pages of 512 rows (`CKPT_PAGE_ROWS`, `CC:720`) from `write_full` with a lineage (`CC:1330-1346`) and from `advance_ckpt` (delta). Reads: `ckpt_assets` (`CQ:1346`): `count()`, `countIf(ver <= head_ver)`, `argMaxIf(base|ckpt_version|ckpt|ver_hi|ver_lo, ver, ver <= head_ver)`, `argMax(base|ver_hi|ver_lo, ver)`; `ckpt_torn_positions` reads pos_state, not pos_ckpt.

### 6.3 Column table

| column | type | meaning | set by | read by | needed? | duplicated where |
|---|---|---|---|---|---|---|
| chain | LowCardinality(String) | `solana` | `CC:1868` | ckpt_assets (WHERE) | yes | all |
| wallet | String | base58 wallet | `CC:1869` | WHERE | yes | all |
| method | LowCardinality(String) | `wac`/`fifo` | `CC:1870` | WHERE | yes | wallet_card.method |
| slot | UInt8 | slot of the lineage | `CC:1871` | WHERE | yes | wallet_card.slot |
| asset | String | mint base58 | `CC:1872` | WHERE `asset IN {assets}`; output | yes | ckpt JSON `position.asset` |
| base | UInt64 | `write_id` of the whole card of the lineage | `CC:1873` | `argMaxIf(base ..)`, `argMax(base, ver)` | yes (own-lineage test, `CC:2005-2014`) | wallet_card.base |
| write_id | UInt64 | id of the write | `CC:1874` | never selected | never read | wallet_card.write_id |
| ckpt_version | UInt16 | `ASSET_CKPT_VERSION` (1, `FOLD/wallet_ckpt.rs:55`) | `CC:1875` | `argMaxIf(ckpt_version ..)` | yes (`row_version != ASSET_CKPT_VERSION` refuses, `CC:2018-2021`) | `version` inside the ckpt JSON (`AssetCkpt.version`) |
| ckpt | String CODEC(ZSTD(3)) | JSON of `AssetCkpt` (6.4) | `CC:1876` | `argMaxIf(ckpt ..)` | yes | none |
| ver_hi | UInt128 | version of the head the row was written at | `CC:1877` | `argMaxIf(ver_hi ..)`, `argMax(ver_hi, ver)` | yes | wallet_card.ver_hi |
| ver_lo | UInt128 | low half | `CC:1878` | same | yes | wallet_card.ver_lo |
| ver | UInt256 | server computed engine version | DEFAULT (`D11:30`) | used inside `argMax*` and `ver <= head_ver` | yes | ver_hi, ver_lo |
| recorded_at | DateTime64(3,'UTC') DEFAULT now64(3) | server insert time | DEFAULT | never selected | never read | none |

### 6.4 `ckpt` JSON: `AssetCkpt<M>` (`FOLD/wallet_ckpt.rs:128-132`)

Fields: `version` (u16), `through` (OrderKey: height, tx_index, signature, asset of the last tx that wrote the row), `position` (the whole `Position<M>` including the cost-basis state of WAC or FIFO lots). All fields are consumed when the step resumes (`service/events/ckpt.rs`); sub-fields of `Position` not traced.

### 6.5 Never read / rarely read

Never read: `write_id`, `recorded_at`. Read only by `ckpt_assets` (the checkpoint catch-up and prefix check).

### 6.6 Duplication

`ckpt_version` equals the JSON `version`. `asset` equals JSON `position.asset`. `slot`, `base`, `ver_*` are the head's values.

### 6.7 Type observations

`ver_hi/ver_lo` carry the head's version (not a per-row clock). The asked-asset list is bounded at 256 (`CQ:1330`). The delta head text is bounded at 1 MiB (`CKPT_DELTA_MAX_BYTES`, `CC:727`).

---

## 7. wallet_tracker.wallet_bucket

### 7.1 Grain, DDL, intent

- One row = one 15-minute bucket of one card slot: key (chain, wallet, method, slot, bucket). `bucket` is UTC minutes since 1970 floored to 15 (`bucket_of`, `FOLD/buckets.rs:68-72`).
- DDL `D7:23-31`; later `ADD COLUMN`: `D8:12-14` (`end_native_balance`, `end_position_basis_native`, `end_known`), `D10:15-16` (`v2_known`, `v2`). Engine `ReplacingMergeTree(ver)`, `ORDER BY (chain, wallet, method, slot, bucket)`, `non_replicated_deduplication_window = 1000`; production `index_granularity = 8192`.
- DDL comments, exact (`D7:6-18`): "the wallet's 15-minute buckets, written by the card store in the same batch as the card (service::store::card_ch). bucket = UTC minutes since 1970 floored to 15 (core::fold::buckets::bucket_of). Every real time zone offset is a multiple of 15 minutes, so a viewer's local day is exactly 96 buckets and the API bins days per request in Rust (tz_offset_min is a per-request parameter). Rows follow the card's lineage like pos_state: a whole card writes every bucket into the slot its head names under its new base, an advance rewrites the buckets of its txs in the head's slot and base at its own ver (running totals, so FINAL returns the latest). No fence lives here: the fence is in pos_state. Unknown is a marker column (*_known), never a Nullable (A7)." "Columns are only what the writer fills for every tx: realized native and USD, disposals, wins, losses and the last time. rated is 1 only when the bucket's realized USD came from a real rate (the TRE-9018 rate book); until that lands every writer writes 0, and the calendar serves rows only when every bucket row is rated."
- Disagreement with code: the last sentence says every writer writes `rated = 0`. The code writes `rated = flag(totals.rated && usd.is_some())` (`CC:960-1003`), so `rated` is 1 once the writer's rate book priced the bucket (TRE-9018 landed). The DDL file cannot change once applied (`D7` header), so the comment is stale.
- `D8` comment (exact): "end_native_balance: the wallet's native (lamport) balance after the bucket's last tx, the fold's last observed post balance (Folder::book_balances). end_position_basis_native: the native cost of the open positions after it. end_known: the marker (A7, never Nullable). 1 means both values are measured by the writer. 0 means the writer could not know them (no balance observed yet, a position whose native basis is unknown, or a value that does not fit an Int64), never a carried or guessed value."
- `D10` comment (exact): "v2: the JSON of core::fold::buckets::BucketV2 ... Summed per window by core::fold::buckets::periods_of. v2_known: ... 1 means the writer summed every per-tx row of the bucket (a whole fold, or a hot advance whose card step kept up). 0 means unknown ... A window that touches an unknown row folds."

### 7.2 Who writes / reads

Writes: `bucket_row` (`CC:960-1003`), whole card `CC:1317-1325`, advance deltas added to stored totals by `write_buckets` (`CC:1379-1425`), insert `INSERT_CARD_BUCKETS` (`CC:489`). Roles writer, walker, api. Reads: `card_buckets` (`CC:475`): every column except `ver` and `recorded_at`; row decoded by `totals_of` (`CC:1016-1038`) and checked by `bucket_breaks` (`CC:1041-1048`). Callers: calendar read (`read_calendar`, `CC:2512-`) and advance prior totals.

### 7.3 Column table

| column | type | meaning | set by | read by | needed? | duplicated where |
|---|---|---|---|---|---|---|
| chain | LowCardinality(String) | `solana` | `CC:977` | card_buckets (WHERE) | yes | all |
| wallet | String | base58 wallet | `CC:978` | WHERE | yes | all |
| method | LowCardinality(String) | `wac`/`fifo` | `CC:979` | WHERE | yes | wallet_card.method |
| slot | UInt8 | 0 or 1, the card's slot | `CC:980` | WHERE | yes | wallet_card.slot |
| bucket | UInt32 | minutes since 1970, multiple of 15, saturating at u32::MAX (year 10,135, `buckets.rs:65-72`) | `CC:981` | WHERE (`has(buckets, bucket)`), ORDER BY, decoded | yes | derivable from `last_t_ms` |
| base | UInt64 | `write_id` of the whole card that started the lineage | `CC:982` | card_buckets | yes (`bucket_breaks`) | wallet_card.base |
| write_id | UInt64 | id of the write | `CC:983` | card_buckets selects it | carried (`totals_of` ignores it) | wallet_card.write_id |
| realized_native_known | UInt8 | marker: 1 when `realized_native` is known; 0 when a sum overflowed Int64 or a native value was unknown | `CC:984` | card_buckets | yes | none |
| realized_native | Int64 | realized PnL of the bucket's disposals in native raw units (lamports); a sum that does not fit an Int64 is stored unknown, never wrapped (`CC:958-959`) | `CC:985` | card_buckets | yes (calendar) | none |
| realized_usd_known | UInt8 | marker for `realized_usd_e6` | `CC:986` | card_buckets | yes | none |
| realized_usd_e6 | Int64 | realized PnL in micro-dollars | `CC:987` | card_buckets | yes | none |
| disposals | UInt32 | number of disposals in the bucket | `CC:988` | card_buckets | yes | none |
| wins | UInt32 | closed episodes won in the bucket | `CC:989` | card_buckets | yes | `v2.breakeven`, `v2.unscored` are the other outcomes |
| losses | UInt32 | closed episodes lost | `CC:990` | card_buckets | yes | none |
| rated | UInt8 | 1 only when the bucket's realized USD came from a real rate; the calendar serves rows only when every bucket row is rated (`D7:16-18`); written as `totals.rated && usd.is_some()` | `CC:991-992` | card_buckets | yes (serve gate) | wallet_card.rated is the head-level cousin |
| last_t_ms | Int64 | ms of the bucket's last applied tx (`BucketTotals.last_t_ms`) | `CC:993` | card_buckets | yes | wallet_tx.block_time (max) |
| ver_hi | UInt128 | version of the write (head's version) | `CC:994` | card_buckets | yes (`bucket_breaks`) | wallet_card.ver_hi |
| ver_lo | UInt128 | low half | `CC:995` | card_buckets | yes | wallet_card.ver_lo |
| ver | UInt256 | engine version (server DEFAULT, `D7:28`) | DEFAULT | never selected | yes (engine) | ver_hi, ver_lo |
| recorded_at | DateTime64(3,'UTC') DEFAULT now64(3) | server insert time | DEFAULT | never selected | never read | none |
| end_native_balance | Int64 DEFAULT 0 | wallet native lamports after the bucket's last applied tx (the fold's last observed `native_post`); 0 when `end_known = 0` | `CC:996` | card_buckets | yes (calendar day balances, `end_of`, `CC:1006-1014`) | wallet_tx.native_post of the bucket's last tx |
| end_position_basis_native | Int64 DEFAULT 0 | native cost of the open positions after that tx | `CC:997` | card_buckets | yes | sum of open positions' basis in pos_state.report |
| end_known | UInt8 DEFAULT 0 | marker; 0 also when a value does not fit an Int64 or is negative (`end_of` reads a negative as unknown) | `CC:998` | card_buckets | yes | none |
| v2_known | UInt8 DEFAULT 0 | marker for `v2` | `CC:999` | card_buckets | yes | none |
| v2 | String DEFAULT '' | JSON of `BucketV2` (7.4); `''` unknown | `CC:1000` | card_buckets | yes (window sums `periods_of`, parsed by `totals_of` `CC:1030-1037`) | none |

### 7.4 `v2` JSON: `BucketV2` (`FOLD/buckets.rs:120-146`)

Fields: `breakeven`, `unscored`, `valued_disposals`, `valued_first_t_ms`, `valued_last_t_ms`, `sharpe_disposals`, `sharpe_realized_usd_e6`, `sharpe_removed_usd_e6`, `sold_unknown_native`, `sold_unknown_usd_e6`, `fee_events_native`, `fee_events_usd_e6`, `fees` (`BucketFees`: `network`, `tip`, `failed`, `platform` as `FeePart`, `platform_quote_e6`, `relayer_paid_txs`), `trades` (`BucketTrades`: `buys`, `sells`, `fill_buys`, `fill_sells`, `fills_uncounted`, `volume_native`, `volume_usd_e6`, `unvalued_native`, `unvalued_usd`, `mints` as a set of mint strings). Summed per window by `periods_of`, `window_amounts_of` (`D10:7-9`, `DOC:6112-6160`); every field is a window input (not traced field by field).

### 7.5 Never read / rarely read; duplication; types

- Never read: `recorded_at`. Carried: `write_id`. `ver` is engine only.
- Duplication: wins/losses/disposals also derivable from `pos_state.report.axiom_episodes`; `end_native_balance` is a copy of a wallet_tx column at the bucket's last tx.
- Types: `realized_native`, `realized_usd_e6`, `end_*` are Int64 although the fold works in i128/u128; the writer stores unknown when a sum does not fit (`CC:960-1000`). `bucket` is u32 (minutes), not a timestamp. `v2` is large JSON (production: 43 GB uncompressed over 60 M rows from `columns.tsv`).

---

## 8. wallet_tracker.wallet_card_pending

### 8.1 Grain, DDL, intent

- One row = the newest pending floor of one card (the revision a confirmed tx would make the card reach, while the checkpoint catch-up that carries it waits or runs). Key (chain, wallet, method).
- DDL `D12:18-23`. Engine `ReplacingMergeTree(ver)`, `ORDER BY (chain, wallet, method)`, `non_replicated_deduplication_window = 1000`. `ver` is `UInt128` (not UInt256). `recorded_at DateTime64(3,'UTC')` has no DEFAULT.
- DDL comment, exact (`D12:6-16`): "the pending floor of a card. When a confirmed tx reaches a wallet that no hot state vouches for and its checkpoint catch-up is deferred (queued on the seed permits or running), the writer stores the tx's floor here instead of invalidating the head, which would end the lineage the catch-up advances. Every card read refuses a head below its wallet's floor, as it refuses a stale head, so an old card is never served as current while the catch-up waits. The floor only grows: ver packs the floor's (height, tx_index, txs), so FINAL keeps the newest floor and an older or late write never lowers it. Nothing clears a row: a head at or past the floor is servable again by comparison, and so is a whole fold card whose fold started after recorded_at (the writer's clock when the floor was stored; the tx was in the ledger by then, so that fold is the ledger's answer, also for a tx later dropped with a fork block). ... One row per (chain, wallet, method) after merges, so no TTL is needed."
- Disagreement with code: the DDL says `ver` packs (height, tx_index, txs). The code packs `generation << 104 | height << 64 | tx_index << 32 | txs` (`pending_ver`, `CC:544-560`): a 24-bit generation was added later ("promotion review: New pending floors disappear"); `txs` is clamped into 32 bits (`u32::try_from(*txs).unwrap_or(u32::MAX)`) although `floor_txs` is UInt64; height is clamped to 40 bits (`PENDING_HEIGHT_MAX`).

### 8.2 Who writes / reads

Write: `pending_row` (`CC:566-580`) from `CardWrite::Pending` (`CC:2323-2350`, built at `service/events/card.rs:82`), insert `INSERT_CARD_PENDING` (`CC:526`), role writer. Read: `card_pending` (`CC:515`), every column; decoded by `pending_of` (`CC:583-596`); only for heads a read would serve.

### 8.3 Column table

| column | type | meaning | set by | read by | needed? | duplicated where |
|---|---|---|---|---|---|---|
| chain | LowCardinality(String) | `solana` | `CC:570` | card_pending (WHERE) | yes | all |
| wallet | String | base58 wallet | `CC:571` | WHERE | yes | all |
| method | LowCardinality(String) | `wac`/`fifo` | `CC:572` | WHERE | yes | wallet_card.method |
| floor_height | UInt64 | slot of the pending tx (`CardKey.height`) | `CC:573` | card_pending | yes (`misses_pending` guard) | `ver` bits 64..103 |
| floor_tx_index | UInt32 | tx index of the pending tx | `CC:574` | card_pending | yes | `ver` bits 32..63 |
| floor_signature | String | signature of the pending tx (not in `ver`) | `CC:575` | card_pending | yes | none |
| floor_txs | UInt64 | transaction count the card must reach | `CC:576` | card_pending | yes | `ver` low 32 bits (clamped) |
| write_id | UInt64 | id of the write | `CC:577` | card_pending selects it | carried | none |
| ver | UInt128 | `generation (24 bits) << 104 \| height (40) << 64 \| tx_index (32) << 32 \| txs (32)` (`CC:544-560`); a new generation outranks any floor of an ended one | `CC:578` | card_pending; `pending_generation(ver)` (`CC:561-564`) | yes (engine version and generation) | floor_height, floor_tx_index, floor_txs |
| recorded_at | DateTime64(3,'UTC'), no DEFAULT | ms: the writer's clock when the floor was stored (`PendingFloor.set_ms`) | `CC:579` | card_pending | yes (compared with a fold's start clock, `misses_pending`) | wallet_card.recorded_at is a different clock |

Never read: none. Carried: `write_id`. Types: floor height < 2^40, generation <= `PENDING_GENERATION_MAX` (24 bits).

---

## 9. wallet_tracker.wallet_card_coverage

### 9.1 Grain, DDL, intent

- One row = the last coverage verdict of one wallet (all methods): key (chain, wallet).
- DDL `D6:51-55`. Engine `ReplacingMergeTree(ver)`, `ORDER BY (chain, wallet)`, `non_replicated_deduplication_window = 1000`.
- Comment (`D6:23-25`): "Coverage lives in its own table, so a coverage write never rewrites a head." `ROWS:1752-1756`: "the coverage verdict of one wallet (every method), as the StoredCoverage JSON, versioned by its own read_at_ms".
- Production holds 0 rows (inventory); the code can write them from the API coverage read.

### 9.2 Who writes / reads

Write: `coverage_row` (`CC:1073-1090`) from `CardWrite::Coverage` (`CC:2366`), `INSERT_CARD_COVERAGE` (`CC:507`), role api (a coverage read) and writer. Read: `card_coverage` (`CC:462`): chain, wallet, coverage, write_id, ver; decoded at `CC:2493-2501`.

### 9.3 Column table

| column | type | meaning | set by | read by | needed? | duplicated where |
|---|---|---|---|---|---|---|
| chain | LowCardinality(String) | `solana` | `CC:1080` | WHERE | yes | all |
| wallet | String | base58 wallet | `CC:1081` | WHERE | yes | all |
| coverage | String | JSON of `StoredCoverage` (`CS:436-446`): `serves` bool, `read_at_ms`, `until_ms`, `known_at_ms` (Option), `known_bound_ms` (Option), `known_floor` (Option LedgerVersion: rows, max_recorded_at_ms, legs) | `CC:1082` | card_coverage | yes (`CC:2493-2501`; an empty text is skipped) | none |
| write_id | UInt64 | id of the write | `CC:1083` | card_coverage selects it | carried | none |
| ver | UInt64 | `read_at_ms` of the verdict (clamped at 0): "An older verdict never replaces a newer one, whatever order the inserts land in" (`CC:1084-1085`) | `CC:1086` | card_coverage selects it; engine version | yes (engine) | `coverage.read_at_ms` |
| recorded_at | DateTime64(3,'UTC') DEFAULT now64(3) | server insert time | DEFAULT | never selected | never read | none |

Types: `ver` UInt64 holds ms since 1970 (not the `(parser << 48) | seq` layout).

---

## 10. wallet_tracker.slot_log

### 10.1 Grain, DDL, intent

- One row = the first observation of a (slot, status) with status confirmed, finalized or dead, across lanes. Key (chain, height, status).
- DDL `D1:86-91`: `MergeTree`, `PARTITION BY toYYYYMMDD(observed_at)`, `ORDER BY (chain, height, status)`, `TTL toDateTime(observed_at) + INTERVAL 30 DAY`, `non_replicated_deduplication_window = 1000`.
- DDL comment, exact: "Finality audit (I18) and retraction evidence: CONFIRMED, FINALIZED and DEAD only, deduped across lanes."
- Reason for partition and TTL: not stated beyond the comment; the TTL makes the daily partition the drop unit (INFERRED).

### 10.2 Who writes / reads

Write: `PIPE:1647-1690` `on_slot`: logs only the first time a (slot, status) is seen (`statuses` ring of 60,000 slots, `PIPE:122,1657-1664`); `SlotLogRow::from_record` (`ROWS:1009-1019`); insert `CH:1570`, `INSERT_SLOT_LOG` `CQ:1491` (token). Role writer. Read: `slot_log_range` (`CQ:1037`, `ClickHouseStore::slot_log_range` `CH:1317`), all 8 columns; no production caller found.

### 10.3 Column table

| column | type | meaning | set by | read by | needed? | duplicated where |
|---|---|---|---|---|---|---|
| chain | LowCardinality(String) | `solana` | `ROWS:1011` | slot_log_range | yes (WHERE) | all |
| height | UInt64 | the slot | `ROWS:1012` (`update.slot`, `PIPE:1668`) | slot_log_range | yes (WHERE, ORDER BY) | wallet_tx.height of txs in the slot |
| parent | UInt64 DEFAULT 0 | parent slot; 0 unless `parent_known = 1` (A7) | `ROWS:1013` | slot_log_range | output-only | none |
| parent_known | UInt8 DEFAULT 0 | marker, 1 when the status update carried a parent | `ROWS:1014` | slot_log_range | output-only | none |
| dead_error | String | error text of a dead slot, `''` otherwise (`update.dead_error`) | `ROWS:1015` | slot_log_range | output-only | none |
| status | Enum8 confirmed=1, finalized=2, dead=6 | slot commitment (`slot_status_code`, `ROWS:291-300`; processed and other are refused) | `ROWS:1016` | slot_log_range | yes (key, ORDER BY) | none |
| lane | LowCardinality(String) | the lane that first observed it: `w1` or `w2` (`Lane::as_str`) | `ROWS:1017` | slot_log_range | output-only | none (armed_log.lane is Enum8, gap_log.lane is a string with a third value `walk`) |
| observed_at | DateTime64(3,'UTC') | ms, the pipeline's event clock (`event_ms()`, `PIPE:1025-1030`: wall clock live, replay clock in replay) | `ROWS:1018` | slot_log_range | yes (TTL and partition key) | none |

Never read in production (no caller). Types: `parent` has no Nullable; a dead status uses code 6 (codes 3..5 unused, `slot_status_of`, `ROWS:303-312`).

---

## 11. wallet_tracker.gap_log

### 11.1 Grain, DDL, intent

- One row = one detected hole (lane, address, height range, reason). No TTL, no partition. Key (chain, address, from_height).
- DDL `D1:123-130`: `MergeTree ORDER BY (chain, address, from_height)`, `non_replicated_deduplication_window = 1000`.
- DDL comment, exact: "Gap evidence: every hole the writer or walker leaves (refused replay, budget shed, decode hole), appended BEFORE any cursor write that passes it. Coverage reads it; the Postgres `gap` table is only the heal queue." and on `address`: "-- '' = the whole lane".
- The rows are not unique per hole: restarts re-detect holes; reads group by (lane, address, from_height, to_height, reason) and keep `min(writer_epoch)` and `min(detected_at)` (`CQ:600-660`, `DOC:1926-1945`).

### 11.2 Who writes / reads

Writers (all `NewGap` constructions): `PIPE:1213`, `PIPE:1396` (inflow gap, reason `replay_window_exceeded`), `PIPE:2696`, `PIPE:2767`, `WALK:1955`, `source/mod.rs:193` (`decode_hole_range`); store stamps `writer_epoch` (`GapRow::from_gap`, `ROWS:1348-1370`); insert first in the batch (`CH:1558`), `INSERT_GAP_LOG` `CQ:1496`. Roles writer and walker. Reads: `coverage_gaps` (`CQ:600`), `gap_log_chain` (`CQ:619`), `gap_log_after` (`CQ:638`): lane, address, from_height, to_height, reason, `min(writer_epoch)`, `min(detected_at)`.

### 11.3 Column table

| column | type | meaning | set by | read by | needed? | duplicated where |
|---|---|---|---|---|---|---|
| chain | LowCardinality(String) | `solana` | `ROWS:1357` | all three (WHERE) | yes | all |
| lane | LowCardinality(String) | `w1`, `w2` (stream lanes) or `walk` (the walker), `GapLane` (`STORE:178-205`) | `ROWS:1358` | all three | yes (armed-lane test in `coverage_gaps`, GROUP BY) | armed_log.lane (Enum8 1,2), slot_log.lane |
| address | String | wallet address of the hole, `''` = the whole lane (`D1:124`) | `ROWS:1359` (`marker_string`) | all three | yes (key, `address IN ('', ..)`) | wallet columns elsewhere |
| from_height | UInt64 | first slot of the hole | `ROWS:1360` | all three | yes (key, ORDER BY) | none |
| to_height | UInt64 | last slot of the hole; must be `>= from_height` (`ROWS:1349-1353`) | `ROWS:1361` | all three | yes (compared with the lane's arm height) | none |
| reason | LowCardinality(String) | one of 8: `replay_window_exceeded`, `pending_overflow`, `ch_buffer_overflow`, `budget_shed`, `arm_bridge`, `decode_hole`, `provider_error`, `finality_unresolved` (`GapReason`, `STORE:213-250`; "the Postgres gap.reason CHECK vocabulary") | `ROWS:1362` | all three | yes (GROUP BY, output) | none |
| writer_epoch | UInt32 | the epoch of the store that wrote it (writer or walker epoch) | `ROWS:1363` | `min(writer_epoch)` | output-only | wallet_tx.writer_epoch of the same process |
| detected_at | DateTime64(3,'UTC') DEFAULT now64(3) | server insert time | DEFAULT | `min(detected_at)`, WHERE in `gap_log_after` | yes (reconciler cursor) | none |

Never read: none. Types: heights u64; `address` `''` marker; the grouped read hides copies and later re-detections.

---

## 12. wallet_tracker.armed_log

### 12.1 Grain, DDL, intent

- One row = one filter change of one wallet on one lane (arm, disarm, shed). Key (chain, wallet, at_height, at).
- DDL `D1:115-121`: `MergeTree ORDER BY (chain, wallet, at_height, at)`, `non_replicated_deduplication_window = 1000`, no TTL.
- DDL comment, exact: "Applied live-filter history: when each wallet became (or stopped being) live, per lane."
- The latest action is chosen by `(writer_epoch, at_height, at)` (R22), not by height alone (`CQ:955-964` comment: "writer epochs only grow, while a restarted writer stamps its first filter write with its durable cursor, which trails the last stamp of the epoch before").

### 12.2 Who writes / reads

Write: `Membership::on_applied` (`service/membership.rs:629-660`) -> `ArmedRecord` -> `ArmedRow::from_record` (`ROWS:1277-1291`), applied at `PIPE:2573`; insert `CH:1572`, `INSERT_ARMED_LOG` `CQ:1501`. Role writer. Reads: `armed_set` (`CQ:965`, `argMax(action|at_height|reason|writer_epoch|at, (writer_epoch, at_height, at))` per (wallet, lane)), `armed_over` (`CQ:988`, `argMaxIf`, `minIf`).

### 12.3 Column table

| column | type | meaning | set by | read by | needed? | duplicated where |
|---|---|---|---|---|---|---|
| chain | LowCardinality(String) | `solana` | `ROWS:1279` | WHERE | yes | all |
| wallet | String | base58 wallet | `ROWS:1280` | armed_set, armed_over (GROUP BY) | yes | all |
| lane | Enum8 w1=1, w2=2 | stream lane (`Lane`, `MODEL:437-444`) | `ROWS:1281` | armed_set (GROUP BY), armed_over (`CAST(lane,'UInt8') =`) | yes | gap_log.lane (string) |
| action | Enum8 arm=1, disarm=2, shed=3 | `ArmAction` (`STORE:60-96`); `shed` = the stream budget guard shed the wallet (W1 only, `membership.rs:644-651`) | `ROWS:1282` | armed_set, armed_over | yes | none |
| at_height | UInt64 | the lane's last seen slot at the change, else its cursor (`service/membership.rs:613-616` doc) | `ROWS:1283` | armed_set, armed_over | yes (key, argMax order) | none |
| reason | LowCardinality(String) | `membership`, `control`, `boot`, `budget`, `admin` (`ArmReason`, `STORE:99-145`); the code emits `control`, `budget`, `membership` in `on_applied` | `ROWS:1284` | armed_set | output-only (parsed into the record; `ArmReason::parse`, `ROWS:1316-1335`) | none |
| writer_epoch | UInt32 | epoch of the writing process | `ROWS:1285` | armed_set, armed_over (argMax tuple) | yes | wallet_tx.writer_epoch |
| at | DateTime64(3,'UTC') DEFAULT now64(3) | ms, sent by the row (`at_ms`) although the column has a DEFAULT (`ROWS:1264-1273`) | `ROWS:1286` | armed_set, armed_over | yes (argMax tie-break, key) | none |

Never read: none. Types: lane Enum8 here, string elsewhere.

---

## 13. wallet_tracker.watermarks

### 13.1 Grain, DDL, intent

- One row = one named counter, latest `rev` wins. Key (chain, name).
- DDL `D1:101-106`: `ReplacingMergeTree(rev) ORDER BY (chain, name)`; production default settings, no partition.
- DDL comment, exact: "Writer key/values, reloaded at boot: cursors (w1.confirmed, w2.confirmed, finalized, replay.first_available) and the day's metered credits (spend.<lane>.<yyyymmdd>, lanes w1, w2, finality)."
- Disagreement with code: no producer of `replay.first_available` exists (a grep for `first_available` outside the doc finds none). The code also writes names the comment omits (list below).

### 13.2 Names found in code

| name | value | writer |
|---|---|---|
| `<lane>.confirmed` (`w1.confirmed`, `w2.confirmed`) | slot cursor | `WR:144-147`, `WR:1129` |
| `<lane>.confirmed_block_ms` | unix ms of the cursor slot's block time (head age) | `WR:149-153`, `PIPE:586-630` |
| `finalized` | finalized root slot | `WR:157` |
| `spend.<lane>.<yyyymmdd>` for lanes `w1`, `w2`, `finality`, `parity` | metered credits of the UTC day | `service/source/meter.rs:39`, `finality_rpc.rs:46`, `shadow/budget.rs:6,19`, `shadow/runner.rs:526-535` |
| `copy.<region>.durable_seq` | highest copy seq stored in `copy_outbox` | `service/copy/outbox.rs:138-140,190` |
| `shadow.reconcile_hour`, `shadow.legacy_diff_hour` | hour index claimed by an hourly check | `shadow/runner.rs:55-56,486-510` |

### 13.3 Who writes / reads, columns

Write: `ClickHouseStore::set_watermark` (`CH:2064-2078`) -> `WatermarkRow::new` (`ROWS:1118-1135`, name is 1 to 128 printable ASCII) -> `WRITE_WATERMARK` `CQ:1521`. Reads: `read_watermarks` (`CQ:931`, `FINAL`): `name, value, epoch, rev`; `watermarks()` keeps only `name -> value` (`CH:2055-2062`).

| column | type | meaning | set by | read by | needed? | duplicated where |
|---|---|---|---|---|---|---|
| chain | LowCardinality(String) | `solana` | `ROWS:1132` | WHERE | yes | all |
| name | LowCardinality(String) | the counter name (13.2) | `ROWS:1133` | read_watermarks | yes (key) | none |
| value | UInt64 | the counter: a slot, a unix ms, credits, a seq or an hour index depending on `name` | `ROWS:1134` | read_watermarks | yes | cursor also in wallet_card? no |
| epoch | UInt32 | writer epoch at the write | `ROWS:1135` | selected (`WatermarkReadRow`) | carried (the map drops it, `CH:2055-2057`) | wallet_tx.writer_epoch |
| rev | UInt64 | version: the `ver` clock's `seq48` (`next_rev`, `CH:977-986`), so the latest write wins | `ROWS:1136` | selected | yes (engine) | none |
| updated_at | DateTime64(3,'UTC') DEFAULT now64(3) | server insert time | DEFAULT | never selected | never read | none |

Types: `name` is LowCardinality over an unbounded set (one `spend.*` name per lane per day, one `copy.<region>.durable_seq` per region); value is u64 for all.

---

## 14. wallet_tracker.writer_epochs

### 14.1 Grain, DDL, intent

- One row = one epoch claim of a role. Key (chain, role, epoch, nonce).
- DDL `D1:108-113`: `MergeTree ORDER BY (chain, role, epoch, nonce)`; not a ReplacingMergeTree (a random nonce makes every claim distinct).
- DDL comment, exact: "Epochs per (chain, role): writer fence and copy seq prefix. No compare-and-swap, so two boots can mint one epoch: the highest (epoch, nonce) wins; sources start after a second read WT_EPOCH_CHECK_SECS (10) later, then every 10 s."
- Code confirms both uses: the writer epoch is read back and a newer winner stops the writer (`service/epoch.rs:1-20,33-51`), and the copy seq is `(epoch << 40) | counter` (`service/copy/emitter.rs:24,43-56`; a u32 epoch above 2^24 would lose high bits in the u64 shift, so the usable epoch space is 24 bits for copy seqs).

### 14.2 Who writes / reads, columns

Write: `mint_epoch` (`CH:2081-2110`): `max(epoch) + 1`, random `nonce` (u64), `holder`; roles `writer` (`epoch.rs:31`) and `walker` (`walker.rs:106,872,1032`); `INSERT_EPOCH` `CQ:1516`. Reads: `epoch_claim` (`CQ:940`: `max(epoch)` by chain, role), `epoch_check` (`CQ:949`: `epoch, nonce, holder` ORDER BY epoch DESC, nonce DESC LIMIT 1).

| column | type | meaning | set by | read by | needed? | duplicated where |
|---|---|---|---|---|---|---|
| chain | LowCardinality(String) | `solana` | `ROWS:1227` | WHERE | yes | all |
| role | LowCardinality(String) | `writer` or `walker` | `ROWS:1228` | WHERE | yes | none |
| epoch | UInt32 | claim number: previous max + 1 | `ROWS:1229` | max(epoch), epoch_check | yes | stamped into wallet_tx/gap_log/armed_log/watermarks `writer_epoch` and into copy seq |
| nonce | UInt64 | random tie-break; the highest (epoch, nonce) wins | `ROWS:1230` | epoch_check | yes | none |
| holder | String | the claiming pod name (`epoch.rs:3`) | `ROWS:1231` | epoch_check | output-only (logged on supersede) | none |
| started_at | DateTime64(3,'UTC') DEFAULT now64(3) | server insert time | DEFAULT | never selected | never read | none |

---

## 15. wallet_tracker.quarantine

### 15.1 Grain, DDL, intent

- One row = one refused input (wallet, tx, reason). Key (chain, wallet, height, signature, reason). Not unique: retries and repeated refusals append.
- DDL `D1:93-99`: `MergeTree PARTITION BY toYYYYMM(recorded_at) ORDER BY (chain, wallet, height, signature, reason)`, `non_replicated_deduplication_window = 1000`; `detail CODEC(ZSTD(3))`. No TTL.
- DDL comment, exact: "Evidence for every refused input (overflow, identity, decimals conflict, sig/height conflict, decode)."

### 15.2 Who writes / reads

Writers: `WR:522-560` (`sig_height_conflict`, I7), `WR:1456` (a pipeline refusal promoted as a row), `WALK:1455,1482`, `PIPE:1576`, `PIPE:2102` (`confirmed_orphan`). Insert `CH:1574`, `INSERT_QUARANTINE` `CQ:1506`. Reader: `quarantine_page` (`CQ:1007`, admin route `API/admin.rs:41`): `wallet, height, signature, reason, detail, parser_version, source` grouped, newest 30 days (`recorded_at >= now64(3) - INTERVAL 30 DAY`).

| column | type | meaning | set by | read by | needed? | duplicated where |
|---|---|---|---|---|---|---|
| chain | LowCardinality(String) | `solana` | `ROWS:1056` | WHERE | yes | all |
| wallet | String | wallet of the refused pair | `ROWS:1057` | quarantine_page | output-only | all |
| height | UInt64 | slot of the refused tx | `ROWS:1058` | quarantine_page | output-only | raw_tx.height |
| signature | String | signature | `ROWS:1059` | quarantine_page | output-only | raw_tx.signature |
| reason | LowCardinality(String) | one of 7: `decode`, `identity`, `decimals_conflict`, `sig_height_conflict`, `leg_value`, `amount_overflow`, `confirmed_orphan` (`QuarantineReason`, `core/stage.rs:247-288`; `confirmed_orphan` is evidence only, ledger unchanged) | `ROWS:1060` | quarantine_page (parsed, `ROWS:1081-1104`) | output-only | none |
| detail | String CODEC(ZSTD(3)) | canonical JSON `{stage, code, detail, wallet, cfg_rev, source, svm_tx, rpc_item}` that the simulator replays (`quarantine_detail` `WALK:2960-2981`, `PIPE:440-460`, `DOC:1916-1921`); I7 rows carry `first_height`, `second_height` (`WR:527-545`); `svm_tx` is the full `SvmTx`, so a refusal also stores a copy of the body | `ROWS:1061` | quarantine_page | output-only | raw_tx.body (same SvmTx) |
| parser_version | UInt16 | `PARSER_VERSION` at refusal | `ROWS:1062` | quarantine_page | output-only | wallet_tx.parser_version |
| source | LowCardinality(String) | `Source::as_str` (stream, backfill, heal, rederive) | `ROWS:1063` | quarantine_page (parsed with `Source::parse`) | output-only | wallet_tx.source (Enum8 there) |
| recorded_at | DateTime64(3,'UTC') DEFAULT now64(3) | server insert time; the partition key and the 30-day window | DEFAULT | WHERE and `max(recorded_at)` ORDER BY | yes | none |

Types: `source` and `reason` are strings here and Enum8 elsewhere.

---

## 16. wallet_tracker.sol_usd_minute

### 16.1 Grain, DDL, intent

- One row = one UTC minute bar of the SOL/USD price from the Pyth feed. Key (chain, minute).
- DDL `D1:132-139`: `ReplacingMergeTree(ver) PARTITION BY chain ORDER BY (chain, minute)`; production default `index_granularity = 8192`.
- DDL comment, exact: "Own SOL/USD minute bars (A5) from the Pyth PriceUpdateV2 account the W2 connection subscribes to (accounts filter wt_pyth). Integers only: a price is value x 10^expo USD, never a float. One row per (chain, minute), written on minute close and batched with the archive tables; a rewrite of a minute carries a higher ver."

### 16.2 Who writes / reads, columns

Write: `PIPE:1780-1820` (`minute_effects`: closed minutes), `SolUsdMinuteRow::from_record` (`ROWS:1433-1454`), insert `CH:1576`, `INSERT_SOL_USD_MINUTE` `CQ:1511` (no token). Role writer. Read: `sol_usd_minute_range` (`CQ:1022`, FINAL) by the rate book (`service/rates_ch.rs:95-120`): it keeps only `bar.minute_ms` and `close_usd_e6()` (close and expo).

| column | type | meaning | set by | read by | needed? | duplicated where |
|---|---|---|---|---|---|---|
| chain | LowCardinality(String) | `solana` | `ROWS:1442` | WHERE | yes | all |
| minute | DateTime('UTC') | start of the UTC minute in whole seconds; the row refuses a start that is not a whole minute (`ROWS:1433-1443`); seconds precision | `ROWS:1443` | sol_usd_minute_range (WHERE, ORDER BY) | yes | none |
| expo | Int32 | the Pyth price exponent: price = value x 10^expo USD | `ROWS:1444` | selected | yes (`close_usd_e6`, `price_usd_e6`, `core/oracle.rs:264-266`) | none |
| open | Int64 | first accepted sample's price (integer in feed scale) | `ROWS:1445` | selected | carried (rates_ch.rs ignores it) | none |
| high | Int64 | max accepted sample | `ROWS:1446` | selected | carried in the CH reader | none |
| low | Int64 | min accepted sample | `ROWS:1447` | selected | carried in the CH reader | none |
| close | Int64 | last accepted sample | `ROWS:1448` | selected | yes (`close_usd_e6`) | none |
| samples | UInt32 | accepted samples in the minute (never 0) | `ROWS:1449` | selected | carried | `ver >> 48` (clamped at 65,535) |
| last_conf | UInt64 | the last sample's confidence half-width, same scale as the price | `ROWS:1450` | selected | carried | none |
| last_publish_time | DateTime('UTC') | publish time (seconds) of the last sample | `ROWS:1451` | selected | carried | none |
| source | LowCardinality(String) | constant `pyth` (`SOL_USD_SOURCE`, `ROWS:1410`) | `ROWS:1452` | never selected | never read | none |
| ver | UInt64 | `(min(samples, 65535) << 48) \| seq48` (`PIPE:1795-1800`): more samples win, then the later write | `ROWS:1453` | selected | yes (engine) | samples |
| recorded_at | DateTime64(3,'UTC') DEFAULT now64(3) | server insert time | DEFAULT | never selected | never read | none |

Types: `minute` and `last_publish_time` are `DateTime` (seconds, `u32`, `seconds_u32`, `ROWS:324-330`); prices are i64 integers, not decimals; the same bars also exist in Postgres `sol_usd_minute` (the API loads it: `DOC:1551`), a second store of the same series.

---

## 17. wallet_tracker.copy_outbox

### 17.1 Grain, DDL, intent

- One row = one copy frame that took a sequence number. Key (region, seq); not unique (a retried flush may land twice).
- DDL `D1:141-149`: `MergeTree PARTITION BY toYYYYMMDD(emitted_at) ORDER BY (region, seq) TTL toDateTime(emitted_at) + INTERVAL 14 DAY SETTINGS ttl_only_drop_parts = 1`.
- DDL comment, exact: "Copy delivery log for pull resume (phase 6). A delivery log, not the record: the ledger is the record." `ttl_only_drop_parts = 1` means the 14-day TTL drops whole daily parts only; the daily partition makes the part boundary the day. `service/copy/outbox.rs:1-20`: "The table is a plain MergeTree with no block ids, so a flush retried after a timeout may land twice: every read takes each seq once (LIMIT 1 BY seq)."

### 17.2 Who writes / reads, columns

Write: `OutboxRow::from_outgoing` (`copy/outbox.rs:111-126`), flushed every 5 s by a task of its own, 5,000 rows per insert (`copy/outbox.rs:34-41`), `INSERT_COPY_OUTBOX` `CQ:1583`; role writer. Read: `copy_outbox_page` (`CQ:1553`, pull endpoint `copy/pull.rs:150-195`), `copy_outbox_recent` (`CQ:1568`, boot, `copy/outbox.rs:225-245`): all 11 columns.

| column | type | meaning | set by | read by | needed? | duplicated where |
|---|---|---|---|---|---|---|
| region | LowCardinality(String) | the producer region (`copyfills:{region}`) | `outbox.rs:113` | both (WHERE, key) | yes | none |
| seq | UInt64 | `(epoch << 40) \| counter` (`emitter.rs:43-56`); the consumer's resume cursor | `outbox.rs:114` | both (WHERE, ORDER BY, `LIMIT 1 BY seq`) | yes | writer_epochs.epoch in its top bits |
| kind | Enum8 fill=1, exit_hint=2, retraction=3, confirmed=4, gap=5 | `FrameKind::code` (`wire/copy.rs:264-271`) | `outbox.rs:115` | both; `frame_kind()` in boot seeding (`outbox.rs:432-446`) | yes | `payload.type` |
| chain | LowCardinality(String) | `solana` | `outbox.rs:116` | selected | carried | all |
| wallet | String | the leader wallet of the frame | `outbox.rs:117` | boot seeding key (`outbox.rs:441`) | yes | payload.wallet |
| signature | String | tx signature of the frame | `outbox.rs:118` | boot seeding key | yes | payload.signature |
| height | UInt64 | slot (`outgoing.height`) | `outbox.rs:119` | `copy_outbox_recent` WHERE `height > above`; boot `highest` | yes | payload.slot |
| commitment | Enum8 processed=1, confirmed=2, finalized=3 | commitment the frame was emitted at; the code maps only processed and confirmed (`Commitment` has two variants, `wire/copy.rs:426-429`, `commitment_code` `outbox.rs:79-85`): `finalized` is never written | `outbox.rs:120` | boot seeding (`row.commitment == confirmed`, `outbox.rs:469`) | yes | payload.commitment |
| xadd | Enum8 ok=1, failed=2, skipped_guard=3 | how the Redis XADD went (`XaddOutcome`, `outbox.rs:46-77`) | `outbox.rs:121` | pull page (`xadd_label`, `pull.rs:97-101`) | output-only | none |
| payload | String CODEC(ZSTD(3)) | the JSON of the frame as XADDed: `CopyBusEvent`, a tagged enum (`"type"`: `wallet_fill`, `leader_exit_hint`, `wallet_fill_retraction`, `wallet_fill_confirmed`, `copy_feed_gap`, `wire/copy.rs:59-67`). `WalletFillWire` v1 fields: wallet, signature, leg_index, slot, block_time, block_time_is_onchain, ...; v2 fields optional (`wire/copy.rs:77-120`). Returned verbatim as a `RawValue` to the pull consumer | `outbox.rs:122` | both; parsed by `frame()` for `is_stale_buy` (`pull.rs:104-111`) and boot seeding | yes | wallet_tx/legs values restated (price, amounts) |
| emitted_at | DateTime64(3,'UTC') | ms the frame was emitted | `outbox.rs:123` | both (`copy_outbox_recent` WHERE); boot seeding | yes (partition and TTL key) | payload.emitted_at_ms |

Never read: none. Types: `seq` assumes epoch < 2^24 (section 14).

---

## 18. wallet_tracker.schema_log

- Grain: one row per (file, boot that applied it); `MergeTree ORDER BY file` (`D1:24-27`). Comment, exact: "Applied-file ledger: a changed hash for an applied file refuses boot."
- Writer: `record_schema_file` (`CH:1248-1270`), only the schema init container (`wt_schema`); `INSERT_SCHEMA_LOG` `CQ:1526`. Reader: `schema_log_read` (`CQ:1260`): `file`, `toString(sha256)`.

| column | type | meaning | set by | read by | needed? | duplicated where |
|---|---|---|---|---|---|---|
| file | String | schema file name, e.g. `0001_init.sql` | `CH:1260` | schema_log_read | yes | none |
| sha256 | FixedString(64) | lowercase hex SHA-256 of the file text (`file_sha256`, `SCHEMA:132-134`), exactly 64 ASCII characters (`FixedString64::from_ascii`, `ROWS:147-160`; a `String` would shift the RowBinary row) | `CH:1261` | schema_log_read (`toString`) | yes (a changed hash refuses boot) | none |
| app_version | String | `CARGO_PKG_VERSION` of the applying build (`CH:1262`) | `CH:1262` | never selected | never read | none |
| applied_at | DateTime64(3,'UTC') DEFAULT now64(3) | server insert time | DEFAULT | never selected | never read | none |

---

## 19. wallet_tracker.legacy_fills

- Grain: one row = one copied row of the old `wt.fills` (one wallet, tx, token leg); key (wallet, slot, signature, leg_index). Engine `ReplacingMergeTree(ver) ORDER BY (wallet, slot, signature, leg_index)`, no partition, no chain column (`D1:151-162`).
- DDL comment, exact: "One-time verbatim copy of prod wt.fills (the live writer's 28-column list, gap-wt 3.1), widened. Never read by the truth fold; served only as a labelled fallback (section 11). Dropped at retirement."
- Writer: `st-wallet-tracker legacy-copy fills` (`service/legacy_copy.rs:1-40`), one `wt.fills` partition at a time, insert `INSERT_LEGACY_FILLS` (`legacy_copy.rs:297`, no token), `LegacyFillRow` (`legacy_copy.rs:80-122`). The source read is `legacy_source_fills` (`legacy_copy.rs:200-218`). Readers: `legacy_fills_wallets`, `legacy_fills_wallet`, `legacy_fills_wallet_count` (`legacy_copy.rs:241-273`), used by the P-5 daily legacy diff (`service/shadow/legacy_diff.rs`).
- "Widened": the tracker column types are UInt128 for `token_raw`, `token_post_observed_raw`, `value_lamports`, `quote_raw`, `tx_fee_lamports` where production `wt.fills` has UInt64 (section 20), and `writer_epoch UInt64`.

| column | type | meaning | read by | needed? | duplicated where |
|---|---|---|---|---|---|
| wallet | String | wallet | legacy_fills_wallets, legacy_fills_wallet, ..._count | yes | wt.fills.wallet |
| slot | UInt64 | slot of the tx | legacy_fills_wallet | yes | wt.fills.slot |
| signature | String | signature | legacy_fills_wallet | yes | wt.fills.signature |
| leg_index | UInt16 | leg position in the old ledger (mints sorted, quote leg removed, `st-wallet-tracking/src/rows.rs:252-258`) | legacy_fills_wallet | yes | wt.fills.leg_index |
| ver | UInt32 | old version: 1 stream, 2 heal or backfill (`source_ver`, `rows.rs:227-232`) | legacy_fills_wallet; engine | yes | wt.fills.ver |
| source | LowCardinality(String) | `stream`, `heal`, `backfill` | legacy_fills_wallet | output-only | wt.fills.source |
| block_time | DateTime64(3,'UTC') | ms | legacy_fills_wallet | yes (diff) | wt.fills.block_time |
| block_time_src | LowCardinality(String) | `blocks_meta`, `interpolated`, `wallclock`, `unknown` (`TimeSrc`, `rows.rs:41-67`) | legacy_fills_wallet | output-only | wt.fills.block_time_src |
| side | LowCardinality(String) | `buy` when the wallet gained the mint, `sell` when it lost it (`rows.rs:263`) | legacy_fills_wallet | yes | wt.fills.side |
| venue | LowCardinality(String) | the transaction's program label (`RowContext.venue`) | legacy_fills_wallet | output-only | wt.fills.venue |
| mint | String | token mint | legacy_fills_wallet | yes | wt.fills.mint |
| token_raw | UInt128 | magnitude in raw token units, clamped to u64::MAX at write (`rows.rs:266`) | legacy_fills_wallet | yes | wt.fills.token_raw |
| token_decimals | UInt8 | decimals | legacy_fills_wallet | yes | wt.fills.token_decimals |
| token_decimals_src | LowCardinality(String) | `tx_meta`, `conflict` (writer path) or `token_dim` (`DecimalsSrc`, `rows.rs:77-92`) | legacy_fills_wallet | output-only | wt.fills |
| token_post_observed_raw | UInt128 | post balance over the accounts this tx touched | legacy_fills_wallet | output-only | wt.fills |
| token_accounts_observed | UInt16 | accounts of the mint in the post balances | legacy_fills_wallet | output-only | wt.fills |
| token_accounts_closed | UInt16 | accounts present pre and gone post | legacy_fills_wallet | output-only | wt.fills |
| activity | LowCardinality(String) | `swap`, `transfer_in`, `transfer_out`, `airdrop`, `sol_transfer`, `fee_only`, `wrap_unwrap`, `unknown` (`rows.rs:188-199`) | legacy_fills_wallet | yes (diff) | wt.fills |
| value_kind | LowCardinality(String) | `sol`, `stable`, `none` (`ValueKind`, `rows.rs:112-130`) | legacy_fills_wallet | yes | wt.fills |
| value_leg_src | LowCardinality(String) | `native`, `wsol`, `stable`, `none` (`rows.rs:336,351,364,326`) | legacy_fills_wallet | output-only | wt.fills |
| value_lamports | UInt128 | exact lamports of the value leg | legacy_fills_wallet | yes | wt.fills |
| quote_mint | String | quote leg mint | legacy_fills_wallet | yes | wt.fills |
| quote_raw | UInt128 | quote leg raw units | legacy_fills_wallet | yes | wt.fills |
| quote_decimals | UInt8 | quote decimals | legacy_fills_wallet | yes | wt.fills |
| tx_fee_lamports | UInt128 | the tx fee | legacy_fills_wallet | yes | wt.fills |
| is_fee_payer | UInt8 | 1 when the wallet paid | legacy_fills_wallet | yes | wt.fills |
| writer_epoch | UInt64 | old writer generation | legacy_fills_wallet | output-only | wt.fills |
| recorded_at | DateTime64(3,'UTC') | old row's build time | legacy_fills_wallet | output-only | wt.fills |
| migrated_at | DateTime64(3,'UTC') DEFAULT now64(3) | server time of the copy | never selected | never read | none |

"yes (diff)" and "output-only" for legacy_fills columns are INFERRED from the SELECT list only (every column except `migrated_at` is selected by `legacy_fills_wallet`); which fields the P-5 diff compares was not traced in `legacy_diff.rs` (not traced).

---

# Part B: the legacy `wt` database

Scope note. The older `wt` database holds 15 objects: 13 tables and 2 materialized views. Only `wt.fills`, `wt.token_identity` and `wt.wallet_coverage` hold rows. Other crates touch `wt.*` too (`crates/st-indexer/src/wt_lane.rs`, `identity_ch.rs`, `search_ch.rs`, `token_card_backfill.rs`; `crates/st-wallet-tracking/src/{sink,read,rekey}.rs`). The task limited the trace to the tracker and st-api, so the "read by" columns below name only `st-wallet-tracker` and `st-api` statements and say so where another crate also reads or writes.

Production shape versus repo DDL. The production column lists differ from `migrations/clickhouse/0026` and `0041`: `wt.fills` has `chain` as the last column (38th, not in the sort key) and `UInt64` amounts where 0026 says `UInt128`; `wt.wallet_coverage` has `chain` last (27th) and `ORDER BY (wallet, parser_version)`. The repo's own explanation for `wt.token_identity` is `migrations/clickhouse/0186_wt_token_identity_reshape.sql:1-30`: "0041 first created the table with supply_raw UInt64 and ORDER BY (mint). a248dd497 edited 0041 in place ... 0050 refuses a non-empty table ... The boot's chain lane then added chain as a plain column. So production kept the OLD table plus a chain column". 0186 rebuilt `wt.token_identity` only (production now shows `ORDER BY mint, chain` and `supply_raw UInt128`). The same mechanism explains `wt.fills` and `wt.wallet_coverage` (INFERRED: 0050 refused them for the same reason; no reshape file exists for them).

## 20. wt.fills

### 20.1 Grain, DDL, intent

- One row = one wallet's movement of one mint in one transaction (a position mint; quote legs are not rows, `rows.rs:236-238`).
- Production DDL: `ReplacingMergeTree(ver) PARTITION BY intDiv(slot, 216000) ORDER BY (wallet, slot, signature, leg_index) SETTINGS index_granularity = 2048, non_replicated_deduplication_window = 1000`; 13,068,867 rows, 2,419 parts in 1,420 partitions (inventory).
- Intent, quoted from `migrations/clickhouse/0026_wallet_tracking.sql:80-213` (the repo text; its sort key is `(wallet, chain, slot, signature, leg_index)`, production lacks `chain` in the key): "PURPOSE: THE LEDGER, and the sole truth. One row per (tracked wallet, transaction, token leg)." Why `wallet` leads: "it is both the read filter and the lowest-cardinality key column (~895 tracked wallets)". Why the partition is `intDiv(slot, 216000)`: "because 8.4 layer 2 requires the partition key to be INVARIANT under re-derivation: block_time is not ... slot cannot vary." Why `index_granularity = 2048`: "R5 leg B returns ~50 rows (one wallet-day) ... 8192 reads 8 192 rows to return 50." Why `ver`: "VERSION COLUMN = `ver UInt32` ... LAST-WRITER-WINS = HIGHEST `ver` SURVIVES ... 1 = live stream, 2 = heal-lane re-derivation, 3+ = operator repair". Reads dedup by `LIMIT 1 BY <full sort key>`, never FINAL (`0026:114-116`).
- The tracker's own DDL comment (`D1:151-153`) says it copied "the live writer's 28-column list": the 28 columns are `FILL_COLUMNS` (24) plus `FILL_COLUMNS_TAIL` (4) (`SAAPI/ch.rs:36-76`).

### 20.2 Who writes / reads

| Who | Code | Notes |
|---|---|---|
| st-api reconcile lane | `SAAPI/reconcile.rs:380-445` builds rows (`source` "backfill", `writer_epoch` 0, `recorded_at` now); `SAAPI/ch.rs:154-188` `fill_row_json`, insert `SAAPI/ch.rs:262-300` | one-time RPC walk per wallet (`WT_RECONCILE_*`, `reconcile.rs:146-157`); writes only the 28 columns |
| st-indexer live lane | `crates/st-indexer/src/wt_lane.rs:1-60` | `WT_LIVE_FILLS` absent means off; ships dark |
| st-wallet-tracking sink | `crates/st-wallet-tracking/src/sink.rs:356` | outside the scope |
| tracker | none (the tracker only copies from it once) | |
| reads | st-api `read_fills` (`SAAPI/ch.rs:518-585`, 18 columns), `read_transfers` (`SAAPI/ch.rs:625-680`, 6 columns); tracker `legacy_source_fills` (`legacy_copy.rs:207-219`, 28 columns, `WHERE chain = ...`) | st-wallet-tracking `read.rs:96-220` also reads (not traced) |

`read_fills` SQL: `SELECT slot, signature, leg_index, side, mint, token_raw, token_decimals, value_kind, value_lamports, quote_mint, quote_raw, quote_decimals, activity, venue, source, toUnixTimestamp64Milli(block_time), tx_fee_lamports, is_fee_payer FROM wt.fills WHERE wallet = ... ORDER BY slot, signature, leg_index, ver DESC LIMIT 1 BY wallet, slot, signature, leg_index` (`SAAPI/ch.rs:535-543`). `read_transfers` adds `WHERE value_kind = 'none' AND token_raw > 0` (`SAAPI/ch.rs:647-651`). Neither filters `chain`.

### 20.3 Column table (production order)

| # | column | prod type | meaning | set by | read by | needed? |
|---|---|---|---|---|---|---|
| 1 | wallet | String ZSTD(1) | base58 wallet | `ch.rs:156` | read_fills, read_transfers, legacy_source_fills (WHERE or select) | yes |
| 2 | slot | UInt64 | slot of the tx; partition and sort key | `ch.rs:157` | all three | yes |
| 3 | signature | String | tx signature | `ch.rs:158` | all three | yes |
| 4 | leg_index | UInt16 | position of the mint inside the tx's own mint ordering: non-zero per-mint deltas sorted by mint ascending after removing the value/quote leg, numbered from 0, so a replay yields the same key (`0026:127-136`, `rows.rs:252-258`) | `ch.rs:159` | all three | yes |
| 5 | ver | UInt32 DEFAULT 1 | version: 1 stream, 2 heal or backfill (`source_ver`, `rows.rs:227-232`), 3+ operator repair | `ch.rs:160` | `ORDER BY ... ver DESC` in st-api; legacy_source_fills selects it | yes |
| 6 | source | LowCardinality(String) DEFAULT 'stream' | `stream`, `heal`, `backfill` | `ch.rs:161` | read_fills, legacy | output-only |
| 7 | block_time | DateTime64(3) | ms | `ch.rs:162` | all three | yes |
| 8 | block_time_src | LowCardinality(String) | `blocks_meta`, `interpolated`, `wallclock`, `unknown` (`rows.rs:41-67`); st-api writes `blocks_meta` or `unknown` (`reconcile.rs:405-420`) | `ch.rs:163` | legacy_source_fills only | output-only |
| 9 | side | LowCardinality(String) | `buy` when the wallet gained the mint, `sell` when it lost it, from the delta sign (`rows.rs:263`) | `ch.rs:164` | read_fills, read_transfers | yes |
| 10 | venue | LowCardinality(String) DEFAULT 'unknown' | the tx's program label (`RowContext.venue`) | `ch.rs:165` | read_fills | output-only |
| 11 | program | String DEFAULT '' | not written by any writer (`SAAPI/ch.rs:36-40` "Columns the writer has no value for ... program ... take their DDL defaults") | none | never selected | never read |
| 12 | mint | String | token mint | `ch.rs:166` | all three | yes |
| 13 | token_raw | UInt64 (0026 text: UInt128) | magnitude in raw token units, direction in `side`; clamped to `u64::MAX` (`rows.rs:266`) | `ch.rs:167` | all three | yes |
| 14 | token_decimals | UInt8 | decimals from the tx's own balances | `ch.rs:168` | all three | yes |
| 15 | token_decimals_src | LowCardinality(String) | `tx_meta` or `conflict` from `fills_for` (`rows.rs:273-277`); `token_dim` is declared but never produced by `fills_for` | `ch.rs:169` | legacy only | output-only |
| 16 | token_post_observed_raw | UInt64 DEFAULT 0 | "Post-transaction balance summed over the accounts THIS TRANSACTION TOUCHED. Never the wallet's holding of the mint" (`0026:239-247`) | `ch.rs:170` | legacy only | output-only |
| 17 | token_accounts_observed | UInt16 DEFAULT 0 | how many of the wallet's accounts of the mint appeared in post balances (`0026:249-254`) | `ch.rs:171` | legacy only | output-only |
| 18 | token_accounts_closed | UInt16 DEFAULT 0 | how many were present pre and gone post | `ch.rs:172` | legacy only | output-only |
| 19 | activity | LowCardinality(String) DEFAULT 'unknown' | classifier label stored so readers do not re-derive: `swap`, `transfer_in`, `transfer_out`, `airdrop`, `sol_transfer`, `fee_only`, `wrap_unwrap`, `unknown` (`rows.rs:188-199`) | `ch.rs:173` | read_fills | yes (st-api fold) |
| 20 | value_kind | LowCardinality(String) | `sol`, `stable`, `none` (`rows.rs:112-130`); `none` = quantity moved with no value leg (transfers) | `ch.rs:174` | read_fills, read_transfers (WHERE `= 'none'`) | yes |
| 21 | value_leg_src | LowCardinality(String) DEFAULT 'none' | which branch produced the value leg: `native`, `wsol`, `stable`, `none` (`rows.rs:326-364`) | `ch.rs:175` | legacy only | output-only |
| 22 | value_lamports | UInt64 DEFAULT 0 | exact lamports of the native value leg (for the wSOL branch, the wSOL raw amount); 0 for a stable or none (`rows.rs:296-317`) | `ch.rs:176` | read_fills, legacy | yes |
| 23 | quote_mint | String DEFAULT '' | the quote leg's mint (wSOL or a stable) | `ch.rs:177` | read_fills | yes |
| 24 | quote_raw | UInt64 DEFAULT 0 | the quote leg in its own raw units (clamped to u64) | `ch.rs:178` | read_fills | yes |
| 25 | quote_decimals | UInt8 DEFAULT 0 | quote decimals | `ch.rs:179` | read_fills | yes |
| 26 | value_usd_e6 | Int64 DEFAULT 0 | micro-dollar value; not written | none | never selected | never read |
| 27 | value_usd_src | LowCardinality(String) DEFAULT 'none' | provenance label of the USD; stays `none` | none | never selected | never read |
| 28 | sol_usd_e6 | UInt64 DEFAULT 0 | SOL/USD rate at the fill; not written | none | never selected | never read |
| 29 | sol_usd_src | LowCardinality(String) DEFAULT 'none' | rate provenance | none | never selected | never read |
| 30 | sol_usd_at | DateTime64(3) DEFAULT 0 | rate time | none | never selected | never read |
| 31 | tx_fee_lamports | UInt64 DEFAULT 0 | the tx fee as W saw it (`d.fee_lamports`, `rows.rs:287`) | `ch.rs:180` | read_fills, legacy | yes |
| 32 | is_fee_payer | UInt8 DEFAULT 0 | 1 when W paid the fee | `ch.rs:181` | read_fills, legacy | yes |
| 33 | venue_fee_lamports | UInt64 DEFAULT 0 | not written | none | never selected | never read |
| 34 | venue_fee_known | UInt8 DEFAULT 0 | marker, not written | none | never selected | never read |
| 35 | writer_epoch | UInt64 DEFAULT 0 | writer generation; st-api writes 0 (`reconcile.rs:443`) | `ch.rs:182` | legacy only | output-only |
| 36 | recorded_at | DateTime64(3), no DEFAULT | the row's build time, ms ("`wt.fills` declares no DEFAULT for this, so omitting it would silently store the epoch", `rows.rs:177-179`) | `ch.rs:183` | legacy only | output-only |
| 37 | ingest_time | DateTime64(3) MATERIALIZED now64(3) | server write clock, forensics only | server | never selected | never read |
| 38 | chain | LowCardinality(String) DEFAULT 'solana' | chain slug; st-api never writes it (default) | DEFAULT | legacy_source_fills (WHERE) | yes (tracker only) |

### 20.4 Notes

- Never selected by the tracker or st-api: `program`, `value_usd_e6`, `value_usd_src`, `sol_usd_e6`, `sol_usd_src`, `sol_usd_at`, `venue_fee_lamports`, `venue_fee_known`, `ingest_time` (9 columns). None of the first eight is written by the st-api writer either.
- Duplication: `side`, `value_kind`, `activity` are derived from deltas and the class; the same movement is now in `wallet_tracker.legs` (`kind`, `delta_raw`, `value_*`) and `wallet_tx` (`fee_total`, `is_fee_payer`, `block_time`); `legacy_fills` was to copy these once.
- Types: the production amounts are `UInt64` and `rows.rs:266` clamps to `u64::MAX`; `st-api` clamps again (`scaled`, `wallet_ledger/mod.rs:139-147`: "`wt.fills.token_raw` is `UInt64`"). The tracker's `LegacyFillRow` declares `token_raw`, `token_post_observed_raw`, `value_lamports`, `quote_raw`, `tx_fee_lamports` as `u128` (`legacy_copy.rs:80-122`) and reads them from this table in RowBinary (`legacy_copy.rs:595`). INFERRED: against production's `UInt64` columns this would shift bytes; `legacy_fills` holds 0 rows in production, so the copy has not been run against this shape (not verified).

## 21. wt.token_identity

- Grain: one row = one mint's identity (symbol, name, image, decimals, supply), per chain. Production: `ReplacingMergeTree(ver) ORDER BY (mint, chain) SETTINGS index_granularity = 1024`, 1,860,634 rows (inventory). Intent (`0041:289-313`): "what a mint IS, for every mint the wallet ledger ever shows ... fetched ONCE per mint and kept forever." `ORDER BY (mint, chain)`: "so a refresh (a mutable token's image changed) is an append that outranks the old row. `mint` still leads, so the batched `WHERE mint IN (...)` read stays a primary-index prefix read." The key's second column: "CREATE2 deploys the SAME contract address on Ethereum, Base and BSC" (`0041:317-320`).
- Writers: st-api `write_token_identities` (`SAAPI/ch.rs:899-985`, `src` "das", `ver` = `fetched_at_ms`); st-indexer `identity_ch.rs:470` (outside the scope). Readers: st-api `read_token_identities_with` (`SAAPI/ch.rs:762-790`): `SELECT mint, symbol, name, image_uri, json_uri, decimals, decimals_known, supply_raw, supply_known, token_program, src, fetched_at FROM wt.token_identity WHERE mint IN (...) ORDER BY mint, ver DESC LIMIT 1 BY mint` (no `chain` filter); st-indexer `identity_ch.rs:157,247`, `search_ch.rs:2383`, `token_card_backfill.rs:728` (not traced).

| # | column | prod type | meaning | set by | read by (st-api) | needed? |
|---|---|---|---|---|---|---|
| 1 | mint | String ZSTD(1) | token mint, base58 (validated before write, `ch.rs:930`) | `ch.rs:934` | WHERE, ORDER BY, output | yes |
| 2 | chain | LowCardinality(String) DEFAULT 'solana' | second sort key column; st-api writes `solana` explicitly (`SOLANA_CHAIN`, `ch.rs:897`) | `ch.rs:937` | never selected or filtered by st-api | never read by st-api |
| 3 | ver | UInt64 | version = `fetched_at_ms` (a later fetch outranks, `ch.rs:942`) | `ch.rs:942` | ORDER BY `ver DESC` | yes |
| 4 | symbol | String DEFAULT '' | ticker | `ch.rs:943` | output | output-only |
| 5 | name | String DEFAULT '' | token name | `ch.rs:944` | output | output-only |
| 6 | image_uri | String DEFAULT '' | image URL | `ch.rs:945` | output | output-only |
| 7 | json_uri | String DEFAULT '' | metadata JSON URL | `ch.rs:946` | output | output-only |
| 8 | decimals | UInt8 DEFAULT 0 | decimals; meaningful only with `decimals_known = 1` | `ch.rs:947` | `(num(f[6]) == 1).then(...)` (`ch.rs:882`) | yes (an input to every rendered amount, `0041:320-321`) |
| 9 | decimals_known | UInt8 DEFAULT 0 | marker | `ch.rs:948` | same | yes |
| 10 | supply_raw | UInt128 (after 0186) | total supply raw units; "UInt128: an 18-decimal ERC-20 with a 1e9-token supply is 1e27 raw units" (`0041:329`); st-api reads it as `u64` (`ch.rs:883`, `num::<u64>` returns 0 on a larger value) | `ch.rs:951` (writes `u64`) | read | yes (market cap at buy time, `0041:305-307`) |
| 11 | supply_known | UInt8 DEFAULT 0 | marker | `ch.rs:950` | read | yes |
| 12 | token_program | LowCardinality(String) DEFAULT '' | token program label | `ch.rs:951` | output | output-only |
| 13 | src | LowCardinality(String) DEFAULT 'das' | provenance: `das` (Helius DAS, `CHAIN_SRC`, `identity.rs:231`) | `ch.rs:952` | output | output-only |
| 14 | fetched_at | DateTime64(3) | fetch time ms | `ch.rs:953` | output | output-only |
| 15 | ingest_time | DateTime64(3) MATERIALIZED now64(3) | server write clock; "Nothing reads it" (`0186:48-50`) | server | never selected | never read |

Never selected by st-api: `chain`, `ingest_time`. Duplicated: `ver` = `fetched_at` ms.

## 22. wt.wallet_coverage

- Grain: one row = one revision of "what the reconcile walk reached" for (wallet, parser_version). Production: `ReplacingMergeTree(rev) ORDER BY (wallet, parser_version) SETTINGS index_granularity = 256`, 688 rows. Intent (`0041:61-143`): "one row per (wallet, parser generation) stating what the reconcile walk REACHED. The reconcile lane reads it before anything else; a row with walk_complete = 1 returns the card with zero RPC calls". Why `index_granularity = 256`: "The read returns exactly ONE row, so a granule is pure waste: at 8192 a point lookup reads 8,192 rows to answer with one" (`0041:273-278`). Why `rev` and not a clock: "`rev` must increase with the AUTHORITY of the row and never with the clock" (`0041:127-134`). Unpartitioned "so two versions of one key can never be stranded in separate parts" (`0041:97-108`).
- Writers: st-api `write_coverage` (`SAAPI/ch.rs:463-510`, JSONEachRow, 25 keys). Readers: st-api `read_coverage` (`SAAPI/ch.rs:386-460`, 22 columns, `WHERE wallet AND parser_version ORDER BY rev DESC LIMIT 1`); tracker `legacy_source_coverage` (`legacy_copy.rs:226-235`, 9 columns, `WHERE chain = ...`, copied into Postgres `legacy_coverage`, `LEGACY_COVERAGE_UPSERT` `legacy_copy.rs:297-309`).

| # | column | prod type | meaning | read by | needed? |
|---|---|---|---|---|---|
| 1 | wallet | String | base58 wallet; wallet-keyed, not user-keyed | WHERE both | yes |
| 2 | parser_version | UInt32 | reconcile generation: a parser fix opens a NEW generation beside the old (`0041:85-95`) | WHERE both | yes |
| 3 | rev | UInt64 | engine version: authority, not clock; st-api sets "previous rev + 1" under a Redis lock | `ORDER BY rev DESC`; selected | yes |
| 4 | covered_from_slot | UInt64 | oldest slot the walk descended to ("THE HORIZON OF THE CARD") | both | yes |
| 5 | covered_to_slot | UInt64 | newest slot the walk started from | both | yes |
| 6 | walk_complete | UInt8 DEFAULT 0 | 1 only for `provider_exhausted` or `reached_covered` onto a complete earlier generation; "the column the entire one-time contract hangs off" (`0041:175-190`) | both | yes |
| 7 | stop_reason | LowCardinality(String) DEFAULT 'unknown' | why it stopped: `provider_exhausted`, `max_txs`, `max_pages`, `deadline`, `reached_covered`, `loop_guard`, `error`, `decode_hole` (`0041:192-203`); "Nothing may infer completeness from this column" | both | output-only |
| 8 | pages | UInt32 DEFAULT 0 | pages walked | st-api | output-only |
| 9 | txs_walked | UInt32 DEFAULT 0 | transactions walked (what the provider bills) | both | output-only (published coverage) |
| 10 | fills_written | UInt32 DEFAULT 0 | ledger rows written (a swap is several legs) | both | output-only |
| 11 | txs_quarantined | UInt32 DEFAULT 0 | transactions the derivation could not read, no fill written | st-api | output-only |
| 12 | oldest_block_time | DateTime64(3) DEFAULT epoch 0 | span the walk observed; epoch 0 = unknown sentinel, readers map it to None (`0041:222-232`) | st-api | output-only |
| 13 | newest_block_time | DateTime64(3) DEFAULT epoch 0 | same | st-api | output-only |
| 14 | state | LowCardinality(String) DEFAULT 'done' | `walking` mid-walk, `done` final | st-api | yes (serve partial vs final) |
| 15 | lanes | UInt8 DEFAULT 1 | parallel slot-window lanes the walk ran | st-api | output-only |
| 16 | walk_ms | UInt32 DEFAULT 0 | duration | st-api | output-only |
| 17 | funder | String DEFAULT '' | address that sent the first inbound SOL (Helius `/funded-by`) | st-api | output-only |
| 18 | funder_name | String DEFAULT '' | label | st-api | output-only |
| 19 | funder_type | LowCardinality(String) DEFAULT '' | label type | st-api | output-only |
| 20 | funded_lamports | UInt64 (0041 text: UInt128) | funding amount | st-api | output-only |
| 21 | funded_slot | UInt64 DEFAULT 0 | funding slot | st-api | output-only |
| 22 | funded_at | DateTime64(3) DEFAULT 0 | funding time | st-api | output-only |
| 23 | funding_src | LowCardinality(String) DEFAULT 'none' | `none` never asked, `checked` asked and no funder, `unknown` first credit not attributable, else the provider's source (`SAAPI/ch.rs:352-364`) | st-api | yes (decides if funding is re-bought) |
| 24 | reconciled_at | DateTime64(3) | when the walk finished ("as of") | both | output-only |
| 25 | recorded_at | DateTime64(3) | when this row was written; st-api writes `reconciled_at_ms` into it (`ch.rs:484`) | never selected | never read |
| 26 | ingest_time | DateTime64(3) MATERIALIZED now64(3) | server clock | never selected | never read |
| 27 | chain | LowCardinality(String) DEFAULT 'solana' | chain; not written by st-api; tracker filters on it | tracker WHERE | yes (tracker only) |

Never selected: `recorded_at`, `ingest_time`. Set by: `SAAPI/ch.rs:463-510` (every column except `chain` and `ingest_time`).

## 23. The 12 empty `wt` objects

All twelve are created at boot by st-indexer's `WT_SCHEMA` lane (`crates/st-indexer/src/persistence/clickhouse.rs:8675-8705,15099-15110`) from `migrations/clickhouse/0026_wallet_tracking.sql`. Neither `st-wallet-tracker` nor `st-api` reads or writes any of them. Rows per production inventory: 0.

| object | purpose (0026 header) | code that writes or reads rows |
|---|---|---|
| wt.flows | non-swap balance movements (transfers, airdrops, wraps, mints, burns), no cost basis | none found; DDL and rekey tool only (`st-wallet-tracking/src/lib.rs:326`, `rekey.rs:589`) |
| wt.holdings | chain-observed token balances per (wallet, token_account) | none found; `rekey.rs:626` |
| wt.mint_mark | current price mark per mint as an integer ratio | none found; `rekey.rs:625` |
| wt.shed | recorded coverage holes | writers exist: `st-wallet-tracking/src/sink.rs:385-411,465` and `st-indexer/src/wt_lane.rs:586,910`; reader `st-wallet-tracking/src/read.rs:265` (`SELECT * FROM wt.shed`); empty because the live lane is off by default (INFERRED from `WT_LIVE_FILLS` absent means off, `wt_lane.rs:6-20`) |
| wt.subs | the subscription boundary per (user, wallet, era) | none found (`rekey.rs:344` counts it) |
| wt.token_dim | per-mint identity and decimals | none found; replaced by `wt.token_identity` (`0041:294-303`) |
| wt.user_feed | per-subscriber fan-out of `wt.fills`, the Live Trades source | none found; "No wt.user_feed write" (`st-api/src/wallet_ledger/mod.rs:36-38`) |
| wt.user_daily | per user per wallet per day PnL rollup (AggregatingMergeTree) | none found |
| wt.user_daily_mv | materialized view `user_feed` -> `user_daily` | fires only on `user_feed` inserts, so never |
| wt.user_wallet_position | per (user, wallet, mint, month) partial sums | none found |
| wt.user_wallet_position_mv | materialized view `user_feed` -> `user_wallet_position` | never fires |
| wt.watch | per-wallet arming state | none found |

---

# Part C: closing sections

## 24. Cross-table duplication summary

| Value | Stored in | Which copy the code reads |
|---|---|---|
| chain | every table (19 + 3) | the key copy of each table; always `solana` |
| wallet, height, signature, tx_index | raw_tx, wallet_tx, legs (and `raw_tx.body.slot/signature/tx_index`) | the table being read; raw_tx and the other two are never joined. `read_body` cross-checks `body.slot` and `body.signature` with the raw_tx key (`REDER:811`) |
| block_time | raw_tx.block_time, wallet_tx.block_time, legs.block_time, `body.block_time_ms` | wallet_tx for tx-level logic (`FOLD/mod.rs:1389..1661`), legs for leg events (`FOLD/events.rs:976`, `mod.rs:2573`); raw_tx.block_time only to repair a body with no time (`REDER:807-809`) |
| source | raw_tx, wallet_tx, legs | none in the fold; raw_tx.source and wallet_tx.source are never compared |
| parser_version | wallet_tx, legs, quarantine, and `ver >> 48` | `ver >> 48` (`ROWS:2005-2020`); the column is carried |
| ver | wallet_tx, legs (same value for one write, `ROWS:2133-2141`) | both, to detect a torn read |
| leg_count / legs rows | wallet_tx.leg_count, count of legs rows | both, invariant I19 (`FOLD/mod.rs:2160-2164`) |
| wrap_delta / wrap legs | wallet_tx.wrap_delta, sum of legs.delta_raw where role = wrap | neither is cross-read; the fold reads the legs' `post_observed_raw` for the wSOL balance (`FOLD/mod.rs:2562`) |
| fee_total / fee_base / fee_priority | wallet_tx (three columns), `body.fee` | `fee_total` only |
| native_pre / native_post / native_delta | wallet_tx (three), `body.pre_lamports/post_lamports` | `native_post` (balance), the other two only in `UnreadBalances` |
| pf_*_route (tx) vs `route_fee_raw` (leg) | wallet_tx.pf_ours_route, pf_other_route; legs.route_fee_raw | the leg value (`FOLD/mod.rs:2446-2449`); the tx columns are not read |
| quote fee asset | wallet_tx.quote_fee_asset, legs.value_asset of the stable leg | wallet_tx for the fee stamp (`FOLD/mod.rs:2398`) |
| applied key of a card | wallet_card.height/tx_index/signature, `wallet_card.ckpt.applied_through`, packed in ver_hi | the columns (`CC:801-855`); the ckpt JSON key is checked equal at write (`CC:1741-1750`) |
| slot, base, ver_hi, ver_lo | wallet_card, pos_state, pos_ckpt, wallet_bucket | compared across tables by the read rules (`CC:2031-2075`) |
| method | wallet_card, pos_state, pos_ckpt, wallet_bucket, wallet_card_pending | each table's key |
| `state`, `last_ms`, `asset` | pos_state columns and `pos_state.report` JSON | the columns for filtering, the JSON for the figures |
| `ckpt_version` | pos_ckpt.ckpt_version and `AssetCkpt.version` | the column (`CC:2018-2021`) |
| price series | wallet_tracker.sol_usd_minute and Postgres `sol_usd_minute` | the API loads the Postgres series at start (`DOC:1551`); the tracker rate book reads the ClickHouse series (`rates_ch.rs:95-120`) |
| epoch | writer_epochs.epoch, `writer_epoch` on four tables, top bits of `copy_outbox.seq` | each as written |
| legacy ledger | wt.fills (13 M rows) and wallet_tracker.legacy_fills (0 rows) | st-api reads wt.fills; the tracker's legacy copy has not run in production |

## 25. Disagreements: DDL comments and doc versus code

| # | Statement | Where | What the code does |
|---|---|---|---|
| 1 | watermarks include `replay.first_available` | `D1:101-102`, `DOC:1742` | no producer or reader of that name exists (grep of `first_available`); the code writes `<lane>.confirmed_block_ms`, `copy.<region>.durable_seq`, `shadow.*_hour`, `spend.parity.*` that the comment omits (`WR:149-153`, `copy/outbox.rs:138`, `shadow/runner.rs:55-56`) |
| 2 | `wallet_bucket.rated`: "until that lands every writer writes 0" | `D7:16-18` | `rated = flag(totals.rated && usd.is_some())` (`CC:991-992`) |
| 3 | `wallet_card_pending.ver` packs "(height, tx_index, txs)" | `D12:10-11` | adds a 24-bit generation above the height and clamps txs to 32 bits (`CC:544-560`) |
| 4 | legs "Identity (chain, wallet, signature, asset)" | `D1:54` | the ReplacingMergeTree key is `(chain, wallet, height, signature, asset)`; height is part of the identity; the I7 guard handles a signature seen at two heights (`WR:419,745-760`) |
| 5 | "Files after 0001 only add columns" | `DOC:1807` | files 0006, 0007, 0011, 0012 create tables (`D6:28,42,51`, `D7:23`, `D11:26`, `D12:18`) |
| 6 | `copy_outbox.commitment` has `finalized = 3` | `D1:146` | `Commitment` has two variants; `commitment_code` never returns 3 (`copy/outbox.rs:79-85`, `wire/copy.rs:426-429`) |
| 7 | `legs.decimals_src` has `unknown`, `conflict`, `token_meta` | `D1:64` | only `tx_meta` is ever written (`DEC:1006`); a decimals conflict quarantines the tx instead (`DEC:1063-1068`) |
| 8 | `legs.value_src` has `per_ix`; `asset_kind` has `perp` | `D1:58,68` | reserved, never produced (`MODEL:357-364,415-436`) |
| 9 | `wt.fills`, `wt.wallet_coverage` columns `UInt128`, key with `chain` | `0026:214-291`, `0041:145-286` | production has `UInt64` amounts and no `chain` in the key (inventory); 0186 explains the mechanism for token_identity only |
| 10 | `index_granularity` 2048, 1024, 256 on the card, raw and ckpt tables | `D1`, `D11` | no reason is given in DDL comments; only `DOC:1565-1597` explains the wallet read cost |

## 26. Columns never selected by any statement (tracker and st-api)

| table | columns |
|---|---|
| raw_tx | recorded_at |
| legs | recorded_at |
| wallet_card | ver (computed; the halves are selected) |
| pos_state | recorded_at |
| pos_ckpt | write_id, recorded_at |
| wallet_bucket | ver, recorded_at |
| wallet_card_coverage | recorded_at |
| watermarks | updated_at |
| writer_epochs | started_at |
| sol_usd_minute | source, recorded_at |
| schema_log | app_version, applied_at |
| legacy_fills | migrated_at |
| wt.fills | program, value_usd_e6, value_usd_src, sol_usd_e6, sol_usd_src, sol_usd_at, venue_fee_lamports, venue_fee_known, ingest_time |
| wt.token_identity | ingest_time (and `chain`, which st-api neither selects nor filters) |
| wt.wallet_coverage | recorded_at, ingest_time |

Count: 16 in `wallet_tracker` and 12 in `wt` (counting `chain` of token_identity as selected by other crates, it is 11). `wallet_tx` has none: `recorded_at` is read by `version_probe`.

Read only by LGF (a tombstone or a test, never by the fold): legs `token_program`, `accounts_opened`, `accounts_closed`, `pool`, `pool_base_post`, `pool_quote_post`, `is_deleted`; wallet_tx `fee_base`, `fee_priority`, `fee_split_src`, the full `programs` array, `created_mints` (also `wallet_created_mints`).

Read by one rare statement: raw_tx (all columns: `raw_tx_wallet`, rederive only); slot_log (all columns: `slot_log_range`, no production caller); `quarantine` (`quarantine_page`, admin route); `wallet_card_coverage` (0 rows in production); `legacy_fills` (0 rows, daily P-5 only).

## 27. Heavy statements: used by the fold/decision or carried but unused

Definition. "used by the fold/decision" = a consumer outside the row mapping reads the value to decide, order, guard or compute. "carried but unused" = selected and deserialized, no such consumer found (any extra output-only use is noted). The heavy set: `fold_wallet_tx_page`, `fold_legs_page`, `fold_wallet_tx`, `fold_legs`, `fold_wallet_tx_capped`, `fold_legs_capped` (and the `_tail` and `activity_*` twins that share the SELECT lists), `raw_tx_wallet`, `card_heads`, `card_positions`.

### 27.1 wallet_tx statements (TXR, 44 columns)

| column | verdict | consumer or note |
|---|---|---|
| height | used by the fold | order key and ranges: `FOLD/mod.rs:1117`, `ROWS:2005-2020` |
| tx_index | used by the fold | `OrderKey` (`order.rs:35-50`) |
| signature | used by the fold | order key, join of legs (`ROWS:2005-2020`), funding record (`FOLD/mod.rs:2582-2587`) |
| block_time | used by the fold | `FOLD/mod.rs:1389,1417,1487-1488,1511,1655,1661` |
| block_time_src | carried but unused (fold); output-only in activity | `API/activity.rs:298` |
| failed | used | `FOLD/mod.rs:1499,1547`, `events.rs:639,812` |
| err | carried but unused | no consumer found |
| is_fee_payer | used | `FOLD/mod.rs:2407` |
| is_signer | used | `FOLD/mod.rs:2407`, `intent.rs:207` |
| native_pre | used (one check) | `API/pnl.rs:389` |
| native_post | used | `FOLD/mod.rs:2557` |
| native_delta | used (one check) | `API/pnl.rs:388` |
| wrap_delta | carried but unused | only `core/invariants.rs:232` (simulator) |
| fee_total | used | `FOLD/fees.rs:26`, `events.rs:627`, `mod.rs:2388,2431` |
| tip | used | `FOLD/mod.rs:2389,2432` |
| pf_ours_wallet | used | `FOLD/mod.rs:2394,2433` |
| pf_other_wallet | used | `FOLD/mod.rs:2395,2434` |
| venue_fee_wallet | used | `FOLD/mod.rs:2435`, `fees.rs:30` |
| pf_ours_route | carried but unused | only `API/portfolio.rs:481` |
| pf_other_route | carried but unused | only `API/portfolio.rs:482` |
| pf_ours_quote | used | `FOLD/mod.rs:2400,2452` |
| pf_other_quote | used | `FOLD/mod.rs:2401,2461` |
| quote_fee_asset | used | `FOLD/mod.rs:2398,2453` |
| rent_paid_own | used | via `rent_locked_delta()` (`MODEL:784-795`, `FOLD/mod.rs:1533`) |
| rent_refund_own | used | same |
| rent_paid_other | used | `FOLD/mod.rs:2436`, `fees.rs:31` |
| rent_refund_other | used | `FOLD/mod.rs:188,2437` |
| rent_gifted | used | `FOLD/mod.rs:189,1540` |
| rent_closed_away | used | `FOLD/mod.rs:1544` |
| swap_native | used | `FOLD/events.rs:643,696`, `mod.rs:184,201` |
| transfer_native | used | `FOLD/mod.rs:187,201`, `intent.rs:217` |
| unexplained | used | `FOLD/events.rs:741` |
| unattributed_value | used | `FOLD/events.rs:692,750,897` |
| leg_count | used | `FOLD/mod.rs:2160` |
| class | used | `FOLD/events.rs:643,677,958` |
| venue | used | `FOLD/intent.rs:182` |
| intent_programs (from programs) | used | `FOLD/intent.rs:179` |
| flags | used (10 of 18 bits) | `FOLD/events.rs:741-770`, `mod.rs:198,2556`, `intent.rs:218`, `hot.rs:541`; not consumed: FEE_SPLIT, CFG_TREASURY_MISSING, TIME_INTERPOLATED, LP_RECOGNIZED, FAILED_TX, VIA_TRENCHERS_MANUAL, VIA_TRENCHERS_BOT, FEE_RATE_MISMATCH, FEE_ON_TYPED_AMOUNT (and bit 6 is EVM-only) |
| source | carried but unused | no consumer on a read row |
| parser_version | carried but unused | guard uses `ver >> 48` |
| cfg_rev | carried but unused | copied to legs' provenance only |
| writer_epoch | carried but unused | copied to legs' provenance only |
| ver | used | `FOLD/mod.rs:1139`, `ROWS:2005-2020`, `FOLD/checkpoint.rs:127-147` |
| transfer_counterparty | used | `FOLD/mod.rs:202`, `intent.rs:222` |

Totals: 44 columns; 35 used (2 of them in one check each); 9 carried but unused by the fold, of which 8 have no consumer at all (`err`, `wrap_delta`, `pf_ours_route`, `pf_other_route`, `source`, `parser_version`, `cfg_rev`, `writer_epoch`) and 1 is output-only in the activity page (`block_time_src`).

### 27.2 legs statements (LGR, 25 columns)

| column | verdict | consumer or note |
|---|---|---|
| height, tx_index, signature, asset | used | order key and join |
| asset_kind | used | `FOLD/mod.rs:2565`, `lp_pool.rs:205` |
| role | used | `FOLD/trades.rs:48`, `events.rs:647,656,684` |
| kind | used | `FOLD/trades.rs:51`, `events.rs:572`, `mod.rs:656,993` |
| leg_index | carried but unused (fold); output-only | `API/activity.rs:289` sort; `service/events/ckpt.rs:675` tie-break |
| delta_raw | used | `FOLD/events.rs:570,648,833` |
| decimals | used | `FOLD/events.rs:657,981`, `mod.rs:2571` |
| decimals_src | used | `FOLD/events.rs:765` |
| pre_observed_raw | used (one check) and activity lifecycle | `API/pnl.rs:393`, `API/activity.rs:83-100` |
| post_observed_raw | used | `FOLD/mod.rs:2562,2572` |
| value_asset | used | `FOLD/events.rs:571,587,684` |
| value_raw | used | via `value()` |
| value_src | used | `FOLD/intent.rs:196`, `quoted.rs:63` |
| route_fee_raw | used | `FOLD/mod.rs:2449`, `events.rs:578` |
| counterparty | used | `FOLD/mod.rs:994`, `events.rs:982`, `lp_pool.rs:251` |
| flags | used (2 of 8 bits) | `FOLD/events.rs:753-765`, `quoted.rs:63` |
| source | carried but unused | |
| parser_version | carried but unused | guard uses `ver >> 48` |
| ver | used | guard and torn check |
| block_time | used | `FOLD/events.rs:976`, `mod.rs:2573` |
| fills | used | `FOLD/trades.rs:232`, `windows.rs:197`, `buckets.rs:335` |
| lp_share_bps | used | `FOLD/lp_pool.rs:495` |

Totals: 25 columns; 22 used; 3 carried but unused by the fold (`source`, `parser_version` have no consumer; `leg_index` is output-only).

### 27.3 raw_tx_wallet (9 columns)

| column | verdict | consumer |
|---|---|---|
| chain, wallet | used (filters) | |
| height | used | order and `read_body` check (`REDER:811`) |
| signature | used | order and `read_body` check |
| tx_index | carried but unused | `read_body` uses `body.tx_index` |
| block_time | used (conditionally) | `REDER:807-809` |
| source | carried but unused | |
| norm_version | used | `REDER:797-806` |
| body | used | `REDER:807` |

### 27.4 card_heads (43 selected columns)

| column group | verdict | consumer |
|---|---|---|
| chain, wallet, method | used (key) | |
| fold_version, height, tx_index, signature, ledger_txs, writer, stale, floor_* | used | `stored_of` (`CC:801-855`), `accepts`, `mark_stale`, `misses_pending` (`CS:607-680`) |
| usd_final, rate_known, rate_boot, rate_generation, rated | used | `CS:865-869`, `CC:1522`, `API/pnl.rs:1869` |
| ledger_known, ledger_rows, ledger_max_recorded_at_ms | used | `folded_from_an_older_ledger` (`CS:652-667`), `API/card_read.rs:229` |
| ledger_legs | output-only | `API/monitor.rs:451` (`as_of`) |
| complete, native_balance_known, native_balance_raw | output-only | `API/monitor.rs:446,456` |
| last_tx_known, last_tx_ms, undated_txs | used | `API/card_read.rs:215`, `API/pnl.rs:1724,1881` |
| slot, base, base_ver_hi, base_ver_lo, ver_hi, ver_lo | used | read rules (`CC:2031-2075`) |
| write_id | carried but unused | not read by `stored_of` |
| recorded_at | used | `misses_pending` (`CC:857-863`) |
| has_buckets | used | `CC:1508-1513,2543` |
| aggregates_known, aggregates | used | `FOLD/report.rs:735-900,3762-3964` |
| ckpt_known, ckpt | used | `CC:1904-1960` |

### 27.5 card_positions (12 selected columns)

chain, wallet, method, slot, asset, state, last_ms, report, base, ver_hi, ver_lo: used (`CC:2468-2490`; `state` and `last_ms` also in the WHERE and ORDER BY). `write_id`: carried but unused.

### 27.6 Counts

| statement set | columns selected | carried but unused (no consumer) | carried but unused by the fold but output-only |
|---|---|---|---|
| TXR | 44 | 8 | 1 |
| LGR | 25 | 2 | 1 |
| raw_tx_wallet | 9 | 2 | 0 |
| card_heads | 43 | 1 | 0 (3 output-only in monitor: `complete`, `native_balance_raw`, `ledger_legs`) |
| card_positions | 12 | 1 | 0 |
| total | 133 | 14 | 2 |

## 28. Could not determine

1. Why `index_granularity` is 2048, 1024 and 256 on these tables beyond the one-granule-per-part argument in `DOC:1565-1597`: no DDL comment or doc sentence states a measurement.
2. Which exact transfers `fees::collect` books as tip, platform fee (ours or other) and venue fee: the classification uses directory lists (`core/svm/directory.rs`, `config.rs`); the lists were not traced, so the "who is the recipient" meaning of `tip`, `pf_*`, `venue_fee_wallet` is stated only at the level of `Fees` (`fees.rs:119-137`).
3. The sub-fields of `PositionReport` (`qty`, `basis`, `flows`, `axiom_episodes`, `sale_groups`, `episode_tally`), of `CardAggregates` (`FeeTotals`, `WalletScalars`, `LinesAcc`, `WalletBalances`, `TxnCounts`), of `BucketV2` (`FeePart`) and of `Position<M>` inside `pos_ckpt.ckpt`: only top-level fields were listed.
4. Which fields of `legacy_fills` the P-5 daily diff compares (`service/shadow/legacy_diff.rs`): the table has 0 rows in production, so no read path runs.
5. Whether anything outside the two crates scoped here reads `wallet_tracker.*`: the inventory found none; not re-checked beyond `git grep` of `wallet_tracker.` patterns.
6. Which columns `st-wallet-tracking/src/read.rs` and `st-indexer` select from `wt.fills`, `wt.token_identity`, `wt.shed`: outside the scope, so the "never selected" list for `wt.*` is for the tracker and st-api only.
7. Whether the `armed_log.reason` values `boot` and `admin` are ever written: `Membership::on_applied` emits `control`, `budget`, `membership` only (`membership.rs:629-660`); other writers of `ArmedRecord` were not found, but the grep covered `ArmedRecord {` constructions only.
8. The `ReplacingMergeTree` tie rule for equal `norm_version` in raw_tx (INFERRED from the card code comment `CC:170-176`).
9. The vocabulary of `wt.wallet_coverage.funding_src` provider values and `wt.fills.venue` labels (`tx.program` strings): the code passes them through; the source list was not traced.
10. How often `legs.value_src = 'market'` or `per_ix` occurs in production: not available from code (`per_ix` has no producer).
11. The meaning of `ledger_max_recorded_at_ms` at a hot write: `ledger_known = 0`, so the three ledger columns are 0; the stored values for a hot head are `0`, not unknown, behind the marker (`CC:901-904`).
12. `wallet_card_pending` and `wallet_card_coverage` production behaviour (49 and 0 rows in the inventory): the code paths were traced, the rows were not seen.
