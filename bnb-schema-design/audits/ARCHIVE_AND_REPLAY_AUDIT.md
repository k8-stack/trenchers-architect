# BNB archive, backfill and replay code audit (phase 1, part B)

**Purpose.** Inventory what raw capture, archive, backfill and replay code exists on branch `BNB`, and compare it with the Robinhood v3 tools (L10, L11, L12).
**Summary.** BNB has no raw capture, no archive reader or writer and no replay. Its only history path is a backward `eth_getLogs` walk over launchpad topics. Derived tables cannot be rebuilt from anything stored. Everything useful (`tools/hood-archive`, `scripts/hood`, `foldv3`) exists only on `feat/hood-v3`, and is Robinhood-specific in names and defaults.
**Status.** Complete for code. Blob contents are covered by another agent. No run, no build.
**Owner session.** Phase 1 audit agent, part B (archive and replay).
**Last updated.** 2026-11-25.
**Sources.** `origin/BNB` (`444597b2b8`) and `origin/feat/hood-v3`, read with `git archive` into a scratch folder. Searches over the whole BNB tree for `hypersync`, `envio`, `raw_blocks`, `raw_logs`, `bnb_raw`: no hit. Paths are under `solana-terminal/`.
**Open questions.** (1) Does `bnb-pass1` on `hood-bf-vm` produce the same `v1/raw/{blocks,transactions,logs}` Parquet layout as Robinhood? (other agent). (2) Is BNB expected to rebuild with `evm-fold` replay as Robinhood did? (3) Which chain id and which block hash does the first handover checkpoint use?
**Next actions.** (1) Confirm the Blob layout from the other agent matches `v1/raw/...` Parquet. (2) Port `tools/hood-archive`, `scripts/hood` and `foldv3` to a `feat/bnb-v3` branch with BNB names and a measured folder size. (3) Add Four.meme, Flap BSC, OpenFour, PancakeSwap v2/v3 decoders to the fold. (4) Add a hash-bearing handover checkpoint.

---

## 1. The answer in short

| Capability | BNB (`origin/BNB`) | Robinhood v3 (`origin/feat/hood-v3`) |
|---|---|---|
| Raw blocks, transactions, all logs stored | No | `blocks`, `raw_transactions`, `raw_logs` tables; Blob archive v1 |
| Full calldata and receipts | No | calldata in archive (decision D2) |
| Archive downloader | No | `tools/hood-archive/hood_archive.py` (584 lines, resumable, manifest, Parquet zstd) |
| Load archive into ClickHouse | No | `scripts/hood/load_archive_folder.sh` |
| Replay / fold from raw | No | `foldv3/replay.rs`, `scripts/hood/replay_archive.sh`, `k8s/testing/evm/evm-fold-replay-job.yaml` |
| Parallel backfill by folder | No | `scripts/hood/backfill_parallel.sh`, `backfill_balances.sh`, `backfill_state_inputs.sh`, `foldv3/backfill.rs`, job yaml |
| Handover checkpoint with real hash | No | `scripts/hood/backfill_finish.sh`, `checkpoints`, `headsig.rs` |
| Export finished folders to Blob | No | `export_folder.sh`, `export_daily.sh`, cronjob yaml |
| Compare two builds | No | `compare_backfill.sh/.sql` |
| Correction of reorged blocks | No | `foldv3/correct.rs` |

## 2. What BNB has for history

| Component | File | What it does | Limit |
|---|---|---|---|
| Backward walk | `bin/evm_indexer.rs:~355-365,1089` (`next_backfill_span`), `indexer.rs` | Walks `eth_getLogs` downward from the cold floor to `backfill_target` using curve topics only, 500 blocks per call, bisecting on refusal | Default target is head minus 1,000,000 blocks (about 5 days at 0.45 s, ESTIMATE) unless `ST_EVM_START_BLOCK` is set. Stores decoded launchpad rows only |
| Cold start | `evm_indexer.rs:94,~340` | With no watermark, start at head minus 20,000 | A new BNB database has about 2.5 h (ESTIMATE) of forward history |
| Heal range | `writer.rs:956 heal_range_for`, `watermark.heal_from/heal_to` | Records a gap the walk claimed but did not scan | 04a: Robinhood's heal was never set; same code |
| Holder catch-up | `indexer/catch_up.rs` | Replays `Transfer` logs per tracked token from its launch, through RPC | About 1,000 tokens (500 newest plus wanted); rebuilt on every restart |
| v2 lane catch-up | `v2_lane.rs` (`CATCH_UP_CAP` 256, `RESOLVE_MAX_TRIES` 30, `PENDING_CAP` 8,192, `PAIR_CAP` 5,000) | Reads a graduated pair's swaps from its graduation block | Work beyond a cap is dropped with a log line (ARC-04) |
| v4 pool lane tail | `pool_lane.rs` | Tail and bounded catch-up | Same drop rules |
| `evm-probe` | `bin/evm_probe.rs` | Read-only decode and soak diagnostic, optional writes | Not a backfill |
| ClickHouse MV population | `k8s/testing/evm/migrate.sh:80-230`, migration 0064 | Re-populates candles and trader_daily from `trades` once | Rebuilds derived views from `trades`, not from raw chain data |
| Docs | `docs/architecture/pulse-evm-schema.md`, `st-indexerd-evm.md` | Describe the same | No archive section |

Nothing writes a raw block, a raw log of a non-decoded topic, a transaction, calldata or a receipt. Decoded rows are the only copy of chain data (L10 fails).

## 3. Can derived tables be rebuilt?

| Derived table | Rebuildable from what BNB keeps? | How |
|---|---|---|
| `candles_1s`, `candles_1m`, `trader_daily` | Yes, from `trades` | `migrate.sh` population pass (needs the indexer scaled to zero; TTL 30/30/90 days drop old rows, so older history is rebuilt only if `trades` is complete) |
| `holders`, `token_holders`, `wallet_cohorts` | No | Rebuilt by the running process from `Transfer` logs over RPC, for about 1,000 tokens only |
| `tokens`, `pools`, `v2_pairs` | Partly | Re-walk of launch topics via backfill; names, media and decimals come from `eth_call` again |
| `trades` | Only for the walked range and venues | Re-run `eth_getLogs` over the chain through the node (no stored raw data) |
| Dollar values | No | Never stored (IDX-05) |
| Anything for a non-decoded venue | No | Never captured (IDX-04) |

So a new decoder (for example PancakeSwap v3) or a fixed attribution rule (IDX-06) means a fresh chain download, as Robinhood had before v3. This is the exact problem decision D2 and the Blob archive solved.

## 4. Comparison with hood-v3 tools

| Tool (hood-v3) | Generic or Robinhood-specific | To reuse for BNB |
|---|---|---|
| `tools/hood-archive/hood_archive.py` | Mostly generic JSON-RPC to Parquet; 5 mentions of `HOOD_`/robinhood (env name `HOOD_RPC_URL`, paths `v1/...`) | Parametrise env names and chain id; keep layout so loaders work |
| `scripts/hood/_common.sh` | 37 mentions: namespace, database `robinhood`, SAS handling | Copy and rename to `bnb`, `bnb_raw`, `bnb_scratch`; keep SAS-on-stdin |
| `load_archive_folder.sh`, `export_folder.sh`, `export_daily.sh`, `drop_archive_folder.sh` | Folder size 1,000,000 blocks hard-coded (`FOLDER`); BNB at about 2.2 blocks per second (ESTIMATE from 0.45 s) makes 1M-block folders about 5 days each, so partition and folder size must be re-chosen from measured volume | Re-derive folder size (PROMPT L2, L11) |
| `backfill_parallel.sh` (B2 balances, A1 registry, A2 prices, trades workers, state last) | Phase steps are generic; SQL and decoders are Robinhood (Pons, Flap, Uniswap v4, USDG) | New decoders for Four.meme, Flap BSC, OpenFour, PancakeSwap v2/v3 needed in `foldv3` |
| `backfill_finish.sh`, `headsig.rs` | Generic mechanism (checkpoint with real hash, parentHash check on first header) | Direct reuse |
| `foldv3/*` | Robinhood venues and quote tables, chain profile pattern shared with BNB (`st-evm-core/src/chain.rs`) | Port the venue set; the fold engine and window/commit/lease code are chain-neutral |
| `compare_backfill.sh/.sql`, `gapfill_prepare.sh` | Generic | Reuse |
| `k8s/testing/evm/evm-fold-*.yaml` | Namespace `ft-1`, Robinhood database | Own namespace and database names |

Reuse is explicitly allowed for shared libraries and scripts (PROMPT section 0). Sharing databases, checkpoints or config is not.

## 5. What BNB code did get right

* Walk never claims a block it did not scan: `commit_watermark` refuses to move above what the flush token proves (`writer.rs:2182-2200`).
* A range the node refuses is halved, never skipped; a single refused block is an error (`http_rpc.rs:456-496`, `v2_lane.rs` header).
* Boot seed of the insert-once set before the first stage (`evm_indexer.rs:~372`).

## Defects

| ID | Item | Severity | Evidence |
|---|---|---|---|
| ARC-01 | No raw capture: blocks, transactions, receipts, calldata and non-decoded logs are never stored; decoded rows are the only copy, so any decoder or attribution fix forces a new download | high | Whole-tree search for `hypersync`, `envio`, `raw_*`, `bnb_raw` finds nothing; `writer.rs` tables list (INDEXER audit section 2) |
| ARC-02 | No replay or fold path on `BNB`: no `foldv3`, no `migrations/clickhouse-robinhood`, no loader, no export, no compare; only `feat/hood-v3` has them | high | `git ls-tree origin/BNB` has none of these paths |
| ARC-03 | Only history path is a topic-only `eth_getLogs` backward walk, default depth 1,000,000 blocks, launchpad venues only, 500 blocks per call; whole BNB history (tens of millions of blocks, ESTIMATE) by this route means more than 100,000 calls with no rate governor | high | `evm_indexer.rs:~355-365`; `config.rs:266`; no limiter (IDX-07) |
| ARC-04 | Lane catch-up drops work silently past caps (`CATCH_UP_CAP` 256, `PENDING_CAP` 8,192, `RESOLVE_MAX_TRIES` 30, `PAIR_CAP` 5,000, graduation channel 4,096); a dropped graduated pair has no history and nothing records the gap | med | `v2_lane.rs:97-124` |
| ARC-05 | Holder and cohort state exist only as a live RAM ledger over about 1,000 tokens, rebuilt by RPC replay after each restart; cannot be rebuilt in bulk from an archive (no balances-by-SQL path) | high | 04a section 1 point 9, same code; `indexer/catch_up.rs` |
| ARC-06 | No handover mechanism: no checkpoint with a real block hash, no first-header parent check, so a backfill from the archive cannot be joined to live without a gap or an overlap proof | high | `watermark` DDL 0051:293; `lane_cursors.block_hash` always `""` |
| ARC-07 | hood-v3 archive scripts assume 1,000,000-block folders and Robinhood names; at BNB block rate a folder is about 5 days (ESTIMATE), so partition and folder size must be chosen from measured volume before reuse | med | `tools/hood-archive/hood_archive.py` (`FOLDER`), `scripts/hood/_export.sh` |
| ARC-08 | Derived views have 30/30/90 day TTL and are created by a manual pass; rebuilding after the TTL needs complete `trades`, which BNB cannot guarantee (ARC-03) | med | 0058:90, 0060:31, 0062:66; `migrate.sh:112` |
| ARC-09 | No `bnb_raw` or scratch database convention in any BNB manifest or script; `pulse_evm` is shared with Robinhood | med | `migrate.sh`, `evm-lane.yaml:154` |
