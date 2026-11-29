# Phase 3: boards, lab and flags: code trace

Read-only code research at commit `7541a10fc9` (read through git objects, no checkout, no pull, no production access). It closes three evidence gaps left by Phase 2: where Pulse, Discover and ranking data come from (Gap 1), what the lab database and any backtesting feature do (Gap 2), and which environment flags switch ClickHouse read paths (Gap 3).

Marks: facts carry `file:line`. Anything I could not read to the bottom is marked INFERRED. No schema changes are proposed.

Contents: Gap 1 (boards and rankings), Gap 2 (lab and backtesting), Gap 3 (flags). Each section ends with "Could not determine".

## Gap 1: Pulse boards, Discover, trending and rankings: the complete execution path

All lines are at commit `7541a10fc9` (read through git objects only). Paths are under `crates/st-indexer/src/` unless a crate is named. "RAM" means the in-process `TokenRegistry` (`registry/mod.rs`). No production access was used.

### 1.0 Answer in short

- Every Pulse board and every Discover board is computed from RAM only. The request handler never opens a ClickHouse, Redis or Postgres connection. Evidence: `http_server.rs` has no `sqlx`, `redis::` or `ConnectionManager` use in the handler range 1-12000, and the page functions in `registry/mod.rs:36824-38700` only read `DashMap` and `BTreeMap` structures behind locks.
- The routes that sit NEXT to the boards on the same router do read ClickHouse: `/search` (cold fallback), `/pulse/token/{mint}` (cold mint), `/pulse/token/{mint}/pools` (always), `POST /pulse/tokens` (cold mints). They are in the verdict table in 1.6.
- The boards have a hidden ClickHouse cost. A token's board fields (volume windows, lifetime counters, ATH, sniper/bundler/insider %, Dex Paid, holders, pro traders, metadata) are kept correct by boot and background reads. Section 1.4 names the shape id for each.
- No ranking or trending result is persisted in ClickHouse, Redis or Postgres. The only persisted ranking is the KOL wallet leaderboard (Redis keys `kols:leaderboard:*`), which ranks wallets, not tokens (1.5).
- Phase 2's inference "no ClickHouse on the board path" is confirmed for the five Pulse and Discover board families. It was too broad for the whole token surface.

### 1.1 Routes, rooms and what each reads

Route table: `http_server.rs:12275-12286` (inside `build_router`, `http_server.rs:12273`).

| Route | Handler (file:line) | Page function that builds it | Data structures read |
|---|---|---|---|
| `GET /pulse/new` | `handle_new` `http_server.rs:523` | canonical request: `board_page` `:424` (published board, in RAM); else `page_new_fresh_filtered` `registry/mod.rs:36824` | `new_by_recency` (BTreeMap keyed `(created_at_ts, mint)`), `by_mint` DashMap |
| `GET /pulse/final_stretch` | `handle_final_stretch` `:567` | `board_page`, else `page_about_to_migrate_filtered` `registry/mod.rs:37038` | `new_by_recency` (on-curve below 75%) plus `final_stretch_by_progress` (BTreeMap keyed `(bcurve_pct, mint)`), `by_mint` |
| `GET /pulse/migrated` | `handle_migrated` `:618` | `board_page`, else `page_migrated_served_filtered` `registry/mod.rs:37741`; window start `migrated_since` `:612` | `migrated_by_recency` (BTreeMap keyed `(migrated_at_ts, mint)`), `by_mint` |
| `GET /discover/top` | `handle_discover_top` `:799` | `discover_page` `:709` then `page_board_filtered` `registry/mod.rs:38402` (cached) or `rank_board_filtered` `registry/mod.rs:38456` (on demand) | `top_boards` (RAM, rebuilt each second), else `by_mint` plus `windows` (per-mint `WindowTracker`) |
| `GET /discover/trending` | `:816` | same | same |
| `GET /discover/early` | `:842` | same | same |
| `GET /discover/surging` | `:869` | same | same |
| `GET /discover/dex_screener` | `:896` | same, plus `is_dex_screener_eligible` `registry/mod.rs:38606` (a fresh Dex Paid proof on the card) | same |
| WebSocket `/pulse` and `/pulse/ready` | `st-ws-server/src/main.rs:824-825`, `pulse_route.rs` | none: relays the Redis pub/sub channel `board:pulse` (`st-common/src/board_contract.rs:37`) published by the indexer's BoardPublisher | the relay's in-RAM bounded ring of `board_tick` frames plus the last snapshot (`st-ws/src/pulse_relay.rs:11-20`) |
| BoardPublisher (producer of `board:pulse`) | `board_publisher.rs:532-538` | calls the SAME page functions: `page_new_fresh_in_sources`, `page_about_to_migrate_in_sources`, `page_migrated_served` | RAM; window `DEFAULT_WINDOW` = 100 ms (`board_publisher.rs:76`); `BOARD_CAP` = 60 per table, `MAX_CARDS` = 180 (`board_contract.rs:39,43`) |
| WebSocket `/ws` rooms (per token, per user) | `st-ws-server/src/main.rs:879`, `ws_route.rs` | none: Redis fan-out bridge (`redis_bridge.rs`); no `clickhouse`, `sqlx` or `.query(` found in `st-ws-server/src` or `st-ws/src` | Redis |
| WS candles resync lane | `st-ws-server/src/resync.rs:271-284` | HTTP GET to `st-indexerd` `/terminal/{mint}/candles` | ClickHouse, through the indexer (a chart read, not a board read) |
| WS search lane | `st-ws-server/src/search_lane.rs:1-60` | forwards to `GET /search` verbatim | same as `/search` below |
| st-api | no route for pulse, discover, trending or token rankings (`git grep` of `.route(` in `st-api/src` for pulse, discover, trending, rank, leaderboard, board: only the KOL, `/x/top-subscriptions` and telemetry routes) | n/a | n/a |

Two flags choose between the published board and the registry scan for the three Pulse columns:

- `ST_BOARD_PAGES` (default off in code, `http_server.rs:12003-12005`). The manifest pins it to `1` (`k8s/frankfurt/apps/st-indexerd.yaml:213`). A request is "canonical" when it has no `source`, no `since_ts`, no row filter, no developer blacklist, and `limit <= 60` (`is_canonical_board_request`, `http_server.rs:415`). Canonical requests read the published board in RAM (`s.board.current()`). Everything else takes the registry page function.
- A row filter (`?kw=`, `?mcap_min=` and the other `PulseFilter` fields, `pulse_filter.rs:198-232`) scans the whole index under a 4-permit semaphore (`FILTERED_SCAN_PERMITS`, `http_server.rs:388`). A filtered or venue-filtered Discover read ranks on demand under a 2-permit semaphore (`DISCOVER_RANK_PERMITS`, `http_server.rs:683`) and is refused with 503 after 2 s when busy. Both run on the blocking pool and use only RAM.

Side effect of serving: `served_page` (`http_server.rs:467`) calls `registry.note_served_visible(...)` (`registry/mod.rs:38692`). That records the mints just served in a queue (cap 1,024, TTL 90 s: `registry/mod.rs:2793,2798`) so background workers prioritize what users see. It also notes the mint for the data-quality ATH lane (1.4). So serving a board is not free of ClickHouse cost, but the read happens later and elsewhere.

### 1.2 What the page functions sort and filter on (all `TokenState` fields in RAM)

| Surface | Order | Gates and filters (in code order) | Where |
|---|---|---|---|
| New | `created_at` newest first. A reserved floor of the newest non-pump launchpad creates is merged in (merged view only) | venue (`?source=`), `launchpad_quality_ok` (merged view), metadata servable (non-pump needs name and ticker), adopted-age proven (`creation_age_proven`), opt-in age cap `ST_NEW_MAX_AGE_SECS` (default uncapped), row filters. Unfiltered scan stops after `FILTER_SCAN_CAP` = 30,000 index entries (`registry/mod.rs:36715`) | `registry/mod.rs:36824` |
| About to Migrate (`final_stretch`) | bonding-curve % descending, tie-break buys | venue, "has a bonding curve", never a Migrated card, wash/bot copycat gate, row filters, graduation ceiling `pct < 99.99`. The quality floor and liveness gate were removed from this read for the field test (comment `registry/mod.rs:37038-37090`) | `registry/mod.rs:37038-37740`, with a running-floor prune |
| Migrated | `migrated_at` newest first | proven graduation instants only, since-window (default last 24 h; 7-day floor; 7 days when a venue or row filter is set: `http_server.rs:612-615`), row filters | `registry/mod.rs:37741` |
| Discover Top, Trending, Early, Surging, DEX Screener | blended score, per tab weights (`discover.rs:77-140`) | candidate: last trade within 24 h (`CANDIDATE_MAX_AGE_SECS` = 86,400, `discover.rs:263`); `launchpad_quality_ok` wash gate; metadata servable; per window (1m, 5m, 30m, 1h) activity: `txns > 0`; hard gates liquidity at least 1.0 SOL (`discover.rs:150`) and top-10 holders at most 90% (`discover.rs:161`); soft penalties on top10, dev, bundler, sniper, insider % (`discover.rs:171-175`); credibility boost for a verified Dex Paid proof and social links (`discover.rs:180-185`); pump.fun boost 1.15 (`DISCOVER_PUMP_BOOST`, `discover.rs:237-246`); Early needs age at most 900 s and on-curve (`discover.rs:145`); DEX Screener needs migrated plus a fresh Dex Paid proof | `registry/mod.rs:38017-38300` (`recompute_top_boards`, `discover_score_inputs`) |

Score inputs per card and window come from the per-mint `WindowTracker` (`window_ring.rs`): `vol_sol`, transaction count, net buy volume, price change. Plus card fields `last_trade_at`, liquidity, `tier2.top10_pct`, `dev_pct`, `bundler_pct`, `sniper_pct`, `insider_pct`, `phase`, `twitter`, `website`, `telegram` (`registry/mod.rs:38169-38226`).

Cadence: the ranker task recomputes all five boards for four windows once per second (`RANKER_INTERVAL` = 1 s, `discover.rs:188`; `start_discover_ranker` `discover.rs:680`). The board holds the top 200 (`TOP_BOARD_SIZE`, `discover.rs:259`). The search index is rebuilt from a full `by_mint` scan every 30th tick (`SEARCH_REBUILD_EVERY_TICKS`, default 30, `discover.rs:201-210`; not pinned in the manifest).

User row filter fields (`pulse_filter.rs:198-232`): keywords, quote class, hide migrated, hide pre-migrated, Dex Paid, social flags, pump live, mayhem, age, top10, dev, snipers, insiders, bundlers, holders, pro traders, dev migrations, dev created, liquidity, volume, market cap, bonding curve %, fees, txns, buys, sells, Twitter followers. All are card fields in RAM.

### 1.3 How a token enters and leaves the registry

Entry (INFERRED where marked, from the cited comments and signatures):

1. Redis snapshot restore at boot: the hash `registry:snapshot` (field = mint, value = gzipped JSON of the card) is paged back with `HSCAN` before the live subscription starts (`persistence/snapshot.rs:1-30`, `SNAPSHOT_HASH` `:73`). The snapshot is written about once per second (`snapshot.rs:1-6`). Sibling hashes: `registry:ledger`, `registry:meta`, `registry:closed_mints` (`snapshot.rs:79-82`, `:815`).
2. ClickHouse boot enrichment of restored cards: `token_card` hydrate (shape TOKEN_CARD_HYDRATE), known-mints seed, pool-inventory seed, window backfill, restart replay (1.4).
3. Live create events: `handle_create*` (`registry/mod.rs:16249-16295`).
4. Live trades for an unknown mint: `handle_trade` (`registry/mod.rs:18310`) creates a "trade-adopted" card. The dust gate says a first-sighting dust trade "must not spawn a card" (`registry/mod.rs:18401`), which implies a normal first-sighting trade does (INFERRED). Comments at `:7382`, `:16783`, `:17343` call these "trade-adopted shells".
5. Pool-init and graduation adoption arms: `adopt_native_birth` `:25089`, `adopt_pumpswap_graduate` `:25481`, `adopt_quote_asset` `:25968`, `adopt_discovered_cpmm_graduation_pool` `:26519`.
6. NOT an entry: opening a cold token. `TokenState::adopt_shell` (`registry/mod.rs:7740-7751`) is "a local trade-backfill candidate, never inserted into the registry". The cold card (`search_ch::cold_card_for_mint`) does not write the registry (no `registry.restore/insert/handle_` call in `search_ch.rs` near `:2626-2700`). Opening a cold token only marks terminal interest (`http_server.rs:8149`; `terminal/interest.rs:1-30`, TTL 600 s, cap 4,096), which starts a history walk.

Exit, in three layers:

| Layer | What it removes | Trigger and cadence | Env name and default | File:line |
|---|---|---|---|---|
| Page-index age sweep | the mint from `new_by_recency`, `final_stretch_by_progress`, `migrated_by_recency`. It STAYS in `by_mint` and keeps taking trades | every 30 s holder-reconciler sweep; age 7 days (`created_at` for on-curve, `migrated_at` for migrated) | none (const `TRENCH_MAX_AGE_SECS` = 7 d) | `registry/mod.rs:2678`, `:36531`; sweep `holder_reconciler.rs:63,577` |
| Dead or weird sweep | same three indexes, broadcasts `Evict` | same sweep | `STALE_EVICTOR_ENABLED`, default OFF; not pinned | `holder_reconciler.rs:523`; `registry/mod.rs:36611` |
| Cold prune | the card from `by_mint` plus its window, holder and signal side cars; queues a Redis `HDEL` of the snapshot field | same sweep; only cards off every column AND idle longer than `COLD_CARD_TTL_SECS` = 3,600 s (shortened under memory pressure by `scaled_cold_ttl_secs`) | `CARD_PRUNE_MAX_PER_PASS`, default 50,000 (clamp 5,000 to 1,000,000); not pinned | `holder_reconciler.rs:70,615,633`; `registry/mod.rs:38865`, `:9131-9133`, `:9203` |
| Budget evict | coldest off-page cards when `by_mint` exceeds the budget; idle floor 300 s | same sweep | `CARD_STORE_MAX` default 600,000 (clamp 100,000 to 5,000,000); `CARD_EVICT_BATCH` default 4,000 (500 to 50,000); not pinned | `registry/mod.rs:38885`, `:9109`, `:9186`; `holder_reconciler.rs:78,660` |
| Evicted queue | mints waiting for the snapshot `HDEL` | snapshot task, every second | `EVICTED_QUEUE_CAP` default 200,000; not pinned | `registry/mod.rs:9072-9085` |
| Evicted-market memory (DLMM guard) | remembers evicted markets so a pool init is not mistaken for a birth | seeded at boot from `pulse.pools` | `DLMM_EVICTED_MARKET_MEMORY` (name `EVICTED_MARKET_MEMORY_ENV`); cap `EVICTED_MARKETS_CAP` = 800,000 | `registry/evicted_markets.rs:60-73`; `st-indexerd.rs:7670-7671,8010-8025` |

How many tokens are held: the code bounds the store at `CARD_STORE_MAX` = 600,000 cards by default (`registry/mod.rs:9109`). Figures recorded in code comments (measured by the authors, not by me): on 2026-09-22 production held 600,041 cards, and 89,223 distinct mints had traded in the last 24 h (`registry/mod.rs:9406-9423`, `:47100`); the three board indexes held 298,964 (New) + 3,339 (Final Stretch) + 47,769 (Migrated) = 350,072 entries (`registry/mod.rs:47094-47097`); the 2026-08-11 incident store reached 747,000 cards (`registry/mod.rs:9095`). The running value now is not knowable from code. Window trackers are primed only for cards that exist (`st-indexerd.rs:8044-8062`).

What happens to a token whose card was evicted:

- It leaves every board as soon as its card leaves the indexes (age, dead/weird) or `by_mint` (cold prune, budget).
- It can come back only through a new live event: a trade, create, pool init or graduation for that mint creates a new card. A new trade-adopted card has `created_at` = the first activity we saw, so the adopted-age gate (`ADOPTED_AGE_ANCHOR`, default on, not pinned) keeps it off New until one `getSignaturesForAddress` call proves the age (`adopted_age_anchor.rs:1-80`; `registry/mod.rs:8602`). That lane is RPC, not ClickHouse.
- Re-adoption triggers these ClickHouse reads (per Phase 2 inventory, function names re-checked):
  - exact-counter base read for the card: shape CARD_BASE, one `pulse.mint_daily` aggregate per mint (`mint_daily.rs:3789`, `registry/exact_counters.rs:5094`, 20 reads/s default `:387`). Without it the card's lifetime counters restart at zero (comment `registry/mod.rs:9089-9100`, incident 2026-08-11).
  - the sticky merge of `pulse.token_card` when the card is imaged again, so a thin re-adopted card does not overwrite the durable row (`token_card_sticky.rs:1-45`; a primary-key read of up to 128 mints per batch).
  - cohort backfill for sniper, bundler, insider % (shape COHORT_BACKFILL, `cohort_backfill.rs`).
  - ATH seed at the tail of every counter rebuild (shape ATH_SEED, `trade_backfill.rs:3950`).
  - Dex Paid lookup for cards on open pages (DEX_CHECKED_LOOKUP, `registry_dex_paid.rs:1748`).
  - the data-quality ATH lane for every card served on a page (`fanout/data_quality.rs:1785`).
- A restart cannot bring an evicted card back from ClickHouse alone. `hydrate_durable_card` is fill-only and "non-resurrecting": it only enriches cards that already exist (`registry/mod.rs:39238`, per Phase 2).
- With no Redis snapshot (cold start) the window backfill and the restart replay are skipped: "no snapshot slot (cold start); ClickHouse restart-backfill skipped" (`st-indexerd.rs:8128-8129`). INFERRED: after such a start the boards fill only from live events.

### 1.4 Background ClickHouse reads that exist to keep board fields correct

Phase 2 shape ids; the code references are the ones Phase 2 recorded, with the function names re-found at `7541a10fc9` (`persistence/clickhouse.rs:18203,18406,18499,18563,18825,18940`; `registry_dex_paid.rs:1642,1748`; `trade_backfill.rs:2223,3766,3950,4744`; `mint_daily.rs:376,3789,3912,3971`; `fanout/data_quality.rs:1785`; `registry/exact_counters.rs:5094,5167`).

| Board field(s) that depend on it | Job and trigger | Shape id | Table read | Cadence or volume (Phase 2 / Phase 1) | Env gate (manifest) |
|---|---|---|---|---|---|
| Volume 5m, 1h, 6h, 24h; buy/sell counts; 6h and 24h price change (and so every Discover score) | boot window backfill, only when a Redis snapshot slot exists (`st-indexerd.rs:8044-8075`) | WINDOW_BACKFILL | `pulse.trades` (or `trades_recent`) last 24 h, 30,000-slot chunks (`CH_BOOT_CHUNK_SLOTS`) | once per boot, about 13 M rows per chunk | `CH_TRADES_RECENT_READ=0` (`st-indexerd.yaml:906`): reads `pulse.trades` |
| Lifetime tx, buy, sell counts, volume, fees | exact counters base read per card appearance; bulk at boot | CARD_BASE, CARD_BASE_BULK | `pulse.mint_daily` | CARD_BASE 38,422 calls/d, 27.8 GB/d; CARD_BASE_BULK 39 calls/d, 79.9 GB/d, 18.0 M rows/call | `CH_MINT_DAILY_READ=1`, `CH_MINT_DAILY_MV=1` |
| Same counters, rebuilt after a walk | counter rebuild after coverage queue settle, walk settle, history heal, gap heal | MINT_DAILY_COUNTERS (rollup), COUNTERS_SPLIT and COUNTERS_REBUILD (raw) | `pulse.mint_daily`, `pulse.trades` | MINT_DAILY_COUNTERS 106,477 calls/d; COUNTERS_SPLIT 158 calls/d, 376.1 GB/d | `CH_MINT_DAILY_READ`, `CH_ZERO_AUTHORITATIVE=1` |
| ATH market cap and ATH price (Discover rows, Pulse cells) | ATH seed at the tail of every counter rebuild; ATH candle floor drain (5 s, 500 mints); data-quality ATH lane (60 s, 500 mints, 5 s deadline) | ATH_SEED, ATH_CANDLE_FLOOR, ATH_DAILY_HIGH_READ | `pulse.mint_price_summary`, `pulse.mint_daily.high`, raw `pulse.trades`, `pulse.candles_1m`, `pulse.candles_usd_1m` | ATH_SEED `pulse.trades` 5,777 calls/d, 5,001 GB/d; `pulse.candles_1m` 49,662 calls/d, 1,564 GB/d | `TERMINAL_ATH_SUMMARY_READ=1`, `CH_BOUND_ATH=1` |
| Boot restore of metadata, image, socials, supply, Dex Paid flag, pool fee | boot token_card hydrate (`st-indexerd.rs:7945-7971`) | TOKEN_CARD_HYDRATE | `pulse.token_card` full scan (6.46 M rows, 1.8 GB) | once per boot and per standby takeover | `TOKEN_CARD_WRITER` default on, not pinned |
| "Has this mint existed" guard for every birth lane | boot known-mints seed (`st-indexerd.rs:7786-7804`) | KNOWN_MINTS_SEED | `pulse.creates`, `pulse.creates_provisional`, `pulse.token_card` | once per boot, about 7 M rows | none |
| DLMM market-before-birth guard | boot pool-inventory seed | POOL_INVENTORY_SEED | `pulse.pools` (28 days) | once per boot | `DLMM_EVICTED_MARKET_MEMORY` |
| Sniper %, bundler %, insider % (cohorts) | cohort backfill sweep every 30 s over the visible window (about 120 per column), reload pool 50 per sweep | COHORT_BACKFILL, COHORT_BIRTH | `pulse.cohorts`, `pulse.token_card`, `pulse.mint_daily`, `pulse.trades_marks`, `pulse.trades` | `pulse.cohorts` 39,947 calls/d, 36.2 GB/d | `COHORT_*` (Gap 3, section 3.1, group C) |
| Insider %, bundler %, funding column | insider reconciler sweep every 30 s, 30 mints per sweep | INSIDER_GRAPH | `pulse.wallet_links` | 8,689 calls/d, 38.5 GB/d; boot warm load `FINAL ... LIMIT 50000` | none |
| Dex Paid badge | sweep every 60 s (`DEX_PAID_SWEEP_SECS`), at most 128 mints per lookup; boot seed | DEX_CHECKED_SEED, DEX_CHECKED_LOOKUP | `pulse.dex_checked` | DEX_CHECKED_LOOKUP 1,434 calls/d, 32.3 GB/d, 424,579 rows/call | none |
| Pro Traders count, smart-trader % | pro trader reconciler: router lane hydrate every 6 h (`PRO_TRADER_REFRESH_SECS` = 21,600) | PRO_TRADER | `pulse.trader_pnl_daily` (rollup), raw `pulse.trades` fallback | 5 calls/d, 46.4 GB/d, 174 M rows/call | `PRO_TRADER_P1_FROM_ROLLUP=1` |
| Dev %, dev launched/migrated | dev ratio worker (boot seed and tail only; sweep and fast lane are dead code at this commit, Phase 2) | DEV_RATIO, DEV_LIFETIME | `pulse.creates` | boot seed full `pulse.creates` scan | `DEV_LIFETIME_ENABLED=off` |
| Holders count and top-10 % | holder reconciler reads RPC (`getProgramAccounts`), not ClickHouse, while `HOLDER_HYDRATE=0` and `HOLDER_DURABLE_TRUST=off`. With hydrate on it would read `pulse.holder_state` and `pulse.holder_book_meta` at boot | HOLDER_STATE_OWNERS, HOLDER_BOOK | `pulse.holder_state`, `pulse.holder_book_meta` | none while off | `HOLDER_HYDRATE=0` (`st-indexerd.yaml:495`), `HOLDER_DURABLE_TRUST=off` (`:569`) |
| History complete and "since" labels | coverage loop and coverage reads | COVERAGE_LOOKUP | `pulse.coverage`, `pulse.mint_daily`, raw `pulse.trades` | `pulse.trades` 304 calls/d, 421.4 GB/d; `pulse.coverage` 27,851 calls/d | `CH_BOUND_COVERAGE=1` |
| Card price for an unpriced card | bootstrap price during counter rebuild; DBC reserve heal every 600 s, 200 cards | RESERVES_LOOKUP | `pulse.trades` | 77 calls/d, 79.4 GB/d | none |
| Lifetime counters and card state after a restart | restart replay of trades since `last_snapshot_slot` (`st-indexerd.rs:8076-8135`) | TRADES_RECENT_SLOTS (and gap heal reads) | `pulse.trades` (or `trades_recent`) | once per boot | `CH_TRADES_RECENT_READ=0` |
| Metadata name, image, socials (board "servable" gate) | metadata and supply enrichers (RPC and CDN); durable `token_card` write | TOKEN_CARD_BACKFILL (one-shot) | `pulse.token_card`, `pulse.creates`, `wt.token_identity`, `pulse.graduations` | leader only, resumable ledger | `TOKEN_CARD_BACKFILL` default on |

Request-time coupling: a page served on `Surface::Http` enrolls its mints for the data-quality ATH lane (`fanout/data_quality.rs:775-776` `note_ath_wanted`, called at `:878`), and `note_terminal_open` joins an opened token to the Dex Paid sweep (`http_server.rs:8132`). Neither read happens on the request path. Both read later in the background.

Terminal room pre-warm (a second hidden cost that follows the boards). `terminal/prewarm.rs:1-60` keeps a live room open for every token a user could click: the visible set of the Trenches columns and the top 120 rows of each of the five Discover boards (`TERMINAL_PREWARM_PER_BOARD` default 120, `prewarm.rs:39`), up to `TERMINAL_MAX_ROOMS` = 2,000 pre-warm rooms (`prewarm.rs:29,102`), at most `TERMINAL_PREWARM_BUDGET` = 32 new rooms per 1 s tick (`prewarm.rs:31,41`). The source comment says a room that is not warm makes the click "pay the ~1s ClickHouse refine" (`prewarm.rs:34-36`). Started only when `TERMINAL_ROOMS` is on (default on: `st-indexerd.rs:26147`; not pinned in the manifest). The room activation reads (chart seed `TERMINAL_ROOM_SEED` default on `terminal/room_seed.rs:65`; candle ring hydrate `TERMINAL_CANDLE_RING_HYDRATE` default on `terminal/ring_hydrate.rs:197`) are chart and tape reads, not board reads, and are not tagged with a shape id inside `rooms.rs`. So the board drives roughly 600 token rooms (5 boards x 120, overlapping) plus the Trenches visible set into room reads. INFERRED: the per-room read mix; it was not traced.

### 1.5 Is any ranking persisted?

| Candidate | Persisted? | Evidence |
|---|---|---|
| Pulse boards (New, About to Migrate, Migrated) | no. Rebuilt from RAM on each request or each 100 ms publisher window. Published as a Redis pub/sub message (`PUBLISH board:pulse`), which stores nothing | `board_publisher.rs:1888` (`.publish(CHANNEL, frame)`), `board_contract.rs:37` |
| Discover boards (5 tabs x 4 windows x top 200) | no. `top_boards` is an in-process `RwLock` rebuilt every second | `registry/mod.rs:38017-38110,38402-38430`, `discover.rs:188,259` |
| Token search index | no. In-process snapshot, rebuilt every 30 ticks | `discover.rs:201-232`, `registry/mod.rs:38259` |
| Per-token card state | yes, but it is state, not a ranking: Redis hash `registry:snapshot` (one field per mint, rewritten about once per second), `registry:ledger`, and ClickHouse `pulse.token_card` (ReplacingMergeTree, "the only durable per-token store", `st-api/src/clickhouse_trades.rs:419`) | `persistence/snapshot.rs:1-30,73-82` |
| KOL wallet leaderboard (daily, weekly, monthly) | yes, in Redis: `kols:leaderboard:{daily,weekly,monthly}` plus per-day chunks and a `system.part_log` cursor (`kols:pnl:v3:partlog_cursor_ms`), 30-day windows. Ranks wallets by PnL from `pulse.trades` over the KOL registry. Producer: `KolLeaderboardReconciler`, every `KOL_LEADERBOARD_REFRESH_SECS` (default 600, floor 300). Served by `GET /public/kols` and `GET /trackers/kols` | `st-api/src/main.rs:826-880`, `providers/kol_leaderboard.rs:36-160,270-273`, `router.rs:81-89,178` |
| Top Traders per token | no table. Computed per request from `pulse.trader_pnl_daily` plus raw `pulse.trades` (Phase 2 `top_traders_rollup`) and cached in RAM | `terminal/trader_rollup.rs:1-54` |
| Postgres table of rankings | none found. The indexer has no Postgres read in the board path. The developer blacklist arrives as a query parameter `dev_ex` (`dev_blacklist.rs:1-10`) | `http_server.rs` handlers |

### 1.6 Per-route verdict: does the request path touch ClickHouse?

| Route | Request path touches ClickHouse? | Evidence |
|---|---|---|
| `GET /pulse/new` | NO | `http_server.rs:523-565`; `board_page` `:424`; `registry/mod.rs:36824` |
| `GET /pulse/final_stretch` | NO | `http_server.rs:567-616`; `registry/mod.rs:37038` |
| `GET /pulse/migrated` | NO | `http_server.rs:618-681`; `registry/mod.rs:37741` |
| `GET /discover/top`, `/trending`, `/early`, `/surging`, `/dex_screener` | NO | `http_server.rs:709-798` (`discover_page`), `:799-935`; `registry/mod.rs:38402,38456`. A busy filtered read returns 503, never a ClickHouse fallback |
| WebSocket `/pulse` (board relay) | NO | `st-ws-server/src/main.rs:794-825`; `pulse_route.rs:1-60` |
| WebSocket `/ws` rooms | NO | no ClickHouse client in `st-ws-server/src` or `st-ws/src` |
| `GET /search` | YES, conditionally: when the warm in-RAM result has fewer than `limit` rows, `search_ch::search_cold_tokens` queries ClickHouse (shape SEARCH_MINT_IN) | `http_server.rs:12148-12270`, cold branch `:12204`, call `:12219` |
| `GET /pulse/token/{mint}` | NO when the card is in RAM; YES for a cold mint (`cold_card_for_mint`, 11 to 13 statements per Phase 2) | `http_server.rs:8120-8176` |
| `GET /pulse/token/{mint}/quality` | NO ("reads no ClickHouse", doc `http_server.rs:8170-8178`) | `http_server.rs:8179` |
| `GET /pulse/token/{mint}/pools` | YES, always ("one bounded ClickHouse query", doc `http_server.rs:8291-8292`) | `http_server.rs:8293`, `terminal/pools.rs` |
| `POST /pulse/tokens` | NO for warm mints; YES for cold mints (4 statements, shape TOKENS_BATCH_COLD) | `http_server.rs:8216`, `token_batch.rs:1-40` |
| st-api pulse, discover, trending, token ranking routes | none exist | route grep in 1.1 |
| st-api `/public/kols`, `/trackers/kols` | NO (Redis read). Producer reads `pulse.trades` in the background every 600 s | `router.rs:81-89,178`; `providers/kol_leaderboard.rs:36-60` |

### Could not determine

- The live card count and the live number of tokens on each board (code gives bounds and comment figures only). Needs Prometheus on the pods.
- Whether the pods run with `STALE_EVICTOR_ENABLED`, `CARD_STORE_MAX`, `ADOPTED_AGE_ANCHOR` or other unpinned flags set by `kubectl set env` or by the SOPS secret file (`k8s/frankfurt/secrets/st-indexerd-secrets.enc.yaml`, not readable).
- The exact line where `handle_trade_with_curve_source` constructs a card for a first-sighting trade. I relied on the function's own comments and the `adopt_*` signatures; the card-creation block lies inside the 20,000-line `registry/mod.rs` and was not read to the bottom.
- The numeric bounds of the WS relay ring (`RING_MAX_AGE`, `RING_MAX_LEN` in `st-ws/src/pulse_relay.rs` were not read).
- Rates of the board-field jobs on a normal day beyond the Phase 1 and Phase 2 figures quoted here, and which of them fire for a re-adopted card in practice (INFERRED from triggers).
- Which exact statements a pre-warmed room issues on activation and how often (rooms live in `terminal/rooms.rs`, over 6,000 lines; not traced).
- Whether the frontend polls `/pulse/*` over HTTP or uses only `/pulse` WebSocket in production (the HTTP routes exist and are served; the FE client was out of scope).


## Gap 2: The lab database, bot strategy and backtesting

All lines are at commit `7541a10fc9`. No production access was used.

### 2.0 Short answer

- The lab ClickHouse (`clickhouse-lab`, tables `pulse.signals_frames` and `bots.replay_days`) was REMOVED from production on 2026-11-21. The st-labd writer and the `st-ai-lab-cycle` CronJob went with it. Source: comment at `.github/workflows/deploy-frankfurt.yml:257-261`, and `crates/st-ai/src/st_ai/jobs/lab_cycle.py:5-6`. No manifest under `k8s/` names a lab component (git grep for `clickhouse-lab|st-labd|st-ai-lab` over `k8s/` returns no line). The code is still in the repo.
- A replay based strategy evaluator exists in code (`st-replay`, driven by the nightly st-ai lab cycle). It is an internal tuner gate, not a user-facing backtest. No user route runs a backtest.
- The live bot decision path reads no ClickHouse. Inputs are Redis pub/sub frames, a Redis stream from the wallet tracker, an HTTP pull from the wallet tracker, and Postgres.

### 2.1 Lab tables

Only two lab ClickHouse tables exist in code. Both live on a separate lab server, never on production ClickHouse (`crates/st-lab-schema/src/ddl.rs:13-14`: "production ClickHouse is never a target").

| Table | DDL file | Engine | ORDER BY | PARTITION BY | TTL |
|---|---|---|---|---|---|
| `pulse.signals_frames` | `migrations/clickhouse/0080_signals_frames.sql:184` plus 10 ADD COLUMN files (`crates/st-lab-schema/src/ddl.rs:31-95`) | `MergeTree` (`0080:480`) | `(chain, mint, slot, seq)` (`0080:482`) | `(toYYYYMMDD(ts), provenance)` (`0080:481`) | `toDateTime(ingest_time) + INTERVAL 30 DAY DELETE` (`0080:483`), `ttl_only_drop_parts = 1`, `index_granularity = 8192` (`0080:484-486`) |
| `bots.replay_days` | `migrations/clickhouse/0117_replay_days.sql:115` | `ReplacingMergeTree(seal_version)` | `(day, provenance)` | `toYYYYMM(day)` | `toDateTime(sealed_at) + INTERVAL 400 DAY DELETE` |

Key columns of `pulse.signals_frames` (`0080:184-200`): `chain LowCardinality(String) DEFAULT 'solana'`, `mint String`, `slot UInt64`, `seq UInt64` (frame ordinal, `(writer_epoch << 40) | counter`), `ts DateTime64(3)` (the instant st-labd took the frame off its subscription), `provenance` (`observed` or `reconstructed`), `fields_unknown Array(...)`. The remaining ~290 columns are the frame fields (trade leg, signals, tier-2, global fees, launchpad facts, DBC snapshot, market price proof, quote mint). Constraints at `0080:~476-479`.

`bots.replay_days` holds one seal row per (day, provenance): frame count, mint count, `seq_min/seq_max`, `content_hash UInt64`, `hash_version`, st-labd ledger counters, `sealed_at` (`0117:115-160`).

Writers and readers:

| Table | Writer | Cadence | Reader | SQL (verbatim) |
|---|---|---|---|---|
| `pulse.signals_frames` | st-labd (`crates/st-labd/src/frames/writer.rs`), as `lab_writer`, from Redis `signals:trades` pub/sub and the `signals:frames` stream (`crates/st-common/src/redis_keys.rs:344,363`, producer `crates/st-indexer/src/fanout/signals_bridge.rs:64,227`). Every pump.fun frame (`redis_keys.rs:332`). | batch closes at 2,000 ms, 10,000 rows or 16 MiB, or on a UTC day change (`crates/st-labd/src/config.rs:19-21`, `writer.rs:4-5`) | st-replay as `lab_ro` (`crates/st-replay/src/reader.rs:174-189`); st-labd seal job (`crates/st-lab-schema/src/seal.rs:1387-1393`) | see below |
| `bots.replay_days` | st-labd seal job as `lab_jobs` (`crates/st-labd/src/seal/job.rs`, schedule `LAB_SEAL_AT_UTC` `config.rs:306`) | once per day | st-replay (`reader.rs:420-430`, `seal_table()` `reader.rs:50`) | `SELECT count() FROM system.tables WHERE database = ? AND name = ?` (`reader.rs:426`) |

Reader SQL, verbatim from `crates/st-replay/src/reader.rs`:

```
SELECT {select_list} FROM {database}.signals_frames WHERE toYYYYMMDD(ts) = ? AND provenance = ?
  [ AND seq >= ? ] [ AND seq BETWEEN ? AND ? ] ORDER BY seq          (stream_sql, :174-189)
```
`select_list` is `FrameRow::columns()` with `frame_json` replaced by `'' AS frame_json` (`:159-170`).

```
SELECT toUInt32(toUnixTimestamp(toStartOfInterval(ts, INTERVAL ? MINUTE))) AS bucket, min(seq) AS seq_lo, max(seq) AS seq_hi, count() AS rows FROM {database}.{table} WHERE toYYYYMMDD(ts) = ? AND provenance = ? GROUP BY bucket ORDER BY bucket     (slices_sql, :193-201)
```
Seal hash (`crates/st-lab-schema/src/seal.rs:1388-1390`):
```
SELECT toUInt64(sum(<row expr>)) FROM pulse.signals_frames WHERE toDate(ts) = toDate(?) AND provenance = ?
```
Access pattern: one whole-day, one-provenance read ordered by `seq`, streamed with one row in flight (`reader.rs:5-8`), `max_execution_time` 1800 s (`reader.rs:37`), workload `replay` (`:40`). Result size is a full day of frames (INFERRED: millions of rows; no count in code). Fences refuse any host that is not the lab (`reader.rs:303-358`, `st_lab_schema::fence`).

No other lab tables: git grep for `CREATE TABLE|INSERT INTO` in `st-lab-schema`, `st-labd`, `st-replay` finds only the two tables above. Candidate and outcome tables are mentioned in a comment (`0117:13` names `bots.candidate_outcomes`) but have no DDL here.

Other crates:

| Crate | Touches lab ClickHouse? | Evidence |
|---|---|---|
| st-labd | yes, writes | above |
| st-lab-schema | schema and hash SQL only, "opens no connection" | `crates/st-lab-schema/Cargo.toml:13` |
| st-replay | yes, reads | `crates/st-replay/Cargo.toml:12,38` |
| st-ai | no direct connection; spawns `st-replay`, which inherits `LAB_CLICKHOUSE_*` | `st_ai/lab/replay_runner.py:5-8`, `jobs/lab_cycle.py:22-24`, `settings.py:163` |
| st-analysis | no; a retired token scanner | `crates/st-analysis/src/lib.rs:1-15` |
| st-bench | no ClickHouse; `pulse_load`, `pulse_replay` (republishes `board:pulse` frames), legacy ingest bench | `crates/st-bench/src/main.rs:1-15` |
| st-sniper, st-botd, st-engine, st-copytrade | no ClickHouse dependency or SQL | `Cargo.toml` grep and `git grep clickhouse` over their `src` return nothing |

### 2.2 Backtesting and strategy evaluation

User-facing backtest: none.

- The assistant tool `simulate_on_recent_stub` returns `not_yet_trained` and says "Backtesting against recent pump.fun launches lands in Phase 5.2" (`crates/st-ai/src/st_ai/agent/tools/read.py:1503-1510`). `suggest_for_market_stub` is the same (`:1491-1500`).
- Searched with `git grep -i backtest` over `crates k8s docs`. Hits are comments, docs and one script. No st-api route.
- `scripts/backtest_entry_filters.py` is an operator script, not a feature. It reads Postgres `bot_trades` through `psql` (`:28-40`): `SELECT bot_id, mint, created_at, rationale FROM bot_trades WHERE side='buy' AND rationale IS NOT NULL ORDER BY created_at;` and `SELECT bot_id, mint, sum(pnl_lamports)::bigint FROM bot_trades WHERE side IN ('sell','sell_partial') AND pnl_lamports IS NOT NULL GROUP BY bot_id, mint;`. No ClickHouse.

Internal evaluator (the "tuner lab"), built but removed from production:

1. Nightly CronJob `st-ai-lab-cycle` ran `python -m st_ai.lab.cycle` (`jobs/lab_cycle.py:1-35`). It posts to st-api internal routes `/internal/ai/lab/cycles`, `/cycles/{id}/verdicts`, `/cycles/{id}/finish` (`crates/st-api/src/router.rs:726-734`). These are token-guarded internal routes, not user routes (INFERRED from the `/internal/` prefix).
2. The job spawns the `st-replay` binary over the last sealed days. st-replay reads `pulse.signals_frames` from the lab (SQL above), replays st-sniper's pure gate and exit code per candidate config, and emits positions and aggregates (`CLAUDE.md:210`, `crates/st-replay/README.md`).
3. Verdicts land in Postgres `tuner_lab_cycles` and `tuner_lab_verdicts` (`migrations/20260929510001_tuner_lab_verdicts.sql:12-60`). The tuner scheduler reads them (`PgLabRepo::latest_verdict`, same file header).
4. Data source is stored signal frames only. It does not read production `pulse.trades`, candles or Redis at replay time (INFERRED from the reader code: the only SQL is the frames and seal reads above).

### 2.3 Live bot decision path

Confirmed: no ClickHouse read on this path.

| Component | Input | Source | file:line |
|---|---|---|---|
| st-sniper bot engine (gate, entry, exits) | signal frames with state and behavioural signals, per trade | Redis pub/sub `signals:trades`, `spawn_redis_dispatcher` | `crates/st-sniper/src/bot_engine.rs:9265-9295`, channel `:9280`, subscribe `:9038` |
| same | data-quality verdict | trailing key in each frame, filled by the indexer at publish; kill switch `BOT_DATA_QUALITY_GATE` | `crates/st-indexer/src/fanout/signals_bridge.rs:12-28`, `crates/st-sniper/src/data_quality_gate.rs:53`, manifest `st-botd.yaml:277-278` |
| same | new-token and pump trade events | in-process broadcast fed by `new_tokens_tx`, `pump_trades_tx`, `signals_tx` | `bot_engine.rs:7147-7149` |
| same | wallet balance and ledger | Redis tracker, `wallet_ledger` | `bot_engine.rs:158-162`, `:370` |
| st-botd copy trading | copy leader fills | Redis Stream `copyfills:{region}` via `XREADGROUP`, written by the wallet tracker | `crates/st-botd/src/copy_feed.rs:1-40`, `:874` |
| st-botd copy gap repair | missed copy frames | HTTP GET to the wallet tracker with `region`, `after_seq`, `limit` | `crates/st-botd/src/copy_repair.rs:228-240` |
| st-botd, st-engine | bot config, trades, fills | Postgres (`ST__DATABASE__MAX_CONNECTIONS` 50) | `st-botd.yaml:72-73`, `crates/st-botd/src/main.rs:112` |
| st-engine | swap quotes and routes | Jupiter and dflow HTTP | `crates/st-engine/src/jupiter.rs:1210`, `dflow.rs:131` |

`git grep -E 'clickhouse|pulse\.|\.query\('` over `st-botd`, `st-sniper`, `st-copytrade`, `st-engine` `src` finds only reqwest `.query(` calls (HTTP query strings), no ClickHouse. A grep for `st-indexerd`, `/terminal/`, `/pulse/` in those crates finds no HTTP call to the indexer (one unrelated comment). The st-ai assistant (not the bot path) reads production ClickHouse through st-api `ai_*` shapes, covered in Phase 2.

### 2.4 Manifests and deployment state

| Component | In production at this commit? | Evidence |
|---|---|---|
| `clickhouse-lab` | no, removed 2026-11-21 | `.github/workflows/deploy-frankfurt.yml:257-261` |
| `st-labd` | no pod. Image still built because st-ai's build copies `st-replay` from it via `RUST_IMAGE` | `deploy-frankfurt.yml:257-286`, `:411,424`, `.github/workflows/build-images.yml:136-145,191` |
| `st-ai-lab-cycle` CronJob | no, removed 2026-11-21 | `jobs/lab_cycle.py:5-6` |
| lab manifests under other `k8s/` dirs (staging, testing) | none found by name | git grep `clickhouse-lab\|st-labd\|st-ai-lab` over `k8s/` is empty |
| st-botd | yes, `replicas: 1` | `k8s/frankfurt/apps/st-botd.yaml:15` |
| st-indexerd signals bridge (producer of `signals:trades` and `signals:frames`) | on by code default; no manifest flag found | no `SIGNALS*` env in `k8s/frankfurt/apps/st-indexerd.yaml` (parsed env list) |
| `LAB_*` env in any production manifest | none | no `LAB_` name in the parsed frankfurt app env |

Consequence for Robinhood schema design: in production today there is no lab ClickHouse read or write. `pulse.signals_frames` is a design-time table that is not live. If the lab returns, it adds a whole-day, mint-ordered `ORDER BY seq` stream read per day on a separate cluster, not on the production `pulse.*` tables.

### Could not determine

- Whether the lab was fully removed from every environment, including any non-GitHub infrastructure (the evidence is a workflow comment, not a manifest diff).
- Row counts and bytes per day of `pulse.signals_frames` (no figure in code).
- Whether the nightly cycle is re-enabled anywhere outside `k8s/`.
- The full column list and `CONSTRAINT` text of `pulse.signals_frames` (only the header and engine lines were read; the table has ~300 columns).
- Which st-sniper gate inputs beyond frames come from RPC (mint guard, transfer fee checks); only Redis, Postgres and HTTP calls to the tracker, Jupiter and dflow were traced.
- Whether `signals:trades` publication is switched off by an env var set in a SOPS secret (`k8s/frankfurt/secrets/st-indexerd-secrets.enc.yaml` is encrypted).


## Gap 3: Feature flags that decide which ClickHouse read paths run

All lines are at commit `7541a10fc9`. "Pinned" means a literal `name`/`value` entry in `k8s/frankfurt/apps/<service>.yaml` at this commit (line given). "Not pinned" means the code default applies unless the running pod was changed another way.

Path abbreviations in the "Read at" column: `IDX` = `crates/st-indexer/src`, `API` = `crates/st-api/src`, `WT` = `crates/st-wallet-tracker/src`, `CMN` = `crates/st-common/src`.

### 3.0 How the environment of a production pod is built (read before comparing with the pods)

1. Order of precedence: a manifest `env` entry beats `envFrom` ("`env` beats `envFrom`", `st-indexerd.yaml:158`).
2. `st-indexerd` and `st-api` both load `envFrom: secretRef: trenchers-secrets` (`st-indexerd.yaml:101-103`, `st-api.yaml:76-78`). SOPS leaves key names readable. I listed the key names of every `*.enc.yaml` under `k8s/frankfurt` (128 distinct names) and intersected them with the 146 flag names below: the intersection is empty. So none of these flags is set from a secret file. Secret keys that look like flags but are outside this table: `HOLDER_SOURCE`, `CPMM_SOURCE`, `ST_ORACLE_SOURCE`, `ST_BOARD_PUBLISH`, `WS_PULSE_PLANE`, `WS_USER_RESYNC`, `HOLDER_BUDGET_PER_SWEEP`, `HOLDER_RECHECK_SECS`, `TOP10_RECOMPUTE_EVERY` (`k8s/frankfurt/secrets/secrets.enc.yaml`).
3. The st-wallet-tracker pods have NO `envFrom` (`st-wallet-tracker.yaml:65`, `-api.yaml:39`, `-walker.yaml:78`): only the entries listed in the manifest plus per-key secret refs.
4. Four wallet-tracker switches can be overridden at runtime by the ConfigMap `st-wallet-tracker-flags`, which is shipped empty (`k8s/frankfurt/apps/st-wallet-tracker-flags.yaml:20-33`, `data: {}`): `WT_COPY_EMIT`, `WT_COMPAT_WALLET_PUB`, `WT_UI_EVENTS` and (st-api) `WT_TRACKER_READS`, `WT_TRACKER_CARD`, `WT_TRACKER_STRICT` (`tracker_read.rs:82-95`). The live ConfigMap can differ from git.
5. Imperative changes (`kubectl set env`) are expected for the producer switches: `TRADE_BACKFILL_ENABLED`, `GAP_HEAL_ENABLED`, `CATCHUP_ENABLED` are deliberately not pinned "so an apply mid-incident does not silently restore the producers" (`st-indexerd.yaml:1855-1880`). The comment gives the command to read the live values: `kubectl get deploy/st-indexerd -n trenchers -o jsonpath='{.spec.template.spec.containers[0].env}'`.
6. Env names are read at process start for almost every flag here (`OnceLock`, "read once per process"). A flag changed in a manifest takes effect after a pod restart.
7. Boolean parsers differ. Opt-in flags count only `1/true/yes/on` as on (`trader_pnl_flag_enabled`, `clickhouse.rs:9907`). Opt-out flags count only `0/false/no/off` as off. Two healers (`GAP_HEAL_ENABLED`, `CATCHUP_ENABLED`) accept only `1/true/yes` as on, so `on` turns them off.

### 3.1 The table

The numbered rows are env names. Row 39 holds four names (`CH_BOUND_REBUILD`, `CH_BOUND_PROBES`, `CH_BOUND_ATH`, `CH_BOUND_COVERAGE`) that share one cell, so the count of distinct env names is the row count plus 3.

#### A. Charts, tape, marks, cold card and search (st-indexer)

Decide which candle rung, trade table or card table a terminal read uses.

| # | Env name | Read at | Code default | What it switches | Pinned in production manifest |
|---:|---|---|---|---|---|
| 1 | `TERMINAL_CANDLE_1M_READ` | IDX/terminal/candles.rs:1222 | off | Resolutions of 1m and above read `pulse.candles_1m` instead of `pulse.candles_1s` (shapes chart_1m vs chart_1s; `pick_candle_rung` candles.rs:1190) | `1` (st-indexerd.yaml:1710) |
| 2 | `TERMINAL_CANDLE_MV` | IDX/terminal/candles.rs:1397; IDX/persistence/clickhouse.rs:11317; IDX/bin/st-indexerd.rs:26153 | on (only `0/false/no/off` disables) | Candle MV read eligibility. Alone it never makes a range trusted; it works with the next flag | not pinned |
| 3 | `TERMINAL_CANDLE_MV_TRUSTED_AFTER_UNIX` | IDX/terminal/candles.rs:1414 | unset: no range is trusted, so candle reads fall to raw `pulse.trades` aggregation (chart_from_trades) | Earliest UTC midnight whose stored candle rows share one MV definition. A range that starts before it reads raw `pulse.trades` for the whole response | `1787011200` = 2026-08-18 00:00 UTC (st-indexerd.yaml:1550) |
| 4 | `TERMINAL_CANDLE_MV_FLOOR_DAYS` | IDX/terminal/candles.rs:1232 (const `DEFAULT_MV_FLOOR_DAYS` :1228) | 28 days (legacy rung-agnostic floor; rung vars `TERMINAL_CANDLE_MV_FLOOR_DAYS_1S` and `_1M` override, candles.rs:7449-7454) | Oldest bar served from the MV rungs; older ranges are clamped | not pinned |
| 5 | `TERMINAL_POOL_CANDLE_MV` | IDX/candle_pool.rs:28 | off | `?pool=` charts read the per-pool candle tables (`pool_candles_1s`, `pool_candles_1m`) instead of mint-wide candles | `1` (st-indexerd.yaml:1582) |
| 6 | `CANDLES_POOL_SCHEMA` | IDX/candle_pool.rs:24 | off | Provisions the per-pool candle tables and MV (write side of the previous flag) | `1` (st-indexerd.yaml:1576) |
| 7 | `TERMINAL_CANDLE_DAY_PRUNE` | IDX/terminal/candles/day_prune.rs:292 | on | Chart reads first run `chart_day_bounds` and skip days with no bars; off reads every window whole | not pinned |
| 8 | `TERMINAL_CANDLE_DAY_TRUST` | IDX/candle_trust.rs:140 | on | Per-day MV trust (`pulse.candle_day_trust`) instead of the single global boundary | not pinned |
| 9 | `TERMINAL_CANDLE_PAGE_CACHE` | IDX/terminal/candles/page_cache.rs:353 | on | Caches candle pages in RAM; off sends every candle page to ClickHouse | not pinned |
| 10 | `TERMINAL_CANDLE_COALESCE` | IDX/terminal/candle_coalesce.rs:152 | on | Identical in-flight candle queries share one ClickHouse round trip | not pinned |
| 11 | `TERMINAL_CANDLE_COMPLETE_TO` | IDX/terminal/complete_to.rs:504 | on | Completeness watermark for candle and room reads; off restores the older read path | not pinned |
| 12 | `TERMINAL_MEMORY_FIRST_CANDLES` | IDX/terminal/memory_tail.rs:96 | on | Newest candle rows served from an in-RAM tail ring before ClickHouse | not pinned |
| 13 | `TERMINAL_CANDLE_RING_HYDRATE` | IDX/terminal/ring_hydrate.rs:197 | on | Boot pass that fills the candle ring from ClickHouse; off starts empty and fills on demand | not pinned (ring size `TERMINAL_CANDLE_RING_MB`=64, st-indexerd.yaml:1606) |
| 14 | `TERMINAL_ROOM_SEED` | IDX/terminal/room_seed.rs:65 | on | Seed reads for a room's buckets before its fold start; off stops every seed read | not pinned |
| 15 | `TERMINAL_ROOMS` | IDX/bin/st-indexerd.rs:26147 | on | Starts the terminal room plane and the pre-warm of board tokens (see Gap 1, 1.4) | not pinned |
| 16 | `TERMINAL_MARKS_ENABLED` | IDX/terminal/marks.rs:334 | on | Off: `/terminal/{mint}/marks` answers 200 empty with no ClickHouse work | not pinned |
| 17 | `TERMINAL_MARKS_SLIM_READ` | IDX/terminal/marks.rs:354 | on | Marks read `pulse.trades_marks` (slim copy, 30 d TTL) inside its filled horizon; off pins marks to `pulse.trades` | not pinned |
| 18 | `DEV_TOKENS_ENRICH` | IDX/terminal/dev_tokens.rs:313 | off | Dev Tokens panel: enriched list (bounded read, 15 s per-creator cache, uncommitted launches) instead of the plain `pulse.creates` list (shape dev_tokens) | not pinned |
| 19 | `TERMINAL_TOKEN_CARD_READ` | IDX/search_ch.rs:2857 | on | Cold token page reads `pulse.token_card`; off reads `pulse.creates` plus the venue curve constant (cold card tables) | not pinned |
| 20 | `SEARCH_COLD_TOKEN_CARD` | IDX/search_ch.rs:300 | on | Cold search identity reads `pulse.token_card` instead of `pulse.creates` (shape search_mint_in) | not pinned |
| 21 | `TERMINAL_MINIMAL_COLD_CARD` | IDX/cold_minimal_card.rs:57 | on | A traded mint with no card row gets a minimal card from a `pulse.mint_daily` probe; off answers 404 | not pinned |
| 22 | `SEARCH_METRICS_ROLLUP` | IDX/search_ch.rs:1239 | on | Search and card metrics read `pulse.mint_daily` first; off takes the raw 30-day `pulse.trades` scan for every mint | `1` (st-indexerd.yaml:1196) |
| 23 | `TERMINAL_TRADES_WINDOW_HOURS` | IDX/terminal/trades.rs:525 (fn `trades_window_hours_from` :425) | 72 h (clamp 1 to 720) | Recency window of the cold tape read (`tape_page`) | not pinned |
| 24 | `TERMINAL_TRADES_TRADER_WINDOW_HOURS` | IDX/terminal/trades.rs:523 (fn :488) | 72 h (clamp 1 to 720) | Recency window of the trader-filtered tape read | not pinned |
| 25 | `TERMINAL_TRADES_MAX_SECS` | IDX/terminal/trades.rs:2652 | 5 s (clamp 1 to 30) | Deadline of the tape read | not pinned |
| 26 | `TERMINAL_CANDLE_MAX_SECS` | IDX/terminal/candles.rs:2033 | 5 s (1 to 30; Phase 2 section 1.3) | Deadline of a chart read | not pinned |

#### B. Rollups, counters, ATH and bounded raw reads (st-indexer)

Decide whether a per-mint or per-trader read goes to a rollup or to raw `pulse.trades`.

| # | Env name | Read at | Code default | What it switches | Pinned in production manifest |
|---:|---|---|---|---|---|
| 27 | `TRADER_ROLLUP_READ` | IDX/terminal/trader_rollup.rs:69 | off (`off|shadow|on`) | Top Traders and Holders trade columns: lifetime from `pulse.trader_pnl_daily` (closed days) plus raw `pulse.trades` (open window); falls back to raw when a gate shuts | `on` (st-indexerd.yaml:1188) |
| 28 | `CH_TRADER_PNL_CHECK` | IDX/terminal/trader_rollup.rs:73; IDX/trader_pnl_check.rs:250 | off | Daily exactness check of the rollup; gate 2 of the previous flag. Without it the rollup read fails closed to raw | `1` (st-indexerd.yaml:1173) |
| 29 | `TRADER_PNL_ROLLUP_READ` | IDX/terminal/traders.rs:388; IDX/pro_trader_reconciler.rs:430 | off | Terminal route: inert even when on, because `rollup_read_admissible(requested, false)` is always false (traders.rs:360-390). Pro-trader classifier: opt-in rollup read | not pinned |
| 30 | `TRADER_BOOK` | IDX/terminal/trader_book.rs:27 | off (`off|shadow|on`) | In-RAM per-mint trader book seeded from ClickHouse (shape trader_book_seed); `on` serves Top Traders from RAM | not pinned |
| 31 | `TRADER_BOOK_MAX_WALLETS` | IDX/terminal/trader_book.rs:28,108-111 | 200,000 wallets per book | Size cap of one book | not pinned |
| 32 | `TRADER_BOOK_MAX_WALLETS_TOTAL` | IDX/terminal/trader_book.rs:29,113-116 | 2,000,000 wallets over all books | Size cap of all books | not pinned |
| 33 | `TRADER_PNL_MV` | IDX/persistence/clickhouse.rs:9902 | off | Provisions and writes `pulse.trader_pnl_daily` and its MV; the rollup read needs it | `1` (st-indexerd.yaml:1505) |
| 34 | `CH_MINT_DAILY_MV` | IDX/persistence/clickhouse.rs:10010 (fn :9993) | off | Provisions and writes `pulse.mint_daily` and its MV (write gate) | `1` (st-indexerd.yaml:1309) |
| 35 | `CH_MINT_DAILY_READ` | IDX/persistence/clickhouse.rs:10009 (fn :10007) | off; needs `CH_MINT_DAILY_MV` too | Coverage, oldest and newest covered, counters rebuild and cohort earliest-slot read `pulse.mint_daily` instead of scanning `pulse.trades` | `1` (st-indexerd.yaml:1463) |
| 36 | `CH_ZERO_AUTHORITATIVE` | IDX/mint_daily.rs:2663 | off | A zero from the rollup on an admitted tier is served as ZERO; off sends a zero to a raw confirm read | `1` (st-indexerd.yaml:731) |
| 37 | `CH_ROLLUP_ERROR_NO_RAW` | IDX/mint_daily.rs:2678 | off | On: a failed rollup read forbids the raw fallback | `0` (st-indexerd.yaml:1047) |
| 38 | `CH_BOUND_RAW_READS` | IDX/ch_bounds.rs:522 | off (master) | Lifecycle floor (`slot >= create_slot AND block_time >= create time`) on raw `pulse.trades` reads and on the ATH pre-flight | `1` (st-indexerd.yaml:710) |
| 39 | `CH_BOUND_REBUILD / CH_BOUND_PROBES / CH_BOUND_ATH / CH_BOUND_COVERAGE` | IDX/ch_bounds.rs:482-493 (`kill_env`), `group_kill_enabled` :535 | on each (kill flags; matter only with the master on) | Per-group kill of the floors for counter rebuild, probes, ATH seed, coverage reads | `1` each (st-indexerd.yaml:952,954,956,958) |
| 40 | `CH_BOUND_ZERO_CONFIRM` | IDX/ch_bounds.rs:698 | on | Floor on the zero-confirm raw read | `1` (st-indexerd.yaml:965) |
| 41 | `TERMINAL_ATH_SUMMARY_READ` | IDX/trade_backfill.rs:2754 | on | ATH seed's cheap rung reads `pulse.mint_price_summary` first; off sends every unskipped seed to the guarded raw read | `1` (st-indexerd.yaml:1731) |
| 42 | `ST_ATH_AUTO_REPAIR` | IDX/ath_auto_repair.rs:151 | on (opt-out) | Boot survey that reads `pulse.trades` to find contaminated ATH cards | `0` (st-indexerd.yaml:384) |
| 43 | `PRO_TRADER_ROLLUP` | IDX/pro_trader_reconciler.rs:438 | on | Pro-trader classifier reads `pulse.trader_pnl_daily` instead of raw `pulse.trades` | not pinned |
| 44 | `PRO_TRADER_ROUTER` | IDX/pro_trader_reconciler.rs:1102 | on | Selects the router rule (rollup-based) over the legacy profitable rule for the card | not pinned |
| 45 | `PRO_TRADER_P1_FROM_ROLLUP` | IDX/pro_trader_reconciler.rs:1484 | off | Router lane window read uses the rollup | `1` (st-indexerd.yaml:1181) |
| 46 | `PRO_TRADER_SHADOW_COMPARE` | IDX/pro_trader_reconciler.rs:945 | off | Runs the legacy classify (raw read) beside the router for comparison | not pinned |
| 47 | `CH_WINDOW_MV` | IDX/persistence/clickhouse.rs:9889 | off | Provisions `trade_rollup_5m` and allows the window rollup read (`fetch_window_rollup`, no caller at this commit) | not pinned |
| 48 | `DEV_LIFETIME_ENABLED` | IDX/dev_lifetime.rs:1023 (parse :684) | on | Dev lifetime fill worker spends RPC; the durable lookup shape is dead code at this commit (Phase 2) | `off` (st-indexerd.yaml:759) |

#### C. Cards, cohorts, holders and point lookups (st-indexer)

| # | Env name | Read at | Code default | What it switches | Pinned in production manifest |
|---:|---|---|---|---|---|
| 49 | `CH_POINT_LOOKUP_MAP` | IDX/point_lookup_map.rs:82,106-110 | off | Per-mint map in RAM for `pulse.creates` and `pulse.graduations` point lookups (shapes creates_lookup, graduations_lookup); probes `LIMIT 2` and stores only single-row answers | `1` (st-indexerd.yaml:688) |
| 50 | `TOKEN_CARD_STICKY_MERGE` | IDX/token_card_sticky.rs:174 | on (absent means on) | Writer stage reads the latest durable `pulse.token_card` row (<=128 mints per read) before each image | not pinned |
| 51 | `TOKEN_CARD_STICKY_RECENT_FIRST` | IDX/token_card_sticky.rs:178 | off | Skips the durable read when a recent merged image is held (TTL `TOKEN_CARD_STICKY_RECENT_TTL_SECS` 300 s) | `1` (st-indexerd.yaml:718) |
| 52 | `TOKEN_CARD_WRITER` | IDX/token_card.rs:155 | on | Writes `pulse.token_card`; AND-term under the cold-card read arms and the backfill | not pinned |
| 53 | `COHORT_SCAN_MARKS` | IDX/cohort_scan_marks.rs:94 | off | Cohort launch-window scans read `pulse.trades_marks` (slim copy) where covered, else `pulse.trades` | `on` (st-indexerd.yaml:812) |
| 54 | `COHORT_CARD_BIRTH` | IDX/cohort_scan_marks.rs:537 | off | Create anchor read from one `pulse.token_card` row instead of `pulse.creates` | `on` (st-indexerd.yaml:858) |
| 55 | `COHORT_COVERAGE_STATE` | IDX/cohort_coverage_state.rs:89 | off | Incremental coverage state for cohort scans (reads only rows newer than the state) | `on` (st-indexerd.yaml:823) |
| 56 | `COHORT_PROOF_CLOSE` | IDX/cohort_proof_close.rs:79 | off | Closes a cohort proof from a rescan of the launch window | `on` (st-indexerd.yaml:832) |
| 57 | `COHORT_PROVE_ON_SAME` | IDX/cohort_prove_on_same.rs:69 | off | Reads the tail of a graduated scan's era to prove a cohort on the same read | `on` (st-indexerd.yaml:843) |
| 58 | `COHORT_READBACK_CACHE` | IDX/cohort_readback_cache.rs:88 | off (budget `COHORT_READBACK_CACHE_MB` 128) | RAM cache in front of the stored `pulse.cohorts` row read (`stamped_cohort_sql`) | `on` (st-indexerd.yaml:871) |
| 59 | `COHORT_REDERIVE` | IDX/cohort_rederive.rs:188 | off (`off|dry|on`) | One-time bulk re-derivation of stored cohorts; reads `pulse.creates`, `pulse.cohorts`, `pulse.graduations`, `pulse.mint_daily`, `pulse.trades` per creation day | `off` (st-indexerd.yaml:802) |
| 60 | `COHORT_BACKFILL_ENABLED` | IDX/cohort_backfill.rs:8465 | on | Runs the whole cohort backfill (30 s sweep); only `0` or `false` disables | not pinned |
| 61 | `HOLDER_HYDRATE` | IDX/holder_hydrate.rs:308 (parse :287-300) | ON when unset; `0/false/off/no` disables; `verify` taps | Boot hydration of holder books from `pulse.holder_state` and `pulse.holder_book_meta` (2 bounded queries per mint) instead of a `getProgramAccountsV2` walk | `0` (st-indexerd.yaml:495): off, so books are walked by RPC |
| 62 | `HOLDER_DURABLE_TRUST` | IDX/holder_state_reader.rs:752 | off (`off|shadow|on`) | Assess durable books against the chain; `on` collapses to `shadow`; off means no ClickHouse read | `off` (st-indexerd.yaml:569) |
| 63 | `CH_TRADES_MINT_ORDERED` | IDX/persistence/clickhouse.rs:16450 | off | Boot provisioning for the mint-ordered `pulse.trades` layout (migration 0092) | `0` (st-indexerd.yaml:891) |
| 64 | `CH_TRADES_RECENT` | IDX/trades_recent.rs:77 | off | Provisions `pulse.trades_recent` (3-day copy) and its MV | `0` (st-indexerd.yaml:898) |
| 65 | `CH_TRADES_RECENT_SEED` | IDX/trades_recent.rs:82 | off | One-shot 3-day seed (INSERT SELECT from `pulse.trades`) | `0` (st-indexerd.yaml:1207) |
| 66 | `CH_TRADES_RECENT_READ` | IDX/trades_recent.rs:91 | off | Routes slot-window readers (boot window backfill, restart replay, gap heal probe, shed redrive) to `pulse.trades_recent` when inside about 2.5 days | `0` (st-indexerd.yaml:906) |
| 67 | `CH_COLD_COMPACT` | IDX/persistence/clickhouse.rs:10645 | off; runs only with `CH_COLD_RETENTION=1` | Maintenance pass over `pulse.creates`, `pulse.graduations` partitions (reads `system.parts`, ALTERs) | `1` (st-indexerd.yaml:630) |
| 68 | `CH_COLD_RETENTION` | IDX/persistence/clickhouse.rs:10627 | off | Rollout switch of the 0021 cold-volume TTLs | not pinned |
| 69 | `CH_QUERY_LANES` | IDX/trade_backfill.rs:1541 (`DEFAULT_CH_QUERY_LANES` true) | on | Interactive vs background lane settings (priority 1 vs 10, threads, cache rule) on every ClickHouse read | `1` (st-indexerd.yaml:948) |
| 70 | `CH_READ_ONLY` | IDX/persistence/clickhouse.rs:6209 | off | Borrowed read-only ClickHouse: skips writers and write lanes | not pinned |
| 71 | `TOKEN_CARD_BACKFILL` | IDX/token_card_backfill.rs:224 | on | One-shot resumable `pulse.token_card` backfill (reads `pulse.creates`, `wt.token_identity`, `pulse.graduations`) | not pinned |
| 72 | `DEX_PAID_SWEEP_SECS` | IDX/registry_dex_paid.rs:960 | 60 s | Cadence of the Dex Paid sweep and its `pulse.dex_checked` reads (shape dex_checked_lookup) | not pinned |
| 73 | `DQ_ATH_LANE_EVERY_SECS` | IDX/fanout/data_quality.rs:1786 (const :127) | 60 s | Cadence of the data-quality ATH lane (500 mints per pass, `pulse.candles_1m` or `pulse.mint_daily` plus `pulse.mint_price_summary`) | not pinned |

#### D. Healers, redrives and consistency lanes (st-indexer; reads of `pulse.watermark`, `pulse.ingest_breaks`, `pulse.trades`, `pulse.shed_ranges`, `pulse.txs_undecodable`)

Parse caveat: `GAP_HEAL_ENABLED` and `CATCHUP_ENABLED` count only `1`, `true`, `yes` as on when the variable is set (gap_heal.rs:432-436, chain_catchup.rs:277-281). A value such as `on` turns them OFF.

| # | Env name | Read at | Code default | What it switches | Pinned in production manifest |
|---:|---|---|---|---|---|
| 74 | `GAP_HEAL_ENABLED` | IDX/gap_heal.rs:439 (default `true` :396-399) | on | Global slot-gap healer (30 s sweep): watermark read, coverage probes, re-ingest | not pinned (deliberate: incident control, st-indexerd.yaml:1855-1880) |
| 75 | `GAP_HEAL_QUEUE` | IDX/gap_queue.rs:192 | on | Multi-range gap queue in `pulse.ingest_breaks`; off restores the single-cursor healer | not pinned |
| 76 | `GAP_QUEUE_BACKFILL_SCAN` | IDX/gap_queue.rs:2178 | off | Backfill scan of historic gaps (needs `GAP_QUEUE_BACKFILL_FROM`) | `1` (st-indexerd.yaml:370), from slot 441617872 (st-indexerd.yaml:372) |
| 77 | `CATCHUP_ENABLED` | IDX/chain_catchup.rs:291 (default true :233) | on | Chain catch-up healer (30 s sweep); at this commit its client logs no statement under its own shape (Phase 2) | not pinned (comment st-indexerd.yaml:1855-1880) |
| 78 | `TRADE_BACKFILL_ENABLED` | IDX/trade_backfill.rs:567 | on | Trade backfill and coverage walks (shapes coverage_lookup, counters rebuild, ATH seed) | not pinned |
| 79 | `HISTORY_HEAL_ENABLED` | IDX/history_heal.rs:111 | on | History heal lane inside the backfill sweep | not pinned |
| 80 | `ST_REDRIVE_UNDECODABLE` | IDX/redrive.rs:138 | on | Redrive lane reading `pulse.txs_undecodable` every 300 s | not pinned |
| 81 | `ST_REDRIVE_REEMIT` | IDX/redrive.rs:157 | on | Re-emit write path of the redrive lane (off: triage only) | not pinned |
| 82 | `ST_SHED_REDRIVE` | IDX/shed_redrive.rs:225 | on | Shed redrive: reads `pulse.shed_ranges`, hourly | not pinned |
| 83 | `ST_RECOUNT` | IDX/recount.rs:245 | on | Daily J7 recount and weekly J6 coverage spot-check (reads `pulse.trades`, `pulse.coverage`) | not pinned |
| 84 | `QUARANTINE_REPLAY_ENABLED` | IDX/quarantine_replay.rs:230 | on | Quarantine replay nominator, 300 s, one statement per sweep | not pinned |
| 85 | `ST_PHANTOM_AUDIT` | IDX/consistency_jobs.rs:1819 (parse :1215) | on | Phantom audit job of the consistency lane | not pinned |
| 86 | `ST_SLOT_LEDGER` | IDX/slot_ledger.rs:532 | on | Slot ledger reads and writes | not pinned |
| 87 | `GLOBAL_FEES_RECONCILE` | IDX/counters_reconcile.rs:358 | not read | Global fees reconcile reads of `pulse.trades` and `pulse.mint_daily` | `1` (st-indexerd.yaml:1326) |
| 88 | `CH_QUERY_MEM_BYTES` | IDX/trade_backfill.rs:1405 | 2,000,000,000 | Per-query memory budget of the shared guard (size limit) | `4000000000` (st-indexerd.yaml:642) |

#### E. st-api

| # | Env name | Read at | Code default | What it switches | Pinned in production manifest |
|---:|---|---|---|---|---|
| 89 | `WT_TRACKER_READS` | API/wallet_ledger/tracker_read.rs:82 | ON (`0|false|no|off` disable); ConfigMap file `st-wallet-tracker-flags` overrides the env every 10 s | Wallet card headline from st-wallet-tracker over HTTP; the legacy ledger card still runs beside it | `on` (st-api.yaml:466) |
| 90 | `WT_TRACKER_CARD` | API/wallet_ledger/tracker_read.rs:86 | ON, effective only with `WT_TRACKER_READS` | Card counts and calendar from the tracker as one population | `on` (st-api.yaml:468) |
| 91 | `WT_TRACKER_STRICT` | API/wallet_ledger/tracker_read.rs:92 | ON in code | On: a tracker miss is served as a visible reason and never falls back to the legacy ledger | `off` (st-api.yaml:476) |
| 92 | `WT_FLAGS_DIR` | API/wallet_ledger/tracker_read.rs (`FLAGS_DIR_ENV`) | `/etc/st-wallet-tracker/flags` | Mount of the runtime switch ConfigMap; shipped empty (`k8s/frankfurt/apps/st-wallet-tracker-flags.yaml:30-33`) | not pinned in env |
| 93 | `WT_CARD` | API/wallet_ledger/mod.rs:56 | ON (`WT_CARD=0` opts out) | Legacy wallet-ledger card read (ClickHouse reads in `wallet_ledger/ch.rs`) | not pinned |
| 94 | `WT_RECONCILE` | API/wallet_ledger/mod.rs:68 | ON | Legacy one-time RPC reconcile lane (writes the ledger) | not pinned |
| 95 | `WT_QUERY_MEM_BYTES` | API/wallet_ledger/ch.rs:102 | 256 MiB (clamp 64 MiB to 1 GiB) | Per-query memory of ledger reads | not pinned |
| 96 | `WT_READ_CONCURRENCY` | API/wallet_ledger/ch.rs:117 | 2 (clamp 1 to 8) | Process-wide ledger reads in flight | not pinned |
| 97 | `WT_CARD_ACTIVITY_ROWS` | API/wallet_ledger/card.rs:1576 | 500 (clamp 50 to 5,000) | Activity rows per card | not pinned |
| 98 | `WT_CARD_MAX_LEGS` | API/wallet_ledger/card.rs:1737 | 200,000 (clamp 1,000 to 2,000,000) | Legs one card may fold (read row cap) | not pinned |
| 99 | `WT_CARD_DUST_USD` | API/wallet_ledger/card.rs:559 | not read | Dust threshold of the card | not pinned |
| 100 | `WT_DEAD_MINT_GRACE_HOURS` | API/wallet_ledger/card.rs:598 | 24 (clamp 1 to 720) | Grace before an unpriceable bag is treated as dead | not pinned |
| 101 | `WT_SCAN_DUST_CAP` | API/wallet_scan.rs:347 | ON | Caps dust arrival rows at 50 per card | not pinned |
| 102 | `WALLET_CARD_PRESENCE_GATE` | API/wallet_tracker.rs:3109,3224 | off (only `1` or `true`) | Skips Monitor card recomputes for viewers who are not present (Redis `rt:presence:users`) | `1` (st-api.yaml:419) |
| 103 | `KOL_SOURCE` | API/main.rs:843 | `both` | Which KOL leaderboard producers run: `kolscan`, `inhouse` (reads `pulse.trades` day chunks), or both | not pinned |
| 104 | `KOL_LEADERBOARD_REFRESH_SECS` | API/providers/kol_leaderboard.rs:270-273 | 600 (floor 300, ceiling 86,400) | Sweep cadence of the in-house leaderboard reads | not pinned |
| 105 | `KOL_DAY_INCREMENT` | CMN/kol_day.rs:36 (parse :62) | off (`1|on|true` = On; `shadow`) | Today's day chunk by increments from late-row marks instead of a full day scan each sweep; read by st-api and st-indexerd | `1` (st-api.yaml:108; st-indexerd.yaml:1160) |
| 106 | `KOL_DAY_FULL_PASS_SECS` | API/providers/kol_leaderboard.rs:134-143 | 3,600 (600 to 21,600) | Interval of the full verification pass when increments are on | not pinned |
| 107 | `KOL_SCAN_WARM_ENABLED` | API/kol_scan_warmer.rs:98 | on (only falsey words disable) | Warmer that builds wallet scan cards for KOL and tracked wallets every `KOL_SCAN_WARM_REFRESH_SECS` | `false` (st-api.yaml:316) |
| 108 | `KOL_SCAN_WARM_TRACKED_ENABLED` | API/kol_scan_warmer.rs:112 | on | Also warm tracked wallets' caches | not pinned |

#### F. st-wallet-tracker (all roles read the same code; role is `WT_ROLE`)

Defaults from `service/config.rs:176-230` unless noted. Pins are in `k8s/frankfurt/apps/st-wallet-tracker*.yaml`.

| # | Env name | Read at | Code default | What it switches | Pinned in production manifest |
|---:|---|---|---|---|---|
| 109 | `WT_READS_FROM_CARD` | WT/service/config.rs:140,1284 | on | Card-shaped API answers read the stored card (`wallet_card`, `pos_state`) instead of a fold | not pinned |
| 110 | `WT_READS_FROM_CARD_DENY` | WT/service/config.rs:142,1285 | empty | Wallets forced onto the fold path | not pinned |
| 111 | `WT_CALENDAR_FROM_ROWS` | WT/service/config.rs:138,1283 | on | Calendar from `wallet_bucket` rows; off always uses the read fold | not pinned |
| 112 | `WT_MARKS_CH_LATEST` | WT/service/config.rs:144,1286 | on | Mark fallback reads `pulse.candles_1m_last_close` before 7-day candles | not pinned |
| 113 | `WT_PROVISIONAL_SEED` | WT/service/config.rs:145,1287 | on | Provisional seed card from `pulse.trades` while the first walk runs | not pinned |
| 114 | `WT_USD_AT_WRITE` | WT/service/config.rs:149,1288 | on | Card USD computed at write time, so reads need no rate book | not pinned |
| 115 | `WT_CARD_STORE` | WT/service/store/card_ch.rs:325 | unset = clickhouse; any other value refuses boot | Backend of stored cards (only ClickHouse since TRE-9464) | not pinned |
| 116 | `WT_RAW_ARCHIVE` | WT/service/config.rs:116,1208 | on | Writes `raw_tx` (the re-derive source) | not pinned |
| 117 | `WT_COMPAT_SHADOW` | WT/service/compat/mod.rs:83,118 | on | Publishes compat frames on `wt:shadow:<channel>` and runs the diff; Redis, no ClickHouse read (INFERRED from the module docs) | `on` (st-wallet-tracker.yaml:229) |
| 118 | `WT_COMPAT_WALLET_PUB` | WT/service/compat/mod.rs:84,119 | on | Live compat publish to the wallet channel | `off` (st-wallet-tracker.yaml:230) |
| 119 | `WT_WALK` | WT/service/history/mod.rs:144,483 | on | History walker (RPC walks that write `raw_tx`, `wallet_tx`, `legs`, coverage); reads `wt` coverage | `on` (st-wallet-tracker-walker.yaml:196) |
| 120 | `WT_WALK_LANES` | WT/service/history/mod.rs:166 | 8 (1 to 8) | Slot-window lanes per walk | `4` (walker.yaml:231) |
| 121 | `WT_WALK_CONCURRENCY` | WT/service/history/mod.rs:164 | 4 (1 to 64) | Walks in flight per process | `2` (walker.yaml:230) |
| 122 | `WT_WALK_DAILY_CREDITS` | WT/service/history/mod.rs:147 | 0 = unlimited | Daily provider credits for walks | `1000000` (walker.yaml:219) |
| 123 | `WT_WALK_USER_ADD_UNCAPPED` | WT/service/history/mod.rs:158 | on | A user-added wallet's walk skips the daily budget | `on` (walker.yaml:228) |
| 124 | `WT_WALK_USER_NEW_WALLETS_PER_DAY` | WT/service/history/mod.rs:171 | 0 = unlimited | New wallets a user may have walked per UTC day | `1000000` (st-wallet-tracker-api.yaml:123) |
| 125 | `WT_WALK_INTAKE_FROM` | WT/service/history/mod.rs:184 | 2026-10-15 | First day the arm intake queues history | `2026-10-15` (walker.yaml:229) |
| 126 | `WT_TAIL_DAILY_CREDITS` | WT/service/history/mod.rs:175 | 50,000 | Credits for prewarm tail refreshes of unarmed wallets | `300000` (st-wallet-tracker-api.yaml:133) |
| 127 | `WT_FOLD_CACHE_MB` | WT/service/config.rs:122; defaults :225 | 512 | Size of the in-RAM fold cache (reads of `wallet_tx`, `legs` are cached) | `256` (st-wallet-tracker-api.yaml:135) |
| 128 | `WT_FOLD_PAGE_TXS` | WT/service/config.rs:123; defaults :226 | 20,000 txs per page (0 = whole read) | Page size of a fold above the whole-row budget | not pinned |
| 129 | `WT_FOLD_WHALE_REFOLD_SECS` | WT/service/config.rs:124; defaults :227 | 300 | How long a whale wallet answers its last fold | not pinned |
| 130 | `WT_CH_API_PERMITS` | WT/service/config.rs:49,880; defaults :183 | 16 (1 to 16) | Concurrent ClickHouse reads of the API role | `12` (st-wallet-tracker-api.yaml:137) |
| 131 | `WT_CH_LIVE_PERMITS` | WT/service/config.rs:50,875; defaults :184 | 8 (1 to 8) | Concurrent ClickHouse reads of the writer role | not pinned |
| 132 | `WT_API_FOLD_WARM` | WT/service/rebuild.rs:117 | on | API pods keep the `wt_ledger_ready` fold warm-up listener | not pinned |
| 133 | `WT_CARD_SEED` | WT/service/rebuild.rs:129 | on | Walker's card seed sweep: durable rebuild request for every armed, walked wallet with no card head | not pinned |
| 134 | `WT_REBUILD_IN_WALKER` | WT/service/rebuild.rs:114 | on | Walker rebuilds cards when a walk ends | not pinned |
| 135 | `WT_REBUILD_CONCURRENCY` | WT/service/rebuild.rs:119 | 2 (max 8) | Rebuild folds in flight in the walker | not pinned |
| 136 | `WT_HOT_SEED_ROWS` | WT/service/events/config.rs:31; defaults :49 | 196,607 rows | Row budget of the hot-card seed read (size limit) | not pinned |
| 137 | `WT_UI_HOT_POSITIONS` | WT/service/events/config.rs:28; defaults :42 | 200,000 | Hot position cap of the UI events book (size limit) | `50000` (st-wallet-tracker.yaml:245) |
| 138 | `WT_HOT_CARDS` | WT/service/events/config.rs:30 (table :12) | on | Hot card state (seed from ClickHouse, advance, whole card) runs even with `WT_UI_EVENTS` off; off: every tx invalidates the card | not pinned |
| 139 | `WT_CKPT_BOOK_MAX` | WT/service/events/config.rs:36; defaults :55 | 8,192 | Checkpoint book size limit | not pinned |
| 140 | `WT_CKPT_TAIL_ROWS` | WT/service/events/config.rs:33; defaults :52 | 4,096 | Catch-up tail rows | not pinned |
| 141 | `WT_KOL_PREWARM` | WT/service/history/kol.rs:59 | on | Walker prewarm of KOL wallets (6 h cycle) | `on` (walker.yaml:259), `WT_KOL_EVERY_HOURS`=6 (:262), `WT_KOL_MAX_PER_CYCLE`=500 (:261) |
| 142 | `WT_UI_EVENTS` | WT/service/events/config.rs:26 (table :8) | on | UI event stream of the tracker (Redis, runtime switch) | `off` (st-wallet-tracker.yaml:232) |
| 143 | `WT_COPY_EMIT` | WT/service/copy/config.rs:28 (table :8) | on | Copy-trade fills into Redis stream `copyfills:{region}` | `off` (st-wallet-tracker.yaml:231) |

Count: 143 numbered rows, 146 distinct env names (row 39 carries four).

### 3.2 Pinned values that differ from the code default (the ones to compare first)

| Flag | Code default | Manifest | Effect in production at this commit |
|---|---|---|---|
| `HOLDER_HYDRATE` | on | `0` | Holder books are walked by RPC, not hydrated from ClickHouse |
| `TRADER_ROLLUP_READ` | off | `on` | Top Traders reads `pulse.trader_pnl_daily` for closed days |
| `CH_MINT_DAILY_READ`, `CH_MINT_DAILY_MV` | off | `1`, `1` | Coverage and counters read `pulse.mint_daily` |
| `TERMINAL_CANDLE_1M_READ` | off | `1` | `pulse.candles_1m` serves resolutions of 1m and up |
| `TERMINAL_CANDLE_MV_TRUSTED_AFTER_UNIX` | unset (raw) | `1787011200` | MV rungs only for ranges starting at or after 2026-08-18 00:00 UTC |
| `TERMINAL_POOL_CANDLE_MV`, `CANDLES_POOL_SCHEMA` | off | `1`, `1` | per-pool candle tables serve `?pool=` charts |
| `CH_POINT_LOOKUP_MAP` | off | `1` | creates and graduations point lookups held in RAM |
| `TOKEN_CARD_STICKY_RECENT_FIRST` | off | `1` | skips the durable `token_card` read when a recent image is held |
| `COHORT_SCAN_MARKS`, `COHORT_CARD_BIRTH`, `COHORT_COVERAGE_STATE`, `COHORT_PROOF_CLOSE`, `COHORT_PROVE_ON_SAME`, `COHORT_READBACK_CACHE` | off | `on` each | cohort reads use the slim marks table, the card, and a RAM cache |
| `CH_ZERO_AUTHORITATIVE`, `CH_BOUND_RAW_READS` | off | `1`, `1` | rollup zeros served as zero; raw reads carry a lifecycle floor |
| `CH_COLD_COMPACT` | off | `1` | compaction pass runs (needs `CH_COLD_RETENTION`, not pinned) |
| `ST_BOARD_PAGES` | off | `1` | Pulse pages read the published board (Gap 1) |
| `KOL_DAY_INCREMENT` | off | `1` (st-api and st-indexerd) | KOL day chunks by increments |
| `KOL_SCAN_WARM_ENABLED` | on | `false` | scan card warmer off |
| `WT_TRACKER_STRICT` | on | `off` | tracker misses fall back to the legacy ledger |
| `CH_TRADES_MINT_ORDERED`, `CH_TRADES_RECENT`, `CH_TRADES_RECENT_READ` | off | `0`, `0`, `0` | `pulse.trades` stays slot-first, no `trades_recent` |
| `DEV_LIFETIME_ENABLED` | on | `off` | dev lifetime fill spends nothing |
| `ST_ATH_AUTO_REPAIR` | on | `0` | no boot ATH repair survey |

### 3.3 The ten flags that matter most for ClickHouse read volume

Volumes are the Phase 1 and Phase 2 figures quoted in `evidence/phase2/code-query-inventory-pulse.md` (per day, shape level), not new measurements. The direction (adds or removes load) is from the code.

| Rank | Flag | Why it matters | Pinned |
|---:|---|---|---|
| 1 | `TERMINAL_ATH_SUMMARY_READ` (with `CH_BOUND_ATH`) | ATH seed runs after every counter rebuild. Without the summary rung each seed goes to a raw read: ATH_SEED `pulse.trades` 5,777 calls/d, 5,001 GB/d, and `pulse.candles_1m` 49,662 calls/d, 1,564 GB/d are measured with it on | `1`; `CH_BOUND_ATH=1` |
| 2 | `CH_MINT_DAILY_READ` + `CH_MINT_DAILY_MV` (with `CH_ZERO_AUTHORITATIVE`, `CH_ROLLUP_ERROR_NO_RAW`) | Moves coverage and counter reads from raw `pulse.trades` to `pulse.mint_daily`: 106,477 calls/d at 63.4 GB/d on the rollup; the raw paths left (coverage 421.4 GB/d, COUNTERS_SPLIT 376.1 GB/d) are what a gate failure falls back to | `1`, `1`, `1`, `0` |
| 3 | `CH_BOUND_RAW_READS` (master) and the four `CH_BOUND_*` kill flags | Adds a lifecycle floor to every raw per-mint read; without it these reads scan the whole slot-first table | `1` |
| 4 | `TRADER_ROLLUP_READ` (with `CH_TRADER_PNL_CHECK`, `TRADER_PNL_MV`) | Top Traders lifetime from the rollup; the comment records the raw lifetime read at 0.7 to 1 TB/day (`st-indexerd.yaml` comment at :1183-1187) | `on`, `1`, `1` |
| 5 | `TERMINAL_CANDLE_1M_READ` + `TERMINAL_CANDLE_MV_TRUSTED_AFTER_UNIX` | Picks `candles_1m` vs `candles_1s` vs raw `pulse.trades` for every chart read (measured 66 ms and 28.6 MiB on `candles_1s` against 25 ms and 11.1 MiB on `candles_1m`, 25 h range, `st-indexerd.yaml` comment at :1696-1709) | `1`, `1787011200` |
| 6 | `CH_POINT_LOOKUP_MAP` | Removes repeated `pulse.creates` and `pulse.graduations` point reads: 124 K calls / 0.50 TB and 121 K calls / 0.23 TB a day at the 10-27 measurement (`point_lookup_map.rs:7-10`) | `1` |
| 7 | `COHORT_READBACK_CACHE` (with `COHORT_SCAN_MARKS`, `COHORT_CARD_BIRTH`, `COHORT_COVERAGE_STATE`) | `pulse.cohorts` one-mint reads: 39,947 calls/d, 36.2 GB/d (Phase 2 shape table); the cohort scan reads `pulse.trades` unless the marks copy covers the day | `on` each |
| 8 | `CH_TRADES_RECENT_READ` (with `CH_TRADES_RECENT`, `CH_TRADES_RECENT_SEED`) | Off: boot window backfill (about 13 M rows per chunk), restart replay, gap-heal probes and shed redrive read the full `pulse.trades`. On would move them to a 3-day table | `0`, `0`, `0` |
| 9 | `TRADE_BACKFILL_ENABLED`, `GAP_HEAL_ENABLED`, `CATCHUP_ENABLED` (and `ST_RECOUNT`, `ST_SHED_REDRIVE`) | Background producers that read `pulse.trades`, `pulse.coverage` and `pulse.watermark` on 30 s to 1 h sweeps. They are ON in code and absent from the manifest on purpose; the live state is only on the pods | not pinned |
| 10 | `WT_TRACKER_READS` (with `WT_READS_FROM_CARD`, `WT_TRACKER_STRICT`, `KOL_SOURCE`) | Decides whether a wallet card is built by the tracker (ClickHouse `wallet_card`) AND the legacy ledger fold (st-api, `WT_CARD`) or only one. With `STRICT=off` the legacy ledger reads still run beside the tracker. `KOL_SOURCE=both` (default) adds the in-house `pulse.trades` day-chunk scan, about 2 GiB per sweep (`kol_leaderboard.rs:88-89`) | `on`, not pinned, `off` |

### Could not determine

- The live environment of any pod. The table is git at `7541a10fc9`. Four things can differ: `kubectl set env` changes, the live `st-wallet-tracker-flags` ConfigMap, values added to the SOPS secrets after the key-name check, and a deployed image older than this commit.
- The SOPS secret VALUES (only key names were readable). The key-name check shows none of the 146 flags is a secret key, but a secret key could still shadow a flag if a name is spelled differently.
- Whether other crates read ClickHouse-related flags that I did not list: `st-ai`, `st-mcp`, `st-botd` (no ClickHouse), `st-common`, `st-wallet-tracking`. I covered `st-indexer`, `st-api` and `st-wallet-tracker` by name search over `env::var`, `*_ENV` consts and `env_*` helpers (1,197 name hits); flags with other reading idioms (for example a shared `FromEnv` struct) may be missing.
- About 40 more `WT_*` variables exist in `st-wallet-tracker` (stream, governor, heal, checkpoint, followup, copy, shadow). I listed those that change a ClickHouse read or set a read size limit. The others change RPC budgets, writer batching or Redis publishing.
- The `*_RELAYOUT` flags (`CH_COHORTS_RELAYOUT`, `CH_CANDLES_1M_RELAYOUT`, `CH_MINT_PRICE_SUMMARY_RELAYOUT`, `CH_WALLET_LINKS_RELAYOUT`, `CH_HOLDER_SNAPSHOTS_RELAYOUT`, `CH_CANDLE_DAY_HIGH_RELAYOUT`, `CH_TRADES_UNPRICED_RELAYOUT`, `CH_TRADES_MARKS_RELAYOUT`, all pinned in the manifest at `st-indexerd.yaml:1094-1150`) exchange table layouts at boot. I did not read what table a read hits before and after an exchange.
- `TERMINAL_CANDLE_MV` is on by default and not pinned, but the read still stays on raw trades without a trusted boundary. I did not trace the full ladder, so the exact table choice for every resolution and range is the Phase 2 chart read ladder (section 3.3 there), not re-derived here.
- Flags that tune a ClickHouse read but are not boolean switches (deadlines, row and byte caps, per-lane thread counts) beyond the ones listed. `CH_QUERY_MEM_BYTES` is pinned at 4,000,000,000 against a code default of 2,000,000,000 (`st-indexerd.yaml:642`).
