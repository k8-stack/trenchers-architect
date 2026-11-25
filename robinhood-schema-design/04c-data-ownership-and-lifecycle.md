# Phase 4c: data ownership and lifecycle

Who owns each fact, how a fact moves from the chain to a screen, and how the system stays correct through restarts, replays and reorganisations.

**Labels.** MEASURED, CODE, ESTIMATE, HYPOTHESIS as in the other Phase 4 files. Anything about how ClickHouse behaves under this design is a HYPOTHESIS until tested on a scratch server (list in 04j section 4).

---

## 1. The answer in short

1. **One process folds the chain.** It reads blocks in order, decodes every selected log, keeps the running state in memory, and writes rows. It is the only writer of chain-derived tables. Nothing else decodes.
2. **Every fact has one owner.** A second copy exists only as the same rows in another sort order, filled by a view from the same insert.
3. **Events are written once and never changed.** Trades, token events and block rows have no version column and no delete flag.
4. **State carries its own position.** Each `token_state` row says which event it is valid up to. A restart cannot count an event twice.
5. **Writes are grouped in fixed block windows** (20 blocks, about 2 seconds). A window is the unit of commit, of retry, and of the insert token that makes a retry harmless.
6. **Rows are written a few blocks behind the head, not after finality.** Finality takes 25 to 27 minutes on this chain (MEASURED). Waiting is not an option for a trading screen. A reorganisation is handled by an explicit repair, which is expected to be rare and is measured from day one.
7. **History is loaded once from the Parquet archive by the same fold**, not by a second decoder written in SQL.
8. **Raw data lives in the archive.** ClickHouse keeps only the newest few million blocks of raw logs, until they are exported.

---

## 2. The layers

```
   chain (RPC)                            Azure Blob Parquet archive (blocks 0 to 120,626,215 exist)
       |                                           ^                       |
       v                                           | export, per folder    | one-time history load
  +----------------------------- the fold (one process) ---------------------------------+
  |  read window of 20 blocks -> decode -> price -> update state in memory -> write      |
  +---+---------------+----------------+-----------------+-----------------+-------------+
      v               v                v                 v                 v
  1 RAW           2 REGISTRY       3 EVENTS          4 STATE           6 CONTROL
  blocks          tokens           trades            token_state       checkpoints
  raw_logs        pools            token_events      balances          ingest_log
  raw_transactions                 quote_prices_1m                     reorg_log
                                       |                 |             archive_exports
                    views in the database, same insert   |
                                       v                 v
                              5 QUERY REPRESENTATIONS
                              candles_1m, candles_1h, token_trader_stats   (from trades)
                              token_board                                  (from token_state)
                              tokens_by_creator, pools_by_token            (from registry)

  separate worker (RPC calls, images):  token_meta
  operator:                             quote_assets
  not in the database:                  live push frames (memory -> Redis), ETH balances, curve reserves (RPC)
```

---

## 3. Finality on this chain, and what follows from it

| Fact | Value | Label |
|---|---|---|
| Block rate | 9.07 to 9.98 a second; about 10 blocks share one timestamp | MEASURED |
| `safe` behind the head | 10,891 to 12,120 blocks, 18 to 20 minutes (three readings) | MEASURED |
| `finalized` behind the head | 15,037 to 16,105 blocks, 25 to 27 minutes (three readings) | MEASURED |
| Same figures in the old design document (2026-10-29) | safe 8 to 9.5 min, finalized 14 to 16 min | DOC |
| Ordering | One sequencer, first come first served, no public mempool | DOC |
| Reorganisations observed | None recorded anywhere. Nothing was measuring | CODE |
| What can still replace recent blocks | A sequencer restart, or the Ethereum batch being reorganised | DOC (code comment) |
| Running indexer's confirmation depth | 8 blocks (0.8 s), "conservative until measured"; socket rows are written at the head | CODE |

**Consequences.**

- A row cannot wait for `finalized`: the tape would be 27 minutes late. A row cannot wait for `safe` either.
- So rows are written at a small depth behind the head. That depth is a setting (`commit_depth`, default 8 blocks as today). Whether 8 is right is unknown; the design makes it measurable (section 6.4).
- Because recent rows could in principle be replaced, the design must be able to take a block back. It does that with a repair procedure, not with a delete flag on every row and FINAL on every read. Paying on every read for something never yet observed is the wrong trade (see 04h, workload W5, for the alternatives).

---

## 4. Ownership of every fact

One owner per fact. "Derived copy" means the same rows in another order or an aggregate of them, filled by a view inside the database from the owner's insert.

| Fact | Owner (system of record) | Written by | Derived copies | Why the copy exists |
|---|---|---|---|---|
| A block's number, time, hash | `blocks` | fold | none | |
| A raw log or transaction | Parquet archive (after export); `raw_logs`, `raw_transactions` before | fold, then export job | none | The hot tail and the archive never hold the same block at rest: the partition is dropped after a verified export |
| Token identity: launch block, creator, launchpad, curve, primary quote | `tokens` | fold | `tokens_by_creator`; three columns repeated in `token_state` | Lookup by creator; ranking and filtering on the board |
| Token decimals, name, symbol, supply, image, socials | `token_meta` | enrichment worker | none | |
| Pool identity | `pools` | fold | `pools_by_token` | Lookup by token for the trading path |
| A trade | `trades` | fold | `candles_1m`, `candles_1h`, `token_trader_stats` (aggregates) | Bars and per-trader totals |
| A trade's dollar rate | `trades.usd_per_quote_raw`, fixed at write | fold | carried into the bars and totals | |
| Per-minute dollar rate of a quote asset | `quote_prices_1m` | fold (pricing step) | none | |
| Launch, graduation and other lifecycle events | `token_events` | fold | `token_state.graduated`, `graduated_block`, `graduation_market` | Point read by the trading path |
| Current price, counters, all-time high, progress | `token_state` | fold | `token_board` | List read for the board |
| A holder's balance | `balances` (sum of deltas) | fold | `token_state.holders`, `top10_raw`, `creator_balance_raw` (figures, not balances) | Board and header show the figures for many tokens at once |
| Supply (minted minus burned) | `token_state.supply_raw` | fold | none | `token_meta.total_supply_raw` is the contract's answer at one moment; the two are different facts and are named differently |
| Verified quote assets | `quote_assets` | operator | none | |
| How far the fold has got | `checkpoints` | fold | none | |
| The user's own orders, fills, positions | Postgres | trading service | none | Out of scope: not market data |
| ETH balance of a wallet, curve reserve | The chain, read by RPC when asked | nobody | none | Not derivable from logs on this chain |
| Live trade, bar and card frames | The fold's memory | fold, to Redis | none | Latency only. Never read back |

Compare with Solana: 13 facts were held in 5 to 12 stores and disagreed 3 to 9% of the time (MEASURED, Phase 3). Here the largest number of places one fact appears is three (a trade's amounts: the trade, a bar, a trader total), and all three are filled by one insert.

**Rules that keep it this way.**

| Rule | Reason |
|---|---|
| The API never writes market data | Today the API steers the indexer through Redis (the wanted set). That loop goes away |
| The enrichment worker writes only `token_meta` | RPC-derived facts are not reproducible from the chain; they must not sit in a row the fold owns |
| No table has two writers | Today `tokens` is written by the main lane and the pool lane with two version schemes, and the pool lane always loses (CODE) |
| A derived copy is never written directly | Otherwise it can drift from its source |

---

## 5. The write path: windows, tokens, checkpoints

### 5.1 The commit window

A window is a fixed, aligned range of blocks: `[k * 20, k * 20 + 19]`. About 2 seconds of chain.

Fixed and aligned matters. A window's contents depend only on the chain, never on when the fold happened to wake up. So a retry after a crash produces exactly the same rows.

For each window the fold does, in order:

| Step | Action |
|---|---|
| 1 | Fetch the 20 blocks: headers, transactions (for `tx_from`), all selected logs |
| 2 | Check each header's parent hash against the previous block. A mismatch is a reorganisation: go to section 6 |
| 3 | Decode in block and log order. Launches and pools first become known, then their trades. Update the minute prices from pool swaps. Stamp each trade with the rate of the previous closed minute |
| 4 | Update state in memory: per-token counters, holder ledgers for active tokens |
| 5 | Write, one INSERT per table, each with its insert token: `blocks`, `raw_transactions`, `raw_logs`, `tokens`, `pools`, `quote_prices_1m`, `token_events`, `trades`, `balances`, `token_state` |
| 6 | Write one row per table to `ingest_log` |
| 7 | Write the checkpoint row |
| 8 | Publish nothing here: live frames were already pushed from memory when the events were seen at the head |

The live push and the durable write are separate paths. The push follows the head for latency. The write follows `commit_depth` behind. A screen merges both, as it does today.

### 5.2 Why a retry is harmless

Three independent guards. Each alone is enough for the common case.

| Guard | How it works | Covers |
|---|---|---|
| Insert token | Every INSERT carries `insert_deduplication_token = '<table>:<window start>:<fork epoch>'`. The table keeps the last 10,000 tokens (`non_replicated_deduplication_window`). The same token again is dropped by the server, and with `deduplicate_blocks_in_dependent_materialized_views = 1` the drop also applies to the views fed by that insert | A crash between any two steps of 5 to 7, then the same window written again |
| `ingest_log` | After a restart the fold reads the rows for the one window in doubt and skips the tables already written | The case where the token window was lost or misconfigured |
| State position | Each `token_state` row holds `as_of_block` and `as_of_log_index`. The fold applies an event to a token only if the event is later than that position | Double counting in state, whatever happened to the inserts |

A window is at most 2 seconds of data and at most one window is ever in doubt.

HYPOTHESIS: the insert token behaves as described on 24.8 for a non-replicated table with dependent views. This is the first thing to test (04j section 4, test T1).

### 5.3 The checkpoint

`checkpoints` is append only. The fold's position is the row with the highest `seq` for lane `ingest`. It holds the block number, the block hash as the fold saw it, and the fork epoch.

No read-modify-write. Today each cursor advance is a SELECT followed by an INSERT (CODE).

### 5.4 What is in memory, and how it comes back

| In memory | Bound | Rebuilt after a restart by |
|---|---|---|
| Hash chain of blocks above `finalized` | About 16,000 headers today, 64 bytes each | `blocks` (one range read) |
| State of active tokens | Tokens with an event in the last 7 days | One read of `token_board` (query K2) |
| State of any other token | Loaded on its next event | One point read of `token_state` (query T2) |
| Holder ledger of a token | Only tokens with a transfer in the last hour; quote assets excluded (too many holders, no token page) | One read of `balances` for that token (query K3) |
| Registry: token to curve, quote, launchpad; pool keys | All tokens, about 100 bytes each: about 100 MB per million | `tokens`, `pools` (two scans at boot) |
| Minute prices | Last few minutes per quote | `quote_prices_1m` |
| Live bars and the 5-minute strip for the push | Tokens active in the last 10 minutes | Not rebuilt. It fills again from live trades, as today |

Nothing here replays history. The largest boot read is the registry scan.

Today's indexer needs 19 kinds of boot read and then a replay of every tracked token's transfers from its launch block (CODE).

**The ledger and the checkpoint agree by construction.** `balances` holds every delta up to the checkpoint window and none after it (insert token). So a ledger loaded from `balances` right after a restart is exactly the ledger as of the checkpoint. No replay is needed to line them up.

**Holder figures are recomputed, not incremented.** `holders`, `top10_raw` and `creator_balance_raw` are read off the in-memory ledger each time a row is written. They cannot double count.

---

## 6. Reorganisations

### 6.1 Detection

Every fetched header's parent hash is compared with the hash held for the previous block. The fold keeps hashes for every block above `finalized`.

Twice a minute the fold also asks the chain for the block at `safe` and at `finalized` and compares hashes with `blocks`. A mismatch at or below `finalized` is not a reorganisation. It is an incident: stop writing and page.

### 6.2 Repair

Let F be the first block whose hash changed. The window containing F starts at W.

| Step | Action | Why it is bounded |
|---|---|---|
| 1 | Stop the fold. Write a `reorg_log` row with status `detected` | |
| 2 | Raise `fork_epoch` by one | New insert tokens, so re-written windows are not dropped as duplicates |
| 3 | Read the rows that will be removed: `trades` and `token_events` with `block_number >= W`, and the `balances` deltas of those windows (recomputed from `raw_logs`) | At most the unfinalized range: about 16,000 blocks. Normally a few blocks |
| 4 | For `balances`, insert the opposite deltas | The column is signed; no delete needed |
| 5 | For bars, delete the affected buckets: `DELETE FROM candles_1m WHERE token IN (...) AND bucket >= minute of W`, same for `candles_1h` at its hour. For `token_trader_stats`, delete the affected tokens whole | Only tokens that traded at or after W |
| 6 | Delete the events: `DELETE FROM trades WHERE block_number >= W`, same for `token_events`, `raw_logs`, `raw_transactions`, `blocks`, `quote_prices_1m` (by minute) | Lightweight delete on the newest partition |
| 7 | Re-fold from W with the new blocks. The views refill the bars and totals from W on. The part before W is refilled by INSERT SELECT from `trades`: the first bucket for bars, the whole history for the trader totals of the affected tokens | The affected tokens only |
| 8 | For each affected token, recompute `token_state` from the last row at or before W. If that version was already merged away, recount the token from its trades (query K5 pattern) | One token at a time. This is the only place history is re-read, and only for tokens touched by the reorganisation |
| 9 | Mark the `reorg_log` row `repaired`. Push a `resync` frame so open screens refetch | |

If the repair cannot finish, the row stays at `needs_operator` and the fold stays stopped. A stopped fold is visible (checkpoint lag). A wrong chart is not.

### 6.3 What this costs in the normal case

Nothing on reads. No table that users read carries a delete flag, and only `token_board` is read with FINAL.

On writes, one hash comparison per block.

### 6.4 Measuring the real risk

`reorg_log` gets a row for every mismatch, with its depth. After a month of running there is a measured answer to "how deep, how often". `commit_depth` is then set from data. Today's 8 is a guess that nobody has tested (CODE comment: "conservative until measured").

HYPOTHESIS: lightweight deletes behave acceptably on these tables at this size. Test T3 in 04j.

---

## 7. Corrections other than reorganisations

| Case | Handling |
|---|---|
| A decoder bug is found | Fix the decoder, raise its version. Re-fold the affected block range for the affected venue into the same tables after deleting that venue's rows in the range. Bars and totals are rebuilt for the affected tokens by INSERT SELECT from `trades` |
| A new venue decoder is added | Its historical logs are read from the archive (or from the provider if its events were outside the selection) and folded. Existing tables do not change |
| `token_meta` was wrong (bad name, wrong decimals) | The worker writes a new row. Nothing else changes, because no other table stores decimals |
| A quote asset is added to the verified list | From then on its pools produce trades. Earlier swaps can be folded from the archive |
| A bar or total is suspected wrong | Recompute it for one token from `trades` and compare (query K5). `trades` is the truth for everything derived from it |
| State is suspected wrong | Same: recount one token. A sampler does this continuously at a low rate |

In every case the correction is scoped to tokens or to a block range. No correction reads a whole table.

---

## 8. Loading history

The archive holds blocks 0 to 120,626,215: 120.6 million blocks, 1.23 billion transactions, 2.76 billion selected logs, 141.97 GB (handoff document).

| Step | Action |
|---|---|
| 1 | Create the schema, views included, before any data |
| 2 | Load `blocks` straight from the archive (no decoding needed) |
| 3 | Run the fold in replay mode over the archive, folder by folder in block order, with large windows (100,000 blocks) so each insert is large and parts are few |
| 4 | The fold writes the same tables through the same code as live. Bars and totals fill through the views |
| 5 | After the last folder, merge each closed month of `trades` and `candles_1m` to one part |
| 6 | Run the enrichment worker over the tokens, most recently active first |
| 7 | Switch the fold to live mode at the block after the archive's end. The gap between the archive's end and today is read from the provider |

Why the fold and not SQL decoders (the handoff's plan):

- State is a fold. `token_state`, holder figures and minute prices depend on order. SQL over unordered files cannot produce them.
- One decoder. Two decoders (SQL for history, Rust for live) will disagree somewhere, and history would then differ from live for the same event.

Raw tables are NOT filled during the history load. The raw rows are already in the archive.

Dollar rates in history come from the same rule as live: the previous minute's median from this chain's pools. Before the first pool of a quote asset against USDG existed, there is no rate and the trade has `usd_source = 'none'`.

---

## 9. Raw data and the archive

| Question | Answer |
|---|---|
| Where is raw data kept for good? | Azure Blob, Parquet, 1,000,000-block folders. It exists, it is validated, and it is cheap |
| What does ClickHouse keep? | Blocks not yet exported: `raw_logs` and `raw_transactions`, partitioned by the same 1,000,000-block unit |
| How does a folder move? | When a folder's last block is below `finalized`, the export job writes the three Parquet files from ClickHouse, reads them back, compares row counts and a checksum, writes `archive_exports`, then drops the partition |
| Why keep a hot tail at all? | So the archive is extended by a batch job that does not depend on the provider, and so a decoder fix for the last few days is a SQL re-read, not a provider re-fetch |
| Why not all raw in ClickHouse? | Roughly 100 to 150 GB with one reader, used only in recovery. The same shape as the Solana raw archive: 597 GiB, one reader (MEASURED) |
| Which logs are captured live? | The same selection as the archive (launchpad contracts and topics, Uniswap events, all Transfers), from a versioned list. Widening it later needs a provider backfill for the past. Open question O5 in 04j |

---

## 10. Retention

| Data | Kept | Reason |
|---|---|---|
| `trades`, `token_events` | For good | The truth for everything derived |
| `candles_1m`, `candles_1h` | For good | One read path for every chart age. About 20 to 35 GB a year (ESTIMATE) |
| `balances`, `token_trader_stats`, `token_state` | For good; they shrink by merging | Current state |
| `token_board` | 7 days after a token's last event | By definition |
| `blocks` | For good | Small |
| `raw_logs`, `raw_transactions` | Until exported and verified | Section 9 |
| `checkpoints` | 30 days | Only the last row matters |
| `ingest_log` | 14 days | Audit window |
| `quote_prices_1m` | For good | Needed to reproduce dollar values |

---

## 11. How the brief's rules are met

| Rule | Where |
|---|---|
| Do not repeatedly reconstruct historical state | Sections 5.4 and 7: state is written with its position; a restart reads state, not history |
| Define ownership of every fact | Section 4 |
| Do not duplicate without justification | Section 4, last column |
| Preserve correctness and recovery | Sections 5.2, 6, 7, 8 |
| Evaluate ingestion, storage, reads and merges together | 04i |
