# BNB Chain requirements (phase 3)

**Purpose.** State what the BNB data platform must do for the product, for which tokens, for which venues, with which numbers, so the physical schema (`PHYSICAL_SCHEMA_DESIGN.md`) and every statement (`QUERY_DESIGN.md`) can be derived from reads and not from tables (lesson L1).

**Summary.** BNB ships the same product as Robinhood (11 features, 9 inherited product decisions) on its own database `bnb`, but four numbers change the engineering: 0.45 s blocks (not 0.1 s), 4.0 M stored trades per day (about 1.4 times Robinhood's average), 83 to 88 percent of swap volume in venues the branch does not decode, and a lifetime history about 13 times deeper than Robinhood's.

**Status.** COMPLETE for engineering requirements. Three product questions are OPEN (section 11) and have a safe default each.

**Owner session.** bnb-schema phase 3+4 design agent.

**Last updated.** 2026-11-25.

**Sources.**
- `benchmarks/CHAIN_CENSUS.md` (CEN-01..13), `audits/QUERY_WORKLOAD_AUDIT.md` (Q1..Q16, T1..T5, B1..B10), `audits/CURRENT_SCHEMA_AUDIT.md`, `references/ROBINHOOD_LESSONS.md` (L1..L40), `references/TRANSFERABILITY_MATRIX.md`, `DECISIONS.md` (D0..D5), `open-items/OPEN_ITEMS.md`.
- Robinhood: `architect/robinhood-schema-design/` `CLICKHOUSE_SCHEMA_ENGINEERING_PLAYBOOK.md` (read in full), `04b`, `04e`, `04g`, `04i`, `04k`.
- Code on `origin/feat/bnb-v3` (tip `9a8efcda7a`): `migrations/clickhouse-bnb/0001_init.sql`, `0002_bnb_quote_seed.sql`, `crates/st-indexerd-evm/src/read_v3.rs`, `foldv3/profile.rs`, `foldv3/chains/bnb_routers.rs`.
- Test cluster, SELECT and `bnb_scratch` only: `SHOW DATABASES` on `clickhouse-evm-0` (2026-11-25).

**Open questions.** OD-1 (which tokens may appear on the board), OD-2 (cohort thresholds on 0.45 s blocks), OD-3 (what to show for tokens with millions of holders or traders). Section 11.

**Next actions.** Main agent: copy section 12 into `DECISIONS.md` and the defects into `open-items/OPEN_ITEMS.md`. Task B04: apply `SCHEMA_CHANGES_FOR_B04.md`.

Labels: MEASURED (a query or a sample on the chain or the test cluster), ESTIMATE (arithmetic from stated inputs), CODE (a line was read), DOC (a document says so, not re-checked).

---

## 1. The answer in short

1. **Same product, own database.** Board, token page, tape, candles, holders, top traders, dev tokens, search, early buyers, cohorts, trading path. Unknown is stored and shown as unknown, never as 0. One database `bnb` (plus `bnb_raw`), no `chain` column anywhere.
2. **The volume premise needs a correction.** The brief says BNB is about 10 to 50 times Robinhood. The measured numbers say: 0.22 to 0.24 times the blocks per day, 1.4 times the stored trades per day, 3.3 times the ERC-20 transfers per day, 5.8 times the logs per day (dense BNB against selected Robinhood), and 13 times the lifetime trades. Section 3 has the table. The schema is therefore designed for **depth** (many partitions of history, many parts per busy key), not for a higher write rate.
3. **Most of the swaps are not decoded today.** 83.3 to 88.1 percent of the 5.61 M swap events a day are in venues the `BNB` branch does not decode (CEN-03). PancakeSwap v3 alone is 40.3 percent. A launchpad-only product shows about 12 percent of the market. Decoders are a requirement, not an option (section 5).
4. **Time is in milliseconds on this chain.** Blocks come every 0.450 s (MEASURED). Header `timestamp` has second resolution, so 2.2 blocks share a second. Order is `(block_number, log_index)`. Anything counted in blocks that was written for 0.1 s blocks (sniper window, bundle rule, window size, readiness lag) is re-derived (section 9).
5. **Finality is fast.** `finalized` trails `latest` by 0 to 2 blocks (MEASURED, 597 cycles) and no reorg was seen in 588 re-checked heads. The commit depth is 4 blocks, not 8 and not 15 (section 9).

---

## 2. Product requirements (the 11 features)

Each row names the read that serves it. The statement ids (B1, TP1, ...) are the ones of Robinhood `04g`, kept so the two projects can be compared; `QUERY_DESIGN.md` has the exact SQL.

| ID | Feature | What the user sees | Freshness | Reads | Robinhood decision | BNB difference |
|---|---|---|---|---|---|---|
| R-01 | Board | Three stages (new, about, migrated), about 100 tokens each, price, market cap, volume, counters, holders, cohort shares | 2 to 4 s (also pushed) | B1, B2 | 04k P4 (lifetime counters, 24 h volume, eligibility 24 h / 7 d) | Active set is larger; OD-1 decides who may be on it |
| R-02 | Token page header | State (price, market cap, supply, fees, graduation, liquidity), windows 1 m to 24 h | 2 to 4 s | T1, T2, H2, F1 | one `token_state` row, no history scan | Liquidity needs a reserve rule per BNB venue (v2 `Sync`, v3 and Infinity L and sqrtPrice, curves); unknown until validated (L31) |
| R-03 | Trade tape | Newest 100 trades, older pages, one wallet's trades | 2 to 4 s (live push first) | TP1, TP1a, TP2, TP3 | token-sorted `trades`, no FINAL | Progressive time window keeps busy old tokens from touching every quarter (section 4 of `QUERY_DESIGN.md`) |
| R-04 | Chart | Bars 1 s to 1 d, in quote units, in dollars (default), as market cap | seconds (live bar pushed) | C1, C2, C2U, C3 | 1 m and 1 h stored, sub-minute from trades | At 2.2 blocks per second a 1 s bar holds about 2 blocks: still computed from trades |
| R-05 | Holders tab | Top 100 holders, share, buy and sell totals, unrealized profit | 15 s | HO1, HO2 | `balances` for every token | Tokens with millions of holders (OD-3) |
| R-06 | Top traders | 50 to 200 traders by realized profit, lifetime | 15 s | TT1 | `token_trader_stats` | Same OD-3 for tokens with millions of traders |
| R-07 | Dev tokens | A creator's other launches with their state | 60 s | D1, D2 | `tokens_by_creator` | Pool tokens have no creator: shown as unknown, not as the factory |
| R-08 | Search | Prefix of symbol or name, or an address | typing, 2 s cache | S1, S2, S3 | narrow scan of two columns | The scan breaks above 5 M tokens (Robinhood's own exit threshold), so BNB gets a prefix-keyed copy (D-S26) |
| R-09 | Early buyers | First 100 distinct buyers with first buy, current balance, totals | immutable once full | EB1, EB2, HO2 | start of the token's range in `trades` | none |
| R-10 | Cohorts | Sniper, bundler, insider labels on tape, holders, traders, chart marks; counts and holdings on the card | 15 s | CM1, M1 | `cohort_members` plus nine state columns, results with detector version | Thresholds are re-derived for 0.45 s blocks (OD-2) |
| R-11 | Trading path | Is this token tradable, on which route, which pools, how fresh is the state | per quote; 3 s fail-closed | T1, P1, P2, P3 | point reads of `tokens`, `token_state`, `pools`, `pools_by_token` | No cap on pools per token (REF-07: Robinhood refused tokens with more than 8 v4 pools, 48.7 percent of its trades); PancakeSwap tokens have several fee tiers |

Out of scope, as in Robinhood (04k P2): wallet page, wallet tracker, portfolio. Each has a named exit in `PHYSICAL_SCHEMA_DESIGN.md` section 8 (a copy built from an existing table).

---

## 3. The workload the requirements are sized against

All from `benchmarks/CHAIN_CENSUS.md` (1-in-60 sample of 2026-11-24 UTC, 24 windows of 133 blocks) unless another source is named. Day values are ESTIMATE; counts of one block or one window are MEASURED.

### 3.1 BNB numbers

| Quantity | Value | Label |
|---|---|---|
| Block interval | 0.4501 s; 191,931 blocks on 2026-11-24 | MEASURED |
| Transactions per day | 16.68 M (86.9 per block) | ESTIMATE |
| Logs per day (all) | 111.6 M (581 per block, 6.7 per transaction) | ESTIMATE |
| ERC-20 `Transfer` per day | 45.3 M (40.7 percent of logs) | ESTIMATE |
| Swap events per day | 5.61 M, 64.9 per second | ESTIMATE |
| Most swap events in one block / in two blocks | 195 / 316 (about 350 per second) | MEASURED |
| Swap events with no non-quote side | 28.7 percent (quote against quote) | MEASURED (sample) |
| **Stored trades per day** (swap events with a non-quote side) | **about 4.00 M** (5.61 M times 0.713), 20.8 per block | ESTIMATE |
| Stored trades per 5-block window | 104 on average, at most about 975 | ESTIMATE (the maximum is 5 times the measured block maximum) |
| New launches and pools per day | at least 18.6 k (four.meme 2,044, Flap 4,269, Pancake v2 pairs 10,703, v4 pools 1,623) | ESTIMATE, Poisson ranges in the census |
| Distinct tokens traded per day | about 32 k (range 3.3 k to 724 k) | ESTIMATE, weak (CEN-13) |
| Distinct transaction senders of trades per day | about 510 k; distinct named beneficiaries about 320 k | ESTIMATE |
| Busiest token | 223 k trades a day (4.0 percent); BTCB 169 k; ETH 150 k | ESTIMATE |
| Top 10 pools / top 50 pools share of trades | 18.2 / 37.6 percent | MEASURED (sample) |
| Blocks since genesis | 135.66 M (60.5 M of them in the 0.45 s era) | MEASURED |
| Lifetime swap logs, v2 and Pancake v3 only | about 5.3 B | ESTIMATE (plus or minus 30 percent) |

### 3.2 Against Robinhood (the correction of the brief)

Robinhood values are from `ROBINHOOD_LESSONS.md` section 6 and the playbook: 120.6 M blocks, 403.9 M trades, 1.97 B transfers, 2.76 B selected logs, over 143 active days (2026-07-02 to 2026-11-23).

| Per day | BNB | Robinhood (average) | Ratio | Label |
|---|---|---|---|---|
| Blocks | 191,931 | about 790,000 to 860,000 (9.07 to 9.98 blocks a second) | **0.22 to 0.24** | MEASURED both |
| Stored trades | 4.00 M | 2.8 M (403.9 M over 143 days) | **1.4** | ESTIMATE |
| Swap events (all, before the quote filter) | 5.61 M | 2.8 M | 2.0 | ESTIMATE |
| ERC-20 transfers | 45.3 M | 13.7 M (1.97 B over 143 days) | **3.3** | ESTIMATE |
| Logs: BNB all, Robinhood selected | 111.6 M | 19.3 M | 5.8 | ESTIMATE (not like for like) |
| Lifetime trades | about 4.2 B stored (ESTIMATE from 5.3 B swap logs) | 0.404 B | **10 to 13** | ESTIMATE |

Reading: the daily write rate of trades is of the same order as Robinhood's recent days (the playbook estimated 4 to 8 M a day recently for Robinhood, weak). The 10 to 50 times claim holds only for lifetime depth and for dense logs. What this changes in the design:

| Because | The design does |
|---|---|
| Lifetime trades are 10 to 13 times deeper | Fewer, wider partitions (quarters) so a busy old token touches about 34 parts, not 86 (D-S16); capacity plan in `PHYSICAL_SCHEMA_DESIGN.md` section 7 |
| Transfers are 3.3 times Robinhood | The `balances` fold is gated on a measurement before it is built for every token (D-S24) |
| Blocks per day are about 0.23 times Robinhood | Windows are 5 blocks, not 20, for the same 2.25 s commit cadence (D-S20) |
| Logs are mostly not trade logs (CEN-05) | The hot raw tail keeps selected logs only (D-S22) |

---

## 4. Token eligibility (three layers, as 04k decision 9)

| Layer | Question | Rule on BNB | Can it delete data? |
|---|---|---|---|
| Storage of facts | Do we store this swap? | Every swap with at least one non-quote side against a verified quote asset, in every decoded venue, is a row in `trades`. A swap of two quote assets is folded into the per-minute rate book and not stored. A swap of two non-quote tokens that is not priced through a verified quote is counted as "unplaced" and not stored (D-S4) | No |
| Registration and page | Does the token get a page? | A row in `tokens`, written when a launch event is seen (four.meme, Flap, OpenFour) or when the first pool against a verified quote exists (PancakeSwap v2, v3, Infinity, Uniswap v3, v4). `asset_kind` says which | No. A quote list change never deletes rows |
| Board | Is the token on the board now? | A WHERE clause on `token_board`: new tokens 24 hours after last activity, graduating and graduated 7 days (04k P4), plus the OD-1 filter | Only the copy in `token_board` (7 day storage bound) |

Verified quote assets (list version 1, `0002_bnb_quote_seed.sql`, read on chain 2026-11-25): BNB (native, zero address), WBNB, USDT, USDC, BUSD, FDUSD, USD1. All have 18 decimals on BSC (MEASURED on chain by task B03Q). Census-driven additions (BTCB, ETH, CAKE are the next most traded counter assets) are task B03X; a changed list is a new numbered seed file.

---

## 5. Venue coverage (what must be decoded)

Ordered by measured share of the 5.61 M swap events a day. "Supported" means decoded **and** its reserve or liquidity rule validated against the chain for one real market (L31); until then liquidity shows unknown.

| Priority | Venue | Events a day | Share | Decoded on `origin/BNB` today | Requirement |
|---|---|---|---|---|---|
| 1 | PancakeSwap v3 (9-argument `Swap`, protocol-fee variant) | 2.26 M | 40.3 % | no | R-V1: decode with its own topic0 (`0x19b47279...`), not the Uniswap v3 one (TM-2, REF-05) |
| 2 | Uniswap v2 and all v2 forks (Pancake, Biswap, Ape) | 1.76 M | 31.3 % | only pairs of graduated launchpad tokens | R-V2: every pair created by a known factory |
| 3 | PancakeSwap Infinity CL (singleton manager) | 0.73 M | 13.1 % | no | R-V3: pool id as market, manager as custodian |
| 4 | Uniswap v3 and forks (7-argument) | 0.45 M | 8.0 % | no | R-V4 |
| 5 | Uniswap v4 (singleton `PoolManager`) | 0.27 M | 4.8 % | a pool lane | R-V5 |
| 6 | Flap curve (`TokenBought`, `TokenSold`) | 0.12 M | 2.1 % | yes (launchpad) | keep; needs a BNB tax-token rule |
| 7 | four.meme curve (`TokenManager2`) | 0.021 M | 0.4 % | yes, but sells 5 times rarer than buys (CEN-07) | R-V6: follow `TokenSale2` and V1 manager or prove they are absent |
| 8 | PancakeSwap Infinity Bin | 0.001 M | 0.02 % | no | R-V7 (low priority) |

Launch and pool-creation events needed so a swap can be attributed: four.meme `TokenCreate`, Flap `TokenCreated`, v2 `PairCreated`, v3 `PoolCreated`, Infinity and v4 `Initialize`. Liquidity events: v2 `Sync`, `Mint`, `Burn`; v3 `Mint`, `Burn`; v4 `ModifyLiquidity`. Everything else is not read by any product feature (CEN-05).

Counting rule before every load (L26): count events by topic0 from the raw source first. The census did this for one sampled day; a one-day exact count needs a HyperSync token (CEN-01, allowed by D4).

---

## 6. Trader attribution (L8, 04k decision 3)

One rule for every venue and every read: the trader is the venue's named beneficiary, unless it is a known router, then the transaction sender. Both `trader` and `tx_from` are stored, so the rule and the router list can change without re-decoding.

| Fact | Value | Label |
|---|---|---|
| Router list version | 1, 13 addresses (PancakeSwap routers and Universal Routers, four.meme and Flap helpers, 1inch v5 and v6, 0x, Kyber, OKX), each with contract code on chain on 2026-11-25 | CODE (`chains/bnb_routers.rs`) |
| Busiest single sender | 147 k trades a day (2.6 percent of all); top 10 senders 10.2 percent | ESTIMATE |
| Why the list will grow | The two rules give different trader sets (about 510 k distinct senders against about 320 k distinct beneficiaries) | ESTIMATE |
| Method to find relays | FIX8: a contract that is the `to` of many unrelated senders' trades; operator contracts that trade the same token themselves stay traders | DOC |
| Known gap | Smart-wallet bundlers (ERC-4337 `EntryPoint` as `to`) | DOC |

Requirement: a list change raises `router_list_version`; earlier rows are corrected from stored columns (`trader` becomes `tx_from`) and only the affected tokens' trader totals are rebuilt.

---

## 7. Unknown is not zero (L7): the flags every reader must honour

| Unknown thing | Stored as | Where |
|---|---|---|
| Token decimals, name, symbol, supply | `decimals_known`, `supply_known`, `complete`, `enrich_state` | `token_meta` |
| Fee and tax of a trade | `fee_known` (0 = split not reported; `fee_raw` and `tax_raw` say nothing) | `trades` |
| Dollar value of a trade | `usd_per_quote_raw = 0` together with `usd_source = 'none'` | `trades` |
| Millisecond part of a block time | `block_ms_known = 0` (blocks before the 0.45 s era have header seconds only) | `blocks` |
| Receipt fields, calldata, log totals | `receipt_known`, `input_known`, `total_log_count_known` | `raw_transactions`, `blocks` |
| Liquidity | `liquidity_known = 0` until the rule for that market kind is validated; `liquidity_sqrt_price_x96 = 0` = not tracked | `token_state` |
| Holder figures | `ledger_ok = 0` for a token whose transfers do not conserve supply (fee-on-transfer, rebasing, reflection tokens, common on BSC); then `holders`, `top10_raw`, creator share are withheld | `token_state` |
| Cohorts | `sniper_known`, `bundler_known`, `insider_known`; insiders stay unknown when the launch names no creator (all pool tokens) | `token_state` |
| Creator | zero address in `tokens.creator` = launch names none | `tokens` |
| Launch time | `launch_time = 0` = not known; the reader shows no age, never 1970 | `tokens`, `token_state` |
| A token with no state row | `state_known = 0` in S3; `graduated` is then not a fact | read side |
| A price with no verified quote | stays unpriced; not guessed | `trades` |

---

## 8. History and retention

| Data | Requirement | Retention |
|---|---|---|
| Trades, bars, trader totals, balances, state, registry | The whole chain from genesis, loaded once from the raw archive, then live | For good. No TTL on a product table (the Robinhood TTL cliffs of 30 and 90 days are not repeated) |
| `token_board` | Active set only | 7 days after last activity (storage bound only; eligibility is a WHERE clause) |
| `blocks.hash` | Hash ring and hand-over proof | 90 days (column TTL, TESTED on Robinhood T8) |
| Raw hot tail (`bnb.raw_*`) | Selected logs and relevant transactions of recent blocks, for repair, re-decode of recent ranges and export | Until a folder is exported and verified, then `DROP PARTITION` (never a TTL) |
| `bnb_raw` | Parquet-shaped copy of the archive for fast rebuild tests | A bounded window on the test cluster (section 10); full history stays in Blob |
| Control tables | `checkpoints`, `ingest_log`, `reorg_log`, `correction_log` | For good (a TTL lost a checkpoint on Robinhood, D13); `ingest_log` is partitioned so an operator can drop a verified range |

The raw archive itself is parked (D4: another engineer is backfilling every BNB block; this program downloads nothing). When Anand says it is complete, the first task is an inventory (location, coverage, columns, selection), then a load into `bnb_raw` and a replay.

---

## 9. Latency, freshness and timing requirements

### 9.1 Targets (requirements, not measurements)

| Read | Freshness | Target on the busiest token, idle server |
|---|---|---|
| Header state (T2) | 2 to 4 s | under 50 ms |
| Tape, newest 100 (TP1) | 2 to 4 s | under 100 ms |
| Chart bars (C1, C2, C2U) | seconds | under 100 ms |
| Sub-minute chart (C3) | seconds | under 150 ms |
| Board (B1) | 2 to 4 s | under 250 ms, shared by all users, once per 2 s |
| Holders, top traders (HO1, TT1) | 15 s | under 500 ms, and bounded by the OD-3 rule for the largest tokens |
| Search (S1) | typing | under 100 ms |
| Trading path point reads | 3 s hard timeout, fail closed | under 50 ms |

Robinhood measured under 100 ms for every user read on its busiest token (playbook 14.3). BNB's busiest tokens have 10 to 100 times more rows; the targets above are the ceiling to benchmark against (L18).

### 9.2 Timing constants (derived, with the evidence)

| Constant | Robinhood | BNB | Evidence |
|---|---|---|---|
| Block interval | about 0.1 s | **0.450 s** | MEASURED: 191,931 blocks on 2026-11-24; `milliTimestamp` over 2,000 blocks |
| Commit window | 20 blocks = 2 s | **5 blocks = 2.25 s** | same cadence; 38,386 windows a day |
| Commit depth | 8 blocks = 0.8 s | **4 blocks = 1.8 s** | `finalized` minus `latest`: median 0, p95 1, max 2 blocks (MEASURED, 597 cycles); 0 of 588 heads replaced; margin 2 blocks for sampling noise |
| Hash ring | 16,000 blocks | **64 blocks = 29 s** | ring must cover finalized lag (2) + commit depth (4) + repair test depth (20) + margin |
| Dedup window | 10,000 inserts = 5.6 h | **20,000 inserts = 12.5 h** | 20,000 times 5 blocks times 0.45 s (ESTIMATE, arithmetic) |
| `/readyz` lag limit | 600 blocks = 60 s | **140 blocks = 63 s** | keep about one minute |
| Live socket silence | 15 s (150 blocks) | **5 s (11 blocks)** | a block is 0.45 s; 15 s is 33 blocks |
| Sniper window (cohorts) | 20 blocks = 2 s | **5 blocks = 2.25 s** (default, OD-2) | same time span |
| Cold lookback | 2,000 blocks = 200 s | **450 blocks = 200 s** | same time span |

`CEN-06` caution: the `finalized` tag from a load-balanced public endpoint was up to 92 blocks ahead of `latest`. The guard "a hash mismatch at or below `finalized` is an incident" must read `latest` and `finalized` from one provider connection.

The chain profile on the branch still carries `block_time_ms_hint = 750` and `safe_depth = 8` (`foldv3/profile.rs`, ESTIMATE comments, B01-03). Both are replaced from this table.

---

## 10. Capacity requirement

| Item | Value | Label |
|---|---|---|
| Disk to hold the full history in the `bnb` database | about 0.5 to 0.6 TB central, about 1.0 TB if bars average 3 trades each and trades are 1.5 times the estimate | ESTIMATE (`PHYSICAL_SCHEMA_DESIGN.md` section 7) |
| Disk growth, live | 0.58 to 0.83 GB a day (0.21 to 0.30 TB a year), of which `balances` is 0.13 to 0.38 GB a day (unmeasured) | ESTIMATE |
| Free disk on the test ClickHouse (`clickhouse-evm-0`, 512 GiB volume) | 156.9 GiB | MEASURED (INF-09) |

The test cluster cannot hold the full history. The load is therefore bounded (a recent window of whole quarters) until Anand decides on more disk; buying infrastructure needs his approval (PROMPT section 2). This is defect DES-02.

---

## 11. Open product questions (each with a default, none blocks the schema)

| ID | Question | Why it is open | Default used by the design | Cost of each option |
|---|---|---|---|---|
| OD-1 | Which tokens may appear on the board? Every pool token against a verified quote is eligible for a page (10.7 k new v2 pairs a day, most of them junk). Show all, or require a minimum of activity | The board is a WHERE clause, so the choice is reversible and needs no migration. A rule on "liquidity above X" cannot use unknown liquidity (unknown is not zero) | New stage: a launchpad launch, or at least 3 trades and 2 distinct traders in the last 24 hours (the second needs a `traders_24h` figure; if absent, trades only) | Showing all: the board read grows with junk. Filtering: a junk token the product wanted disappears |
| OD-2 | Cohort thresholds on 0.45 s blocks. Robinhood: sniper = within 20 blocks of launch, bundler = 4 or more buy transactions in one block (both tuned for 0.1 s blocks; `RL-5`) | Product decision DN-15 | Sniper window 5 blocks (2.25 s, same time span); bundler rule unchanged but marked `detector_version 1` and flagged | Detector output carries `detector` and `detector_version`, so a change is not a schema change |
| OD-3 | What to show for a token with millions of holders or traders (BTCB, ETH, CAKE: top traders and holders read every row of the token, estimated 4 to 8 M rows) | Reads grow with the token's holder or trader set (04e); Robinhood's largest was 293 k traders | Serve it from a 60 s cache and benchmark first (QUERY_DESIGN statements HO1, TT1); if over target, show "not available for this token" (unknown, not zero) until a per-token top-N snapshot exists | Snapshot table = one more owner and writer (L3); cache = stale by 60 s |

---

## 12. Decisions

| ID | Decision | Rationale |
|---|---|---|
| D-S1 | BNB ships the Robinhood product (11 features R-01..R-11, 9 inherited product decisions) on database `bnb` with no `chain` column; wallet page, tracker and portfolio stay out of scope | PROMPT section 0 and 11; 04k P1..P9 inherited; a constant key column removes nothing (playbook 6.7) |
| D-S2 | Three eligibility layers: storage of every swap with a non-quote side, a page per registered token, the board as a WHERE clause | 04k decision 9; reversible; late-qualifying tokens keep complete data |
| D-S3 | Decoder priority follows the census share: Pancake v3, v2 forks, Infinity CL, Uniswap v3, v4, Flap, four.meme, Infinity Bin. A venue is "supported" only after its liquidity rule is validated on one real market | CEN-03 (83 to 88 percent undecoded), L26, L31 |
| D-S4 | A swap of two quote assets is not stored (it feeds the per-minute rate book); a swap of two non-quote tokens with no verified quote is counted as unplaced and not stored | 28.7 percent of swap events have no non-quote side (MEASURED); a stored row would have no page to serve; counts keep the loss visible |
| D-S5 | One trader rule (named beneficiary unless a known router, then `tx_from`), both columns stored, router list version 1 (13 addresses) | L8, 04k decision 3, `bnb_routers.rs` |
| D-S6 | Timing constants of section 9.2 replace the Robinhood block-count constants (window 5, depth 4, ring 64, readiness 140 blocks, socket silence 5 s, cold lookback 450) | Measured block interval 0.450 s and finalized lag at most 2 blocks (CEN section 1 and 2) |
| D-S7 | Cohort thresholds default to the same time span as Robinhood (5 blocks); the detector and its version are stored with every member | OD-2 open; storing the result with the rule version makes a change free (04k decision 1) |
| D-S8 | The test cluster load is bounded to whole recent quarters until more disk is approved | 156.9 GiB free against about 0.5 TB for full history (INF-09, section 10) |

---

## Defects

| ID | Item | Severity | Evidence |
|---|---|---|---|
| DES-01 | The brief's premise "BNB is 10 to 50 times Robinhood volume" is wrong for the write rate: 0.22 to 0.24 times the blocks, 1.4 times the stored trades and 3.3 times the transfers per day; only lifetime depth (10 to 13 times) and dense logs (5.8 times) are large. Decisions made on "10 to 50 times" (very wide partitions, huge windows) would over-correct | med | section 3.2; `CHAIN_CENSUS.md` sections 3, 4, 6, 8; `ROBINHOOD_LESSONS.md` section 6 |
| DES-02 | Full history needs about 0.5 to 0.6 TB (1.0 TB high case) in `bnb`; the shared test ClickHouse has 156.9 GiB free. A full load cannot be tested there | high | section 10; INF-09 |
| DES-03 | No source of an exact count exists (HyperSync token unreachable, `eth_getLogs` refused on the public node); every daily figure is a 1-in-60 sample, distinct counts up to 3 times off | med | CEN-01, CEN-02, CEN-13 |
| DES-04 | The BNB chain profile carries Robinhood-derived timing (`block_time_ms_hint` 750, `safe_depth` 8) and the `BNB` indexer config carries `safe_depth` 15; none matches the measurement | med | `foldv3/profile.rs` (BNB profile), `config.rs:250` in old code (CEN section 2), section 9.2 |
