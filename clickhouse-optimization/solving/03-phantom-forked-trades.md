# Issue 3 · Phantom trades from abandoned (forked-out) blocks

**Status:** "Observe" PR OPEN: solana-terminal **#3201** into dev (head `2376c1576`, Greptile 5/5 after 4 rounds, task CI green for st-common + st-indexer on the dev-merged tree; G9 and G10 fixed on this branch). Waiting on code-owner review, then dev → main → deploy → manifest PR `ST_SLOT_STATUS=1`, `ST_PHANTOM_OBSERVE=1` for 7 days. Previously: BUILDING "Observe" (steps 0 + 1 + metrics O1-O7), approved by Anand 2026-10-06, branch `feat/phantom-observe` (from part A only, `feat/counters-exact-gate` @ `1e2171429`), clone `~/TrenchersAI/st-wt-phantom-observe`, stream worktrees `st-wt-phantom-core` (O1-O4) and `st-wt-phantom-t7` (O5-O7). Watch only, flag `ST_PHANTOM_OBSERVE` default off; route: PR to dev then main, Anand merges and turns `ST_SLOT_STATUS` + `ST_PHANTOM_OBSERVE` on in production. Research done 2026-10-06. Nothing changed in production. The core mechanism (a slot-status feed and a confirmation gate in the ClickHouse writer) is already **built, flag-off,** as part A of issue 1 on branch `feat/counters-exact` (`837d0822e`); it has not run anywhere yet.
**Opened:** 2026-10-06 · **Owner:** Anand · **Linear:** [TRE-6086](https://linear.app/trenchersai/issue/TRE-6086) 
**This file is self-contained.** A new session needs only this file and its evidence folder `evidence/03-phantom-trades/` (start at `00-INDEX.md`: every query, script, code line and source). The rules for working on it are in §11. It shares one mechanism with issue 1 (`01-counters-exact-and-cheap.md`, part A) and feeds issue 2 (`02-global-fees-paid.md`, the confirmed fee amount).

Labels: **MEASURED** (a production number with its query, or code at the deployed commit `af9b3b44b` / the branch commit `837d0822e` with file:line), **INFERRED**, **ESTIMATE**, **PROPOSED**, **UNKNOWN**.
Measurement window unless stated: finalized slots **452,079,458 to 453,879,458** = 2026-09-30 20:21Z to 2026-10-06 10:09Z = **5.575 days** (public RPC `getBlockTime`), 267.6 ms per slot, about 323,000 slots a day.

---

## 1. The problem in plain words

The indexer reads the chain at **Processed** commitment: it sees a block about a second before the cluster votes on it. Most blocks are then confirmed. A few are abandoned: the network builds on a different parent and the block is skipped for good. Every trade we read from an abandoned block is a trade that did not happen, at least not there. We store it, count it, chart it, show it to users and send it to bots, and **nothing ever removes it.**

What it looks like today (MEASURED, `evidence/03-phantom-trades/31-…`, `34-…`, `42-…`):

| Per day (5.575-day window) | Value |
|---|---:|
| Abandoned (finalized-skipped) slots | ~244 (1,361 in the window; 0.076 % of slots) |
| Abandoned slots that held trades we stored | ~20 (114; typically one leader's 4-slot window) |
| **Rows stored from abandoned blocks ("phantoms")** | **~919** (5,122 rows, 4,818 transactions, 1,643 tokens, 4,320 traders) |
| Fake volume and fees stored | ~778 SOL volume, ~2.8 SOL venue fees + ~1.2 SOL creator fees |
| Of those, **real trades counted twice** (the canonical copy is stored too) | ~341 rows (1,900) |
| Real trades **missing** because the fake copy blocked the real one | ~24 transactions (88 proven + ~46 estimated) |
| Rows that are pure fakes (never landed, or landed as a failed transaction) | ~512 transactions |
| Range on single days | 440 (10-04) to 1,760 (10-01); 09-09/10: ~2,800 a day |

The writer's duplicate door, which is supposed to stop a transaction being stored twice, **keeps the phantom copy and throws away the real one in 46 % of fork pairs** (1,919 of 4,169 transactions, every pair checked against the finalized chain). The real copy then usually comes back 17 minutes later through the gap healer, after the door has forgotten the key, so both are stored.

Put plainly: about one row in 24,000 is fake. That is small in aggregate and large where it lands. Phantoms cluster on young, thinly traded tokens, where one fake trade sets a price, a candle, an all-time high, a holder or a counter that never comes back down.

**The requirement (R1 and C1 to C7, `redesign/DECISIONS.md`):** correctness is non-negotiable. A row from a block the cluster abandoned must never be counted as a trade. Restarts, duplicates, phantoms and corrections must be handled without full rebuilds. Partial must never be shown as complete.

---

## 2. Live metrics (MEASURED)

### 2.1 Phantom rows by day (`31-ch-phantom-rows-skipped-slots.txt`)

Skipped slots come from public RPC `getBlocks` (finalized) over the whole window (`30-skipped-slots-public-rpc.json`); rows are `pulse.trades WHERE slot IN (skipped)`.

| Day | Rows | Abandoned slots with rows | Transactions | Tokens | SOL volume | Fees (venue + creator) SOL | Ingested < 10 s after block |
|---|---:|---:|---:|---:|---:|---:|---:|
| 09-30 (from 20:21Z) | 124 | 5 | 121 | 65 | 98.7 | 0.28 | 124 |
| 10-01 | 1,760 | 33 | 1,714 | 556 | 982.2 | 6.21 | 1,760 |
| 10-02 | 1,103 | 14 | 903 | 276 | 493.2 | 3.65 | 1,103 |
| 10-03 | 541 | 13 | 513 | 197 | 334.1 | 4.65 | 541 |
| 10-04 | 440 | 17 | 437 | 177 | 218.3 | 1.06 | 440 |
| 10-05 | 965 | 26 | 941 | 409 | 863.6 | 4.26 | 965 |
| 10-06 (to 10:09Z) | 189 | 6 | 189 | 71 | 1,346.8 | 2.50 | 189 |
| **Total** | **5,122** | **114** | **4,818** | **1,643** | **4,336.8** | **22.59** | **5,122** |

- **Every phantom row came from the live stream** (ingested within 10 s of its block). No repair lane stored a phantom in this window. (The repair lanes do store the *duplicate* of a phantom, §2.3.)
- Venues: pump.fun 3,574, Meteora DAMM v2 953, DBC 181, Whirlpool 95, Raydium CPMM 87, CLMM 87, stonkfun 87, DLMM 52, others 6. Buys 2,697, sells 2,425. Median 32 rows per abandoned slot, max 265 (`34-…`).
- Older sample, 2026-09-09 02:43Z to 09-10 07:12Z (28.5 h): 3,320 rows in 46 slots, 740 tokens, 7,184 SOL (`30b-…`, `31-…`). The rate varies several-fold between weeks.
- The in-process hourly audit agrees: `st_indexer_phantom_skipped_slot_rows_total` 959 in 24 h, 5,891 in 7 d; audited slots 311,000 in 24 h, which matches the real slot rate (no double counting) (`20-prom-rates.txt`).

### 2.2 Fork pairs and which copy the door keeps (`41-…`, `42-fork-pair-canonical-full.txt`)

Every `pulse.trade_key_breaks` `fork_reinclusion` pair in the window (7,574 kept-rows, 4,169 transactions), both slots checked against the finalized chain:

| | Transactions | Share |
|---|---:|---:|
| Door kept the **canonical** copy (dropped the phantom) | 2,250 | 54 % |
| Door kept the **phantom** copy (dropped the real one) | 1,919 | **46 %** (69.5 % by row) |
| Both copies on the canonical chain | 0 | |
| Both copies abandoned | 0 | |

So in every fork pair exactly one copy is real (INFERRED from 4,169 of 4,169; consistent with the runtime's rule that a transaction lands at most once on one chain). Issue 1's 40-row clustered sample (28 of 40) is replaced by this complete count.

Door metrics, 24 h / 7 d (`20-prom-rates.txt`): fork re-inclusions 1,167 / 8,742; door pair drops (kept lane → dropped lane) committed → gap_heal 533 / 3,494, live → live 386 / 7,784, committed → live 248 / 1,384.

### 2.3 What happens to each phantom (`34-phantom-twin-analysis.txt`, `35-…json`)

Cross-check of the stored phantoms, the door ledger and the chain (public RPC `getSignatureStatuses`, history search):

| Class | Transactions (5.575 d) | What the chain says | Effect |
|---|---:|---|---|
| Door kept phantom, real copy re-stored later ("twin") | 1,831 | real copy landed, 319 of 319 checked | **real trade counted twice**, with two prices, slots and amounts |
| Door kept phantom, real copy never stored | 88 | 88 of 88 landed OK | **real trade missing, fake present** |
| Phantom never met another copy | 2,899 | random 250: 214 never landed, 32 landed as a **failed** transaction (our stream excludes failed ones), 4 landed OK elsewhere | ~98 % pure fakes; ~1.6 % real trades missing |

Twins: slot gap p50 7, p90 16, p99 107, max 116; the real copy was ingested **p50 1,006 s (16.8 min), 95.7 % more than 15 minutes** after the phantom, i.e. just after the door's 15-minute window (`persistence/clickhouse.rs:16249`). Same `event_index` in 1,879 of 1,900. The door ledger explains every twin (0 twins without a ledger entry). Issue 1's "70 to 130 twins a day" was too low: it is **~340 rows a day**.

### 2.4 Commitment timing (`21-commitment-lag-public-rpc.txt`)

Public RPC, 20 samples 2026-10-06 11:13Z: confirmed is at or within 2 slots of processed (≤ ~0.5 s); finalized trails processed by 27 to 31 slots (~8 s). Slot time 268 ms (it was ~317 ms on 09-09). Alpenglow is not live on mainnet (finalization still ~30 slots; public reports: no activation on 09-28; https://cryptoticker.io/en/solana-alpenglow-mainnet-date-missed/). **Our own stream's processed → confirmed lag and DEAD frequency are UNKNOWN until experiment X1.**

### 2.5 Stream volume and credits (`22-prom-stream-cost.txt`)

24 h: stream A 492 GB, T 44 GB, B 19 GB, J7 recount 18 GB, replay 6 GB. At Helius' 2 credits per 0.1 MB that is ~9.8 M credits a day for stream A alone (ESTIMATE from the published rate). Credits this cycle: 311.5 M used against a 200 M plan limit.

---

## 3. Blast radius: where a phantom ends up (MEASURED unless marked)

```text
Helius LaserStream (Processed)
  └─ stream A handler ── registry apply (one synchronous step, no commitment check)
        ├─ token card in RAM: price, mcap, counters, volume, fees, ATH, last_signature ──► Redis snapshot ──► API / boards
        ├─ pulse:events / room:events ──► st-ws-server ──► users' live tape, card, chart
        ├─ signals:trades ──► st-botd ──► bot decisions (paper and live)
        └─ ClickHouse writer ──► pulse.trades ──MVs──► candles_1s ─► candles_1m, mint_price_summary (ATH)
                                                 ├──► candles_q_1s ─► candles_q_1m ; candles_usd_1s ─► candles_usd_1m
                                                 ├──► mint_daily (counters, volume, fees)
                                                 └──► trader_pnl_daily (trader PnL)
```

| Surface | What a phantom does | Measured size (5.575 d unless marked) | Ever corrected? |
|---|---|---|---|
| `pulse.trades` | fake row stored; twin = real trade twice; wrong copy = real trade missing | 5,122 rows; 1,900 twins; ~134 missing real trades | **No.** No delete path, no finality column (`clickhouse.rs:14598-14747` row struct; grep for DELETE on trades = test only) |
| `pulse.mint_daily` (token counters, volume, fees) | additive fold at insert | every phantom and twin row counted: ~919 rows, ~778 SOL, ~4 SOL fees a day | No (insert-only MV; drift checks compare against `trades`, which holds the same rows) |
| `pulse.candles_1s` and the cascade to `1m`, quote and USD candles | price and volume in the candle of that second | 2,266 one-second candles touched; **1,684 exist only because of phantoms** (`38-…`) | No. Candle repair rebuilds a (token, day) from `trades` *as stored* (`candle_repair.rs:2916-2920`); fork pairs queue a rebuild that keeps the stored copy |
| `pulse.mint_price_summary.ath_high` (ATH, `max`) | a phantom high price is a permanent ATH | 18 tokens whose stored ATH equals a phantom trade's price (upper bound: the twin may carry the same price) (`37-…`) | No: `max` cannot go down without rebuilding the token |
| `pulse.trader_pnl_daily` | the fake trade's wallet is credited a buy or sell | 4,320 wallets touched | No |
| In-memory card, Redis snapshot | counters, volume, fees, price, ATH moved by the fake fill | all live phantoms (live lane only) | Counters and ATH are raise-only (`registry/mod.rs:15768-15781`); price self-heals at the next real trade |
| Card anchor `last_signature` | if the last fill was a phantom, chain catch-up's `until` can never match | frequency UNKNOWN | INFERRED hazard: the walk can then re-list and re-apply history (`chain_catchup.rs:1597-1603`, evidence `2026-10-05-R1R2/counters/BD-…` Q5) |
| Live tape and card (WS) | the fake fill is pushed to users | not stored (frames are not logged); same rate as the live lane | No retraction frame exists: none in `st-ws-server`, none handled in the frontend (`trenchers_fe` `origin/main` `ea733b0d5`, grep `retract`/`trade_removed`: only users' own staged fills) |
| Bot signal frames (`signals:trades`) | bots see the fake fill and the state it produced | **4,474 frames** in abandoned slots, incl. token **create** and **migration** frames (lab `pulse.signals_frames`, `50-…`) | No |
| Bot decisions (`bot_trades`) | a bot acts on a fake trade | **6 paper sells** triggered by a phantom trade (stop_loss, trailing_stop, ath_drawdown, exit_tier, max_hold_time); **0 live** (`51-…`) | No. Decisions influenced by phantom-moved *state* (not the trigger) are not attributable (F-005) |
| Global fees on the card and bot fee floor (issue 2) | fake fees counted | ~4 SOL a day across all tokens | No (issue 2's "~0.9 SOL a day" estimate is low by ~4×) |
| `pulse.transfers` / holder state (streams T and B, also Processed: `st-indexerd.rs:27342`, `:27473`) | fake transfers and balance changes | 174 transfer rows on 10-05 alone (`14-…`) | No (adjacent; see §9 U5) |
| `pulse.creates` | a token create from an abandoned block | 8 rows in 5 slots | Partly: `creates` is keyed by token, so a later real create replaces it |

**Monitoring that lies:**
- **J7's phantom check is a false alarm generator.** All 1,451 `phantom_finalized` breaks since 09-30 are in slots the chain **produced**, and 20 of 20 sampled "phantom" signatures landed and finalized in exactly that slot (`39-ch-ingest-breaks.txt`). J7 flags ~290 of the 300 slots it audits per run. Its `st_indexer_recount_phantom_rows_total` (3,053 in 24 h) measures nothing real. Cause UNKNOWN (§9 U4). It is also blind to abandoned slots by design (F-006).
- J1 reads a forked slot as "missing rows" (F-007), and the gap healer then re-inserts the real copy after the door window: J1 + heal + door are the twin factory.
- T7 (hourly `getBlocks` audit, `consistency_jobs.rs:1118-1280`) is correct, but only counts rows in abandoned slots. It does not count twins or missing real trades, and it never acts.

---

## 4. How it works today (MEASURED, code at `af9b3b44b`)

| Piece | Behaviour | Where |
|---|---|---|
| Stream A | one request, `commitment = Processed` for transactions, block meta and accounts; no `slots` filter | `laser.rs:1016-1020` (`DEFAULT_PUMP_COMMITMENT`), `:1954-2010`; `ST_PUMP_COMMITMENT` unset in prod |
| SDK slot updates | the Helius SDK subscribes to processed slots for its own reconnect cursor and hides them from us | `helius-laserstream-0.4.1/src/client.rs:102-113, 195-216` |
| Streams B (holders) and T (transfers) | same Processed commitment | `st-indexerd.rs:27342`, `:27473`; `holder_stream.rs:887-936`, `transfers_live.rs:247-272` |
| Gap-heal gRPC replay | hard-coded Processed | `gap_heal.rs:5077` |
| Registry apply | card, fan-out to users, `signals:trades` to bots, writer: one synchronous step, no commitment check | F-002 (`redesign/FINDINGS.md`), `st-indexerd.rs:24133-24148` (signals bridge) |
| Writer batching | live flush by rows or age (`CH_WRITER_MAX_BATCH_AGE_MS=5000`) | `persistence/clickhouse.rs:19256-19272` |
| Key door | in-RAM, keyed `(signature, event_index)`, 15 min / 400,000 keys, per process; a second copy at another slot is a `fork_reinclusion`; **the first copy is kept whichever is canonical**; both are ledgered in `pulse.trade_key_breaks` | `clickhouse.rs:16249`, `:16260`, `:16634-16637`, `:16860-16867` |
| The repair the door's comment promises | "asks the chain (`getSignatureStatuses` …) and swaps the stored row": **does not exist** | `clickhouse.rs:16820-16823`; grep `getSignatureStatuses` = this comment only |
| Table probes | keyed with `slot`, so a twin at another slot is "new" to them | `clickhouse.rs:1906`, `:2404-2421` |
| `pulse.trades` | `ReplacingMergeTree(block_time)`, key `(slot, signature, event_index)`, day partitions, hot 60 days then Blob cold volume, no projections | `13-ch-projections-summary.txt` |
| T7 phantom audit | hourly, 9,000-slot window 150 slots behind the tip, `getBlocks` finalized, counts rows; measurement only | `consistency_jobs.rs:1118-1280` |
| J7 recount | daily, one sampled hour, finalized replay; phantom leg over 300 slots; false positives (§3) | `recount.rs:14-47`, `:395-441` |
| J1 slot audit | expected vs landed per slot; no fork knowledge | `slot_ledger.rs:2421-2427`, `:2528-2573` |
| Candle repair | rebuilds (token, day) from stored trades; does not remove phantoms | `candle_repair.rs:124-131`, `:2893-2920` |
| Hold-by-slot (PR #3037) | the ~400 ms BlockMeta hold was **removed** before merge; #3037 only adds a per-slot Clock store (`trade_block_time.rs`). Nothing waits | issue 1 research index |

### 4.1 Already built, flag-off: issue 1 part A (`feat/counters-exact` @ `837d0822e`, not deployed)

`git diff --stat af9b3b44b 837d0822e`: `slot_status.rs` (+1,240), `confirmed_gate.rs` (+981), `persistence/clickhouse.rs` (+298), `slot_ledger.rs` (+46), docs and staging manifest.

- **Slot-status feed** (`ST_SLOT_STATUS`, default off): its own slots-only LaserStream subscription (`filter_by_commitment=false`, `interslot_updates=true`, SDK replay off). A tracker keeps 8,192 slots (`slot_status.rs:113`) with first-seen time of each status, the parent link, "on a confirmed chain" (ancestors of a confirmed slot count as confirmed) and "canonical" (walked down parent links from each finalized watermark). This follows Triton's guidance that not every slot receives its own finalized notification and ancestors must be marked retroactively (https://docs.triton.one/project-yellowstone/dragons-mouth-grpc-subscriptions).
- Verdicts: `Confirmed`, `Abandoned(Dead)`, `Abandoned(SkippedByFinalized)`, `Unknown(OutOfWindow)`, `Unknown(CoverageGap)`, `Pending`. Unknown is never guessed into Abandoned. Abandoned slots are broadcast (`slot_status.rs:720`, `subscribe_abandoned`) for a card retraction (issue 1 part C, not built).
- **Gate** (`CH_CONFIRMED_GATE`, default off, needs the feed): the first door of the writer's trade arm. A row passes, is held per slot, or is dropped. Stream lanes (live, pool poll, restart replay, gap heal, untagged) are always gated; RPC lanes pass at or below finalized. Keeps the frontier, slot ledger, flush barrier and shutdown invariants (`docs/architecture/st-indexerd.md`, "Confirmation gate").
- **Fail-open by design:** an unhealthy feed (disconnected or no confirmed advance for 10 s), the 30 s age cap, the 200,000-row cap, a coverage gap and shutdown all **release** held rows. Each is counted in `st_indexer_confirmed_gate_rows_total{lane,outcome}`. In those cases phantoms can still be stored.
- **Staging cannot run the feed.** Anand 2026-10-06: no Helius spend on staging. The branch manifest now sets `ST_SLOT_STATUS=0` and `CH_CONFIRMED_GATE=0` and drops the paid-RPC exception (MEASURED, `d31636620`, `k8s/staging/apps/st-indexerd.yaml:585-586`). Staging ingests prod's tee (`ST_INGEST_SOURCE=tee`), so it sees the same phantoms, but it cannot judge them. Staging image was `3f155be75` (11:12Z).

What part A does **not** cover: the live path (card, users, bots); leaks through its fail-open paths; the rows already stored; the false J7 signal; streams B and T.

### 4.2 Gaps found in parts A and B (review 2026-10-06, `evidence/03-phantom-trades/60-part-a-b-gap-review.txt`)

| # | Gap | Label | Effect | Closed by |
|---|---|---|---|---|
| G1 | **Part B keeps the phantom.** B's canonical rule (shared with `rollup_repair`'s cell rewrite) keeps one row per `(mint, signature, event_index)`, the **lowest slot** (`counters_reconcile.rs:33-46`, `:743-778`). In 1,640 of 1,831 twins (89.6 %) the phantom is the lower slot. Pure phantoms have a unique key and are kept | MEASURED (code + evidence files) | run on today's data, B certifies phantoms into `mint_daily` instead of removing them; a twin is counted once, but at the fake price and amount | B may only declare a day exact after that day's `pulse.trades` has no abandoned-slot rows (Phase 5 runs first per day), or B takes the abandoned-slot list as an input |
| G2 | **Out-of-window rows pass ungated.** A row older than the tracker window (8,192 slots, ~37 min at 268 ms) is `Unknown(OutOfWindow)` and passed as "long final", on stream lanes too (`slot_status.rs:110-113`, `:553-554`; `confirmed_gate.rs:25`) | MEASURED (code); size UNKNOWN | a gap-heal PROCESSED replay of an old range, or a restart replay after > ~37 min down, can store phantoms | Phase 5 backstop; and count the outcome per lane (`passthrough_final` on a stream lane) so the size is known |
| G3 | **Fail-open releases** (feed unhealthy, 30 s age cap, 200,000-row cap, coverage gap, shutdown) | MEASURED (code, by design) | phantoms stored, each counted by outcome | Phase 5 backstop must correct them; Phase 2 proof needs `released_*` near 0 |
| G4 | **No door rule.** With the gate on, a released (fail-open) phantom still meets the door first and the door still keeps the first copy | INFERRED | the 46 % wrong-copy case survives on every leak | option E door rule (Phase 2) |
| G5 | **Abandoned broadcast is best effort:** "a verdict that only becomes decidable later is answered but not broadcast" (`docs/architecture/st-indexerd.md:67536-67538`) | MEASURED (doc on branch) | a live retraction built only on `subscribe_abandoned` can miss slots | Phase 3: the retraction source must be complete (re-check pending pushed slots on every watermark move) |
| G6 | **Part C's handling of abandoned slots not read.** Part C (`e7b3b6ec1`, `b88b6575d`) is not in this clone's refs, and the issue 1 clone is off limits here | UNKNOWN | whether the overlay ever evicts a fill whose row the gate dropped | read part C once it is on `origin` here |
| G8 | **Abandonment is decided late.** The tracker says `Abandoned` only on a DEAD frame or once the finalized watermark passes the slot (`slot_status.rs:537-562`): ~27 to 31 slots, ~8 s after the block (`21-…`). It already knows the confirmed chain (`confirmed_chain`, ancestors of a confirmed slot), so a slot that a **confirmed** descendant bypassed is known abandoned ~1 to 2 s after the block (ESTIMATE: competing block + 0.15 to 0.6 s confirmation, `71-…`). Reversing that would need a third of stake to vote against its own confirmation (INFERRED from Solana's commitment definition) | MEASURED (code) | live retraction is ~8 s late instead of ~1 to 2 s; the durable path is unaffected (held rows only wait) | add verdict `Abandoned(BypassedByConfirmed)` for the live retraction; durable drop still double-checked at finalized (drop ledger allows re-insert) |
| G9 | **Late parent links leave a gap (part A tracker).** Greptile review of `feat/phantom-observe` (run 0fd2236b, 2026-10-06): after slot 100 finalizes, 105 can finalize with parent 104 before 104's parent frame arrives; the later 104 -> 100 link triggers no walk, so 101 to 103 stay outside `covered` and with the gate on their trades pass as `released_unknown` | FIXED on `feat/phantom-observe` (975588990, tests `late_parent_link_*`) | phantoms leak through the gate exactly when links arrive out of order | resume incomplete walks when the missing link arrives; the same fix is needed on issue 1's `feat/counters-exact` |
| G10 | **Gate drops distort J1's expected counts (part A).** Greptile round 3 (2026-10-06): `note_gate_drops` subtracts an expectation for every dropped live row, but rows refused by `trade_leg_bound` never added one, and `try_send` publishes the row before `note_live_trade_send` records the expectation, so a fast drop can subtract nothing | FIXED on `feat/phantom-observe` (1a2982c70, 2376c1576) | with the gate on, J1 can report false gaps or undercount | only subtract counted rows; make the accounting order-independent; same fix needed on issue 1's branch |
| G7 | **The feed cannot be measured anywhere yet** (staging: no Helius spend) | MEASURED | X1, X2, X3 have no venue | only production, feed only, needs Anand's go (§7 Phase 1) |

---

## 5. What must be true (correctness target)

1. **Durable truth.** `pulse.trades` holds exactly the canonical trades: each fill `(signature, event_index)` once, at the slot where the cluster finalized it. No row from an abandoned block; no second copy; no real trade lost because a fake copy took its key.
2. **Every derived view follows.** `mint_daily`, all candle tables, `mint_price_summary`, `trader_pnl_daily` and card counters equal what the canonical rows give. This is automatic if rule 1 holds at insert time, because the views fold at insert.
3. **Live may run ahead, never permanently wrong.** Users and bots may see a fill before it is confirmed. If its block is abandoned, it is retracted from everything that showed it, within seconds, and nothing additive or monotone keeps it.
4. **Bots never decide on a value they cannot trust** (R4). Additive inputs (fees, counters) come from confirmed data; the product decides whether a trigger may be a processed fill (§10 P1).
5. **Complete detection.** A check that cannot miss a case proves rule 1 every hour: zero rows in abandoned slots, zero twins, zero missing real copies. Any violation is corrected automatically, not just counted.

---

## 6. Options researched and ranked

### 6.1 Comparison

| # | Option | Durable correctness | Live / bots | Latency | Cost | Complexity / risk | Verdict |
|---|---|---|---|---|---|---|---|
| **A** | **Gate durable writes on CONFIRMED with a slot-status feed** (issue 1 part A) | All phantoms, twins and wrong copies stop at the source: the phantom copy is never committed, so the door never meets it and the healer never needs to re-insert the real copy | unchanged by itself (needs §6.2) | durable path +~0.15 to 0.6 s (network confirmation, MEASURED §6.4; our stream UNKNOWN until X1); rows of an abandoned slot are dropped, not delayed. The writer already batches 0 to 5 s | slots-only feed ~0.1 GB/day, ~2,000 credits/day (ESTIMATE: ~4 slots/s × a few statuses × ~50 B) | **built**; fail-open paths leak; must be measured (X1) before it is trusted | **1: core.** Keep it, add the backstop below |
| B | Two streams: CONFIRMED for durable, PROCESSED for live | same as A | unchanged | durable = Helius buffering, similar to A | **doubles stream A: +~492 GB, ~+9.8 M credits/day** (credits already 311 M against a 200 M plan) | two delivery paths to reconcile (gaps, replays, cutovers twice) | Rejected: cost, and A gives the same answer from a tiny feed |
| C | Store at Processed with a commitment column, filter at read time | the materialized views fold at insert and cannot filter later (ClickHouse MVs are insert triggers: https://clickhouse.com/docs/en/materialized-view), so `mint_daily`, candles, PnL stay wrong; every one of 20+ read shapes changes; a row's status changes after insert (update or re-insert) | unchanged | none | read-time cost on every query; `FINAL` | high | Rejected |
| D | Store at Processed and retract later: delete rows of abandoned slots, repair every derived view | exact after repair | needs §6.2 anyway | wrong for minutes to hours | ~20 abandoned slots/day → a lightweight `DELETE` per batch (it only masks rows; the MVs are not told, https://clickhouse.com/docs/en/sql-reference/statements/delete), then cell rewrites in `mint_daily`, (token, day) rebuilds of 4 candle families, per-token ATH rebuild (`max` cannot go down), PnL cell rebuilds; wrong-copy cases also need the real copy re-ingested | many views to keep consistent; mutations on hot and cold (Blob) parts | **Not primary. Needed as the backstop for A's leaks and for history** (§6.3) |
| E | Store everything, but make the door keep the canonical copy using slot status | fixes the 46 % wrong-copy and twin cases only; pure fakes (~512 a day) stay | unchanged | none | small | medium | **Fold into A as a door rule** (prefer the confirmed copy; never commit a copy whose slot is not confirmed); not enough alone |
| F1 | Ingest everything at CONFIRMED (one stream, no gate) | as A | phantoms gone from the live path too | **every event later**, by an amount UNKNOWN on LaserStream (our code comment says "~1-13 s", `laser.rs:1016-1019`; X4 measures) | same stream size | simplest; loses the processed head start on creates and trades that the product relies on | Only if the product accepts the latency (§10 P1). Not recommended without X4 |
| F2 | Infer forks from BlockMeta parent links without a slot feed | can detect a bypass only after a later block names another parent; needs confirmation anyway | | | free | partial, fragile | Rejected (A already walks parents) |
| F3 | Ask the chain per fork pair (`getSignatureStatuses`) | fixes pairs only | | | RPC per pair | the door's promised repair; superseded by A | Rejected |

### 6.2 The live / display side (PROPOSED)

A phantom is visible to users and bots from its arrival until its slot is judged abandoned: immediately on DEAD, or when finalization bypasses it (~30 slots, ~8 s). For the ~20 affected slots a day (~919 fills):

- **Retraction event.** When the tracker declares a slot abandoned (`subscribe_abandoned` already exists), the indexer emits one `trades_retracted {slot, [(mint, signature, event_index)]}` event on the existing fan-out (users) and on `signals:trades` (bots). It only lists fills it actually pushed for that slot: the handler keeps the pushed fill keys of each slot until the slot's verdict (only pending slots, typically under ~40 slots × ~69 fills a slot ≈ 3,000 keys; 22.3 M rows a day over ~323,000 slots).
- **Card.** Issue 1 part C's card = durable sum + committed deltas + an identity-keyed overlay of not-yet-durable fills. Retraction removes the overlay entries, so counters, volume and fees go back down exactly. Price and mcap: recompute from the last non-retracted fill on that token (the card already holds the last fill's reserves; keep the previous one per token). ATH on the card must be "max over confirmed fills, plus the overlay", so a retracted fill cannot leave an ATH behind. `last_signature` must only advance on a confirmed fill (removes the chain catch-up hazard).
- **Frontend.** Tape: remove the listed rows. Chart: the live candle of that second is rebuilt from the remaining fills, or the client requests the existing resync. Counters follow the card frame. Rate: ~20 events a day, so the cost is nil; the work is one frame type plus handlers.
- **Bots.** Fee floor and other additive gates read the confirmed amount (issue 2 §6). For a trigger, see §10 P1. A bot that already acted on a retracted fill keeps its position (it is a real position), and the decision is logged with `trigger_slot`/`trigger_signature` so it is auditable (F-005 shows these are filled on ~95 % of live trades).

### 6.3 Backstop and cleanup: one mechanism, run forward and backward (PROPOSED)

Upgrade T7 from "count" to "count and correct":

1. Every hour (as today) take a finalized window, ask the chain which slots it skipped, and find stored rows in those slots (cheap: `slot` is the leading key; 5.6 days = 2.56 M rows estimated, 0.45 M rows a day).
2. Also find **twins**: for each stored row in a skipped slot, the same signature within +200 slots (measured max gap 116) (`33-…`: 1.05 M rows estimated for 5.6 days).
3. Correct: lightweight `DELETE FROM pulse.trades WHERE slot IN (abandoned)` for that window; if a real copy is missing (the signature landed per `getSignatureStatuses`, or it is a ledgered fork pair), queue a targeted re-ingest of the real slot; then queue repairs of every derived cell touched: `mint_daily` (token, day) through `rollup_repair`'s cell rewrite or issue 1 part B's day reconciliation; candle (token, day) through the existing candle-repair queue; `mint_price_summary` per token; `trader_pnl_daily` (token, trader, day).
4. With the gate on, the forward run should find ~0 rows; every hit is a gate leak, counted by cause (`released_unhealthy`, `released_age_cap`, `released_unknown`, …).
5. **Run the same code backward over history** for the cleanup (§7 phase 5).

### 6.4 Latency: what waiting for confirmation really costs (MEASURED 2026-10-06, `70-…`, `71-…`)

| Fact | Value | Source |
|---|---|---|
| Trade row: block → ClickHouse commit today | p50 ~3.6 s, p90 ~7.8 s, p99 ~9.8 s; 76 % ≤ 5 s (coarse buckets; block_time is whole seconds, so up to ~1 s high). Made of ~0.9 s block → handler (p50) + 0 to 5 s batch wait + insert (re-checked 2026-10-06, `73-…`) | `st_indexer_ch_ingest_freshness_seconds`, 1 h and 24 h |
| Why | the live trade batch is flushed **only by age**: one flush every 5 s (`reason=age` 0.20/s, `reason=rows` ~0), so every row already waits 0 to 5 s in RAM | `st_indexer_ch_flushes_total{table="trades"}`; `clickhouse.rs:19256-19272` |
| Block → confirmed on the network | from block complete: p50 151 ms, p99 319 ms, max 1,050 ms; from first shred: p50 390 ms, p99 632 ms, max 1,130 ms; 3,403 of 3,403 blocks confirmed | public RPC `slotsUpdatesSubscribe`, 15 min + 2 min |
| Who waits for a durable trade | only background repair lanes (`gap_heal.rs:3206`, `shed_redrive.rs:1610`, `trade_backfill.rs:8016`) | code `af9b3b44b` |
| Bots | no ClickHouse anywhere in `st-botd` (`Cargo.toml`: no ClickHouse crate); input is Redis `signals:trades` (`st-sniper/src/bot_engine.rs:6565`) | code |
| Live chart, tape, top traders | chart and tape fill unflushed seconds from RAM and WS (`http_server.rs:885-930`, `:3103-3140`; FE `trenchers-datafeed.ts:5376`, `use-trades.ts:92`); top traders refetch at most every 20 s | code |
| Where +0.5 s is visible | chart bubbles (`marks.rs:930`, ClickHouse only, 10 s cache) may appear one refresh later; own "avg entry" line (`trades?trader=`, ClickHouse only) may wait one more 15 to 30 s poll. Both already lag today because the store is 2 to 10 s behind | code, INFERRED effect |

**Result:** the gate adds about the confirmation time, ~0.15 to 0.6 s (ESTIMATE; our own stream's slot-status delivery is UNKNOWN until X1), to the database copy only: p50 ~3.6 s → ~4 s. Screens and bots keep processed speed. The alternative that does add latency everywhere is a confirmed-commitment stream (F1: "~1-13 s of uniform delivery lag to every event", `laser.rs:1016-1019`); it is not used.

### 6.5 The chosen method, complete (PROPOSED)

1. **Live stays at processed speed.** Card, tape, chart, bots unchanged in speed.
2. **Durable copy waits for confirmation** (part A gate), inside the 5 s batch it already waits in.
3. **Dropped rows are kept, not lost.** Every row the gate drops as abandoned is written to the existing ledger `pulse.trade_key_breaks` (kind `abandoned_slot`, ~919 rows a day), never to `pulse.trades`. Audit and re-insert stay possible. No new table (C4).
4. **Door rule:** a fork pair keeps the confirmed copy (closes G4).
5. **A second verdict source instead of failing open.** While the slot feed is unhealthy, and for stream rows older than the tracker window (G2), the gate asks RPC `getBlocks(start, end, commitment=confirmed/finalized)` for the held range instead of releasing blind. Cost only during feed outages and old replays (ESTIMATE: one call per held range every ~2 s while unhealthy). Releases that still happen (RPC also down, caps) are logged per slot so the hourly check looks at those slots first (closes most of G3).
6. **Hourly check that corrects** (§6.3), plus the history clean-up, run per day **before** part B may mark that day exact (closes G1).
7. **Live retraction**, decided at the earliest safe moment (a confirmed block bypasses the slot, ~1 to 2 s, G8; DEAD at once), from a complete source: re-check every pushed-but-undecided slot on each watermark move, not only the best-effort broadcast (closes G5); bots get the same event; P1 and P2 decide behaviour.
8. Streams B and T afterwards (Phase 6).

Why this is not "retract later" as the main design (option D): it runs on almost nothing once the gate is on, so the many-view repair is rare and bounded. It is the "complete detector + correction" that rule 5 requires, and the only way to fix the history.

---

## 7. The plan (PROPOSED), in phases

Each phase: change, components, proof, validation, rollback, dependency.

### Phase 0 · Make the measurements true (no behaviour change)

- **Change:** (a) extend T7 to also count **twins** and **missing real copies** per window (one more bounded read per hour, and `getSignatureStatuses` for fork-pair signatures only); (b) mark J7's `phantom_finalized` leg as untrusted in dashboards and alerts until U4 is solved (it is 100 % false in the sample); (c) add a metric for retraction-eligible live fills (fills pushed per slot, so phase 3 has a baseline).
- **Components:** `consistency_jobs.rs` (T7), `recount.rs` (flag only), registry fan-out (counter).
- **Proof:** T7 reports rows ≈ 919/day, twins ≈ 340/day, missing ≈ 24/day, matching §2.
- **Rollback:** flags. **Depends on:** nothing.

### Phase 1 · Experiment X1: slot-status completeness on the real stream (feed only)

- **Change (revised 2026-10-06):** staging is ruled out (no Helius spend on staging, §4.1). The only venue is production, feed only: `ST_SLOT_STATUS=1`, `CH_CONFIRMED_GATE=0`, for 24 h. The feed only observes; it changes no row, card or frame. It needs part A in a production image, which is issue 1's deploy decision.
- **Proof (from the feed's own series):** per slot, which statuses arrive (`st_indexer_slot_status_updates_total{status}`); `_slots_confirmed_total{via}`; `_slots_never_confirmed_total{outcome}`; `_status_missing_total`; `_coverage_gaps_total`; processed → confirmed delay `_delay_ms`. Cross-check against public RPC `getBlocks` over the same 24 h: **every abandoned slot must be judged `Abandoned`, every produced slot `Confirmed`, `Unknown` only during disconnects.** The 114 abandoned-with-data slots per 5.6 days give ~20 positive cases a day.
- **Cost:** ESTIMATE < 2,000 credits/day; no ClickHouse change.
- **Rollback:** unset the flag. **Depends on:** Anand's go for a production feed-only run; part A in the production image (issue 1).

### Phase 2 · Gate on (durable path)

- **Change:** `CH_CONFIRMED_GATE=1` on staging for ≥ 2 days, then production. Add the door rule (option E): never commit a copy whose slot is not confirmed; on a fork pair inside a batch keep the confirmed copy.
- **Proof:** T7 rows in abandoned slots → 0 except counted leaks; twins → 0; door `fork_reinclusion` with kept = phantom → 0; `st_indexer_confirmed_gate_rows_total{outcome="dropped_abandoned"}` ≈ 919/day and matches T7's skipped slots; `released_*` outcomes near 0; gate hold p99 (`_held_age_ms`) recorded; J1 `slot_missing_rows` in forked slots → 0; gap-heal re-inserts of fork twins → 0 (`heal_inserted_rows_total{lane="gap_replay"}` should fall).
- **Validation:** staging runs on prod's tee, so its stored phantoms must be 0 on the same days prod still stores ~900; compare staging and prod T7 day by day.
- **Rollback:** `CH_CONFIRMED_GATE=0` restores today's behaviour (held rows are released, not lost).
- **Depends on:** X1 clean. This is the same switch as issue 1 part A; issue 1 part B (day reconciliation) assumes it.

### Phase 3 · Live retraction (users and card)

- **Change:** `trades_retracted` event from `subscribe_abandoned`; card per §6.2 (built as issue 1 part C: overlay, confirmed-only ATH and `last_signature`, previous-fill price fallback); ws-server passes the frame; frontend removes tape rows, rebuilds the live candle, takes the card's counters.
- **Proof:** for each abandoned slot with pushed fills, one retraction event; card counters after retraction equal durable sum + overlay; lab replay (X5) with an injected abandoned slot shows tape, card and chart return to the pre-phantom state.
- **Rollback:** flag on the event; frontend ignores an unknown frame type.
- **Depends on:** Phase 2 (the overlay must know which fills will never be durable); issue 1 part C; frontend work; **product decision P2** (how a retraction looks).

### Phase 4 · Bots

- **Change:** fee floor and additive gates on the confirmed amount (issue 2 §6); bots receive `trades_retracted`; trigger policy per **P1**.
- **Proof:** bot decisions with `trigger_slot` in an abandoned slot → 0 (if P1 = confirmed triggers) or each one logged with its retraction (if P1 = processed). Today: 6 paper, 0 live in 5.6 days.
- **Rollback:** per-bot or global flag. **Depends on:** Phase 2, issue 2, P1.

### Phase 5 · Backstop and history cleanup (T7 "count and correct")

- **Change:** §6.3 forward (hourly) with deletes and repairs; then backward over history in day chunks: survey first (counts only), then correct.
- **Survey cost:** per day of history: ~17 `getBlocks` calls (public or paid RPC) + one `slot IN` read of ~0.45 M rows estimated + one twin read; 60 hot days ≈ 30 M rows in total, run one day at a time (each < 2 GB / 20 M rows).
- **Correction cost (ESTIMATE):** ~20 abandoned slots a day → one lightweight `DELETE` per day partition (it writes a row mask on the parts it touches); `mint_daily`: one day reconciliation per corrected day (issue 1 part B, 3.6 GiB of columns per day); candles: ~300 (token, day) rebuilds a day of history through the existing queue; ATH: a few tokens a day; PnL: ~800 (token, trader, day) cells a day of history (4,320 wallets in 5.6 days). Parts older than 60 days are on the Blob cold volume: correct them last and only after measuring one (X7).
- **Proof:** after a corrected day, T7-style survey of that day = 0 rows, 0 twins; issue 1's day reconciliation of that day = 0 mismatches; ATH of the 18 tokens recomputed.
- **Rollback:** a deleted phantom row is never needed again (it is provably not on the chain); keep the deleted keys in a ledger (`trade_key_breaks` gains kind `abandoned_slot_deleted`, no new table) so any deletion can be audited or re-inserted.
- **Is the cleanup needed (R1 to R4)?** Yes for counters and ATH: R1 requires exact lifetime counters and Dec-14 an exact ATH, and both include historical phantoms (~50,000 to 250,000 rows, ESTIMATE from 440 to 2,800 a day over the live-ingest period). Not for fees: R2 tracks fees only from the point the new state is authoritative. **Depends on:** Phase 2 (otherwise the cleanup chases a moving target), issue 1 part B.

### Phase 6 · Streams B and T

- **Change:** same gate for the transfers and holder writers, after measuring their rate (U5).
- **Depends on:** Phase 2 pattern. Separate issue if the rate is material.

### Order and dependencies

```text
Phase 0 ──► Phase 1 (X1) ──► Phase 2 gate ──┬─► Phase 3 live retraction (issue 1 part C, frontend, P2)
                                            ├─► Phase 4 bots (issue 2, P1)
                                            ├─► Phase 5 backstop + history (issue 1 part B)
                                            └─► Phase 6 streams B/T
```

---

### Phases 0 + 1 combined: "Observe" (Anand 2026-10-06: do steps 0 and 1, and add metrics everywhere first so the architecture is built on real data)

Watch only: no row, card, frame or bot input changes. Every series below is new unless marked EXISTS. Existing pipeline timings (MEASURED at `af9b3b44b`): `st_indexer_stream_wire_lag_ms`, `_ingest_lag_ms`, `_ingest_queue_wait_ms`, `_publish_lag_ms`, `_blockmeta_delivery_lag_seconds`, `_ch_ingest_freshness_seconds`. Part A's feed series (EXISTS on the branch): `st_indexer_slot_status_{updates_total,delay_ms,slots_confirmed_total,slots_never_confirmed_total,status_missing_total,coverage_gaps_total,connected,reconnects_total}`. The gap is that none of them is joined to the slot's final verdict.

| Group | Series (proposed names) | Answers |
|---|---|---|
| O1 Chain timing | `slot_status_verdict_seconds{verdict=confirmed\|dead\|bypassed_by_confirmed\|skipped_by_finalized}` (first sight → verdict); add the `bypassed_by_confirmed` verdict as **observe only** (G8); `slot_status_feed_vs_stream_skew_ms` (first trade of a slot on stream A vs the slot's first status frame) | how fast we can know, per case; U1, U2, U12 |
| O2 Shadow gate | with the gate off, per committed live row: `confirmed_gate_shadow_wait_ms{lane}` (how long it would have waited after its batch would have flushed), `confirmed_gate_shadow_rows_total{lane,would=pass\|hold\|drop\|release_unhealthy\|release_age_cap\|release_unknown\|passthrough_out_of_window}` | the real latency cost and the real catch rate before switching anything on; X3, G2, G3 |
| O3 Exposure by surface | `phantom_exposure_total{surface=ch_row\|ws_push\|bot_signal\|card_counters\|card_ath\|card_last_signature\|create\|migration, lane}` counted when a slot that carried them is judged abandoned; `phantom_exposure_seconds{surface}` (how long a fake was visible) | exactly what users and bots saw; U3, U9 |
| O4 Door | `trade_key_door_fork_total{kept=canonical\|abandoned\|undecided}` | the 46 % wrong-copy rate live, per hour |
| O5 Hourly check (Step 0) | T7 adds `phantom_twins_total`, `phantom_missing_real_total` (fork-pair signatures via `getSignatureStatuses`), per window and lane; J7's phantom leg labelled `trusted="false"` in dashboards | rows / twins / missing per day, independent of the feed (cross-check of O3) |
| O6 Other streams | T7 also counts `pulse.transfers` rows in abandoned slots (bounded per window) | U5 |
| O7 Dashboard | one Grafana board: verdict timing, shadow gate, exposure by surface, door, T7; alert only on feed down | one place to read it |

Cost: slots-only feed ESTIMATE < 2,000 Helius credits a day; label sets are small and fixed (no per-mint labels). Duration: at least 7 days in production, so weekly variation (440 to 1,760 fakes a day) is covered.

### Gate every table (Anand 2026-10-07: "cover all the tables; every single trade confirmed before it goes into the database")

Inventory of all 47 ClickHouse write paths at #3216 head `ce292ca55`: `evidence/03-phantom-trades/77-clickhouse-write-inventory.md`. #3216's gate covers only the `WriterEvent::Trade` arm (`clickhouse.rs:19535-19551`), i.e. `pulse.trades` and its MV tables. Fake rows MEASURED in other tables (`76-…`): trades_unpriced 292 / 5.6 d, transfers 174 on one day, fee_claims 13, creates 8; holder_state UNKNOWN (unboundable read).

| Group | Writes | Treatment |
|---|---|---|
| A chain rows with a slot | Trade, Create (+provisional), Graduate, FeeClaim, UnpricedTrade, Transfer, WalletTransfer (`slot_gate.rs:69-104` already classes them `Slot`), HolderState (per-row slot, latest-wins) | one gate for all: hold the ORIGINAL `WriterEvent` per slot in arrival order, drop on Abandoned, re-inject so per-slot order across kinds is kept; frontier floor = min over every held event; durable acks (`TokenCardDurable`, `CoverageDurable`) and `TradeFlush` answer not-ready while a relevant row is held; verdict alone decides (a finalized RPC row is on a canonical slot, so it passes), no lane needed; flag `CH_CONFIRMED_GATE_ALL` |
| B inserts outside the writer | `pool_topology` → `pulse.pools`; `wt_lane` → `wt.fills`; `unpriced_reprice` → `pulse.trades` | same verdict check at the producer; the reprice tool checks slots with `getBlocks` finalized before inserting |
| C state snapshots with no event slot | token_card(+durable), holder_book_meta, holder_snapshots, cohorts, wallet_links, exec_fee_inflated, quote_price_log | cannot be judged per slot; clean only when the in-RAM state retracts fakes (card counters: #3216 part C; price/ATH/holders: Phase 3) |
| D bookkeeping / external | watermark, coverage, slot_expected, trade_key_breaks, dex_*, token_boosts, diagnostics | no chain data, ungated |

Build: branch `feat/confirm-all-tables` stacked on `feat/counters-exact` (#3216), carrying the G9, G10 and feed-watcher fixes from #3201.

**Status 2026-10-07:** PR **st#3221** (base `feat/counters-exact`, head `f03ed8510`), Greptile 5/5 after 4 rounds (fixed: unflushed-buffer frontier, reprice continuation, docs, producer cap, cap test), task CI green (st-common, st-indexer, st-wallet-tracking). Prod manifest `CH_CONFIRMED_GATE_ALL=1`. Limits in the PR body: non-trade wrong drops not re-ingested; fail-open releases still write unconfirmed rows (counted; needs RPC backup verdict + hourly correction); group C not gateable per slot.

**Trade-offs (answered for Anand 2026-10-07):** network confirmation max 1.13 s in 17 min (MEASURED); finalization ~8 s; chain halts last hours (public record, last major Feb 2024 ~5 h). Past 30 s, or with the feed down, the gate releases unconfirmed rows (counted), so a long stall can still let fakes in until 2b (RPC backup verdict) and 5 (hourly correction) exist.

### Final build plan (2026-10-07, after the latency discussion)

Design kept: the separate waiting room (`WriterGate` before the batch), NOT marking rows inside the batch: a fake inside the batch would meet the key door first and block the real copy (the 46 % wrong-copy bug), and would touch J1 and the store rule before it is known real. Batch stays 5 s.

| # | Build | State |
|---|---|---|
| 1 | Gate trades + MV tables | built, #3216 |
| 2 | Gate every chain table + pools / wt.fills / reprice; crash-safe frontier; G9, G10, feed watcher | built, #3221 (5/5) |
| 3 | Measurement O1-O7 | built, #3201 (rebase after #3216) |
| 4a | Save-time grace: rows still pending at the 5 s flush wait up to ~1 s instead of the next batch | BUILDING 2026-10-07 (branch feat/confirm-latency on #3221; flag CH_CONFIRMED_GATE_FLUSH_GRACE_MS) |
| 4b | Fast abandonment: `bypassed_by_confirmed` verdict (~1-2 s instead of ~8 s), checked at finalization; rows dropped early are kept until finality agrees, re-injected otherwise | BUILDING (flag CH_CONFIRMED_GATE_FAST_ABANDON) |
| 4c | RPC backup verdict (`getBlocks` confirmed/finalized) instead of a blind release when the feed is down or a slot is held 30 s | BUILDING (flag CH_CONFIRMED_GATE_RPC_BACKUP) |
| 5 | Hourly correction (delete leaked rows, re-insert missing real copies, repair mint_daily / candles / ATH / PnL) + re-insert wrongly dropped non-trade rows | to build |
| 6 | History clean-up, one day at a time, before issue 1 part B certifies that day (G1) | to build |
| 7 | Live retraction: screens, card price/ATH, holders (`trades_retracted`) | to build; needs P2 |
| 8 | Bots: retraction + trigger policy | to build; needs P1 |

### Decisions 2026-10-09 (Anand)
- **P2 DECIDED: a retracted fill disappears silently** (tape row removed, chart / counters / price / ATH step back, no marker).
- Steps 5 (hourly correction, I3-T01) and 6 (history clean-up, I3-T02) **not built** by owner decision; their leaks stay counted only.
- Step 7 (live retraction, I3-T03) **building now**.
- Design: `evidence/03-phantom-trades/80-live-retraction-design.md`. Prod 24 h to 10-09 (MEASURED, pod /metrics): 49 abandoned slots, early verdict agreed with finality 49/49 (0 disagree); 585 fake fills pushed to users, only 147 retracted by the exact card (gap: cards it does not own), 60 fake ATH raises, fake fill on screen p50 ~8 s. Decision (engineering, from those numbers): retract on the early verdict (~0.07 s p50, 2.5 s p99), restore exactly if finality ever disagrees. Build: R1 indexer book + card, R2 room frame `trades_retracted` v1, R3 ws-server backlog slot, R4 frontend (silent), R5 holders later after measuring.

## 8. Experiments that must run first

| # | Question | Experiment | Where | Cost |
|---|---|---|---|---|
| **X1** | Does LaserStream send CONFIRMED / DEAD / FINALIZED for every slot, how fast, and does the tracker judge every abandoned slot correctly? | Phase 1: part A feed only, 24 h; compare verdicts with `getBlocks` | production, feed only (staging has no Helius); needs Anand's go | < 2,000 credits/day (ESTIMATE) |
| X2 | Gate behaviour under load and failure | staging with the gate on: kill the feed, stall it, restart the pod; check `released_*` counts, frontier, J1, shutdown | staging | hours |
| X3 | Gate hold time and its effect on durable lag | `_held_age_ms` p50/p99, writer commit lag before and after | staging, then prod | none |
| X4 | Delivery delay of a CONFIRMED-commitment subscription (only for option F1 and P1) | one-hour parallel subscription of one venue program at CONFIRMED; compare first-seen times with stream A | small script with the Helius key | proportional to that venue's bytes (`st_stream_a_venue_bytes_total`) |
| X5 | Retraction end to end | replay one hour into a test indexer with an injected abandoned slot and a fork pair; check card, tape frames, candle, bot frame | testing cluster / lab | hours |
| X6 | History size | Phase 5 survey, counts only, one day at a time | prod read-only + RPC | ~0.5 M rows read per day surveyed |
| X7 | Cost of a lightweight DELETE on a hot and on a cold (Blob) partition | one day copied to the lab; then one hot day in prod off-peak | lab, then prod | minutes |

---

## 9. Open unknowns

| # | Unknown | What was checked | How to settle |
|---|---|---|---|
| U1 | Slot-status completeness and lag on our stream | public RPC only (§2.4); part A not deployed anywhere | X1 |
| U2 | Whether DEAD is emitted for abandoned slots or only bypass-by-finalized | Triton docs define DEAD; our 114 cases are "skipped by finalized" on RPC | X1 (`_slots_never_confirmed_total{outcome}`) |
| U3 | How many live fills users actually saw from abandoned slots | frames are not stored | Phase 0 (c) counter |
| U4 | Why J7 flags ~97 % of audited slots as phantom | 20 of 20 sampled signatures finalized in that slot (`39-…`) | compare one flagged slot's replay delivery list with stored rows; likely a replay filter or key mismatch |
| U5 | Phantom rate in `pulse.transfers` and holder state | 174 transfer rows on 10-05; 6 days estimated at 33 M rows, over the read limit | one bounded day per query; holder_state is keyed by owner (no slot read) |
| U6 | Total historical phantoms and twins | two windows measured (5.6 d; 28.5 h on 09-09/10) | X6 |
| U7 | Whether `trader_pnl_daily` has a cell rewrite path | `trader_pnl_backfill_ledger` exists with 0 rows | read the code before Phase 5 |
| U8 | Alpenglow: slot statuses and commitment change when it activates | not active on mainnet (finalized still ~30 slots behind) | re-check the tracker's verdict mapping before activation; the parent-walk fallback still applies |
| U10 | Size of the out-of-window leak (G2): how often a stream lane writes a slot older than ~37 min | code only | gap-heal / restart-replay row counts by slot age in Prometheus (`heal_inserted_rows_total`) plus T7 forward; then the gate's per-lane `passthrough_final` |
| U11 | Whether part C evicts a fill the gate dropped (G6) | part C not readable here | read part C on `origin` |
| U12 | Time from an abandoned block to the moment a confirmed block bypasses it, and how often DEAD is sent (Yellowstone `SLOT_DEAD` with `dead_error`, RPC `slotsUpdatesSubscribe` type `dead`) | 17 min public capture: 0 abandoned, 0 dead | X1, or a multi-hour public `slotsUpdatesSubscribe` capture with parent links (free) |
| U9 | Chain catch-up re-applying history after a phantom `last_signature` | inferred from code only | `st_indexer_registry_out_of_order_fills_total{source="non_live"}` and catch-up RPC calls per walk; disappears with Phase 3's confirmed-only anchor |

---

## 10. Product decisions (genuine, for Anand)

**P1. Bot triggers: processed or confirmed?** Today a bot can act on a fill ~0.4 s before the cluster confirms it. Measured cost of that: 6 paper sells and 0 live trades triggered by a fake fill in 5.6 days. Waiting for confirmation removes the risk and adds ~0.4 to 1 s (UNKNOWN on our stream until X1) to every trigger. Recommendation: **confirmed for entries (buys)**, processed for protective exits (stop loss) with retraction logged. Additive inputs (fees, counters) are on confirmed in every case (R4); that part is not a choice.

**P2. What a user sees when a fill is retracted.** About 20 times a day a few fills disappear from a token's tape within ~10 s, and counters and chart step back. Options: remove silently (recommended: rare, and the data becomes right); remove with a short "trade reverted (block abandoned)" marker; or hide fills until confirmed (~0.5 s later, on every trade). The data side is the same in all three.

Not product decisions (decided by evidence here): gate on confirmed at the writer (A), backstop and history cleanup through T7 (§6.3), no second stream (B), no read-time filter (C).

---

## 11. Rules for working on this issue

- Correctness is non-negotiable. Never propose accepting phantoms, sampling the check, or weakening it. A fail-open path is allowed only if it is counted and the backstop corrects what it lets through.
- Do not ask Anand to choose an implementation the code, chain or metrics can answer. Only §10 goes to him.
- Production is read-only. ClickHouse: `kubectl --context franktrench-production-admin -n trenchers exec clickhouse-0 -c clickhouse -- clickhouse-client --readonly 1 -q "<SELECT>"`. No data-table read unless bounded, `EXPLAIN ESTIMATE` first, under 2 GB / 20 M rows. For long slot lists, pipe the SQL on stdin (`evidence/03-phantom-trades/chqf.sh`, which substitutes `{SKIPPED}`). Prometheus: port-forward `svc/monitoring-kube-prometheus-prometheus` (namespace `monitoring`), filter `namespace="trenchers"`, stop the port-forward after. Lab: `clickhouse-lab-0`, user `lab_ro`, password from secret `trenchers/clickhouse-lab-secrets` read at run time (`labf.sh`). Platform DB: `trenchers-ops-ro` `db_query` (5 s transaction limit; keep queries narrow).
- Public Solana RPC is fine for `getBlocks` (20,000-slot chunks), `getBlockTime`, `getSlot`; `getSignatureStatuses` with history search is slow (~1 minute per 32 signatures for unknown ones): sample.
- Code: read-only at the deployed commit (`kubectl … get deploy st-indexerd` image tag; `af9b3b44b` on 2026-10-06) and on `origin/feat/counters-exact`, via `git -C /home/anand/TrenchersAI/solana-terminal show/grep`. Never checkout, pull or modify that repo. Never run cargo locally.
- Discussion mode: no code, PRs or infrastructure changes unless Anand says so for that step. Part A's code belongs to issue 1's branch; changes to it are made there.
- Keep this file current: every new measurement goes into `evidence/03-phantom-trades/` and this file in the same turn. Verified defects also go to `architect/redesign/FINDINGS.md` (re-read its "Next free ID" first). Commit in `/home/anand/TrenchersAI/architect` without a Co-Authored-By Claude trailer.

---

## 12. Expected effect (ESTIMATE until measured)

| | Today (per day) | After phases 2 to 5 |
|---|---:|---:|
| Rows stored from abandoned blocks | ~919 | 0 (leaks corrected within the hour) |
| Real trades counted twice | ~341 | 0 |
| Real trades missing behind a fake copy | ~24 | 0 |
| Door keeps the fake copy | 46 % of fork pairs | 0 |
| Fake volume / fees in counters | ~778 SOL / ~4 SOL | 0 |
| Candles created by fakes | ~300 | 0 |
| Bot signal frames from fakes | ~800, never retracted | still sent at processed, each retracted (or not sent, per P1) |
| False "phantom" breaks from J7 | ~290 per run | 0 (fixed or retired) |
| Gap-heal re-inserts caused by the door | ~340 | 0 |
| Durable lag added | 0 | ~0.4 to 1 s typical (X3) |
| Stream credits added | 0 | ~2,000/day (slots-only feed) |

---

## 13. History

- 2026-09-24: F-001 to F-008 (`redesign/FINDINGS.md`): ~370 phantoms/day in skipped slots, paper bot bought on one, J7 blind, J1 inverted, breaks never closed.
- 2026-09-14: `data-platform/adr/ADR-009-reorg-handling.md` (accepted, rev 2): "ClickHouse never receives provisional rows"; frames carry commitment; bots and state take provisional with eviction on Dead. Option A plus §6.2 is that decision, implemented.
- 2026-09-28/29: F-160: both copies of a fork pair stored; the door keeps the fork copy.
- 2026-10-03: PR #3037: the 400 ms BlockMeta hold was rejected by Anand (latency); the Clock-sysvar slot clock replaced it. This plan does not hold the live path; it holds only durable writes.
- 2026-10-06: issue 1 research: gate feasible, door keeps the wrong copy (40-row sample); part A built on `feat/counters-exact`, flag-off.
- 2026-10-06 (later): latency measured (§6.4): store already 2 to 10 s behind (5 s age flush), network confirms 0.15 to 0.6 s after a block, no bot or live screen waits on the store; method completed (§6.5: drop ledger, RPC fallback verdict instead of fail-open, door rule, correct-before-B). 15-min capture saw no abandoned slot, so U2 stays open.
- 2026-10-06 (later): review of parts A and B against this issue: B's canonical rule keeps the phantom in ~90 % of twins and every pure phantom (G1); out-of-window rows pass ungated (G2); abandoned broadcast is best effort (G5); staging cannot run the feed (G7). Phase 1 venue revised to production feed-only.
- 2026-10-06: this issue: full blast radius measured; door wrong-copy rate measured on every pair (46 % by transaction); twins re-measured (~340/day, not 70 to 130); 88 real trades lost behind fake copies; J7's phantom leg shown false; bot impact 6 paper, 0 live; plan in six phases.
