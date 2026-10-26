# Phase 3: State

**Studied:** 2026-09-28 → 2026-09-30 · **DONE** (all of §1-§11 written; brief `03-state-BRIEF.md` §6)
**Brief:** `03-state-BRIEF.md`. Scope: from a decoded trade / create / migrate reaching the registry, to state being read
out by the board publisher, rooms, the ClickHouse writer and the HTTP API.
**Code:** `solana-terminal` at **`ce0df48df`** (prod `st-indexerd`, pod `st-indexerd-6d565b8b79-7m87k`, image read
2026-09-28, pod started 2026-09-27 16:48:49Z, `RollingUpdate` maxSurge 1, limits 7 CPU / 20Gi, requests 3 CPU / 13824Mi).
`origin/dev` = `b9c8a31d5` (54 commits ahead). Paths are under `crates/st-indexer/src/` unless stated.
**Prod moved during the phase; each section names the commit it read:** `ce0df48df` (§1-§2), `0bd5c35d0` (§3-§5, deployed
2026-09-29 17:58Z), `955303912` (§6, 20:42Z), `0450a8009` (§7-§8, 23:13Z).

Labels: **CONFIRMED** = code and live · **INFERRED** = code only · **UNKNOWN** = could not determine.


## Summary (read this first)

The in-RAM truth is one `TokenRegistry`: 600k cards (capped from the first hour), three sorted column indexes, and ~30 per-mint
side maps, mirrored every second into a shared Redis. The state layer is well built at the level of single fields (a commit door
that merges counters, ATH, metadata, market) and at the deploy (handover with 0 slots lost, 3.6 s freeze). It fails at the joins,
exactly the class this program set out to find: **where two copies of the truth should agree, nothing checks that they do.**

| Where two things should agree | Measured disagreement | Finding |
|---|---|---|
| card counters ↔ `pulse.trades` after eviction | 1 trade on the card vs 78,050 in ClickHouse | F-122, F-127, F-147 |
| cards ↔ ClickHouse after every restart | 13,679 of 19,958 replay rows skipped (every venue but the pump.fun curve) | F-151 |
| trade key ↔ trade | two venues' trades share a key; ~37/h real trades dropped from storage | F-153 |
| Final Stretch index ↔ cards | 31,025 entries for 126 cards | F-145 |
| graduation row ↔ where the token trades | 193 of 400 DBC graduates trade on PumpSwap, row says DAMM v2 | F-139 |
| card holder count ↔ durable holder book | 39% differ by > 10% | F-123 |
| rolling windows ↔ `pulse.trades` | 7 trades short on the traced token | F-155 |
| registry mirror ↔ Redis capacity | 97.7% full, cannot shrink once writes fail (mitigated live, fix-02) | F-148, F-150 |

Plus: memory held near the limit by emergency eviction with the card count flat (F-100); multi-writer fields that resolve by last
commit (F-126); almost nothing sized (F-125, T47 now live). Full list: the findings index below §9; assumptions: §11.

---

## 1. State map (4.1)

The in-RAM truth is one struct, `TokenRegistry` (`registry/mod.rs:4127-4466`, ~45 fields), cloned by `Arc` into every
task. Around the card store sit three sorted column indexes, and a set of per-mint side maps kept outside the card so
the per-trade card clone stays cheap.

Live sizes: `st_indexer_card_count`, `st_indexer_card_store_max`, `st_indexer_durable_known_mints`,
`st_indexer_card_evictions_total` (Prometheus, `namespace="trenchers"`, 2026-09-28 13:07Z), and the 5s `ingest health`
log line (Loki, same pod, 13:08:45Z: `cards=600003 new=323402 final_stretch=12092 migrated=45955 pumpswap_pools=45097
holders_tracked=20094`). **No other structure below has a size metric.**

### 1.1 The card store and its indexes

| Structure | `file:line` | Keyed by | Holds | Bounded? | Persisted? | Live prod |
|---|---|---|---|---|---|---|
| `by_mint` | `registry/mod.rs:4128` | mint | `Arc<TokenState>`, the card (§2) | **count cap `CARD_STORE_MAX` 600k** (`:4706`, env, clamp 100k-5M); budget evictor + cold TTL, both only for cards off every column (`:23120-23169`) | `registry:snapshot` (Redis, dirty fields every 1s, full rewrite hourly); evicted image → ClickHouse `pulse.token_card` (0047 hooks, `:23241`) | **600,003-600,037, flat for 20h** (CONFIRMED) |
| `new_by_recency` | `:4144` | ts → mint | "New pairs" column | page age-out: >7 days removed every 30s sweep (`evict_stale_from_pages`, `:20843`) | rebuilt from cards on hydrate (§6) | **323,402** |
| `final_stretch_by_progress` | `:4145` | pct → mint | "About to graduate" column | same | same | **12,092** |
| `migrated_by_recency` | `:4146` | ts → mint | "Graduated" column | same | same | **45,955** |
| `top_boards` | `:4356` | board → ranked mints | Discover Top 1m/5m/30m/1h, rebuilt wholesale 1/s | rebuilt each tick | no | UNKNOWN |
| `search_index` | `:4383` | — | one `SearchDoc` per servable card, rebuilt 1/s | rebuilt each tick | no | UNKNOWN |
| `counts_cache` | `:4389` | — | atomics for `/healthz` | fixed | no | — |

### 1.2 Per-mint side maps (live and die with the card, unless noted)

| Structure | `file:line` | Holds | Bound | Persisted? | Live |
|---|---|---|---|---|---|
| `windows` | `:4152` | `WindowTracker`: up to 24h of trade points per mint in a `VecDeque` (`window_ring.rs:128`) | removed with its card (`:23272`) or as an idle ORPHAN (`evict_window_trackers_at`, `:8079`). **Capacity never shrunk** (no `shrink_to` in `window_ring.rs`) | no; boot re-primes from ClickHouse | UNKNOWN (F-100) |
| `signals` | `:4256` | `TradeSignalsTracker` for bots | removed with card (`:23282`) | no | UNKNOWN |
| `holders` (`HolderLedger`) | `:4217` | per-mint wallet balances, cohorts | removed with card; internal caps (`holder_ledger.rs:585-1318`) | `registry:ledger` (dirty every 20s, full hourly) | `holders_tracked` **20,094** |
| `pending_pumpswap` | `:4143`, `registry/pending_fills.rs` | PumpSwap fills parked for an unknown pool | TTL `ST_PUMPSWAP_DEFER_TTL_SECS` (120s, F-095) | no | metrics `st_indexer_pumpswap_deferred_*` |
| `paired_by_quote` | `:4172` | quote mint → cards priced through it | 4,096 quotes × 16,384 cards (`:2237-2242`); rebuilt on tick | no | UNKNOWN |
| `pumpswap_pool_quote` | `:4214` | pool → quote mint + last use | `POOL_QUOTE_MAX` 200k, oldest first (`:4030`) | no | UNKNOWN |
| `kol_repaint_pending`, `kol_boot_staged` | `:4225-4232` | KOL recount queue / boot staging | staging 50k (`:4101`), closed after boot | no | — |
| `estimated_launch_creators` | `:4281` | mint → creator for estimated launches | 100k (`:25715`) | no | UNKNOWN |
| `uncarded_fill_slots` | `:4424` | mints that traded with no card → earliest slot | 200k, grows to cap, nothing evicted (`:4485`); seeded 28d from `pulse.pools` | no | UNKNOWN |
| `birth_pools` | `:4444` | DEX-native card → the LB pairs it was born on | 50k, retired with the card (`:4519`), reconciler ceiling 100k | no | UNKNOWN |
| `binding_reconcile_requests` | `:4449` | unbound DLMM natives awaiting a reconcile | 4,096 (`:4532`) | no | — |
| `evicted_mints` | `:4401` | queue of mints to HDEL from the snapshot | `EVICTED_QUEUE_CAP` 200k (`:4669`), drained 1/s | — | — |
| `evicted_markets` | `:4435`, `registry/evicted_markets.rs:60` | mints whose card was evicted (DLMM create guard) | 800k | no | UNKNOWN |
| `durable_mints` | `:4440`, `registry/durable_mints.rs` | every mint that existed before now (u64 prefix): boot part from `pulse.creates`/`creates_provisional`/`token_card`, plus live evictions | boot part fixed; live part 1.5M (`durable_mints.rs:108`) | ClickHouse (it is read from there) | **seeded 3,941,409 · live 56,068** |
| `closed_mints` | `:4419` | terminal close tombstones | **no removal path** | snapshot (restored with states) | UNKNOWN |

### 1.3 Maps with no removal path (grow for the process life)

`grep` of every mutation of each field in `registry/mod.rs` at `ce0df48df` finds inserts and no `remove`/`retain`/`clear`:

| Map | Insert | One entry per | Live |
|---|---|---|---|
| `bc_pda_cache` | `:7022` | mint the holder path touched (pump.fun curve PDA) | UNKNOWN |
| `pumpswap_pools` | `:10179`, `:14717` | routed PumpSwap pool | **45,097** after 20h (code comment: 38,703 on 2026-09-22) |
| `pumpswap_pool_orientation` | swap parse | PumpSwap pool seen routing | UNKNOWN |
| `canonical_ps_pool_cache` | probe | mint probed ("never evicted", its doc `:4304`) | UNKNOWN |
| `proven_pumpswap_pools` | `note_proven_pumpswap_pool` | mint with a proven pool ("never evicted", `:4309`) | UNKNOWN |
| `closed_mints` | terminal close | closed mint | UNKNOWN |

Each entry is ~100 B, so these add tens of MB per day. That is a cost, not the main memory story (F-100). Recorded as **F-124**.

### 1.4 Outside the registry

| Structure | `file:line` | What | Phase |
|---|---|---|---|
| `RecentTradeKeys` (writer) | `persistence/clickhouse.rs` | 15-min trade-key dedup, cap 400k | 4 (only dedup there is: F-039) |
| `CpmmWatchStore` | `persistence/cpmm_watch.rs:135` | CPMM pools to subscribe; Redis-persisted (`ST_CPMM_WATCH_PERSIST`) | 1/3 |
| `FrameSeq` | `registry/frame_seq.rs:124` | signals-frame ordinal, leader-term epoch | 5/6 |
| `pool_book`, `pool_topology`, `trades_recent`, `holder_book` | — | Redis / ClickHouse write buffers and readers, not per-token truth | 4/6 |

### 1.5 What the map shows

1. **The store is capacity-bound, not TTL-bound.** It sits at 600k from the first hour. 54,418 `budget` evictions in 20h
   (~45/min) against 71 `cold`: a card leaves because a newer one needs the room, not because it went dead.
2. **About 381k of the 600k cards are on a column and can never be evicted** (`collect_coldest_offpage`, `:23134-23147`).
   The evictor chooses from the other ~219k. The budget only converges while the paged set stays below 600k (§11).
3. **Memory sits near the limit with the card count flat** (F-100). Working set 8.4 GB at boot → 17.3 GB at 20h → ~18.3 GB,
   flat from ~32h to 46h; `memory.current` 0.905 of 20 GiB, in the "mid" pressure tier. The emergency evictor holds it there
   (41 → 306 `emergency` evictions). **Correction 2026-09-29:** the first reading here extrapolated +0.18 GB/h to "~23h to
   the limit"; that did not hold.
4. **Almost nothing is sized** (**F-125**). Three of ~30 structures have a metric; the column sizes are only in a log line.

---

## 2. The token card, field by field (4.2)

`TokenState` (`registry/mod.rs:2350-3122`) has **94 public fields**. The table below groups them by how a conflict between
writers is resolved, because that is what decides "who wins".

### 2.1 How a card is written: clone, mutate, commit

Every writer takes an `Arc<TokenState>` out of `by_mint`, clones it, mutates the clone and puts the whole card back.
A clone taken before another writer's commit would erase that commit, so the doors (`commit_card_inner`,
`registry/mod.rs:11827`; the counter-overwrite and ATH-rescale doors) re-merge field groups from the STORED card under
the entry guard. The code's own statement of the residual (`:11484-11527`): "Most card fields are self-healing (the next
trade or sweep rewrites them)"; only the groups below are protected.

| Rule at the door | Fields | Who wins | Code |
|---|---|---|---|
| **Max-merge** (never lowered by a stale clone) | `tx_count`, `buy_count`, `sell_count`, `total_volume_sol`, `global_fees_paid_sol`, `ath_market_cap_usd` (on one supply basis) | the larger value; lowered only by `set_cumulative_counters` (CH re-derivation door) or the supply rescale door | `:11988-12173`, `:11947-11973` |
| **Additive** | `counted` (wash-predicate pair) | stored + this writer's fill | `:11980`, `:11625` |
| **Revision-keyed** (higher rev wins) | metadata group (`image_url`, `description`, socials, `enriched`); `quote`/`quote_mint`/`paired.*`; anchor trio `last_slot`/`last_signature`/`last_trade_at`; `pool_fee_*`; `windows`; `tier2.kol_count`; `tier2.bundler_*`; `tier2.dev_pct` clears | newest stamp | `:5366`, `:5638-5781`, `:11570` |
| **One-way** | `creator` (unknown → known only), `declared_supply` + `is_mayhem` (raise-only), `mint_decimals` (write-once), `ath_history_seeded_*`, graduation proof (`migration_anchored`) | the more-known value | `:5735`, `:12003`, `:11994` |
| **Three-way market merge** | `source`, `migration_target_dex`, `active_dex_confirmed`, `migration_gen` (forward only) and the graduation group (`phase` Migrated, `migrated_at`, `migration_*`, `reanchor_from_slot`) | a writer's own move lands; a clone never reverts a move it did not make; two writers moving the same fact = last commit wins; a reconciler verdict read before a migration is refused (F-077) | `merge_market` `:5410-5488` |
| **Fences** | `pool_fee_*` retired when off-market; `tier2.insider_pct` withheld while the insider set is incomplete; ATH reset fence | fence beats merge | `:5518`, `:5555`, `:11964` |
| **Price group, fenced ONLY against a CREATE rebuild** | `price_sol`, `price_usd`, `market_cap_usd`, reserves (4), `liquidity_*`, `bonding_curve_pct`, `dex_real_supply`, `price_observed`, OnCurve/FinalStretch phase | kept from the stored card only when the incoming clone has NO trade anchor (`keep_price_group`, `:11921`); otherwise **last commit wins** | `:12258-12290` |
| **Nothing** (last commit wins) | `name`/`symbol`/`uri` (identity has its own setter), `tier2.holder_count`/`top10`, `lp_burned`, `mint_revoked`, `freeze_revoked`, `dex_paid*`, `total_fees_sol` (has a walk-back path), `total_volume_usd`, `tradeable_liquidity_sol`, `twitter_*`, `history_complete`, `seen_create` | whoever commits last | — |

**F-126: a stale ANCHORED clone rewinds the price group** (the defect, no check, is confirmed in code; its frequency is unmeasured). `recompute_all_cards`
(`:17686`) runs on every SOL/USD move and walks all 600k cards `get → clone → recompute_price_group → commit_card`
outside the entry guard. A trade that lands on the same mint between that `get` and the commit is ahead of the clone:
the door restores the anchor trio (`keep_anchor`) but the clone's OLDER price and reserves land, and a visible card also
emits a `Trade` frame carrying them. The same shape applies to `flush_window_vols` (`:8518`), `handle_metadata`
(`:19771`) and `set_dex_real_supply` (`:20329`). Self-heals on the next trade; an idle token keeps it. The window is
microseconds, so frequency is probably low but unmeasured → **T50**. On dev, #2888 (`feat/card-price-main-pool`) changes
how the card price is chosen; re-check this against it.

### 2.2 Where a card's values come from (writers other than live apply)

| Writer | Fields it writes | Path | Checked against anything? |
|---|---|---|---|
| Live trade apply | price group, counters, windows, anchor, phase OnCurve/FinalStretch | `handle_trade`, `handle_pumpswap_trade_counted` | no |
| `recompute_all_cards` (every SOL/USD move) | price group (USD re-derive) | `:17686` | no |
| Counter rebuild from ClickHouse | `tx/buy/sell_count`, `total_volume_sol` (raise-only; overwrite door can lower) | gap heal / history rebuild (T30) | it IS the check, one-directional |
| Venue reconciler | market group | `set_active_dex` `:20612` | migration-generation guard (F-077) |
| Supply resolver | `dex_real_supply`, `declared_supply`, `mint_decimals`, MC, ATH rescale | `set_dex_real_supply` `:20329` | `st_indexer_supply_drift_total` 21,787 |
| Holder reconciler / ledger | `tier2` holder_count, top10, dev%, insider, bundler, kol | `restamp_holders_live` `:20538` | **compare-only vs durable book: 39% diverged >10% (F-123)** |
| Metadata / enrichment | metadata group, identity | `handle_metadata` `:19771` | no |
| Creator repair, ATH seed/reset, KOL refresh | `creator`; ATH; `kol_count` | `creator_repair.rs`, `trade_backfill.rs` | no |
| Durable restore (`pulse.token_card`, sticky merge) | identity, birth, creator, launchpad, graduation instant | `restore_from_durable_image` `:13955` | sticky rules (`token_card_sticky.rs`) |
| Boot hydrate (Redis snapshot) + CH replay | everything persisted in `TokenStateSnapshot` | §6 | §6 |

### 2.3 One card, three copies

| Copy | Holds | Written | Role |
|---|---|---|---|
| RAM `by_mint` | everything (94 fields) | every commit | the truth users see |
| Redis `registry:snapshot` | `TokenStateSnapshot` (gzipped JSON) | dirty cards every 1s, full rewrite hourly | boot cache (§6) |
| ClickHouse `pulse.token_card` | identity, birth, supply, badges, graduation; **no market data** | create, enrichment, graduation, eviction, re-adoption (no per-trade trigger) | cold tier: served for a mint with no RAM card (`http_server.rs:4092`), and restored on re-adoption |

Nothing compares RAM with `pulse.token_card`, or RAM with `pulse.trades` for the counters, except the raise-only rebuild, which reports nothing (**F-127**).

### 2.4 Measured: what a re-adopted card holds (F-122)

~4,300 evicted cards/day come back through a PumpSwap fill. The new card starts at `tx_count 0`, volume 0, no ATH, and only
identity and dates are restored. In a sample of 13 re-adopted 1.5-2.5h earlier: 7 evicted again, **5 still at
`tx_count = 1`** against 3,485-78,050 real trades, 1 repaired. Details and queries in F-122.


---

## 3. Token phases (4.3)

**Code moved:** from 4.3 on this document reads prod **`0bd5c35d0`** (pod `st-indexerd-57467d445b-twgkd`, started 2026-09-29
17:58:40Z; 266 commits after `ce0df48df`, includes #2830 Mayhem floor, #2831 LaunchLab CPMM graduation, #2845 telemetry batch 4,
#2858 adopted-token age, #2888 card price from the main pool). §1-§2 were read at `ce0df48df`.

### 3.1 The phases

`TokenPhase` (`registry/mod.rs:1839`) has three values: `OnCurve`, `FinalStretch`, `Migrated`. "New", "dormant", "evicted" and
"closed" are NOT phases: "new" is a column, "evicted" means the card left `by_mint`, "closed" is a tombstone in `closed_mints`.

```
                trade: bonding % ≥ 75 (curve venues only)        MIGRATE ix · PumpSwap adoption · pool learned
    OnCurve ───────────────────────────────────────► FinalStretch ─────────────────────────────────────► Migrated
       ▲   ◄───────────────────────────────────────       │                                                │
       │     trade: bonding % < 75 (demotion)             │                                                │
       └──────────────────────────────────────────────────┴──── un_migrate_dbc (false DBC graduation) ─────┘
    any state ── send.fun recycle / heal-lane close ──► tombstone (card removed, never re-created)
    any state ── budget / cold eviction ──► no card; a later fill re-adopts a thin card (F-122)
```

| Transition | Moved by (`file:line` at `0bd5c35d0`) | Can it be missed? | Can it be reversed? | What the user sees when it goes wrong |
|---|---|---|---|---|
| OnCurve → FinalStretch | `handle_trade` `:10521-10526`, threshold `FINAL_STRETCH_THRESHOLD` 75.0 (`:76`), curve venues only | yes, until a trade: a % moved by `recompute_all_cards` or a restore does not re-phase (none seen: 0 of 600 served cards) | yes, demotion below 75 on a trade (`:10532-10538`) | nothing on the served column, which ranks by % regardless of phase (by design); the phase only changes eviction protection and reconciler priority |
| any → Migrated | `handle_migration` `:10794` (live MIGRATE ix, venue reconciler, heal lanes; a mint with no card gets a shell), PumpSwap adoption `handle_pumpswap_trade_counted` `:16740`, `note_pumpswap_pool` `:21156`, quote-asset adoption `:15697`; CREATE rebuild over a Migrated card keeps Migrated (`commit_card_inner` lifecycle carry) | a migrate ix lost by ingest is caught later by an adoption fill or the venue reconciler | yes, `un_migrate_dbc` `:11297` (DBC only, from `bin/st-indexerd.rs:14966`, `:16930`, `seven_day_backfill.rs:3649`) | the token leaves "About to Migrate" and appears in "Graduated" |
| Migrated target DEX | set at the migrate event (guessed for pump.fun v1: F-091; DBC always `meteora_damm_v2`); re-pointed by the venue reconciler (`set_active_dex_read_at` `:22103`, largest-vault rule) | the durable `pulse.graduations` row is never corrected | the card flips as often as the largest vault changes | DEX badge and trade link; **~half of DBC graduates trade on PumpSwap while their graduation row says DAMM v2 (F-139)** |
| Migrated → OnCurve/FinalStretch | `un_migrate_dbc` | — | — | deliberate and narrow (DBC false graduations only, per its own doc) |
| any → tombstone | `handle_terminal_close` `:11150`: live only for send.fun recycled mints (`bin/st-indexerd.rs:11960`), else heal/backfill lanes | — | never (permanent, `closed_mints`) | the card disappears (`PulseEvent::Evict`) |

### 3.2 Measured (prod, first hour of `0bd5c35d0`, T40-T42 now live)

- Graduations counted by T40 (~75 min): DBC 149 (146 with the pool `missing` from the event), pump.fun 112 (pool named),
  stonkfun **10 (pool named, `raydium_cpmm`)**, bags 2, jupiter_studio 2.
- T40 outcome at 1h: DBC traded 136 / dark 2; pump.fun 112 / 0; **stonkfun 10 / 0** (F-096 fix working: was 2.3% traded);
  bags 1 / 1; jupiter_studio 2 / 0.
- T41 verdicts: confirmed `damm_v2` 80, `pumpswap` 46; **corrected `damm_v2 → pumpswap` 68**, `none → raydium_clmm` 4,
  `none → dlmm` 3, `none → orca` 1, `pumpswap → raydium_clmm` 1. Verdicts include cards graduated before this boot.
- T42 (1h): Mayhem trades priced on the 1B constant: **0** (F-087 fix working).
- Served pages (200 each): phase agrees with bonding % on all 600 cards; "About to Migrate" = 55 FinalStretch + 145 OnCurve.

### 3.3 What 4.3 shows

1. The phase is not what users see. The curve phase gates eviction protection and reconciler budget; the column is a % sort.
2. Curve phase changes need a trade. Anything else that moves the % leaves the phase behind until the token trades.
3. Graduation is right about WHETHER a token graduated far more often than about WHERE it trades afterwards: the durable record
   keeps the event's target, the card follows the largest vault, and nothing reconciles the two (F-139).
4. "Migrated is sticky" holds for genuine graduations; `un_migrate_dbc` reverses only false DBC ones, as its doc says.

---

## 4. Column indexes (4.4)

Code at `0bd5c35d0`. Three in-RAM sorted indexes in `TokenRegistry`; each is a `BTreeMap<(sort key, mint), mint>` (`registry/mod.rs:4301-4302`)
with **no mint → key reverse map**, so moving a card means removing it under its exact old key.

| Column (index) | Sort key | Filed by | Removed / moved by | Age-out | Size (prod) |
|---|---|---|---|---|---|
| New (`new_by_recency`) | `created_at` (s) | create, first trade of an unknown mint, demotion, restore | promotion, migration, `anchor_creation` re-key, age-out | 7 days by key (`evict_stale_from_pages`, `split_off`) | ~321k-325k |
| Final Stretch (`final_stretch_by_progress`) | bonding % | promotion on a trade (≥ 75), restore | trade (re-key), demotion, migration: all remove `(card's CURRENT %, mint)` | 7 days by the card's `created_at` | **126 real at boot, 31,025 at 49h (F-145)** |
| Graduated (`migrated_by_recency`) | `migrated_at` (s) | migration, adoptions, restore | `un_migrate_dbc`; `anchor_migration` re-keys when the graduation instant is corrected | 7 days by key | ~44k-48k |

**What users see is not read straight from these.** The served `/pulse/{new,final_stretch,migrated}` come from the board publisher
(`board_page`) when present, else from the page readers: "About to Migrate" is `page_about_to_migrate_filtered`, which reads the
Final Stretch AND New indexes, dedups, filters and sorts by % (§3.3). The board is Phase 5; this section stops at the indexes.

**Can a card be missing from a column it belongs in, or stuck in one it left?**
- Stuck: yes, in Final Stretch, measured (F-145): any change of a Final Stretch card's % that is not followed by a re-key (dust
  trades) leaves a ghost behind at the old key, which then survives demotion and graduation until the 7-day age-out.
- Missing: not found. The same miss inserts a fresh key, so the card is still reachable; its phase is what places it.
- New / Graduated: keyed by timestamps that change rarely and are re-keyed where they change (`anchor_creation`, `anchor_migration`);
  no drift measured, but nothing checks it either (T51 would).

**Does anything check that an index matches the cards?** No. The index is rebuilt only at boot (`restore`, `:25330-25385`); the only
signal is the size in a log line. The deploy on 2026-09-29 is the one natural experiment: 31,025 → 126.

**Update frequency.** On every applying event (trade, create, migration), under the index write locks; the 30 s reconciler sweep does
the age-out and the evictions.

---

## 5. Every cap, TTL and eviction (4.5)

Code at `0bd5c35d0` (`registry/mod.rs` unless noted). **Live value = the effective value the process logged at boot** (pod
`st-indexerd-57467d445b-twgkd`, 2026-09-29 17:58-18:00Z); no registry knob is set in the deployment env, and the boot banners show
every one at its default, so `trenchers-secrets` overrides none of those logged.

### 5.1 Card store

| Constant | Code default | Env | Live | What is evicted, when | What the user sees | Can it come back? |
|---|---|---|---|---|---|---|
| `CARD_STORE_MAX` | 600,000 (`:4706`), clamp 100k-5M | `CARD_STORE_MAX` | **600,000** (banner) | budget evictor: the coldest cards OFF every column, idle ≥ 300 s, when count > cap | cold card from `pulse.token_card`: identity, no market data (F-132) | yes, on its next fill, as a thin card with counters at 0 (F-122); the rebuild may never repair it (F-147) |
| `CARD_EVICT_BATCH` | 4,000/sweep (`:4719`) | same | **4,000** | at most this many per 30 s sweep | — | — |
| `BUDGET_EVICT_MIN_IDLE_SECS` | 300 (`holder_reconciler.rs:72`, base TTL / 12) | none | 300 | idle floor for the budget evictor | — | — |
| `COLD_CARD_TTL_SECS` | 3,600 (`holder_reconciler.rs:64`) | none | 3,600 base; scaled by memory pressure | cold prune: off-page cards idle > TTL | as above | as above |
| Memory tiers | soft 0.75 / mid 0.85 / hard 0.92 of cgroup limit → TTL /2, /4, /12 (`memory_budget.rs:57-59`) | `MEMORY_TIER_{SOFT,MID,HARD}_PCT` | **0.75 / 0.85 / 0.92** (banner); old pod sat at 0.905 = mid tier, TTL 900 s (F-100) | prunes under a scaled TTL are counted `emergency` | as above | as above |
| `CARD_PRUNE_MAX_PER_PASS` | 50,000 (`:4728`) | same | **50,000** | cap on one cold-prune pass | — | — |
| Burst cap | 1,024 MiB (`memory_budget.rs`) | `MEMORY_BURST_CAP_MB` | **1,024 MiB** | denies burst reservations (gPA, image decode, snapshot chunks) | — | — |
| Reconciler sweep | 30 s | (holder reconciler env) | **30 s** | runs age-out, prune, budget | — | — |
| Dead/weird evictor | off | (flag) | **off** (`stale_evictor_enabled=false`) | — | dead cards stay on pages until age-out | — |

Live eviction totals on the old pod (46.5h): budget 126,489 · cold 71 · emergency 306. The store is capacity-evicted, not
TTL-evicted.

### 5.2 Pages and columns

| Constant | Default | Env | Live | Effect |
|---|---|---|---|---|
| `TRENCH_MAX_AGE_SECS` | 7 days (`:1614`) | none | 7 d | a card leaves New/Graduated at 7 days by key, Final Stretch by `created_at`; the card stays in `by_mint` (then cold/budget-evictable) |
| `FINAL_STRETCH_LIVE_WINDOW_SECS` | 3,600 (`:251`) | same | default (not in env) | a Final Stretch card with no trade in 1 h is hidden from `page_final_stretch` |
| `ST_FILTERED_LIVE_WINDOW_SECS` | 86,400 (`:269`) | same | default | same, for filtered reads |
| `FINAL_STRETCH_THRESHOLD` | 75.0 % (`:76`) | none | 75 % | promotion/demotion on a trade (§3) |

### 5.3 Per-mint side maps

| Map | Cap / TTL | On overflow |
|---|---|---|
| `windows` (trade points) | 24 h of points per tracker (`window_ring.rs:57` windows 60 s … 24 h); tracker leaves with its card | capacity is never shrunk (open unknown U-7) |
| `pending_pumpswap` | `ST_PUMPSWAP_DEFER_TTL_SECS` 120 s, clamp 10-600 (`pending_fills.rs:192-203`) | expired fill → `Unrouted` quarantine row |
| `pumpswap_pool_quote` | `POOL_QUOTE_MAX` 200,000 (`:4030`), oldest first | evicts oldest |
| `uncarded_fill_slots` | 200,000 (`:4485`) | new mint not remembered (one WARN) |
| `birth_pools` | 50,000 (`:4519`); reconciler ceiling 100,000 | new binding not recorded |
| `evicted_markets` | 800,000 (`evicted_markets.rs:60`) | — |
| `durable_mints` live part | 1,500,000 (`durable_mints.rs:108`) | refused (counted `live_refused`, 0 in prod) |
| `paired_by_quote` | 4,096 quotes × 16,384 cards (`:2237-2242`) | dropped, rebuilt on tick |
| `estimated_launch_creators` | 100,000 (`:25715`) | — |
| `evicted_mints` (HDEL queue) | `EVICTED_QUEUE_CAP` 200,000 (`:4669`) | surplus dropped; hourly orphan sweep heals | 
| never evicted | `bc_pda_cache`, `pumpswap_pools`, `pumpswap_pool_orientation`, `canonical_ps_pool_cache`, `proven_pumpswap_pools`, `closed_mints`, `cpmm_graduation_pools` (F-124) | grow until restart |

### 5.4 Repair lanes that decide whether an evicted or adopted card gets its history back

| Knob | Live | Effect |
|---|---|---|
| `TRADE_BACKFILL_TX_BUDGET` | **60** (deploy env) | RPC walk per request: 60 transactions |
| `TRADE_BACKFILL_MAX_INFLIGHT` | **1** (deploy env) | one walk at a time |
| `TRADE_BACKFILL_MAX_SIG_PAGES` | **30** (deploy env) | signature pages per walk |
| Counter rebuild (ClickHouse) | per-query memory budget `CH_QUERY_MEM_BYTES` (not in deploy env) | gives up after 3 fails, retries every 1,200 s: 15 mints in 2.7 h (F-147) |

### 5.5 Memory: what holds it and what bounds it

- Bounded by count: the card store (600k). Everything per card leaves with it except the F-124 maps.
- Not bounded by count: tracker capacity (U-7), the F-124 maps, the Final Stretch ghosts (F-145, small in bytes but they pin
  their cards against eviction).
- The actual bound in prod is the cgroup-pressure tiers: the old pod plateaued at ~0.905 of 20 GiB under the mid tier (F-100).

---

## 6. Snapshot and crash recovery (4.6)

Code at prod **`955303912`** (deployed 2026-09-29 20:42Z; includes the F-146 lock fix #2911, T47 #2903, cutover enable #2895).

### 6.1 What `registry:snapshot` holds

| Key | Content | Size (prod, 2026-09-29 ~20:55Z) | Written |
|---|---|---|---|
| `registry:snapshot` (hash) | one gzipped JSON `TokenStateSnapshot` per card, ALL 600k cards | 600,039 fields, 952 MB, median field 1,353 B | dirty cards every 1 s; full rewrite + orphan HKEYS sweep hourly (`SNAPSHOT_REWRITE_EVERY_TICKS` 3600) |
| `registry:ledger` (hash) | one holder book per card (cohorts, balances) | 599,890 fields, 483 MB, median 336 B, max 165 KB | dirty books every 20 ticks; full hourly |
| `registry:meta` | `last_snapshot_slot`, `last_snapshot_at` | — | every tick |

No TTL on any of them; the Redis is shared and `noeviction` (F-148). Deletes of evicted cards go through a queue drained each tick,
but NOT while the last flush failed (`evicted_drain_gate`, `persistence/snapshot.rs:1257`).

### 6.2 The write fence

Every snapshot write is a Lua script that first checks the leader lock: `if redis.call('GET', KEYS[1]) ~= ARGV[1] then return -1 end`
(`persistence/snapshot.rs:354-378`). A non-leader's write is refused and counted (`st_indexer_snapshot_fence_rejections_total`: 1 on
pod `…7m87k`, 0 on `…rrbsn`). It guarantees single-writer; it does not guarantee the write lands (a full Redis refuses the script: F-148).

### 6.3 Boot, traced on a real deploy (2026-09-29, `…twgkd` → `…rrbsn`)

| Time (Z) | Step (new pod unless noted) | Measured |
|---|---|---|
| 20:42:02 | pod starts (standby) | |
| 20:42:23 | Redis snapshot hydrate (HSCAN, 1,000/page) | 600,124 cards, 600 pages, 16.2 s |
| 20:42:50 | Redis ledger hydrate | 599,934 books, 27.1 s |
| 20:42:55 | `pulse.token_card` fill-only hydrate | 1,328,950 rows read, 279 applied, 4.9 s |
| 20:43:15 | ClickHouse replay, snapshot slot 451,752,295 → 451,752,560 | 19,958 rows: applied 3,617, on card 2,662, **skipped 13,679 (F-151)**, 0.2 s |
| 20:43:15 | standby reports Ready (pre-booted) | 73 s after start |
| 20:44:25.196 | old pod: writer drained, handover recorded `slot=451752813`, lock released | |
| 20:44:28.358 | `boot complete` | `boot_ms=141538` |
| 20:44:28.468 | first stream frame `451752814` | **gap 0 slots, freeze 3.6 s** (`pause_ms=3267 freeze_ms=3614`) |
| 20:44:30.535 | restart gap row | "zero-width", source `handover` |

Earlier the same day, the 18:00Z deploy did NOT hand over (lock release failed, F-146, fixed in this build) and the new pod took the
crash path: `crash resume: no fresh handover record; ... outcome="resumed_from_frontier"`.

### 6.4 What is exact after a boot, and what is not

| State | Planned handover | Crash | Why |
|---|---|---|---|
| Stream position | exact (resume at H + 1, gap 0 measured) | frontier resume (`ST_RESUME_FROM_FRONTIER=1`, 150-slot margin) | fix-01 |
| pump.fun curve cards | exact: snapshot + ClickHouse replay to H, per-card anchor dedup | same, to the frontier | `already_on_card`, key dedup |
| **Every other venue's cards** | **miss the snapshot → H window** (~518 slots here) | same, larger window | F-151 |
| Cards evicted from RAM | come back only on a later fill, thin (F-122) | same | not in the snapshot once HDEL'd |
| Holder books | restored all 600k (27 s), then shed to ~20k tracked | same | the ledger hash mirrors a book per card |
| Final Stretch index | rebuilt clean from the cards (ghosts gone until they re-accumulate) | same | F-145 |
| Window trackers (24h points) | UNKNOWN how they are re-primed (T47: 69,656 trackers / 14.6 M points 13 min after boot) | same | open unknown U-10 |
| Snapshot freshness | ≤ 1 s for dirty cards, per-card, not a point-in-time cut (HSCAN pages) | same | covered by the per-card anchor in the replay |

### 6.5 Is anything checked?

- Snapshot vs RAM: no. `hydrate_states_clean` only records that a hydrate finished without an HSCAN error.
- Snapshot vs ClickHouse: no. The replay's `skipped` count is the one signal that the two disagree, and it is labelled "should never
  happen" and not alerted on (F-151).
- The deploy itself is measured well (T12 handover gauges, `restart gap` rows).

---

## 7. Duplicates and ordering at the registry (4.7)

Prod `0450a8009` (pod `st-indexerd-6c7c7f4898-vvljl`, up 2026-09-29 23:13Z); readings over its first 6.65h.

### 7.1 Duplicates (F-039, T9)

- **The registry still has no signature dedup** (`bin/st-indexerd.rs:5690` at `0450a8009`: "The registry has no signature dedup").
  The only dedup is the ClickHouse writer's 15-min key window, AFTER the registry has applied and published the fill.
- **T9:** `within_batch live>live` = 244 (~37/h); nothing else. T9 documents `live>live` as "the registry applied the fill twice".
- **What they actually are:** 3 of 3 sampled keys, checked on chain, were **two different trades sharing one key** (PumpSwap +
  LaunchLab, LaunchLab + pump.fun), because pump.fun, PumpSwap and LaunchLab all number into band 0 until
  `event_index_band_cutover_slot` 452,000,000 (pinned, ~14h after this reading). The registry applied both correctly; the writer
  dropped one real leg from `pulse.trades` (F-153). So the measured duplicates are a storage loss, not a card double-count, and
  T9 cannot tell the two apart (F-154).
- **F-039's effect on cards is therefore still unmeasured.** After the cutover, any `live>live` left in T9 is the true
  double-apply signal.

### 7.2 Ordering (F-020, T3)

| path | route | live out-of-order fills (6.65h) |
|---|---|---|
| curve | multi_mint | 24 |
| curve | single_mint | 1 |
| pumpswap | multi_mint | 34 |
| pumpswap | single_mint | 2 |

61 of 6,846,930 live fills (~9/h, 8.9e-6), 95% from router transactions on lane 0, as F-020 predicted.
What an out-of-order fill does to each card field (code, Phase 1 + 4.2): price and reserves are not repriced by an older fill
(`newer` gate / `reprice_ok`); the anchor trio is guarded (`merge_newer_anchor`); counters and volume are additive, so order does
not matter; window points take the tracker's max time. Exposed: the ORDER of live `Trade` frames users and bots receive for those
~9 fills/hour. F-020 stays S3, now measured.

---

## 8. One real record traced (4.8)

**Token** `FWgYQYbLB2FBVn2DnUtqeT9douyyXATPAYXhBxQ7pump` ("dotsworld"): pump.fun create 2026-09-29 22:01:12, 1,043 curve trades,
graduated 22:31:32 to PumpSwap, 2,817 PumpSwap trades, 46 trades inside the 23:08-23:16 deploy window, still trading.
Chosen because its entire history is short enough to count exactly. Prod `0450a8009`, pod `…vvljl`. RAM via
`GET /pulse/token/{mint}` (port-forward), Redis via `redis-cli --raw HGET registry:snapshot {mint}` (gunzipped locally),
ClickHouse via `pulse.trades`. RAM and Redis read at 06:17:29Z and again at 06:19:03Z (unchanged); ClickHouse as of 06:17:12Z.

| Field | RAM card | Redis snapshot | ClickHouse | Verdict |
|---|---|---|---|---|
| name / symbol / creator / source | dotsworld / dots / `6Xfv…fAC8` / pump.fun | same | — | agree |
| created_at / migrated_at | 22:01:12 / 22:31:32 | same | first trade 22:01:12 | agree |
| phase / target | migrated / pumpswap | same | 2,817 PumpSwap rows | agree |
| lifetime trades | `tx_count` 3,861 | `all_fill_tx_count` 3,861 | 3,860 + the create | **agree** (rebuilt from ClickHouse at 00:13:30, `history_complete=true`) |
| buys / sells | 2,209 / 1,651 | `all_fill_*` 2,209 / 1,651 | 2,209 / 1,651 | agree |
| volume | `total_volume_sol` 2,288.09 | `display_volume_sol` 2,288.089 | 2,288.0892 | agree |
| counted (wash-filtered) pair | not on the wire | `tx_count` 3,612, `counted_volume_lamports` 2,076.79 SOL | — | by design; note the snapshot names this `tx_count` |
| last trade anchor | 06:13:40, slot 451,880,485, `5thrfPY5…` | same | same (argMax) | agree |
| price / MC / ATH | 4.37139e-07 SOL / $50,730.6 / $193,421 | same | — | agree RAM↔Redis; ClickHouse not re-derived |
| supply | 978,336,170.53 | same | — | agree |
| 1h window | 2 / 17 / 1.30649 SOL | not persisted | 2 / 17 / 1.3065 | agree |
| 6h window | 323 / 295 / 427.806 | not persisted | 325 / 298 / 429.148 | **short 2 / 3 / 1.34 SOL (F-155)** |
| 24h window (= whole life) | 2,208 / 1,645 / 2,286.23 | not persisted | 2,209 / 1,651 / 2,288.09 | **short 1 / 6 / 1.86 SOL (F-155)** |
| column | Graduated (phase Migrated, key `migrated_at` 22:31:32, < 7 days) | — | — | INFERRED from phase (index not readable; T51 not live) |

Not fetched (ops ClickHouse proxy failing with "endpoint not found" from ~06:20Z while `clickhouse-0` was Running): this token's
`pulse.graduations` and `pulse.token_card` rows.

**What the trace shows.** For a young token the counter rebuild makes the card exact, and the Redis snapshot mirrors RAM field
for field. What drifts is the part nothing rebuilds: the rolling windows, short by 7 trades over the token's life (F-155).
My first reading ("the snapshot is 249 trades behind with the same `last_updated`") was wrong: the snapshot stores the counted
pair under `tx_count` and the all-fill counters under `all_fill_*`. It was checked before being written anywhere.

---

## 9. Failure modes

For each part of the state layer: how it fails, and **what that looks like from outside**. "Looks fine" is the finding.

| # | Part | How it fails | What it looks like from outside | Detected? | Ref |
|---|---|---|---|---|---|
| FM-1 | Card store budget | the never-evictable paged set (plus Final Stretch ghosts) approaches `CARD_STORE_MAX`; the evictor has fewer candidates, the store overshoots, and only the cgroup-pressure tiers bound it | nothing until memory pressure: more `emergency` evictions, then an OOM restart (a crash, not a handover) | no alert on the paged share; column sizes only in a log line until T47 | A-1, F-125, F-145 |
| FM-2 | Memory | per-card state grows with the card count flat (tracker capacity, never-evicted maps) | working set plateaus near the limit, held by `emergency` eviction; users see nothing unless it OOMs | memory alerts at the limit only | F-100, F-124, U-7 |
| FM-3 | Eviction → re-adoption | an evicted token trades again and is rebuilt from one fill; the counter rebuild is raise-only, per request, and gives up on some mints | a once-large token shows a handful of trades, near-zero volume, ATH = current MC; an evicted token's page shows no market data at all | no (T49 in PR) | F-122, F-132, F-147 |
| FM-4 | Multi-writer card fields | a stale clone commits an older price group, holder count or badge over a newer one | a price or MC that steps back with a later "last trade" time; corrects on the next trade, stays for an idle token | no (T50 in PR) | F-126 |
| FM-5 | Card vs ClickHouse | the card and `pulse.trades` diverge (re-adoption, double-apply, replay skip, windows) | the card is internally consistent; only a ClickHouse comparison shows it | no check exists | F-127, F-155, A-5 |
| FM-6 | Holder counts | the live ledger and the durable holder book disagree | holder count on a card differs from another source; which is right is unknown | compare-only counter, no alert | F-123 |
| FM-7 | Graduation target | a second pool becomes the market | the card's DEX badge flips when the reconciler re-points it; `pulse.graduations` keeps the wrong target forever | T41 counts corrections; no durable fix | F-139, A-7 |
| FM-8 | Column indexes | a sort value changes without a re-key (dust trades); the old entry becomes a ghost | none on the served page (it dedups); ghosts pin their cards against eviction and inflate the only size signal | no (T51 in PR); rebuilt only at boot | F-145, A-9 |
| FM-9 | Redis mirror | Redis fills (`noeviction`); a failed flush stops the HDEL drain, so it cannot shrink | snapshot writes fail, then the leader lock, handover record, fence and pub/sub writes fail: broken deploys, possibly stalled live delivery | `RedisOOMRejections`, `IndexerSnapshotFlushFailing` fire; the self-sustaining state is not detected | F-148, fix-02 |
| FM-10 | Redis process | Redis is OOM-killed (fork COW + buffers above `maxmemory`) | up to 15 min of keys lost, leader lock and every subscriber dropped at once | pod restart only | F-150 |
| FM-11 | Restart replay | trades with an empty `creator` (every venue but the pump.fun curve) are skipped | after every deploy, PumpSwap/DAMM/DBC/LaunchLab/CPMM/Orca cards miss minutes of trades; logged as `skipped` beside "should never happen" | no | F-151, A-11 |
| FM-12 | Trade keys | two venues share an `event_index` band in one transaction | the card is right; `pulse.trades`, candles, PnL and history lose one real leg (~37/h until slot 452,000,000); heals cannot restore it | T9 counts it, but labels it a registry double-apply | F-153, F-154, A-12 |
| FM-13 | Registry dedup | the same fill delivered twice is applied twice (no signature dedup) | a card counts one trade twice; users and bots see two frames | unmeasured (T9 cannot separate it from FM-12) | F-039 |
| FM-14 | Cross-lane order | a token's router fill and plain fill are applied out of order | ~9 fills/h reach users out of order; card price and counters are protected | T3 | F-020 |
| FM-15 | Deploy handover | the lock release fails, so the new pod takes the crash path | ~38 s of no pulse instead of ~4 s | T12 / `IndexerPublishStalled` | F-146 (fixed #2911) |

---

## Phase 3 findings index (kept current; details in `FINDINGS.md`)

| ID | Sev | Status | Sub-topic | One line |
|---|---|---|---|---|
| F-100 | S3 | CONFIRMED, cause UNKNOWN | 4.1 | memory ~0.9 of the 20 GiB limit with cards flat at 600k; held by emergency eviction |
| F-122 | S3 | CONFIRMED | 4.2 | re-adopted cards come back with counters/volume/ATH at zero; big histories never rebuilt |
| F-123 | S3 | CONFIRMED, truth UNKNOWN | 4.2 | card holder count vs durable book: 39% differ >10%, compare-only |
| F-124 | S4 | CONFIRMED (code) | 4.1, 4.3 | seven registry maps never evicted (`cpmm_graduation_pools` added in `0bd5c35d0`) |
| F-125 | S3 | CONFIRMED | 4.1 | in-RAM state almost unsized (T47) |
| F-126 | S3 | CONFIRMED (code), frequency UNKNOWN | 4.2 | multi-writer card fields (price group, holders, badges) last-commit-wins, no check (T50) |
| F-127 | S3 | CONFIRMED | 4.2 | card counters/ATH never compared with ClickHouse; only a silent raise-only repair |
| F-132 | S3 | CONFIRMED | 4.2 / 4.5 | an evicted token reads back with no market data (cold card = identity only) |

| F-139 | S3 | CONFIRMED | 4.3 | ~half of DBC graduates trade on PumpSwap; `pulse.graduations` says DAMM v2 and is never corrected |
| F-145 | S3 | CONFIRMED | 4.4 | Final Stretch index: 31,025 entries for 126 cards at the 09-29 deploy (stale keys, no reverse map) |
| F-147 | S3 | CONFIRMED | 4.5 | counter rebuild gives up on some mints (15 in 2.7h, incl. a 6,370-trade one); counters stay stale |
| F-148 | S2 | CONFIRMED · mitigated live (fix-02 step 1) | 4.6 | prod Redis 97.7% full (noeviction), registry mirror 1.43 GB = 73%, cannot shrink once writes fail |
| F-149 | S3 | CONFIRMED | 4.6 | prod Redis has no password (out of scope, verified) |
| F-150 | S2 | CONFIRMED | 4.6 | prod Redis OOM-killed 2026-09-27 21:10Z (fork COW + buffers above maxmemory) |
| F-151 | S2 | CONFIRMED | 4.6 | restart replay skips every trade with an empty `creator` (all venues but the pump.fun curve): 13,679 of 19,958 rows on the 20:42Z boot |
| F-153 | S2 | CONFIRMED | 4.7 | shared event_index bands drop real trades (~37/h); the fix waits on cutover slot 452,000,000 |
| F-154 | S3 | CONFIRMED | 4.7 | T9 labels band collisions as registry double-applies; F-039 still unmeasured |
| F-155 | S4 | CONFIRMED (1 token) | 4.8 | rolling windows short of `pulse.trades` (7 trades / 1.86 SOL on the traced token) while lifetime counters agree; nothing compares them |
Items noticed but NOT findings (no defect shown) are in §10. Removed from the ledger 2026-09-30: R-006.

Carried from earlier phases and touched here: F-039 (no registry dedup, 4.7), F-020 (reorder, 4.7), F-071 (old-mint rebuilds).

---

## 10. Open unknowns

Observations that are not findings: nothing shown to be wrong yet, or the cause is not established. Each names what would settle it.

| # | What is not known | Why it could not be determined | Settle by |
|---|---|---|---|
| U-2 | the 9 `states` + 1 `cpmm_watch` snapshot flush failures and 1 fence rejection on pod `…7m87k` | not investigated per failure; Redis logged 62 `-OOM` since its 09-27 restart, which is consistent, not proven | read `IndexerSnapshotFlushFailing` history against Redis OOM times **→ ANSWERED 2026-10-03 (prod re-verification, retired F-129):** Redis OOM: pod `…7m87k` logged `snapshot: flush failed error=redis: OOM ... maxmemory` at 2026-09-28 02:40:24-25Z beside pool-book/wallet:created/blockhash OOM failures (Loki); cause is F-148/F-150. 0 flush failures and 0 fence rejections on all 16 pods since (Prometheus `max_over_time` 7d, 2026-10-03). |
| U-3 | what `st_indexer_supply_drift_total` (21,852 in 46.5h) measures and whether anything acts on it | meaning not read | Phase 4 / supply resolver study **→ ANSWERED 2026-10-03 (retired F-130): not a defect.** `st_indexer_supply_drift_total{direction,magnitude}` (`metrics.rs:10465`, d4d40dc37) counts stored post-resolution supply changes on visible cards; prod 10-03 pod `…xnq7j` (15.7h): 3,354, of which 3,253 burns (2,249 ≤ 1.0001x) and 102 mints. The residual risk is the last-write-wins supply write (`metrics.rs:10427-10445`), bounded by the 102 mint-direction counts. |
| U-4 | why 6,428 history rebuilds failed and 3,375 hit their deadline on pod `…7m87k` | F-147 covers the counter rebuild giving up; the failures of the other rebuilds are not classified | Phase 4 (F-071 slot-ordered reads) **→ ANSWERED 2026-10-03 (retired F-134):** `st_indexer_history_rebuild_total` counts only `rebuild_counters` (one lane, `trade_backfill.rs:4524-4566`), so its deadline/failed ARE the counter-rebuild failures of F-147, mechanism F-179 (CH TIMEOUT_EXCEEDED). There are no "other rebuilds". Prod 10-03 pod `…xnq7j` 15.7h: done 21,119 / deadline 1,594 / failed 535. |
| U-6 | whether gap-heal `healed` counts (e.g. `rows=1684 preexisting=1111` on 17 slots) are rows live missed | log semantics not read | Phase 1 owner |
| U-7 | whether never-shrunk tracker capacity is the F-100 memory growth | T47 first reading only (13 min: 14.6 M points, 21.1 M capacity, ~675 MB) | re-read T47 after ≥ 24h on one pod **→ ANSWERED 2026-10-03 by F-230:** partly. Tracker capacity is never shrunk and grows for the pod's life (pod `…xnq7j`: points flat ~20.9M for 12h, capacity 29.8M → 42.9M, ratio 2.05 at 15.7h; ~410 MB unused), about 20% of F-100's growth; the rest of F-100 is still unattributed. |
| U-8 | whether `active_dex_confirmed` / `migration_witnessed` being absent from the wire is intended | no consumer studied | Phase 5 / 7 |
| U-10 | how the 24h window trackers are re-primed at boot (points are not in the snapshot) | boot primer not read | Phase 4 (history reads) |
| U-11 | the Redis snapshot names the wash-filtered pair `tx_count` and the all-fill counters `all_fill_*`, the reverse of the wire; whether any reader of the raw snapshot uses the wrong one | readers of `registry:snapshot` outside the indexer not surveyed | Phase 4 / 6 |
| U-12 | the cause of F-155 (windows short of ClickHouse while lifetime counters agree) | one token traced | T51-style census for windows, or several tokens traced |
| U-13 | the F-039 double-apply rate | T9 cannot separate it from band collisions (F-154) | re-read T9 after slot 452,000,000 |
| U-14 | the F-126 stale-clone rate | needs T50 | T50 (st#2915) once live |
| U-15 | token cards differ between the old and new pod at each planned cutover: 99-123 of 180 sampled cards (`st_indexer_cutover_card_divergence` 99/115/119/123/121/107 on the 6 transferred cutovers 2026-10-01..02) | added 2026-10-03 by the prod re-verification; not attributed to F-095 or F-113, and the sample may compare cards still moving at N, so nothing is shown wrong yet (FINDINGS.md OQ-S29) | at the next cutover diff the sampled cards field by field on both pods at N (which fields, by how much, converged by N+k?) → T38 |
| U-16 | `st_indexer_card_counters_retracted_total{reason="writer_dropped"}` = 1,105,833 in 24 h (vs `abandoned` 1,632) on prod `1fbc17121` (batch 02, 2026-10-23): overlay fills past the writer frontier + 60 s that never committed (`exact_counters.rs:29-35`, `expire_through` `:3469`). Dust fills (no row) are a legitimate source, but ~1.1 M/day (~5 % of fills) is unverified | the issue 1 owner splits the reason by store-rule outcome (dust vs gate/door drop of a live row) | a `kind` label or a one-hour sample of dropped keys against `pulse.trades` |
| U-17 | T17 `gap_replay` over-counts at deploy boundaries: the deploy-boundary force-heal queues the boot band while stream A's from_slot replay delivers it; each of 3 retried attempts (~37k rows) is counted at hand-off and then dropped by the writer's boot-band probe (T13 62,638/24 h; F-045 prod check 2026-10-23). Also ~3 GB/day of replay stream bytes for nothing | count T17 from the writer's post-probe accepted set (or `chunk_durable`'s `landed_new`) and skip the force-heal of the band the replay already covers | a counter change PR, measured against T13 after a deploy |
| U-18 | block-walk retry loop: two chunks (460001452-460001468, 460012878-460012897) re-walked every ~30 min for ~20 h on pod npzd2 (`chunk did not heal … not in pulse.trades (refused or shed by the old-partition lane)`, 80 lines/24 h), ~3.9k T17 block_walk rows/day; pod 7qtp9 loops 441742187-441742250 on `writer barrier … not answered`; gap queue 1,444 slots / 4 ranges, results 24 h failed 207 / parked 137 / healed 49 (batch 02, 2026-10-23) | why the writer confirms rows that never land (old-partition shed?) and whether the chunk should park after N retries | one chunk traced writer → `pulse.trades` |
| U-19 | J7 reports still-buffered rows as `missing_rows` (all 9 flagged rows in the 10-22/10-23 passes drained `handed=0` after `writer barrier … still buffered`), so `missing_rows` > 0 is not loss until the re-ingest reports `handed` > 0; and `restart gap monitor: watermark read failed … TOO_MANY_SIMULTANEOUS_QUERIES (56/56)` at boot 08:20:58Z on pod 7qtp9 (batch 02, 2026-10-23) | wait for the writer barrier before counting, or report `missing_after_barrier`; the boot watermark read needs a retry | log fields on the next J7 passes |
| U-20 | Whether the durable trust pass's `trusted` verdict (62% of books, 7 d to 10-25) means the book is correct | F-211 found complete books summing above supply; the verdict checks completeness and epoch, not balances against chain | TRE-8130: sample `trusted` books against chain `getTokenAccountsByOwner` / supply before any flip to `on` · **2026-10-26:** F-211 re-check 14/200 over supply, 136/200 owners off > 10 %; still not proven. And moot for dev%: the lane asks 167 times/day (F-231), so no flip to `on` is planned for dev%; the question moves to holder count under ledger v2 |

Answered during the phase and kept for the record: U-1 → F-145 (Final Stretch ghosts); U-5 → `anchor_migration` re-keys, not a
defect; U-9 → F-146 (lock release, fixed #2911). **2026-10-03 (prod re-verification of `200010ba4`):** U-2 → Redis OOM (F-148/F-150); U-3 → not a defect; U-4 → F-147/F-179 (the counter rebuild is the only rebuild); U-7 → F-230 (tracker capacity never shrunk, ~20% of F-100). Rows kept above with their answers.

---

## 11. WHAT THIS DESIGN ASSUMES

The invariants the state layer relies on that can silently stop being true. Phase 10 is built from this table.

| # | Assumption | What breaks it silently | Evidence so far |
|---|---|---|---|
| A-1 | **The paged set stays well below `CARD_STORE_MAX`.** Cards on any column are never evicted (`collect_coldest_offpage`, `registry/mod.rs:23134-23147`), so the budget evictor can only choose among off-page cards. | Launch volume growth, or a column that grows (a longer page age than 7 days, a bigger final-stretch band). Once paged ≥ 600k the evictor finds no candidates, the store grows past its budget, and only the cgroup-pressure tiers (then an OOM) bound it. No alert: the column sizes are only in a log line (F-125). | paged = 381k at 09-28 13:08Z → **397k at 09-29 15:23Z** (`new` 323,402 → 324,614, `final_stretch` 12,092 → **28,775**, `migrated` 45,955 → 44,019), i.e. 63% → 66% of the cap in 26h. The `final_stretch` growth is ghosts (F-145), which also count as paged. |
| A-2 | **Memory is bounded by the card count.** | Per-card state that grows without the card count (tracker capacity, never-evicted maps): F-100, F-124. | working set ~18.3 GB with cards flat at 600k; emergency tier active |
| A-3 | **An evicted card that returns can be rebuilt.** Eviction is called "durability-safe" (`memory_budget.rs` module doc: "the cost of a too-aggressive shed is re-enrichment, never data loss"). | Identity comes back from `pulse.token_card`; market history (counters, volume, ATH) does not, and the 60-tx RPC backfill cannot rebuild a large history. | F-122: 5 of 6 still-resident re-adoptions at `tx_count = 1` after 1.5-2.5h |
| A-4 | **Unprotected card fields self-heal on the next trade** (`registry/mod.rs:11489`). | A token that does not trade again keeps whatever a stale clone left (price group, holder counts). | F-126; T50 proposed, not measured |
| A-5 | **The card agrees with ClickHouse because both are fed the same fills.** | Anything that changes one and not the other: eviction and re-adoption (F-122), a registry double-apply (F-039), a stale clone (F-126). Only a raise-only repair exists and it reports nothing (F-127). | F-122 sample |
| A-6 | **Genuine graduations are final.** | A false DBC graduation is reversed by `un_migrate_dbc` by design; an evicted graduate returns as a thin card (F-122). | code |
| A-7 | **A graduation's recorded target is where the token trades.** | A second pool (e.g. a PumpSwap pool on a DBC token) becomes the market; the card follows the largest vault, the durable row does not. | F-139: 193 of 400 DBC graduates in 3h |
| A-8 | **The curve phase tracks the bonding %.** | Any writer other than a trade that moves the % (SOL repricing, restores, supply fixes). | not observed: 0 of 600 served cards; the unserved index is unreadable |
| A-9 | **A column index entry's key equals its card's current sort value** (every move removes `(current value, mint)`). | Any writer that changes the sort value without re-keying (dust trades on the %, F-145). No reverse map, no check, rebuilt only at boot. | F-145: 31,025 vs 126 |
| A-10 | **The registry mirror fits in Redis.** It mirrors all 600k cards (+ ledgers) into a shared `noeviction` Redis with no TTL. | Card size growth, a larger `CARD_STORE_MAX`, the ledger growing, other keys growing: a full Redis refuses the lock, fence, handover and pub/sub writes. | F-148: 0.80 → 0.977 of 1.95 GB in 7 days |
| A-11 | **A restart replay re-applies every missed trade to the cards.** | Any row field the replay's parse needs but a decoder leaves empty (`creator`). | F-151: 13,679 of 19,958 skipped |
| A-12 | **A `(slot, signature, event_index)` key identifies one trade.** | Two venues numbering into the same band in one transaction (router/multi-hop): the writer keeps one and drops a real trade. | F-153: ~37/h until the band cutover |
| A-13 | **There is one writer.** The leader lock plus the Lua write fence mean only the leader writes the snapshot. | The lock lives in the same Redis as the mirror: a full Redis (F-148) or an OOM-killed Redis (F-150) takes the lock with it; a failed release turns a planned deploy into a crash boot (F-146). | fence rejections 1 / 0 per pod; F-146 fixed in #2911 |
| A-14 | **Boot finishes before users notice.** | Planned deploy: holds (pre-boot 73 s as standby, freeze 3.6 s, gap 0 on 2026-09-29 20:42Z). Crash: frontier resume, and every non-pump.fun-curve card misses the replay window (A-11). A larger card store makes the 16 s + 27 s Redis hydrate longer. | §6.3 |
| A-15 | **Reconcilers never race live apply in a way that matters.** | The commit door merges only some field groups (A-4); the venue reconciler re-points by largest vault and can flip a card (F-139); the holder reconciler compares but never heals (F-123). | F-126, F-139, F-123 |
| A-16 | **The Redis snapshot is a faithful copy of RAM.** | Holds field for field on the traced card (§8), but it is per-card, not a point-in-time cut, it stops being written when Redis is full (F-148), and its counter names are the reverse of the wire (U-11). | §8 |
| A-17 | **Volume stays within the caps.** | The card store is at its 600k cap from the first hour; ~2,700 cards/h are budget-evicted and ~4,300/day come back thin; a busier market shortens every card's residency. | §5.1, F-122 |
| A-18 | **What is lost at eviction is re-derivable.** | Identity is (`pulse.token_card`); market history, ATH and windows are not, and the rebuild that should re-derive counters gives up on some mints (F-147) and never touches windows (F-155). | F-122, F-147, F-155 |
