# Phase 3: data ownership code trace (who writes each duplicated fact)

Scope: read-only code research. Describes what exists at deployed commit `7541a10fc9`. It does not propose any schema change.

## 0. How to read this file

**Sources used**
- Code at `7541a10fc9`, read through git objects only (`crates/`, `migrations/`, `docs/`). Paths below are repo-relative. `file:line` always means that commit.
- `evidence/phase1/ddl.tsv` (production DDL of tables and MVs). Cited as `ddl.tsv:N` (N = line number in that file).
- `evidence/phase2/code-query-inventory-pulse.md`, cited as "inventory section X". Used as a map for READERS. Writer claims were re-checked in code.
- `evidence/phase3/prod_env_flags.tsv`, cited as "prod flags", for whether a repair or backfill lane is switched on in production.

**Labels**
- INFERRED: my reading, not stated in a comment or proven by a query.
- NOT FOUND: I searched and found no writer or reader at this commit. It is not a claim that none exists elsewhere.
- "store" = one physical location (a ClickHouse table, a Postgres table, a Redis key or a RAM struct). Counts per fact are my count of stores that hold the fact or a derived part of it.

**The write path in one picture (verified)**

```
chain event ──► parser ──► st-indexerd stream handler
                              │  (1) TokenRegistry (RAM, TokenState)   handle_create / handle_trade / handle_migration
                              │  (2) WriterEvent::{Create,Graduate,Trade,Cohort,Coverage,HolderState,...}
                              │         st-indexer-core/src/writer.rs:152-282 (event enum)
                              │         batch routing writer.rs:2295-2296 (creates, graduations)
                              ▼
                     ClickHouse inserts ──► MVs fold pulse.trades into the derived tables
Redis registry:snapshot  = 1 s gzipped dump of every TokenState (persistence/snapshot.rs:1-17, :73)
Redis registry:ledger    = holder-ledger books (snapshot.rs:79)
```

Per-trade choke point `send_trade_and_stamp_with_pool_mode` (`crates/st-indexer/src/bin/st-indexerd.rs:287`) does, in order: block-time settle (`:302`), trade-time SOL/USD stamp (`:312`), canonical pool price stamp (`:325`), creator fill from the card (`:331`), then the row goes to the writer. The card in RAM is updated by `handle_trade` before or beside this (`registry/mod.rs:18310-18740`).

**Table engines that decide "which copy wins" (from ddl.tsv)**

| Engine family | Tables | What a re-write or duplicate does |
|---|---|---|
| ReplacingMergeTree(ver or time) | creates (block_time), token_card (ver), graduations (block_time), cohorts (updated_at), coverage (updated_at), pools (ver), holder_state (ver), wallet_card (ver) | highest version replaces the WHOLE row; a late duplicate with a higher time wins |
| AggregatingMergeTree, SimpleAggregateFunction max/min | mint_price_summary, candles_1m_day_high, mint_daily.high | idempotent, never retracts |
| AggregatingMergeTree, sum | mint_daily counters, trader_pnl_daily, candle volume | NOT idempotent: a block inserted twice is counted twice (rollup_repair.rs:7-15) |
| AggregatingMergeTree, argMin/argMax state | candles close/open, mint_first_fill, candles_1m_last_close, mint_daily first/last_sig | idempotent, ordered by a tuple key |

---

## 1. Latest price of a token (and last trade time)

**Original source.** The on-chain trade event of the venue (reserves before and after the swap). Price rules:
- Canonical pool price stamp: `canonical_price::stamp_pool_price`, called at `st-indexerd.rs:325` and in `TradeRow::from_record` (docs/architecture/price-source-of-truth.md:12-24). Result lands in `pulse.trades.pre_price_sol` and `post_price_sol`.
- Card header price: `cm.price_sol(e.virtual_sol_reserves, e.virtual_token_reserves)` at `registry/mod.rs:43682`, assigned at `:43764` inside `update_with_trade` (`:43584`).

| Location | Writer and trigger | Derivation rule | Readers | Authoritative? |
|---|---|---|---|---|
| RAM `TokenState.price_sol`, `price_usd`, `last_trade_at`, `last_slot`, `last_signature` (`registry/mod.rs:5405,5433-5441`) | `handle_trade` per live fill (`:18310-18740`, fold at `:43584-43767`); also paired re-anchor, migration pool read (`:17140`, `:17595`), price pin | Curve-model price from the fill's reserves. Only if `newer && takes_price` (main pool only, `card_takes_fill_price`). Non-curve venues reject a print outside 0.02x to 50x of the held price unless 3 or more in a row (`:43720-43755`) | Pulse boards, `/pulse/token` hot path (`served_card`), bots, sniper, WS frames | YES for the header of a loaded token (inventory 3.4, "HOT path") |
| Redis `registry:snapshot` field per mint (`persistence/snapshot.rs:73`) | snapshot task every 1 s (`:88`), dirty-iter | gzipped JSON of the card | st-indexerd boot hydrate; st-api resolver `registry:snapshot -> DexScreener -> Jupiter` (`st-api/src/last_trade_price.rs:3-8`) | NO. "boot cache, not durability" (migrations 0047 header) |
| `pulse.trades.pre_price_sol/post_price_sol` and reserve columns (ddl.tsv:113) | Per trade INSERT by the CH writer after the stamp (`st-indexerd.rs:325`) | `canonical_price::pool_price`, "IS the candle formula" (price-source-of-truth.md:14-17). Dropped rows keep 0 | Candle MVs, tape, chart raw fold, top-trader and cost-basis reads | Base fact for all CH copies |
| `pulse.candles_1s.close` (ddl.tsv:36 table, :37 MV) | MV `candles_1s_mv` on every trade insert | `argMaxIfState(price_sol, ord, ohlc_eligible)` over `pulse.trades WHERE (is_wash_dust = 0) AND (ohlc_side_pool = 0)` then `WHERE isFinite(price_sol) AND (price_sol > 0)` (ddl.tsv:37). TTL 30 days | Chart 1s | Authoritative for chart price |
| `pulse.candles_1m.close` (ddl.tsv:27, MV :33) | MV `candles_1m_mv` from `candles_1s`: `argMaxMergeState(close)` | Same bars, 1 minute bucket. TTL 13 months | Chart 1m, tokens_batch_cold | same |
| `pulse.candles_usd_1s/1m`, `candles_q_*`, `pool_candles_*` | MVs on the same fold (ddl.tsv:46,47) | Same bars in other units (USD at trade-time rate, quote asset, per pool) | Chart units | same, per unit |
| `pulse.candles_1m_last_close` (ddl.tsv:31, MV :32) | MV `candles_1m_last_close_mv` on every `candles_1m` insert | `argMaxMergeState(close_state)` and `max(bar_ts)`, only `WHERE finalizeAggregation(close_state) > 0` | st-api `api_last_trade_price`, wallet tracker marks (`wt:candle_marks_latest`), search | Last-resort price. Used only if no live layer prices the mint and the close is fresh (`last_trade_price.rs:17-22`) |
| `pulse.mint_price_summary.last_ts` (ddl.tsv:86, MV :87) | MV on `candles_1s` | `max(ts)`: TIME only, no price | search, tape_page, tokens_batch_cold | time only |
| `pulse.mint_daily.max_slot`, `last_sig` (ddl.tsv:72, MV :80) | MV `mint_daily_mv` | argMax state keyed by (slot-with-hash, event_index) | search `last_day`, cohort re-derive | position only, no price |
| External: DexScreener, Jupiter | st-api read-time ladder | not stored | portfolio | rungs 2 and 3 after the registry |

**Where copies can disagree**
1. Documented, deliberate gap. The header, tape, search last price and `terminal_trade` are listed as "NOT yet" consumers of the canonical price (`docs/architecture/price-source-of-truth.md:106-110`). So `TokenState.price_sol` (reserve price of the card door) and `candles_1s.close` (stamped canonical price) can differ for the same moment.
2. Different outlier rules. Card: 0.02x to 50x band with a 3-miss escape (`registry/mod.rs:43720-43755`). Candles: `ohlc_eligible` (10x quarantine, dust, main pool; ddl.tsv:37). A print can move one and not the other.
3. Different freshness. RAM is per fill. The CH copies appear after the writer batch commits (`CH_WRITER_MAX_BATCH_AGE_MS=5000` in prod flags) and pass the confirmation gate (confirmed_gate.rs). Snapshot lags RAM by up to 1 s. INFERRED: so after a restart the card can start from a price up to one snapshot old until a new fill.
4. `candles_1m_last_close` skips volume-only minutes (`> 0` filter), so its `last_ts` is "last priced minute", while `mint_price_summary.last_ts` is the last priced second and `mint_daily.max_slot` includes unpriced rows.

**Why each copy exists**
- Snapshot: boot cache and standby warm (snapshot.rs:1-17).
- `candles_1m_last_close`: migration 0183 header: wallet tracker read "scans 7 days of `pulse.candles_1m` per batch ... 440k rows on average and up to 1.59M per read, 323 reads refused by its row limit". One row per mint instead. Base read too expensive.
- `mint_price_summary`: migration 0038, for the ATH probe (see fact 2). `last_ts` is a by-product.
- `token_card` deliberately holds NO price: "NOT live market data. Price, market cap, volume and liquidity stay in the RAM registry, `pulse.mint_price_summary` and the rollups" (0047 header).

**Latency or availability?** RAM and snapshot: latency and restart availability (INFERRED, snapshot header says boot cache). `candles_1m_last_close`: cost avoidance (0183 states it). 

---

## 2. All-time high (price and market cap, SOL and USD)

**Original source.** Highest eligible candle price. Live: `bump_ath_from_trade` (`registry/mod.rs:41143`) and `raise_ath_on_candle_basis` (`:23779`) from the fill's candle verdict. Stored: `max(high)` of `candles_1s` (migration 0038).

| Location | Writer and trigger | Derivation rule | Readers | Authoritative? |
|---|---|---|---|---|
| RAM `TokenState.ath_price_sol` (`:5633`), `ath_price_usd` (`:5653`), `ath_market_cap_usd` (`:5451`), `ath_peak_supply` (`:5708`), `ath_sol_peak_supply` (`:5717`), `ath_denom_supply` (`:5470`), `ath_reset_slot`, `ath_history_seeded_at` (`:5587`) | Live raise per fill; history seed at counter rebuilds (`trade_backfill.rs:3950`, applied by `seed_ath_from_history_price` `registry/mod.rs:23544`); candle floor lane (`ath_candle_floor.rs`); repair `set_ath_on_candle_basis`; `reset_ath` (`:12164`) is the only way down | "THE ALL-TIME HIGH ON THE CANDLE BASIS ... raise-only at every commit door (`merge_candle_ath`)" (`:5598-5631`). `ath_market_cap_usd` is DERIVED from price x supply at the peak (`:5609-5611`) | Hot card, WS, bots, `/pulse/token` | YES for a loaded token (`commit_card` max-merges a stored peak over any clone: `docs/runbooks/ath-reset.md`, Why) |
| Redis `registry:snapshot` | snapshot task | `ath_*` fields persisted (`:5654-5679` says `ath_usd_provisional` is persisted) | boot restore | restores the RAM peak, including a poisoned one (`ath_auto_repair.rs:12-15`) |
| `pulse.mint_price_summary.ath_high` (ddl.tsv:86, MV :87) | MV `mint_price_summary_mv` on every `candles_1s` insert | `max(high)` of `candles_1s`, `SimpleAggregateFunction(max)`. NO TTL, so it outlives the 30 day candle TTL (0038 header). Backfill is MANUAL (0038) | ATH seed rung 1, ATH candle floor, tokens_batch_cold | Candidate only. A seed from it may raise a card "only as far as the CLEAN candle max supports" (`ath_clean_peak.rs:18-19`) |
| `pulse.mint_daily.high` (ddl.tsv:72, MV `mint_daily_high_mv` :79) | MV on every `pulse.trades` insert, all days (no cutover WHERE, 0174 header); one-time fold `ath_high_fold.rs`; cell rewrite in rollup_repair and counters_reconcile | `maxIf(greatest(open_price, price_sol), ohlc_eligible AND NOT <u64 sentinel>)` over `pulse.trades WHERE (is_wash_dust = 0) AND (ohlc_side_pool = 0)`. Rule hash recorded (`ath_daily_high::rule_hash`) | Cold card ATH (`SEARCH_MINT_IN.10`), ATH daily read | Cold ATH source |
| `pulse.candles_1m_day_high` (ddl.tsv:29, MV :30) | MV on every `candles_1m` insert; one-time fill `candle_day_high.rs` | per (mint, day): `maxIf(h, isFinite(h) AND h > 0 AND NOT sentinel)`, plus `n_rows` | Only the day-pruned clean read (`ath_clean_pruned.rs:1-15`) | Upper bound, not an ATH |
| `pulse.candles_1s/1m/usd .high` | the bars | the bars | chart; clean peak check (`ath_clean_peak.rs`) | the bars are the check |
| `pulse.trades` raw `max()` | no writer, a read | raw max, used when summary does not cover the lifecycle floor (`trade_backfill.rs:3940-3943`) | ATH seed rung 2 | fallback |
| Redis `PENDING_KEY` hash (`ath_candle_floor.rs:39-45`) | the floor lane | set of mints awaiting a floor check, not an ATH value | the lane | n/a |
| `pulse.token_card` | NONE | the table has NO ATH column (ddl.tsv:103) | n/a | n/a |

**Where copies can disagree**
1. Poisoned max never retracts. `mint_price_summary.ath_high` is `max(high)` and "ONE polluted bar poisons it for good": CATE held 21.58, 31.82 and 35.20 SOL vs a real peak near 0.0012 SOL (`ath_clean_peak.rs:6-16`). The card could have read about $4 trillion. Hence the clean-peak gate.
2. The RAM peak can be wrong too and is only lowered by an operator. POG showed $21.21m vs a real $90.3K (`docs/runbooks/ath-reset.md`, Why). ALIGN carried $160,396,000 vs about $2.4m, exactly 100x, from a supply-basis race (`registry/mod.rs:5460-5468`).
3. Two "per-day high" tables with different inputs. `mint_daily.high` is computed from trades "under TODAY's rule"; candle days folded under an older view formula "hold bars ABOVE it: measured 1 of 89 sampled token-days on 2026-10-05" (0178 header). That is why `candles_1m_day_high` exists.
4. Basis. Legacy peak = raise-only USD max over time `max_t(price_t x supply x sol_usd_t)`; it "sits above every candle whenever SOL/USD has fallen since the peak (GOIF, prod 2026-10-01: 0.02 to 0.05% above the max high)" (`:5619-5623`). Candle basis fixed that for cards that got a live fill since. A restored card with only the old peak converts it at its first fill and can land BELOW the max candle (PFP, `ath_candle_floor.rs:7-20`).
5. Hot vs cold. Hot ATH is the RAM peak. Cold card ATH is `mint_daily` `max(high)` (inventory 3.4, cold step 3e). Different rules (live candle verdict vs trade rule). INFERRED: a token can show a different ATH after eviction.
6. Supply at peak. `ath_market_cap_usd` is "frozen" on `ath_peak_supply` (TRE-7301, `:5680-5706`). The cold card derives market cap from `durable_mc_supply` (inventory 3.4). Different denominators are possible.
7. Foreign quote pollution is repaired in CH by `foreign_quote_repair` which "deletes the poisoned rows from all six derived tables, `pulse.mint_price_summary` included", but cannot touch the card (`ath_auto_repair.rs:7-15`). `ath_auto_repair` only REPORTS, and prod flags have `ST_ATH_AUTO_REPAIR=0`.

**Repair and reconcile jobs that exist because copies disagree**
`ath_clean_peak` / `ath_clean_pruned`, `ath_candle_floor` (5 s drain), `ath_high_fold` (one-time), `ath_auto_repair` (report only, off), `foreign_quote_repair` (binary), `reset_ath` via `POST /admin/recompute?fields=ath_reset` (runbook says the route was 404 on 2026-09-22 because the admin token was unprovisioned).

**Why each copy exists**
- `mint_price_summary`: 0038 measured the lifetime ATH probe as 18,442 calls and 1016.63 GiB in 24 h (avg 56.45 MiB), 12.5x the chart path. "A projection would still be per-part ... What this query wants is ONE row per mint". Also fixes the 30 day candle TTL making `max(high)` "a 30-day peak wearing a lifetime name". Base read too expensive, plus survival past TTL.
- `mint_daily.high`: 0174: "a point read on the rollup's sort key, instead of a scan of every raw trade (up to 50 M rows a call) or every 1m candle (about 72 M rows a call)". Base read too expensive.
- `candles_1m_day_high`: a different question: a provable upper bound for pruning the clean read.
- RAM peak: live display; max-merge by design.

**Prod switches (prod flags):** `TERMINAL_ATH_SUMMARY_READ=1`, `CH_BOUND_ATH=1`, `CH_MINT_PRICE_SUMMARY_BACKFILL=0`, `ST_ATH_AUTO_REPAIR=0`, `CH_CANDLE_DAY_HIGH_RELAYOUT=1`. INFERRED: with the summary backfill off, `ath_high` for mints older than the view is only as complete as the earlier manual backfill.

---

## 3. Token creator / dev

**Original source.** pump.fun: the `creator` in the create instruction (`parse_pump_fun_create`, `crates/st-indexer-parsers/src/parsers/pump_fun_create.rs:125`), written at `st-indexerd.rs:12865`. Launchpad families on a shared program (DBC brands): the dev is resolved by a signer rule at decode; before #2860 Bags and Moonshot stored the platform wallet (`creator_repair.rs:62-72`). AMM natives: the pool init payer (the pool FUNDER, not the dev) (`migrations/clickhouse/0191` and `0112` headers). Other venue trade handlers pass an all-zero creator key (`creator_repair.rs:11-14`).

| Location | Writer and trigger | Derivation rule | Readers | Authoritative? |
|---|---|---|---|---|
| `pulse.creates.creator` (ddl.tsv:54) | `WriterEvent::Create` at each venue's create handler (`st-indexerd.rs:11150`, `:12860`, `:13938`, 14310-15519, 22120-22787); route by venue `creates_table_for` (`persistence/clickhouse.rs:20617`); also `creator_repair::reinsert_create` (`creator_repair.rs:2439`) | `ReplacingMergeTree(block_time) ORDER BY mint`: ONE row per mint, the one with the LATEST `block_time` | creates_lookup, dev_tokens, api_created_mints, cohort anchors, token_card_backfill | Treated as "the witnessed CREATE" source |
| `pulse.creates_provisional.creator` (ddl.tsv:56) | Same `CreateRecord` for venue `meteora_dlmm_native`; writer reroutes (`clickhouse.rs:20617`) | pool-init row, key `(mint, signature)` | NOTHING in serving, by design (0112 header) | audit only |
| `pulse.creates_mint_genesis.creator` (ddl.tsv:55) | Only `curve_age_anchor::prove_card` after a probe proved the mint creation (0191 header) | one immutable row per mint, no version | only the cohort anchor `card_anchor` for pool-init cards, only if slot equals the card's proven birth (0191 header) | proof row |
| `pulse.token_card.creator` (ddl.tsv:103) | `TokenCardWriter` full-image on triggers `Create, Enrichment, SupplyResolved, DexPaid, Graduation, Eviction, CreatorRepair, Readoption, CreatorLearned, AgeAnchor, MintFacts, BirthWithdrawn` (`token_card.rs:601-669`); one-shot `token_card_backfill`; through the sticky merge | `card.creator` (`:833`). Sticky: "filled when empty; replaced by an ANCHORED durable creator when the image is a re-adoption" (`token_card_sticky.rs:48-50`) | cold card, dev_launches, search | The "durable card" identity for cold reads |
| `pulse.cohorts.creator` (ddl.tsv:52) | `cohort_event_from_export_at` (`cohort_backfill.rs:5138-5149`) | `bs58(x.creator)` from the holder ledger book, not from the card | cohort stats, ai_token_traders | cohort-local |
| `pulse.trades.creator` and `trades_marks.creator` (ddl.tsv:113,114) | Per trade. pump.fun event names it; else `stamp_trade_creator` copies the card's creator (`registry/mod.rs:25862-25874`, called at `st-indexerd.rs:331`) | "A creator the row already names is kept"; a placeholder (empty, zero key, platform wallet) is never written | marks `is_dev`, tape | follows the card at trade time |
| RAM `TokenState.creator` (`registry/mod.rs:5036`) | `handle_create`, `fill_unknown_creator` (`:29390`), `repair_creator` (`:29319`), `replace_named_creator` (`:29516`), `learn_pumpswap_coin_creator` (`:29638`), `merge_known_creator` at commit (`:10541`) | `creator_or_unknown` (`:43254`) suppresses zero and empty | everything hot | hot authority |
| RAM holder-ledger book creator and Redis `registry:ledger` (`snapshot.rs:75-79`) | holder ledger | creator and create slot per book | cohorts, dev% | book-local |
| Redis `registry:snapshot` | snapshot | card field | boot | restores whatever the card held |
| Redis `wallet:created:{creator}` ZSET (`fanout/wallet_index.rs:105`; also st-api `providers/pumpportal_subs.rs:674`) | st-indexerd index, plus PumpPortal feed in st-api | one entry per mint per creator | Dev Tokens tab (`dev_launches.rs:9`) | index of creates |
| `pulse.creator_launch_history` (ddl, `ReplacingMergeTree`) | "dead worker" per inventory section 5.1 Part C | | | NOT FOUND (no live writer verified) |
| `wt.token_dim.creator` (ddl.tsv:155) | NOT FOUND (no INSERT in `crates/` at this commit) | | | |
| `wallet_tracker.wallet_tx` `created_mints` | per inventory Part F only; not re-checked | | wallet created mints | INFERRED separate rule |

**Where copies can disagree (all with code)**
1. Sentinel overwrote the real creator. `update_with_trade` tested `!trade_creator.is_empty()`, always true because bs58 never returns empty, so the all-zero key `11111111111111111111111111111111` overwrote the CREATE's creator. Prod 2026-09-22, `pulse.token_card FINAL`: 1,089,192 cards, 123,334 sentinel (11.3%), 98,745 of those had a usable creator in `pulse.creates`, 64,461 carried an honest empty (`creator_repair.rs:6-31`).
2. Platform wallet instead of the dev: 3,257 Bags and 2,300 Moonshot cards (`creator_repair.rs:62-66`).
3. Pool funder replaced the witnessed CREATE. `pulse.creates` keeps the latest `block_time` per mint, and a pool init is always later, so a native pool-init row DELETES the CREATE at the next merge. Prod: BULLEN (pump CREATE at slot 436824480, re-born by an Orca `InitializePoolV2` at 450455916), AWS9, 118 `meteora_dbc` cards relabelled, "817 cohort creator changes in 12h" (`st-indexerd.rs:11174-11182`). Fixes: `creates_provisional` (0112), `creates_mint_genesis` (0191), `native_birth_refused` gate (`st-indexerd.rs:11186`).
4. A thin re-adopted card erased creators: "3,241 [cards] their creator" lost, in the 2026-09-26 sample (`token_card_sticky.rs:12-15`). Fixed by the sticky merge.
5. Different reader rules for the same column: `AI_TOKEN_SUMMARY.1` argMin, `API_CREATED_MINTS.1` birth rule argMin with `ingest_time` tie-break, `API_BOT_DEV_LAUNCHES.1` no birth rule (inventory section 5.1 Part F). Plus cohort `creator` from the ledger and `trades.creator` copied from the card at trade time (so a creator that is later repaired is NOT back-filled into old trade rows; INFERRED, no back-fill job found).

**Repair jobs because copies disagree:** `creator_repair` (RAM, `token_card`, `pulse.creates` re-insert), creator curve probe (`creator_curve`), `stonkfun_age_repair`, `pool_init_unanchor` (admin). Prod flags: `CREATOR_SENTINEL_REPAIR=0` (the sentinel repair lane is OFF in production), `COHORT_BACKFILL_ENABLED=false`, `DEV_LIFETIME_ENABLED=off`.

**Why each copy exists**
- `creates`: "immutable BIRTH log" (0047 header).
- `token_card`: cold tier for what leaves RAM (0047).
- `cohorts`: durable cohort (0002 header: trades age out, so cohorts are "unrecoverable from ClickHouse" otherwise).
- `trades.creator`: so the chart dev mark (`trader = creator`) fires for every venue (TRE-10024, `registry/mod.rs:25844-25853`).
- `wallet:created`: Dev Tokens tab source.
- `creates_provisional` and `creates_mint_genesis`: avoid the merge-deletes-the-CREATE problem. A different question (proof vs audit).

**Latency or availability?** `token_card`, `cohorts`: availability when RAM or RPC cannot answer (0002, 0047). `wallet:created`: latency (INFERRED).

---

## 4. Token name and symbol

**Original source.** pump.fun create instruction carries name, symbol, uri (`st-indexerd.rs:12866-12868`). Launchpad creates generally "carry NO name in their create event" (`registry_metadata.rs:33-37`), so identity is resolved from the chain: `getMultipleAccounts` over the mint account and its Metaplex PDA, `resolve_identities_batch` (`identity_ch.rs:3-8`, TRE-9999). The launcher arms call a local `identity(&mint)` before writing the create row (`st-indexerd.rs:11131`).

| Location | Writer and trigger | Derivation rule | Readers | Authoritative? |
|---|---|---|---|---|
| `pulse.creates.name/symbol/uri` (ddl.tsv:54) | `WriterEvent::Create` per create | the create instruction or the resolved identity; ReplacingMergeTree(block_time) | `identity_lookup` (11.7k calls/day) and st-api `api_identity_lookup` (13.6k calls/day), search, dev_tokens | birth identity |
| `pulse.token_card.name/symbol/uri` + `identity_src`, `identity_rank` (ddl.tsv:103) | full-image writer, sticky merge | RAM card name; `identity_rank` Das=1, Stream=2, Create=3, Operator=4 (`token_card.rs:545-585`); lower rank never replaces higher (`token_card_sticky.rs:44-47`) | cold card, search `SEARCH_MINT_IN.3/.4/.8` | durable card |
| `wt.token_identity.symbol/name/json_uri` (ddl.tsv:156) | indexer identity rung `identity_ch.rs:470` and st-api `wallet_ledger/ch.rs:927`; `ver` = fetch time ms | whole-row write of what the chain read returned (`identity_ch.rs:47-63`); `src='das'` now means "identity rung" | `IDENTITY_LOOKUP.1`, wallet ledger card, search | wallet-ledger identity |
| `wt.token_dim.symbol/name/uri` (ddl.tsv:155) | NOT FOUND | `ver` formula from rank (0026 header) | | |
| RAM `TokenState.name/symbol/uri` (`registry/mod.rs:5034-5037`) | `handle_create`, `registry_metadata` enricher (`handle_metadata`), hydrate | | all hot reads | hot authority |
| Redis `registry:snapshot` | snapshot | | boot | |
| Redis `tokens:meta:{mint}` (st-api `providers/pumpportal_subs.rs:603,758`) | st-api PumpPortal subscriber, merged with existing | PumpPortal-derived | wallets route `routes/wallets.rs:793` | third source |
| `pulse.creates_provisional` (ddl.tsv:56) | DLMM native pool-init rows | | none | audit |
| Postgres `pf_tokens`, `tokens` | NOT FOUND in `crates/` outside a test join (`st-db/src/repo_arena_publication.rs:556`); comment in `st-ai/.../bots_read.py:476` says "`tokens` ... has no writer" | | | legacy |

**Disagreement.** The "three stores for identity, read on different paths" in inventory section 5.0 hold three different derivations: instruction args (`creates`), on-chain metadata read (`wt.token_identity`, card rank Das), and stream or operator (card). Concrete failures: 12,205 pump.fun cards lost their name when a thin re-adopted card replaced the full row (`token_card_sticky.rs:12-14`); Bags and Moonshot rows carried the platform creator (fact 3). `~2.42M of 6.46M traded mints have no token_card row` on 2026-11-22 (`cold_minimal_card.rs:5-9`, "the live writer was dark for several boots"), so for those mints `creates` or `wt.token_identity` is the only durable name.

**Why each copy exists**
- `token_card`: 0047 header, a full-image cold tier because `pulse.creates` "carries only name/symbol/uri/creator/venue".
- `wt.token_identity`: created for the wallet ledger because `token_dim` "has no image column" and its CHECK enumerates provenance (0041 header). Indexer later joined the same ladder "to avoid two answers to one question" (`identity_ch.rs:33-42`). One DAS call per mint ever.
- `tokens:meta`: PumpPortal feed convenience for the legacy FE path (INFERRED).

**Needed for latency or availability?** `wt.token_identity` is a cost cache: "A cache read costs no credits, so this rung runs even when the paid lane is off" (`identity_ch.rs:19-31`). Marked as an optimisation, never a dependency (`:65-70`).

---

## 5. Token image and other metadata (uri, description, socials, decimals, supply)

**Original source.**
- uri: create instruction (pump) or on-chain metadata (others).
- image, description, socials: off-chain JSON fetched from the uri by `registry_metadata` ("fetches the off-chain JSON, extracts `image` + socials", `registry_metadata.rs:3-9`). IPFS gateways in prod flags (`IPFS_GATEWAYS`).
- decimals: tx meta or mint account; `DecimalsSource` on the trade row (`writer.rs:684-700`).
- supply: create tx (`create_supply.rs:1-22`, InitializeMint + MintTo), `getTokenSupply` (`registry_supply`), DAS-style identity read.

| Location | Writer | Rule | Readers | Authoritative? |
|---|---|---|---|---|
| RAM `image_url, description, twitter, website, telegram, social_urls, enriched` (`registry/mod.rs:5172-5183`) | `handle_metadata`, `hydrate_durable_card` (`:39238`) | fill-only at hydrate; `metadata_rev` keeps higher rev (`:5190-5200`) | hot card | hot |
| `pulse.token_card.image_url, description, twitter, website, telegram` (ddl.tsv:103) | full-image writer on `Enrichment` trigger | "filled when empty" in sticky merge (`token_card_sticky.rs:66`) | cold card | durable card |
| `pulse.token_card.uri` + `pulse.creates.uri` + `wt.token_identity.json_uri` | see fact 4 | | | three uri copies |
| `wt.token_identity.image_uri` | identity rung (chain read carries NO image, so "empty `image_uri` unless the collector carries forward the image a partial cached row already held", `identity_ch.rs:6-9`); st-api writes with image from `content.links.image` | | wallet cards | |
| Image BYTES: disk cache `{mint}.bin` plus Azure blob store (`ST_IMAGE_STORE_PUT_BASE=https://trenchersimg.blob.core.windows.net/token-images` in prod flags) | `image_cache` prewarm by the enricher and `/img/{mint}` proxy (`image_cache.rs:1-15`) | | FE | |
| Decimals: `pulse.trades.token_decimals`, `token_decimals_known`, `token_decimals_authority`, `token_decimals_source` (ddl.tsv:113) | per trade row | resolved by the venue arm; 0 with `known=0` falls back to a venue default in the MVs (`if((token_decimals = 0) AND (token_decimals_known = 0), if(venue IN (...), 9, 6), token_decimals)`, ddl.tsv:80) | every MV | per-row copy |
| `pulse.token_card.decimals/decimals_known` | `full_image` (`token_card.rs:785-795`): observed mint decimals, else launchpad invariant for curve venues, else unknown | | | |
| `wt.token_identity.decimals/decimals_known`, `wt.token_dim.decimals` (no writer found) | see fact 4 | | | |
| `pulse.mint_decimals` (ddl.tsv:82) | NOT FOUND: migration 0033 says "intentionally dormant ... no reader consumes it yet" | | | dormant |
| RAM `mint_decimals` (`:5546`) | enrichers | | | |
| Supply: `pulse.token_card.supply_raw/supply_resolved` | `full_image` stores the LIVE supply only when resolved (`token_card.rs:796-808`) | "never persist a venue supply constant" | cold market cap | live supply |
| `pulse.holder_book_meta.supply_raw/supply_resolved` (ddl.tsv:64) | holder book meta writer | the DECLARED supply, "the largest it has had, never lowered by a burn" (`token_card_backfill.rs:42-50`) | holder % | declared supply |
| `wt.token_identity.supply_raw` | identity rung | chain/DAS `token_info.supply` | `supply_seed` (60 s, 100 mints), wallet card entry market cap | |
| RAM `dex_real_supply` (`:5497`), `declared_supply` (`:5535`) | enrichers, hydrate | market cap denominator uses live; holder % uses declared | | |

**Disagreement.**
- Two supply definitions on purpose. `token_card.supply_raw` is LIVE; `holder_book_meta.supply_raw` is DECLARED. `token_card_backfill` refuses the latter: "a burned mint seeded from the book would price its market cap on its pre-burn supply" (`token_card_backfill.rs:42-50`). Kim The Fatty: $61.6k on 1B became $55.71k on 904.58M before the frozen peak supply fix (`registry/mod.rs:5686-5689`).
- A 100B-supply mint read 100x wrong when a cold read invented market cap from the venue constant, 2026-08-10 (0047 header).
- Decimals derived in three places with different fallbacks (trade-row MV default 6 or 9 by venue; card `full_image` curve invariant; identity read). A wrong width moved market cap by 10^n (`token_card.rs:776-784`).
- `uri` JSON is mutable; creates is a birth log. INFERRED: the image URL can differ between `token_card` and `wt.token_identity` after a metadata update.

**Why each copy exists.** `token_card` cold tier (0047). `wt.token_identity` wallet ledger (0041). `holder_book_meta.supply_raw` percent denominator (0034, "the same lesson `pulse.holder_book_meta`'s `supply_raw` comment records"). Image bytes: the first viewer "no longer pays the upstream fetch" (`image_cache.rs:8-11`).

---

## 6. Trading volume and trade counters (lifetime and windowed, buys/sells, fees)

**Original source.** Each trade row of `pulse.trades` (`sol_amount_lamports`, `side`, `fee_lamports`, `creator_fee_lamports`, global-fee legs). Live RAM adds one fill at a time in `update_with_trade` (`registry/mod.rs:43882-43897`).

| Location | Writer | Rule | Readers | Authoritative? |
|---|---|---|---|---|
| RAM `tx_count, buy_count, sell_count, total_volume_sol, total_volume_usd, total_fees_sol` (`:5797-5811`), `counted: CountedTally` (`:4592`), `global_fees_*` (`:5834-5948`), `windows: WindowVols` (`:3023`) | `update_with_trade` per fill; `update_windows` (`:13547`) from `window_ring::WindowTracker` | Exact card: `BASE (mint_daily lifetime sums) + COMMITTED (rows the CH writer committed after the cut) + OVERLAY (live not-yet-durable fills)`; "the card can go DOWN, there is no raise-only rule" (`registry/exact_counters.rs:5-20`). Gross volume (P4 ruling, `:38-41`) | hot card, boards | YES hot |
| Redis `registry:snapshot` | snapshot | `TokenStateSnapshot` carries the pre-split meaning plus `counted_volume_lamports` (`:4584-4590`) | boot | boot only. Windows are NOT restored: "a boot-restored snapshot carries empty windows" (`:3025`) |
| `pulse.mint_daily` `trades, buys, sells, vol_lamports, fees_lamports, fp, gfee_lamports, gfee_unstamped_rows, gfee_dust_rows` (ddl.tsv:72) | MV `mint_daily_mv` (ddl.tsv:80) for rows `WHERE block_time >= 2026-08-07`; `mint_daily_gfee_mv` (:78); backfill MV via `mint_daily_backfill_null` (:73,:76) for older days | `count()`, `countIf(side='buy')`, `sum(sol_amount_lamports)`, fees = `sum(multiIf(fee_lamports > sol_amount*0.1 (0.55 DAMM v2), sol_amount*0.003, fee_lamports) + same for creator_fee)` over `pulse.trades WHERE ohlc_side_pool = 0` | card BASE, search, `CARD_BASE_BULK`, ai | Durable lifetime, read as BASE |
| `pulse.candles_1s/1m` `vol_sol, vol_token, trades, buys, sells` + `*_off` (ddl.tsv:36,27) | MVs | rows `is_wash_dust = 0 AND ohlc_side_pool = 0` AND `price_sol > 0`; non-eligible volume goes to `*_off` columns; 1s TTL 30 days, 1m 13 months | chart volume | chart |
| `pulse.trader_pnl_daily` `buys, sells, buy_lamports, sell_lamports` per (mint, trader, day) (ddl.tsv:110, MV :111) | MV for `block_time >= 2024-08-20`, `trader != ''`, `ohlc_side_pool = 0` | | Top traders, pro-trader | per-trader |
| `pulse.trades_marks` `sol_amount_lamports, side` (ddl.tsv:114, MV :116) | MV copy of `trades WHERE block_time >= now() - 30 days`; TTL 30 days | | chart marks counts | slim copy |
| `pulse.trades` raw | the writer | base | counters_rebuild, ai windows | base |
| `trade_rollup_5m` | NOT in prod DDL (ddl.tsv has no `trade_rollup*`); inventory says "unused" | | | INFERRED dropped or never applied |
| Windows 5m/1h/6h/24h: RAM only live; primed at boot from the last 24 h of `pulse.trades` (`WINDOW_BACKFILL`, inventory 3.4 step 5); cold card computes from a 30 day `pulse.trades` aggregate (`SEARCH_MINT_IN.5`) | | | | |

**Where copies can disagree**
1. Different row filters. `mint_daily` counts every non-side-pool row including wash dust and unpriced rows (`FROM (SELECT * FROM pulse.trades WHERE ohlc_side_pool = 0)`, ddl.tsv:80). Candles drop `is_wash_dust = 1` rows and rows with no price (ddl.tsv:37). So candle `trades` and `mint_daily.trades` are not the same count. `CountedTally` is a third count (wash netting only on PumpSwap path, `registry/mod.rs:4570-4577`).
2. Sum legs are NOT idempotent. A row inserted twice (chain catch-up, gap heal, history walk, restart) collapses in `pulse.trades` at merge but the MV already counted it twice (`rollup_repair.rs:7-15`). Hence the writer's committed-frontier filter and the repair stack.
3. MV only folds from a cutover: `mint_daily_mv` has `WHERE block_time >= 2026-08-07` (ddl.tsv:80); `trader_pnl_daily_mv` from 2024-08-20. Older days exist only if a backfill wrote them; prod flags show `CH_MINT_DAILY_BACKFILL=0`, `TRADER_PNL_BACKFILL=0`, `CH_MINT_DAILY_CUTOVER=2026-08-07`.
4. Fee definitions: `mint_daily.fees_lamports` clamps a fee over 10% of notional (0.55 for DAMM v2) to 0.3% (ddl.tsv:80); `gfee_lamports` is global fees: `fee_counted_lamports` or network + tip + router share (ddl.tsv:78); the card keeps `total_fees_sol` (venue fees) and `global_fees_paid_sol` separately and "on the same token they disagree in BOTH directions" (`registry/mod.rs:5825`).
5. Duplicate dedup spelled differently. `FINAL`, `LIMIT 1 BY signature, event_index` and `(k, slot) NOT IN later copies` all appear (inventory section 5 Part D). `AI_TOKEN_SUMMARY.3` counts raw rows with no dedup (inventory Part F).
6. Day dedup copy rule `LIMIT 1 BY (signature, event_index)` keeps the lowest slot of a fork twin; the MV counted both (`counters_reconcile.rs:44-48`).

**Repair and reconcile jobs that exist because of this:** `rollup_repair` (per cell; header: "the backstop for the residual"), `counters_reconcile` (daily exact reconcile of every (mint, day); replaced a lifetime recheck that "costs 22.8 TB of reads a day and still checks only mints someone happened to write", `counters_reconcile.rs:6-15`), `fold_confirm`, `mint_daily_backfill`, `global_fees_fold`, `mint_daily_fp` fingerprint (0141), `zero_exact`, `trader_pnl_check/rebuild`, sampled 1% lifetime check `shadow_sampler`. Prod flags: `CH_MINT_DAILY_REPAIR_PER_HOUR=60`, `CH_COUNTERS_RECONCILE_MASS_CHUNK=1000`, `GLOBAL_FEES_RECONCILE=1`, `CH_TRADER_PNL_CHECK=1`, `TRUNCATION_REFILL=0`.

**Why each copy exists.** `mint_daily` (0022): per-mint aggregates were scans of "hundreds of MiB spread across thousands of parts" (`mint_daily.rs:7-24`; measured `rebuild_counters()` 31.3 query-hours/day, cohort min(slot) fallback 39.8, `coverage()` 10.0 on 2026-08-01). Candle volume: chart question. `trader_pnl_daily` (0019): replaces "the per-mint Top Traders aggregation (today a query-time scan over pulse.trades)". `trades_marks`: slim 30 day copy for chart marks (0176). RAM: live display. Reader-expensive base: `mint_daily`, `trader_pnl_daily`, `trades_marks` (INFERRED from the headers). Different question: candles (price-eligible volume), `gfee` columns (fees paid by traders).

---

## 7. First trade / token birth / history start

**Original source.** Birth = the create transaction (`pulse.creates.block_time/slot`), or for a mint without a launchpad create the mint creation tx (`creates_mint_genesis`), or proven from the launch-curve account's oldest succeeded signature (`curve_age_anchor.rs:18-32`). First trade = min over trades.

| Location | Writer | Rule | Readers | Authoritative? |
|---|---|---|---|---|
| `pulse.creates.block_time, slot` (ddl.tsv:54) | create handler | latest block_time wins per mint | cohort anchor, floors, top_traders.2 floor | witnessed birth |
| `pulse.creates_mint_genesis.slot/block_time` (ddl.tsv:55) | `curve_age_anchor::prove_card` | immutable per mint | cohort anchor | proof |
| `pulse.token_card.created_at, create_slot, creation_anchored` (ddl.tsv:103) | full image; `AgeAnchor` and `BirthWithdrawn` triggers; sticky merge | "the EARLIEST PROVEN birth wins ... A birth is PROVEN only when it is anchored AND names its create slot" (`token_card_sticky.rs:51-59`) | cold card age | cold card |
| RAM `created_at, slot, creation_anchored, detected_at, seen_create, history_complete` (`registry/mod.rs:5038-5051,5120-5132`) | `from_create`, `anchor_creation`, `settle_age_from_chain`, `pool_init_unanchor` | first observed activity when not anchored | hot card | hot |
| `pulse.mint_price_summary.first_ts` (ddl.tsv:86) | MV from `candles_1s` | `min(ts)` of the first priced, non-wash-dust second. NO TTL | `terminal_first_candle`, ATH coverage gate (`candle_covers_lifetime`, 0038) | first priced candle |
| `pulse.mint_first_fill` (ddl.tsv:84, MV :85) | MV from ALL of `pulse.trades` | `argMinIfState((vol_sol/vol_token, unix_ts), ord, ohlc_eligible AND finite price)`; FROM NEW INSERTS ONLY; "knows nothing of history"; backfill optional and not run (0195 header) | first-bar open (Axiom parity, TRE-10063) | executed price of first fill |
| `pulse.mint_daily.min_slot`, `first_sig`, `first_time` (ddl.tsv:72) | MV | `argMinState(block_time, (slot*2^30 + hash(signature)) after 2026-08-25 else slot, event_index)` | `terminal_token_anchor`, cohort `min(min_slot)` | first day cell |
| `pulse.coverage.birth_slot, have_from, have_to, reached_birth` (ddl.tsv:53) | `WriterEvent::Coverage` from `trade_backfill.rs:7156,15848` and `slot_gate.rs:503` | "which slot range of each mint's trade history `pulse.trades` already holds" (0002 header) | `/open` status, floor | coverage ledger |
| `pulse.cohorts.create_slot`, `anchored` (ddl.tsv:52) | cohort export | | cohort | |
| `pulse.candles_1m` first bar; `pulse.trades` `min(slot)` | | | `terminal_token_anchor`, `cohort_birth.2/.3` | |
| Redis `registry:snapshot`, `registry:ledger` | | | | |

**Where copies can disagree**
1. Three different tie-break orders inside one slot. `mint_daily_mv` orders by `(slot*2^30 + cityHash64(signature))` and `event_index` after 2026-08-25 (ddl.tsv:80). `candles_1s_mv` uses `tx_index` when `slot >= 451719008 AND tx_index < 2^30`, else the signature hash (ddl.tsv:37). `mint_first_fill_mv` uses `tx_index` whenever below 2^30 (ddl.tsv:85). So "first trade" inside the birth slot can differ between the day cell and the candle.
2. Different row sets. `first_ts` excludes wash dust and unpriced rows; `mint_daily.min_slot` includes them (ddl.tsv:37 vs :80).
3. History start vs birth. `mint_daily` begins at the MV cutover 2026-08-07 unless backfilled; `trades` moves to the cold volume after 60 days (ddl.tsv:113 `TTL ... + toIntervalDay(60) TO VOLUME 'cold'`) while candles_1s deletes at 30 days. So `mint_price_summary.first_ts` (no TTL) can be older than the oldest surviving candle. 0038: "`min(ts)` returns the oldest SURVIVING bucket, here `first_ts` returns the genuinely oldest one".
4. Birth proof. An adopted card dates from first sighting ("CODEC created on pump.fun at 2025-04-24 ... the card said `created_at = 2026-09-12`", `curve_age_anchor.rs:7-16`). About 36k pump.fun and 54k StonkFun cards had no anchored creation (2026-09-30 upper bound, `:14-16`). AMM-native cards were born from a pool init that "dates the pool, never the token" (OFFICIAL TRUMP, `:36-39`). `pulse.creates` can hold the pool init instead (fact 3 item 3).
5. `mint_first_fill` is empty for tokens older than its view (0195 rollout step 2, "Old tokens therefore keep the 0122 first-bar open").

**Repair jobs:** `curve_age_anchor` (paid RPC, once per card), `adopted_age_anchor`, `pool_init_unanchor` (admin `POST /admin/unanchor-pool-init-births`), `cohort_scan_marks`, `token_card_backfill`, `trade_backfill` coverage queue, `stonkfun_age_repair`.

**Why each copy exists.** `coverage`/`cohorts` (0002): trades aged out. `mint_price_summary` (0038). `mint_first_fill` (0195): launch price vs executed price, first candle colour differed in 361 of 3,468 tokens (10.4%). `mint_daily` (0022). `creates_mint_genesis` and `creates_provisional`: stop a later row from deleting the CREATE.

---

## 8. Graduation / migration status

**Original source.** pump.fun `migrate` / `migrate_v2` instruction (`parse_pump_fun_migrate`, handled at `st-indexerd.rs:12876`), LaunchLab migrate (`:13952-13984`), DBC graduation inferred from swaps, AMM pool discovery by the venue reconciler.

| Location | Writer | Rule | Readers | Authoritative? |
|---|---|---|---|---|
| `pulse.graduations` (ddl.tsv:62) | `WriterEvent::Graduate` at each venue handler (`st-indexerd.rs:12976`, `:13983`, 14349-15444, 21873, 23585) | `ReplacingMergeTree(block_time) ORDER BY mint`: latest `block_time` wins; `target_dex` v1 stored as `"raydium"` (`:12936-12955`) | graduations_lookup, dev_ratio, ai, marks, token_card_backfill | durable event |
| RAM `phase`, `migrated_at`, `migration_anchored`, `migration_target_dex`, `active_dex_confirmed`, `migration_gen` (`registry/mod.rs:6122-6190`) | `handle_migration` (`:19093`) with `witnessed: true` only from the live pump hot pass (`:12966-12971`) | | hot | hot |
| `pulse.token_card.graduated, graduated_at, launchpad, also_on` (ddl.tsv:103) | full image: `graduated = phase == Migrated`; `graduated_at` only if anchored (`token_card.rs:810-815`) | "an unanchored graduation instant is UNKNOWN, not a guess" | cold card phase | card |
| Redis `registry:snapshot` | | | | |
| `pulse.pools` (ddl.tsv:93) new pool discovered after migration | `pool_topology` | not a graduation record | pools tab | indirect |
| `pulse.cohorts`, `holder ledger` migration pool identity | holder ledger "persists the pool in its holder-ledger book" (`st-indexerd.rs:13964-13966`) | | | |

**Where copies can disagree**
1. No-op retry replaced the real row. After `migrate_v2`, the bot sends a legacy `migrate` that "SUCCEEDS but migrates nothing"; it replaced the real `pulse.graduations` row: "523 mints in 7 days carried v1/'raydium' and none kept its pumpswap row (prod, 2026-09-26)" and re-fired the card's migration with a later `migrated_at` (`st-indexerd.rs:12879-12889`). Fixed at the write site by the log-frame gate, but no repair of old rows was found (INFERRED).
2. Two labels for the same event. Durable row keeps `"raydium"`, card gets `"pumpswap"`. Previously one variable made v1 graduates look like confirmed Raydium V4 (5,473 v1 graduations in 90 days, `:12949-12955`).
3. A card can be Migrated without a graduation row: "an adopted native is Migrated with an unanchored `migrated_at` that only marks the adoption" (`curve_age_anchor.rs:47-50`). And the reverse: a graduation row exists while the card's `graduated_at_ms` is 0 because it was unanchored.
4. Sticky merge rule: `graduated` is kept from the durable row only when the image lost its launchpad label (DBC to `meteora_damm_v2_native` relabel, 115 cards lost `graduated = 1`, `token_card_sticky.rs:71-74`, `:14-16`).
5. `launchpad` relabels: 254 `pumpswap_native`, 118 `meteora_dbc` to `meteora_damm_v2_native` (`token_card_sticky.rs:14-16`).

**Why each copy exists.** `graduations`: durable event log, one row per mint. Card: cold tier. RAM phase: live board classification. 

---

## 9. Holder count, top-10 %, holder balances

**Original source.** Token account balance changes on the stream (stream B, memcmp filters on both token programs, `holder_stream.rs`; 0034 header), bootstrap by `getProgramAccounts` walk, audit by holder reconciler (`getProgramAccounts`, `getTokenAccountsByOwner`).

| Location | Writer | Rule | Readers | Authoritative? |
|---|---|---|---|---|
| RAM holder ledger (`holder_ledger.rs`) and card `tier2` (holder count, top10, dev %) | stream deltas + bootstrap + reconciler | exact only for tokens "we saw born"; others from reconciler; truncated gPA only as "raise-only FLOOR" (`holder_reconciler.rs:3-30`) | hot card, Holders tab RAM view | hot |
| Redis `registry:ledger` | snapshot flush every Nth tick, dirty books only (`snapshot.rs:90-95`) | | boot | |
| `pulse.holder_state` (ddl.tsv:67) | `WriterEvent::HolderState(Vec<..>)` coalescing flush (`writer.rs:259`) | ReplacingMergeTree(ver), per (mint, owner); rows UNFILTERED, vaults included ("invariant I8") | `holder_state_owners`, boot hydrate | durable current book |
| `pulse.holder_book_meta` (ddl.tsv:64) | `WriterEvent::HolderBookMeta` (`writer.rs:241`) | `complete`, `holders_est`, `covered_through_slot`, `supply_raw`; a stale heartbeat means NOT complete (0034 I4) | completeness gate, holders_est | durable completeness |
| `pulse.holder_book` (ddl.tsv:63) | `holder_book.rs` worker, only OPENED + RAM-incomplete mints, every `HOLDER_BOOK_SNAPSHOT_SECS` | MergeTree with `snap_ts` in key, TTL 2 hours; `filter_book` drops pools, curves, shared authorities (`holder_book.rs:14-23`) | `GET /terminal/{mint}/holders` | holders tab for huge mints |
| `pulse.holder_snapshots` (ddl.tsv:65) | `WriterEvent::HolderSnapshot` from reconciler (gPA rebuilds and largest-accounts top10 lane; change-gated, `writer.rs:197-200`) | `holders, top10_pct, dev_pct, top_owners, top_balances` per (mint, ts) | search, tokens_batch_cold, holder meta | durable snapshot series |
| `pulse.transfers` | transfers live and backfill | balance movements, not balances | holder flows | flows |
| Redis registry snapshot | | | | |

**Where copies can disagree**
1. Deliberately different filters: "`pulse.holder_book` ... filtered through the pool-only holder rule ... This is the OPPOSITE rule to `pulse.holder_state`, which keeps vault owners ON PURPOSE (invariant I8) ... The two tables disagree deliberately; do not 'fix' one to match the other" (`holder_book.rs:14-23`).
2. Different freshness: `holder_book` TTL 2 h and refreshed every 600 to 1800 s; `holder_state` is live; `holder_snapshots` change-gated.
3. Truncation: the provider truncates gPA for popular mints; a total that fails the supply plausibility check is applied only as a floor, never marked complete, "top10 not written from it" (`holder_reconciler.rs:25-29`).
4. Durable hydrate is OFF in prod: `HOLDER_HYDRATE=0` and `HOLDER_DURABLE_TRUST=off` (prod flags). INFERRED from the code that parses these (`holder_hydrate.rs:308`, `holder_state_reader.rs:752`): the durable `holder_state` is written but not trusted to rebuild the RAM book at boot, so boot still re-walks. The 0034 header says this walk costs 185,550 credits/day.
5. Supply denominator: percentages use the declared supply (`holder_book_meta.supply_raw`), market cap uses the live supply (fact 5).

**Why each copy exists.** `holder_state` + `holder_book_meta` (0034): "a book is only `holders_complete` after a full gPAv2 walk, that proof lives in RAM, and RAM dies. ... Roughly 85% of that spend is mints re-photographing themselves". `holder_book` (0007): Holders-tab snapshot feed, kept separate because 0034 says it "cannot serve this" (append log with TTL). `holder_snapshots`: history of counts and top10. Answered by RAM when loaded.

---

## 10. Per-trader PnL on a token (top traders)

**Original source.** Trades of `pulse.trades` by `trader` per mint (per-trade `sol_amount_lamports`, `token_amount_raw`, side).

| Location | Writer | Rule | Readers | Authoritative? |
|---|---|---|---|---|
| `pulse.trades` aggregated at read (`terminal/traders.rs`) | none; query-time | "there is no precomputed per-mint PnL table"; 7 day bounded then full lifetime refresh; `LIMIT 1 BY signature, event_index` dedup (`traders.rs:1-22`) | `top_traders.1/.2`, `ai_token_traders.1`, `api_kol_day_chunk`, `api_cost_basis_lookup` | live fallback |
| `pulse.trader_pnl_daily` (ddl.tsv:110) | MV `trader_pnl_daily_mv` (ddl.tsv:111) for rows `>= 2024-08-20`; one-shot `trader_pnl_backfill` below the cutover (0019 header) | sums per (mint, trader, day); realized = `sell - least(sell_tokens, buy_tokens) * (buy/buy_tokens)` (average cost), "FIFO cost basis is provably NOT [incremental]" (0019) | `top_traders_rollup`, `trader_book_seed`, `pro_trader` | rollup |
| RAM live trader book (`terminal/trader_book.rs:1-10`) | seeded from the rollup at a proven cut T, then live room-feed fills | `book = base + tail fills` | Top Traders panel | hot |
| RAM ledger (balances) joined at read for holders | | | | |
| `wt.fills` (ddl.tsv:149), `wt.user_daily`, `wt.user_wallet_position` (ddl.tsv:157,160) | `wt_lane` live (dark unless `WT_LIVE_FILLS` truthy, `wt_lane.rs:12-22`), st-api wallet-ledger reconcile (`wallet_ledger/ch.rs:280`); MVs from `wt.user_feed` | per wallet legs with FIFO in the pipeline | wallet scan card | wallet question |
| `wallet_tracker.*` (see fact 11) | | | | |
| Postgres `user_positions` (`migrations/20260617000002`) | `PgPositionRepo::apply_trade` per app swap | AVERAGE-cost, not FIFO (`repo_positions.rs:7-22`) | `GET /portfolio/positions` | per app user, not per on-chain wallet |
| Postgres `trades` + request-time FIFO replay | `routes/portfolio.rs` | FIFO | `GET /portfolio` | |
| Postgres `pf_wallet_pnl` | NOT FOUND in `crates/` | | | legacy |

**Where copies can disagree**
1. Cost basis formula written three times in st-api (`ai_token_traders.1`, `api_kol_day_chunk`, `api_cost_basis_lookup`) plus the card's `build_trader_row` rule I.2 (tokens received free are not profit, `traders.rs:24-33`) and the SQL `realized_pnl_sol` column that "no row reads any more". `pro_trader_reconciler`'s classifier still uses the old rule (a trader who only sold realizes all proceeds).
2. Average cost (rollup, `user_positions`) vs FIFO (`wt` pipeline, `portfolio.rs`). Different answers by design.
3. Lifetime vs window. Until the full refresh lands, a multi-week mint's PnL reflects the 7 day window, and a trader whose last activity predates it "is ABSENT" (`traders.rs:11-18`).
4. Rollup starts at a cutover, and prod flags show `TRADER_PNL_BACKFILL=0`, `CH_TRADER_PNL_REBUILD=1`, `CH_TRADER_PNL_CHECK=1` (repair active).
5. `trader_pnl_daily` counts only `trader != ''` and `ohlc_side_pool = 0`.

**Why each copy exists.** `trader_pnl_daily` (0019): replaces the query-time aggregation over `pulse.trades` and a 30 day whole-table scan that "runs for minutes". RAM trader book: avoid re-reading per tick. `wt.*`: wallet ledger.

---

## 11. Wallet summaries and wallet statistics

**Original source.** On-chain transactions of the wallet: live stream (Yellowstone/laserstream) plus a history walk by RPC into `wallet_tracker.raw_tx`, parsed into `wallet_tx` and `legs`; the card is a FOLD of those (`st-wallet-tracker` `core/fold`).

| Location | Writer | Rule | Readers | Authoritative? |
|---|---|---|---|---|
| `wallet_tracker.raw_tx`, `wallet_tx`, `legs` (ddl.tsv:146,134) | tracker writer/walker (history walk, live events, re-derive when `PARSER_VERSION` rises, `20261020000001_wallet_derivation.sql`) | raw to parsed rows | activity tabs, folds | ledger of record for tracker |
| `wallet_tracker.wallet_card` (ddl.tsv:143) | `ChCardStore::write` (`service/store/card_ch.rs:1-35`); producers `fold` (every finished read fold) and `hot` (per confirmed tx) per the PG migration header | version `ver` UInt256 built from `ver_hi` (fold_version, height, tx_index, ledger_txs) and `ver_lo` (writer bit, ledger version, bump); every write strictly above the head it read; slot 0/1 + base for consistency (`card_ch.rs:36-53`) | `/v1/monitor`, wallet scan card, `/pnl`, `/positions`, `/portfolio` via aggregates in head (0009) | YES for tracker cards |
| `wallet_tracker.pos_state` (ddl.tsv:136) | same | one row per position, `report` = whole fold `PositionReport`; fences `~fence:<base>` | card read | |
| `wallet_tracker.wallet_bucket` (ddl.tsv:142) | same batch (TRE-9019) | 15 minute buckets with realized native and USD, wins, losses; `rated` only when USD came from a real rate | calendar | |
| `wallet_tracker.wallet_card_coverage/pending`, `pos_ckpt` (ddl.tsv) | same | | | |
| Tracker Postgres `wallet_card_seed` | seed from `pulse.trades` from 2026-06-08 (`20261025130001_wallet_card_seed.sql`) | PROVISIONAL, "served only while the wallet has no finished head walk" | Monitor | provisional |
| Tracker Postgres `wallet_card` and `pos_state` | REMOVED (TRE-9464); `WT_CARD_STORE` accepts only `clickhouse` (`card_ch.rs:322-341`) | | | gone |
| In-process fold cache (API pods) | `fold_cache` | | | cache |
| `wt.fills`, `wt.flows`, `wt.holdings`, `wt.watch`, `wt.subs`, `wt.wallet_coverage`, `wt.user_daily`, `wt.user_wallet_position` (ddl.tsv:149-160) | `wt_lane` (dark unless `WT_LIVE_FILLS`), st-api reconcile `wallet_ledger/ch.rs:280` | same pipeline `delta -> classify -> rows` (`wt_lane.rs:3-10`) | st-api `WT_FILLS_READ`; `WT_TRACKER_STRICT=off` in prod flags | older ledger |
| `wallet_tracker.legacy_fills` (ddl.tsv:133) | migrated copy of `wt.fills` rows (`migrated_at`) | | | migration leftover |
| `wt.wallet_coverage` 356 rows copied to Postgres `legacy_coverage` (`20261006000001_wallet_tracker_init.sql`) | | | | |
| `pulse.trades` by `trader` (KOL, cost basis, seed) | | | | not a wallet ledger |
| Postgres `user_positions`, `trades` (app users) | see fact 10 | | | |
| Redis `wt:fill` flight keys (`fill_flight.rs:59`), copy bus keys | tracker | transient | | |

**Where copies can disagree**
1. Three generations of the wallet ledger. `wt.*` (st-indexer live lane + st-api reconcile), `wallet_tracker.*` (tracker), plus `pulse.trades` by trader. Prod flags: `WT_TRACKER_READS=on`, `WT_TRACKER_CARD=on`, `WT_TRACKER_STRICT=off`. So the scan card is served from tracker data but the strict mode is off.
2. Provisional seed from `pulse.trades` (from 2026-06-08) vs the walked card: "can never leak into a walked card" by separate table.
3. Version-ordering guards because "ClickHouse has no compare-and-set" (`card_ch.rs:24`). Torn writes are made unservable by slot/base/fence rules rather than prevented.
4. USD figures: `usd_final`/`rated` flags; a card with non-final rates "is served only from its own rate epoch" (PG migration header).
5. The same position PnL in four forms: card fold (tracker), `wt.user_wallet_position` (MV), `user_positions` (avg cost), request-time FIFO.
6. History depth: pulse.trades-based seed has partial history; tracker walks the full history.

**Why each copy exists.** TRE-7946: "A Monitor card used to exist only as a fold in one API process's memory ... a restart, an LRU eviction ... left the card pending until a full re-fold finished" (PG migration header); moved to CH in TRE-9016. Buckets: calendar without re-fold. Aggregates in the head (0009): answer `/pnl` without a fold. `wt.*`: wallet scan card ledger (0026, 0041). Needed for latency: card store (INFERRED, header says pending until re-fold). 

---

## 12. SOL/USD rate per minute

**Original source.** Pyth `PriceUpdateV2` on-chain account. st-indexerd decodes it (`oracle.rs` `decode_price_update_v2`) and writes Redis `price:SOL_USD` (`st-api/src/providers/sol_price_feeder.rs:31,63`). The wallet tracker has its OWN subscription to the same account (`core/oracle.rs:1-30`, filter `wt_pyth`). Note: the header of `st-indexer/src/oracle.rs:1-25` still says it polls Pyth Hermes and upserts `pf_oracle`. INFERRED stale, since `sol_price_feeder.rs:63` and `sol_usd_minute.rs:13-16` say the indexer feeds Redis from the on-chain account.

| Location | Writer | Rule | Readers | Authoritative? |
|---|---|---|---|---|
| RAM registry oracle `TokenRegistry::sol_usd()` (`registry/mod.rs:10968`) | oracle feeder | live spot | card USD, trade stamp | live |
| Redis `price:SOL_USD` (and `price:updates` push) | st-indexerd | spot, sub-second | st-api, tracker `rates_pg.rs:11-12` | live backstop |
| Postgres `sol_usd_minute` (migration `20260830000001`) | st-api minute persister (`sol_usd_minute.rs:1-19`): top-of-minute sample within 10 s, FIRST WRITER WINS (`insert_if_absent`); `sol_usd_backfill` historical fill uses upsert from candle opens (`repo_sol_usd_minute.rs:1-8`) | | `sol_usd_history`, wallet ledger rates, tracker rate book | "source of record" (`candle_repair.rs:2285-2293`) |
| Postgres `sol_usd_hourly` (migration `20260710000005`) | st-api hourly persister | hourly | realized history | |
| `pulse.sol_usd_minute` (ddl.tsv:101) | mirror from Postgres by `candle_quote_backfill.rs:668-693` and `candle_repair.rs:2285` | `ReplacingMergeTree(written_at)`, `argMax(rate, written_at)` read (`candle_repair.rs:1035`) | USD candle rung fold for rows with `sol_usd = 0` | mirror |
| `pulse.quote_price_log.sol_usd` (ddl.tsv:95) | quote-price book publish | oracle rate at each publish, 0 if cold; evidence table, TTL 400 days | `sol_usd_history` per-minute median (`sol_usd_history.rs:15-22`) | evidence |
| `pulse.trades.sol_usd` and `trades_marks.sol_usd` per row | `stamp_trade_time_rate_cached` (`st-indexerd.rs:312`): current rate only within `CURRENT_RATE_HORIZON_SECS`; else the row's own minute | trade-time rate | USD candles | per-row copy |
| `wt.fills.sol_usd_e6, sol_usd_src, sol_usd_at` | wallet pipeline | rate at the fill | wallet cards | per-row copy |
| `wallet_tracker.sol_usd_minute` (ddl.tsv:141) | tracker writer, archive flush on minute close | integers: open/high/low/close with `expo` (`core/oracle.rs:25-30`) | tracker rate book | tracker's own |

**Where copies can disagree**
- Four minute series with different rules: Postgres minute (sample or candle open, first writer wins), `pulse.sol_usd_minute` (mirror), tracker `open/high/low/close` Pyth bars, and per-trade `trades.sol_usd`. The tracker rate book merges Postgres and its own series (`rates_pg.rs:1-25`).
- A live sample "whose value depends on when inside the minute it sampled" is never allowed to overwrite a deterministic candle (`repo_sol_usd_minute.rs:3-8`).
- Minutes missing: "about 1,030 minutes missing" back to 2024-08-31; rows with no rate "keep their volume and price no USD" (price-source-of-truth.md, Decision 3).
- Staleness: a repair priced fills at today's rate before `sol_usd_history`: 2% off for a BONK/USDC fill (`sol_usd_history.rs:1-14`).

**Why each copy exists.** Postgres series: durable minute history for realized PnL. `pulse.sol_usd_minute`: lets ClickHouse repair folds join the minute rate without a cross-database call (INFERRED from `candle_repair.rs:1024-1035`). Tracker series: own feed "A5" so the tracker has no dependency on the shared stack (comment `core/oracle.rs`, INFERRED). `trades.sol_usd`: "a bar folds many trades at many rates, so no single read-time multiplier can reproduce it" (price-source-of-truth.md, Decision 2).

---

## 13. Pools of a token and their reserves / liquidity

**Original source.** Pool init and swap events already parsed on the fill path: "pool accounts are never streamed" (0035 invariant, `pool_topology.rs:43-48`). Reserves come from the post-trade reserves carried by the trade events (0088). LP add/remove from the vaults' pre/post balances in the tx meta (`liquidity_events`, 0194).

| Location | Writer | Rule | Readers | Authoritative? |
|---|---|---|---|---|
| `pulse.pools` (ddl.tsv:93) | `pool_topology` batched INSERT (`pool_topology.rs:470-526`), also `liquidity_events_backfill` (`bin/liquidity_events_backfill.rs:19-23`) | `ReplacingMergeTree(ver)`, `ver = slot`; reader takes `argMax(sol_reserve_lamports, ver)`; `0` means NOT measured | pools tab, quote_price_pool, search `SEARCH_MINT_IN.9` | topology |
| `pulse.liquidity_events.pool_sol_after_lamports, pool_token_after_raw` (ddl.tsv:71) | live parse `st_indexer::liquidity_events` and the backfill bin | one row per pool per tx | `GET /terminal/{mint}/liquidity` tape | LP events |
| `pulse.trades` reserves per row: `virtual_*_reserves`, `real_*_reserves`, `quote_virtual_reserve_raw`, `pool` (ddl.tsv:113) | per trade | | `reserves_lookup`, `terminal_pools.5`, `pool_topology.2/.3` | base |
| RAM `liquidity_sol`, `liquidity_usd`, `real_sol_reserves`, `virtual_*` , `main_pool`, `pool_fee_*` (`registry/mod.rs:5476-5478,5784-5787,6011-6086`) | `update_with_trade` (`:43780-43785`), pool vault TVL streamer for concentrated pools (`pool_vault_tvl.rs`: 128 watched vault accounts), sweep every 600 s | per-venue liquidity formula, depth ordering `depth_write_lands` (TRE-10389) | hot card, pools tab | hot |
| `pulse.token_card.pool_fee_bps, pool_fee_venue, pool_fee_at` (0139, ddl.tsv:103) | full image | one fact, only a complete triple | cold fee display | |
| Redis `registry:snapshot` | | | | |
| `pulse.candles_q_*`, `pool_candles_*` | MVs | per-pool candles | chart pool switch | |

**Where copies can disagree**
1. The module header of `pool_topology.rs:22-33` says the writer does NOT record reserves and "Both were in the first cut and both were wrong". The code at `pool_topology.rs:470-526` writes `sol_reserve_lamports` (added by migration 0088). So the header is out of date against the code. INFERRED: the comment predates 0088.
2. Venue differences. DLMM, Orca Whirlpool and DAMM v1 events carry no reserve (`real_*_reserves = 0`); stamping the swap's quote leg once made the card show "twice the last trade" as liquidity (176 of 176 whirlpool rows, 0088 header). DAMM v2 `real_sol_reserves` is already HALF the both-sides TVL in SOL (`pool_topology.rs:25-33`). A reserve unit mix is possible across venues (INFERRED).
3. LP pull never observed: `BfSP4uTE...` showed 187.6 SOL on the card over a 511-lamport vault (`liquidity_events_backfill.rs:1-4`). `pulse.pools` reserve at a slot only updates on a swap or LP event.
4. A newer identity-only row replacing a measured reserve with "unknown" (`raydium_amm.rs:1384-1393`): handled by dropping unpriced fills for V4.
5. Card liquidity vs pools reserve vs `liquidity_events` post balances are three derivations of one number: `liquidity_sol = sol_reserve_lamports * 2 / 1e9` is "the venue models' own" convention (0088), the card uses per-venue `card_liquidity_sol` (`:43782`).

**Repair jobs:** `liquidity_events_backfill` (dry run unless `--apply`), `venue_reconciler`, `pool_vault_tvl`, `pool_init_unanchor`.

**Why each copy exists.** `pools` (0035): topology cache so `venue_reconciler` stops re-buying structure over RPC; reserve column (0088): switcher TVL. `liquidity_events` (0194): a table of its own because `pulse.trades` "feeds candles, volume, PnL, fees and holder reads, and every one of them would count an LP pull as a giant sell". Different question. RAM: live card.

---

## 14. Closing summary

Counts are my count of stores holding the fact or a derived part (see section 0). "True owner today" is what the code treats as authoritative for the live user-facing value.

| Fact | Stores | True owner today | Copies that exist only because the base read was too expensive | Copies that exist for a different question | Known disagreement cases |
|---|---:|---|---|---|---|
| 1 Latest price, last trade | 9 (RAM, snapshot, trades, candles_1s, candles_1m, USD/quote/pool rungs counted as 1, last_close, price_summary.last_ts, mint_daily last_sig) | RAM card (`registry/mod.rs:43764`) for loaded tokens; `candles_1m_last_close` as last resort (`last_trade_price.rs:17-22`) | `candles_1m_last_close` (0183), `mint_price_summary.last_ts` | candle rungs per unit, snapshot (boot cache) | card vs candle price, "NOT yet" consumers (price-source-of-truth.md:106-110); band 0.02x-50x vs 10x quarantine |
| 2 All-time high | 7 (RAM, snapshot, price_summary, mint_daily.high, candles_1m_day_high, candle bars, raw trades) | RAM max-merge peak (`commit_card`); cold: `mint_daily.high` | `mint_price_summary` (0038: 1016 GiB/day probe), `mint_daily.high` (0174: 50M-row reads) | `candles_1m_day_high` (bound for pruning) | polluted max never retracts (CATE, `ath_clean_peak.rs:6-16`); POG $21.21m vs $90.3K; two per-day highs differ (0178: 1 of 89) |
| 3 Creator | 11 (creates, creates_provisional, creates_mint_genesis, token_card, cohorts, trades, trades_marks, RAM card, RAM ledger book, Redis snapshot+ledger+wallet:created) | `pulse.creates` birth row for birth; card for serving; event beats card on trades (`registry/mod.rs:25862`) | none (all hold a different derivation) | `cohorts`, `wallet:created`, `creates_provisional`, `creates_mint_genesis`, `trades.creator` | sentinel in 123,334 cards (`creator_repair.rs:19-31`); pool-init row deletes CREATE (`st-indexerd.rs:11174-11182`); `CREATOR_SENTINEL_REPAIR=0` in prod |
| 4 Name, symbol | 7 (creates, token_card, wt.token_identity, RAM, snapshot, Redis tokens:meta, wt.token_dim no writer) | RAM card hot; `token_card` cold (rank-ordered); `creates` birth | `wt.token_identity` is a call cache (`identity_ch.rs:19-31`) | `creates` (birth log), `tokens:meta` | thin re-adopted card erased 12,205 names (`token_card_sticky.rs:12-14`); 2.42M traded mints have no card row |
| 5 Image, uri, socials, decimals, supply | 12+ (card, creates, wt.token_identity, RAM, snapshot, blob store, trades decimals, holder_book_meta supply, ...) | RAM hot; `token_card` cold | `wt.token_identity` (DAS cost), image disk/blob cache | `holder_book_meta.supply_raw` (declared supply for %), trades decimals per row | declared vs live supply (`token_card_backfill.rs:42-50`); 100x market cap 2026-08-10; decimals fallbacks |
| 6 Volume, counters, fees | 8 (RAM, snapshot, mint_daily, candles, trader_pnl_daily, trades_marks, trades, wt.user_daily) | RAM exact card = mint_daily + committed + overlay (`exact_counters.rs:5-20`) | `mint_daily` (0022), `trader_pnl_daily` (0019), candle volume | candles (priced volume), gfee columns, per-trader sums, trades_marks | double-count on replay (`rollup_repair.rs:7-15`); filter differences wash dust and unpriced (ddl.tsv:37 vs :80); cutover 2026-08-07 with `CH_MINT_DAILY_BACKFILL=0` |
| 7 First trade, birth | 10 (creates, mint_genesis, token_card, RAM, price_summary.first_ts, mint_first_fill, mint_daily min_slot/first_time, coverage, cohorts, trades) | `creates` for witnessed birth; card for proven birth (`token_card_sticky.rs:51-59`) | `mint_price_summary.first_ts`, `mint_daily` firsts | `coverage` (completeness), `mint_first_fill` (executed price), `creates_mint_genesis` | three within-slot orderings (ddl.tsv:37,80,85); adopted card dated at first sighting (CODEC 17 months, `curve_age_anchor.rs:7-16`); pool init as birth |
| 8 Graduation | 5 (graduations, token_card, RAM, snapshot, pools indirect) | RAM phase live; `pulse.graduations` durable | none | `pools` (indirect) | no-op `migrate` retry replaced 523 rows (`st-indexerd.rs:12879-12889`); `raydium` vs `pumpswap` labels; Migrated card with no graduation row (`curve_age_anchor.rs:47-50`) |
| 9 Holders | 8 (RAM ledger, registry:ledger, holder_state, holder_book_meta, holder_book, holder_snapshots, transfers, card tier2) | RAM ledger when complete; durable hydrate OFF in prod (`HOLDER_HYDRATE=0`) | `holder_state`+`holder_book_meta` (0034: avoid 185k credits/day walks) | `holder_book` (filtered Holders tab), `holder_snapshots` (history) | deliberately opposite vault rules (`holder_book.rs:14-23`); truncated gPA only as floor |
| 10 Per-trader PnL on a token | 8 (trades at read, trader_pnl_daily, RAM trader book, wt.fills/user_*, wallet_tracker, user_positions, PG trades, pf_wallet_pnl no writer) | rollup + live RAM book for Top Traders; `wallet_card` for a wallet | `trader_pnl_daily` (0019) | `user_positions` (app users), `wt.*` | cost basis formula written 3x; average vs FIFO; window vs lifetime absent rows |
| 11 Wallet summaries | 12+ (wallet_card, pos_state, wallet_bucket, wallet_tx, legs, raw_tx, PG wallet_card_seed, fold cache, wt.*, legacy_fills, user_positions, pulse.trades seed) | `wallet_tracker.wallet_card` + `pos_state` (CH, only store since TRE-9464) | card store (TRE-7946: avoid re-fold after restart), aggregates in head (0009) | `wt.*` ledger, `user_positions`, seed | `WT_TRACKER_STRICT=off`; three ledger generations; provisional seed vs walked; no CAS so fences (`card_ch.rs:24-90`) |
| 12 SOL/USD per minute | 9 (RAM, Redis spot, PG minute, PG hourly, pulse.sol_usd_minute, quote_price_log, trades.sol_usd, wt.fills, wallet_tracker.sol_usd_minute) | Postgres `sol_usd_minute` as source of record for history; Redis/RAM for live | `pulse.sol_usd_minute` (mirror to avoid cross-DB join, INFERRED) | tracker own Pyth bars, per-row trade rates | 4 minute series with different rules; first-writer-wins vs candle upsert; 1,030 minutes missing; 2% repair-time error (`sol_usd_history.rs:1-14`) |
| 13 Pools, reserves, liquidity | 6 (pools, liquidity_events, trades reserves, RAM, token_card pool fee, snapshot) | RAM card hot; `pulse.pools` argMax(sol_reserve_lamports, ver) cold | `pulse.pools` reserve (0088: switcher TVL) | `liquidity_events` (LP tape) | unmeasured reserves (0) on DLMM/Orca/DAMM v1; DAMM v2 half-TVL unit; LP pull unobserved (187.6 SOL vs 511 lamports); `pool_topology.rs:22-33` header vs `:470-526` code |

**Cross-cutting observations (descriptive)**
1. The `pulse.trades` base table is `ORDER BY (slot, signature, event_index)` with only bloom indexes on `mint` and `trader` (ddl.tsv:113), and prod flag `CH_TRADES_MINT_ORDERED=0`. Every "too expensive" justification in the migration headers is a by-mint read of that table.
2. Repair and reconcile jobs that are OFF or report-only in prod flags: `CREATOR_SENTINEL_REPAIR=0`, `ST_ATH_AUTO_REPAIR=0`, `COHORT_BACKFILL_ENABLED=false`, `COHORT_REDERIVE=off`, `TRUNCATION_REFILL=0`, `DEV_LIFETIME_ENABLED=off`, `CH_MINT_DAILY_BACKFILL=0`, `TRADER_PNL_BACKFILL=0`, `CH_MINT_PRICE_SUMMARY_BACKFILL=0`. Repair jobs that are ON: counters reconcile, mint_daily repair, global fees reconcile, trader pnl check and rebuild, candle repair and backfill, pool backfill (prod flags).
3. Writers not found at this commit: `wt.token_dim`, `wt.mint_mark`, `pulse.mint_decimals`, `pulse.creator_launch_history` (live), Postgres `pf_*` tables.
4. Stale comments found: `pool_topology.rs:22-33` (reserves), `st-indexer/src/oracle.rs:1-25` (Hermes and `pf_oracle`), `creator_repair.rs:86-88` ("`wt.token_identity` does not exist on this cluster", while ddl.tsv:156 shows it exists now), the `0002_cohorts_coverage.sql` header and `mint_daily.rs` era comments describe `pulse.trades` as keeping 30 days, while `ddl.tsv:113` shows a 60 day move to the cold volume (no delete TTL on that table).
