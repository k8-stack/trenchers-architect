# S01: how real-time data is delivered today, and what `evm-fold` must do

Date: 2026-11-25. Read-only study. No code was changed, nothing was compiled, no cluster was touched.

## 0. Sources, method, labels

| Short | Ref and commit | Path prefix |
|---|---|---|
| SOL | `origin/main` at `dc0fae9328` | `crates/st-indexer/src/` |
| OLD | `origin/robinhood` at `d45e154138` | `crates/st-indexerd-evm/src/` |
| NEW | `origin/feat/hood-v3` at `1e91402fa6` | `crates/st-indexerd-evm/src/foldv3/` |

All three were read through git objects (`git show`, `git grep`) after `git fetch origin main robinhood feat/hood-v3`. Every `file:line` below is at the commit in this table.

Labels:

- CODE: I read the line myself at the commit above.
- COMMENT: a figure that a code comment states. It is the author's measurement, not mine.
- CONSTANT: a value written in the code. It is not a measured latency.
- NOT VERIFIED: taken from an earlier audit or inferred. I did not read it to the bottom.

There are no latency measurements in this report. I ran nothing. Where a number appears it is a CONSTANT or a COMMENT and is marked.

Limits of this study: the Solana crate is about 150,000 lines in the files that matter (`registry/mod.rs` 85,014 lines, `bin/st-indexerd.rs` 55,330 lines). I traced the trade path by search and read the parts named below. I did not read `st-ws-server` or the frontend beyond the lines cited.

## 1. The answer in short

1. **Solana publishes before the durable write, always.** A trade is decoded from a `processed` stream frame, folded into the in-memory token card, and sent to the fan-out in one synchronous step. The ClickHouse row is handed to a writer channel afterwards with `try_send`. In production the writer flushes on a 5,000 ms timer (CONSTANT) and holds rows until the slot is confirmed. The screen never waits for any of that.
2. **Solana corrects the screen when a block is dropped.** A fork watch and a slot-status feed decide which slots were abandoned. The card counters step back, and the room gets a `trades_retracted` frame. The durable writer drops the rows of an abandoned slot.
3. **The old Robinhood indexer also publishes before the durable write, but it is not instant.** A socket log waits in a channel for the single-owner loop. On this chain the loop is always busy walking, so the trade frame is built only after that loop step's RPC calls. On the idle path there is a fixed 150 ms settle sleep (CONSTANT). `stats` and board cards go out only on the loop tick, cards at most once per token per 1,000 ms (CONSTANT). Uniswap v4 swaps are never published at the head: they are published after the walk at depth 8, after the ClickHouse insert was acknowledged, on a 2 s tick (CONSTANT).
4. **The old Robinhood indexer never takes a frame back.** A socket log flagged `removed` is ignored for trades.
5. **The new indexer publishes nothing.** It has a `newHeads` socket used only as a signal that a window may be ready. It commits 20-block windows at depth 8. Its in-memory registry holds most of what a card needs, except token decimals, name, symbol and image, which it never reads.
6. **Recommendation:** a separate live task in `evm-fold` that decodes socket logs with the same pure decoders, keeps a small head overlay in memory, and publishes in the same turn as the socket read. It never writes ClickHouse and never touches the fold's state. The commit loop tells it what was committed, and the live task reconciles: anything it published that was not committed is taken back, anything committed that it did not publish is published then. Section 6 has the details and section 7 lists 21 places where brief T11a is wrong or incomplete.

## 2. PART 1: Solana (`st-indexer`), one trade from the stream to the browser

### 2.1 Where frames arrive, and at which commitment

| Fact | Evidence |
|---|---|
| The stream is Yellowstone gRPC (Shyft in production) or Helius LaserStream | CODE `laser.rs:1-12` |
| The default commitment is `processed` | CODE `laser.rs:1304-1308` (`DEFAULT_PUMP_COMMITMENT = CommitmentLevel::Processed`) |
| It can be changed with `ST_PUMP_COMMITMENT` | CODE `bin/st-indexerd.rs:7312-7314` |
| Production does not set it, so production runs at `processed` | CODE: `git grep ST_PUMP_COMMITMENT origin/main -- k8s` returns nothing |
| The code comment on why: `confirmed` or `finalized` "add ~1-13s of uniform delivery lag to every event" | COMMENT `laser.rs:1305-1307` |
| The block time of a row does not wait for the block's meta frame. The module says "NOTHING WAITS": the slot's clock comes from a Clock account update that arrives before the slot's transactions; if no exact source is known yet the row keeps an estimate and is counted | CODE `trade_block_time.rs:20-45` |

A `processed` block is one the node executed, not one the cluster kept. So Solana publishes data that can still be replaced.

### 2.2 The token registry and the card

| Fact | Evidence |
|---|---|
| The registry is `TokenRegistry`, in process memory. Cards are `DashMap<String, Arc<TokenState>>` keyed by mint | CODE `registry/mod.rs:8380-8381` |
| A card is `TokenState`. It has about 145 public fields: identity, price, market cap, counters, volume windows, fees, ATH, cohort figures, holders, pool and liquidity facts | CODE `registry/mod.rs:5006` onward (field count by `grep` of `pub <name>:` lines between 5006 and 6500) |
| Boards are served from this memory, not from ClickHouse | NOT VERIFIED here; stated by `evidence/phase3/boards-lab-flags-code-trace.md` section 1.0 at an older commit |
| A card is created by a create event (`apply_create_genesis`) or, if the first thing seen is a trade, as a shell built from that trade | CODE `registry/mod.rs:24288`, `registry/mod.rs:18769` (`TokenState::shell_from_trade`) |
| Every trade goes through one fold, `handle_trade`. The live stream, the restart replay, the chain catch-up and the backfill all call it | CODE `registry/mod.rs:18373`, COMMENT `registry/mod.rs:18613-18616` |

### 2.3 The order of work for one fill

The live handler, for each decoded fill of a transaction (the Boop venue is shown; the other venues have the same shape at `bin/st-indexerd.rs:19228, 19457, 19656, 19859, 20386, 20600, 20773, 20964`):

| Step | What happens | Evidence |
|---|---|---|
| 1 | `registry.handle_trade(...)`: the card is updated in memory | CODE `bin/st-indexerd.rs:19046` |
| 2 | Inside the same call: `fanout.send(PulseEvent::Trade { state, seq, epoch, .. })`. The frame carries the fresh card, a `seq` and the process `epoch` | CODE `registry/mod.rs:18747-18754` |
| 3 | Bot signals are computed after the send to the screen, on purpose: "their computation must never sit between a trade and the pulse stream" | COMMENT `registry/mod.rs:18756-18757` |
| 4 | The row is built. The card's ATH and header price are raised and pinned from the row, and the token's room is fed (tape, live bar) | CODE `bin/st-indexerd.rs:514, 529, 537` |
| 5 | `ch.try_send(WriterEvent::Trade(rec))`: the row is handed to the ClickHouse writer channel. It is a `try_send`, never an await | CODE `bin/st-indexerd.rs:582` |
| 6 | The fill's key is noted so it can be retracted later | CODE `bin/st-indexerd.rs:589` |

The comment at the writer start says it in one line: "We use `try_send` on the hot path so a slow/full ClickHouse never stalls ingestion; the registry stays authoritative" (COMMENT `bin/st-indexerd.rs:29054-29061`).

### 2.4 Where the frame is built and published

| Path | Detail | Evidence |
|---|---|---|
| In-process fan-out | `tokio::broadcast`, capacity 16,384 (CONSTANT). The registry sends, it never waits for a receiver | CODE `fanout/broadcast.rs:37` |
| Board frames | A bridge task drains the broadcast and publishes on Redis channel `pulse:events`, as `<mint>|<json>`. One awaited `recv()`, then `try_recv()` until empty, at most 128 frames (CONSTANT) per Redis pipeline round trip. It coalesces only what is already waiting; there is no timer | CODE `fanout/redis_bridge.rs:26-43, 62, 70, 684-700` |
| Board frame size | A full card is sent as a keyframe on first sight, on a phase change and every 10 s (CONSTANT). Other trades send a small `PriceUpdate` delta. Every trade sends something | CODE `fanout/redis_bridge.rs:72-90` |
| Token page frames | Rooms. One actor per token owns the tape, the open bars and the wallet ledger. Frames go to Redis channel `room:events` as `<mint>|<msgpack>`, at most 256 per pipeline (CONSTANT) | CODE `terminal/rooms.rs:1-30`, `fanout/room_bridge.rs:1-15, 49` |
| Room flush | `TERMINAL_ROOM_INSTANT_FLUSH` is on by default: a room drains its frames on the same actor turn as the input that made them. A 250 ms timer (CONSTANT, `DEFAULT_COALESCE_MS`) carries only clock work and leftovers | CODE `terminal/rooms.rs:5694-5720` |
| `terminal_trade` frame | Sent on the pulse fan-out for tokens that a terminal page is viewing | CODE `registry/mod.rs:10787-10792`, COMMENT `registry/mod.rs:10757-10760` |
| Lag | If the bridge falls behind the broadcast, it counts the skipped events and owes the clients a `resync` frame | CODE `fanout/redis_bridge.rs:681-700, 719-745` |
| Browser hop | `st-ws-server` subscribes to both channels and forwards to sessions | NOT VERIFIED here beyond the module comments above |

### 2.5 Where ClickHouse is written relative to the publish

| Fact | Evidence |
|---|---|
| The writer batches. It flushes a partial batch by age: 1,000 ms by default (CONSTANT), 5,000 ms in production (CONSTANT) | CODE `persistence/clickhouse.rs:953-957`, `k8s/frankfurt/apps/st-indexerd.yaml:662-663` |
| The author's reason for the long timer: "liveness for the trenches page is carried by the registry/WS hot path, not the durable writer" | COMMENT `persistence/clickhouse.rs:953-956` |
| The writer has a confirmation gate. A row reaches `pulse.trades` only once its slot is confirmed. A row of an abandoned slot is dropped. A pending row is held and re-checked every 150 ms (CONSTANT) and whenever the confirmed watermark moves | CODE `confirmed_gate.rs:1-14, 159` |
| The gate fails open: unhealthy feed, a 30,000 ms hold cap (CONSTANT), a row cap, shutdown | CODE `confirmed_gate.rs:80-91, 162` |
| The gate runs whenever the slot-status feed runs (`ST_SLOT_STATUS`). The code default is off. Production sets it to 1 | CODE `confirmed_gate.rs:171-172`, `slot_status.rs:145-152`, `k8s/frankfurt/apps/st-indexerd.yaml:1009-1010` |

**Is anything published before the durable write? Yes, everything.** The card update and the fan-out send are steps 1 and 2. The row enters the writer channel at step 5, then waits for the batch timer and for slot confirmation. No frame waits for ClickHouse.

### 2.6 A dropped slot or a fork

| Piece | What it does | Evidence |
|---|---|---|
| Fork watch | Decides which slots that delivered live trades were never kept. Proofs: a finalized slot's parent link (every tracked slot between parent and child is orphaned), a dead slot, and a depth fallback. A slot with no proof within 512 slots (CONSTANT) is "unknown" and kept | CODE `laser/fork_watch.rs:1-47, 55` |
| Card retraction | Fork verdicts are applied to the registry from the ingest path. The card's counters, volume, fees, windows and price step back for the fills of an orphaned slot | CODE `registry/mod.rs:10866-10878` (`note_ingest_slot` calls `drain_fork_verdicts`), `live_retract.rs:11-19` (the boundary table) |
| Screen retraction | `live_retract` takes back the room tape, the room ledger, the live bars, the served memory-first candles and the card's ATH, with a `trades_retracted` room frame. It is always on | CODE `live_retract.rs:1-19, 73-81`, `terminal/rooms.rs:2834` |
| Early, provisional | With the slot-status feed, a slot that the confirmed chain bypassed is retracted from the screen at once and restored if it turns out to be kept | CODE `live_retract.rs:34-40` |
| Completeness | The resolver re-judges every pending slot on each wake and on a 250 ms safety tick (CONSTANT). "complete, never a best-effort broadcast" | CODE `live_retract.rs:42-47, 113` |
| Late frames | A screen update for a fill that is already off the screen is withheld, so it cannot bring the fill back | CODE `live_retract.rs:956-963`, `registry/mod.rs:10766-10786` |
| Durable side | The gate drops rows of abandoned slots before they reach `pulse.trades` | CODE `confirmed_gate.rs:20-28` |

So Solana's rule is: the screen may run ahead of the truth, the store may not, and what the screen showed wrongly is taken back by a complete detector.

### 2.7 Restart

| Step | Evidence |
|---|---|
| Once per second (CONSTANT) every card is written to the Redis hash `registry:snapshot`, with `last_snapshot_slot` in `registry:meta` | CODE `persistence/snapshot.rs:1-8, 88` |
| At boot the snapshot is paged back with `HSCAN` and each card restored, before the stream subscription starts | CODE `persistence/snapshot.rs:9-18` |
| Volume windows are not in the snapshot. They are rebuilt from the last 24 h of trades in ClickHouse | COMMENT `bin/st-indexerd.rs:8046-8052` |
| Trades that reached ClickHouse after the snapshot are replayed into the registry, deduplicated by `(signature, event_index)` | COMMENT `bin/st-indexerd.rs:8115-8122` |
| Every boot writes a restart-gap record and queues a re-ingest of the hole | CODE `restart_gap.rs:1-45` |
| A new process has a new `epoch` on every frame, so a client can tell a restart from a gap | CODE `registry/mod.rs:18752`, `registry/mod.rs:10753-10755` |

## 3. PART 2: the existing Robinhood indexer (`evm-indexer` on `origin/robinhood`)

### 3.1 Two lanes, two different behaviours

| Lane | What it reads | When it publishes |
|---|---|---|
| Curve lane (Pons, Flap) | Socket logs at the head, and an `eth_getLogs` walk that stops 8 blocks below the head | Before the ClickHouse insert of the row, at the first chance the single-owner loop gets |
| v4 pool lane | An `eth_getLogs` walk only, at `head - safe_depth`, every 2 s | After the ClickHouse insert was acknowledged |

### 3.2 The curve lane, one trade from the socket to Redis

| Step | What happens | Evidence |
|---|---|---|
| 1 | One WebSocket session subscribes to curve-topic logs, `newHeads`, and `Transfer` logs of the newest tracked tokens. Logs and heads go into ONE `mpsc` channel of 65,536 (CONSTANT) with `try_send`, so their order is kept. A full channel drops the frame and counts it | CODE `bin/evm_indexer.rs:110, 627-682` |
| 2 | The channel is drained by the main loop, which is the one owner of all state: at the top of each loop step, and during the wait between steps | CODE `bin/evm_indexer.rs:874-883, 1210, 1317-1365` |
| 3 | `apply_live`: a header only records the block's timestamp. A log goes to `observe` | CODE `bin/evm_indexer.rs:1286-1301` |
| 4 | `observe`: one decode path shared by the socket and the walk. A launch updates the registry and publishes a `new` frame at once if the block is above the publish floor. A trade is only put into `pending`, keyed by `(block_number, log_index)` | CODE `indexer.rs:1232-1241, 1283-1291, 1332-1338` |
| 5 | `build_rows_with`: for each pending trade, find the token in the registry, get the block time, build the row, call `writer.stage(&row)` | CODE `indexer.rs:3143-3282` |
| 6 | If the writer's insert-once set accepted the row and the block is above the floor: publish `terminal_trade`, fold the trade into the vitals, publish the touched `bar`, and mark the board card dirty | CODE `indexer.rs:3283-3363` |
| 7 | Only then the flush: one INSERT to ClickHouse | CODE `indexer.rs:3571-3577` (fast path), `indexer.rs:3883, 3955` (walk commit) |

The comment at step 6 states the intent: "Before the flush, deliberately: the socket path exists for latency, the buffer is retained and retried on a failed flush, and a frame is not the system of record" (COMMENT `indexer.rs:3283-3289`).

**So the old indexer also publishes before the durable write.** The frame leaves on the writer's in-memory verdict, not on the insert.

### 3.3 What a frame waits for in the old indexer

This is the part the earlier audits got only half right. There are two loop shapes.

**The busy shape (the normal one on this chain).** `next_scan_span` returns a span whenever the watermark is more than 8 blocks behind the head, so the loop walks and `continue`s on every step and never reaches the wait (CODE `bin/evm_indexer.rs:1054-1075`; COMMENT `bin/evm_indexer.rs:885-890`: "the loop never idles ... zero entries in 17 minutes"). In this shape a socket trade waits for all of this before its frame is built:

| Waits for | Evidence |
|---|---|
| The loop to come round and drain the channel | CODE `bin/evm_indexer.rs:874-883` |
| `eth_blockNumber` | CODE `bin/evm_indexer.rs:927` |
| `eth_getLogs` for the walk span | CODE `bin/evm_indexer.rs:945` |
| Metadata, curve price and media `eth_call` batches (64 tokens each, CONSTANT; media runs twice) | CODE `bin/evm_indexer.rs:947-954` |
| `eth_getLogs` for `Transfer` over the same span | CODE `bin/evm_indexer.rs:971` |
| Inside `commit_scan`: a ClickHouse lookup of unknown curves, and a header fetch for any block whose time is not cached | CODE `indexer.rs:3150-3164` |

The author's own figure for one walk step is 0.83 s (COMMENT `bin/evm_indexer.rs:886-887`, ft-1, 2026-09-13). I did not measure it.

**The idle shape.** When the loop is caught up it waits for the tick or the socket. The first socket message wakes it, then it sleeps `LIVE_SETTLE = 150 ms` (CONSTANT) so the block header can arrive, drains the burst, and runs the fast path (`commit_live_fast`) (CODE `bin/evm_indexer.rs:1303-1348`). The fast path skips the curve lookup but still resolves block times, by RPC if the header did not arrive (CODE `indexer.rs:3150-3164`).

**Frames that only go out on the tick**, in both shapes:

| Frame | Rule | Evidence |
|---|---|---|
| `stats` (ticker and 5-minute strip) | On the loop tick, for tokens whose figures moved | CODE `bin/evm_indexer.rs:902-904`, `indexer.rs:2028-2069` |
| `bar` closed by the clock | Same tick | CODE `indexer.rs:2035, 2050-2053` |
| Board card (`metadata_update` with live figures) | On the tick or the fast path, at most one per token per 1,000 ms (CONSTANT `CARD_WINDOW_MS`) | CODE `board_cards.rs:40`, `indexer.rs:3529-3560`, `bin/evm_indexer.rs:908-909, 1362-1363` |
| `cohort_update` | On the tick or the fast path, only when changed. Fed by socket `Transfer` logs of the newest 200 tracked tokens through an overlay on the holder ledger | CODE `bin/evm_indexer.rs:897, 1356`, `indexer.rs:2076-2092, 1637-1700`, `config.rs:112` |
| `status` | On the tick, only when the verdict changed | CODE `bin/evm_indexer.rs:920`, `indexer.rs:1180` |

In the busy shape the tick pushes run at the top of the next loop step, which is after the previous step's ClickHouse insert and watermark write. So `stats` and cards for a trade do wait for a ClickHouse write: the one of the step that built the trade frame.

### 3.4 The v4 pool lane

| Fact | Evidence |
|---|---|
| It reads `PoolManager` logs by `eth_getLogs` up to `head - safe_depth`, on a 2 s tick (CONSTANT) | CODE `pool_lane.rs:88, 222-223, 1928` |
| "THE ORDER IS WRITE, THEN PUBLISH. A frame goes out only for a row whose `trades` insert was acknowledged" | COMMENT `pool_lane/tape.rs:8-11`; CODE `pool_lane/tape.rs:149-177` |
| Its trade frames carry no supply (market cap is null) and all four cohort flags are `false`, because the cohort sets live in the other lane's memory | CODE `pool_lane/tape.rs:66-103` |

So for Uniswap v4 swaps the old indexer published after the walk at depth 8 and after the database write. There is no head publish for pool swaps in the old code at all.

### 3.5 Where a frame gets its facts

| Fact in the frame | Source | Evidence |
|---|---|---|
| Token, curve, deployer, quote asset, graduation threshold | The in-memory registry `CurveRegistry`, keyed by token with a curve index, filled from launch events and from a boot seed of the newest launches | CODE `registry.rs:42-126, 138, 167, 419-432`, `indexer.rs:2685` |
| Token and quote decimals, name, symbol, supply, image | The same registry entry, filled later by `eth_call` batches on the loop. Unknown stays `Unknown`, never a guess | CODE `registry.rs:74-99`, `indexer.rs:2909` |
| Scaled amounts and price | `scale` returns `None` when decimals are unknown. The raw amounts are always in the frame as strings | CODE `publisher.rs:571-592, 798-802` |
| Dollar rate | An in-memory table refreshed every 30 s (CONSTANT) by its own task, from on-chain pools and Coinbase. Read at push time. A rate older than 300 s (CONSTANT) is treated as unknown | CODE `quote_usd.rs:79, 81, 244-263`; `publisher.rs:584` |
| `is_dev` | Trader equals the registry deployer | CODE `indexer.rs:3318-3321` |
| `is_sniper`, `is_bundler`, `is_insider` | In-memory sets per token. Snipers are judged in `build_rows` from the launch block. Bundlers are judged when the block closes, in the walk commit | CODE `indexer.rs:3230-3267, 3292-3303, 2155` |
| Block time | The `newHeads` cache, else `eth_getBlockByNumber`. A trade with no block time is held, not stamped with the clock | CODE `indexer.rs:3196-3224, 1416-1418` |
| `seq`, `epoch` | One `Publisher`. `seq` is taken under a lock together with the queue push. `epoch` is boot time in ms | CODE `publisher.rs:482-494, 556-565` |
| Channel and envelope | `robinhood:pulse:events`, `<token>|<json>`. Queue of 4,096 and pipelines of 128 (CONSTANTS). `try_send`, never an await. A dropped frame owes a `resync`, which is sent again until Redis acknowledged it | CODE `publisher.rs:63, 65, 502-515, 762-775, 779-794, 804-900` |
| Dedup | A frame is published only when `EvmWriter::stage` accepted the row, so the socket copy and the walk copy of a log give one frame | CODE `indexer.rs:3279-3290`, COMMENT `publisher.rs:27-34` |
| The publish floor | Frames only for blocks above the boot floor, so a catch-up walk does not push history as news | CODE `bin/evm_indexer.rs:1264-1277`, `indexer.rs:3290` |

### 3.6 Delays written in the old code (constants, not measurements)

| Constant | Value | Where |
|---|---|---|
| `LIVE_SETTLE` | 150 ms | `bin/evm_indexer.rs:1308` |
| Poll tick | `ST_EVM_POLL_SECS` (2 s in the manifest per the phase 4 audit, NOT VERIFIED here) | `bin/evm_indexer.rs:1210` |
| `CARD_WINDOW_MS` | 1,000 ms | `board_cards.rs:40` |
| Pool lane `TICK` | 2 s | `pool_lane.rs:88` |
| `DEFAULT_SAFE_DEPTH` | 8 blocks | `config.rs:200` |
| Rate refresh | 30 s, max age 300 s | `quote_usd.rs:79, 81` |
| Socket reconnect back-off | 1, 2, 4 ... 32 s (per the phase 4 audit) | `transport.rs:96` |
| `PUBLISH_BATCH_MAX` | 128 frames per pipeline, no timer | `publisher.rs:65` |

### 3.7 Known flaws of the old indexer's live path

| # | Flaw | Evidence |
|---|---|---|
| 1 | A trade log flagged `removed` by the provider is ignored. The frame that was sent is never taken back, and the row may already be stored by the fast path | CODE `indexer.rs:1233-1237` |
| 2 | No hash check at all. `newHeads` carries `parentHash`, the classifier reads only number and timestamp | NOT VERIFIED here; phase 4 audit section 2.3 cites `transport.rs:300-312` |
| 3 | The only "reorg" handling is to forget cached block times near the head after a socket reconnect | CODE `indexer.rs:1405-1408`, `bin/evm_indexer.rs:786-801` |
| 4 | The socket's fast path WRITES ClickHouse rows at the head, inside the 8-block unsafe zone, with no retraction | CODE `indexer.rs:3571-3577` |
| 5 | The trade frame is not instant: see 3.3. On the busy shape it waits for a full walk step | CODE as in 3.3 |
| 6 | `stats`, cards, `cohort_update` and `status` are tick-driven | CODE as in 3.3 |
| 7 | Pool swaps are published late and after the write, with null market cap and `false` cohort flags | CODE as in 3.4 |
| 8 | The dollar rate in a frame is the rate at push time, not the rate the stored row will carry | CODE `publisher.rs:584`; phase 6 audit section 3.13 |
| 9 | The registry is seeded with only the newest launches. A trade on an older curve is held up to 3 cycles while storage is asked, then dropped from the push | CODE `indexer.rs:232, 3170-3194` |
| 10 | The vitals (5-minute strip, live bar) start empty after a restart and fill only from new trades | CODE `indexer.rs:2014-2021`, `vitals.rs:13-17, 31` |
| 11 | A dropped socket frame is not re-pushed at the head. The walk publishes it later, 8 or more blocks behind | CODE `bin/evm_indexer.rs:656-673` |

## 4. PART 3: the new indexer (`foldv3` on `origin/feat/hood-v3`)

### 4.1 What exists

| Piece | What it does | Evidence |
|---|---|---|
| The loop | Reads the chain in aligned windows of 20 blocks (CONSTANT default), decodes, folds state in memory, writes one INSERT per table per window, then the checkpoint | CODE `mod.rs:1-4`, `config.rs:8`, `run.rs:1120-1170` |
| Commit depth | A window is fetched only when its LAST block is at least 8 blocks (CONSTANT default) below the head: `window_end + depth <= head` | CODE `config.rs:10`, `window.rs:40-42` |
| So, in blocks | A block is fetched for commit when the head is between 8 and 27 blocks past it. Then come the fetch, the fold and the inserts. This is block arithmetic from the two constants, not a measured time | derived from the two lines above |
| The head socket | `ws.rs` subscribes to `newHeads` only and keeps the highest block number seen. "It is never a source of rows." The loop waits on it instead of polling | CODE `ws.rs:1-2, 92-128`, `run.rs:1449-1454` |
| `headsig.rs` | A pure rule: which head to believe (socket if a header arrived within 5,000 ms, else the polled head), and whether to fetch, wait or poll | CODE `headsig.rs:1-15, 64-72` |
| Reorg handling | A hash ring of every block above `finalized`. A parent-hash mismatch is located, the rows from that window on are removed, the fork epoch is raised and the fold continues. Every 30 s (CONSTANT) the `safe` and `finalized` hashes are checked | CODE `run.rs:31-45, 87, 94-130` |
| Any error | The in-memory fold is thrown away and booted again from the database | CODE `run.rs:12-17` |
| The registry | `Registry`: tokens, a curve index, pools, hooks, the main pool of each token, the Pons pool. Owned by the `Fold` struct, not shared | CODE `fold.rs:239-256, 493-496` |
| Token state | `TokenState` per token, loaded at boot for tokens active in the last 7 days and on first touch otherwise, with eviction | CODE `state.rs:93-170`, `fold.rs:917-976, 1488-1503` |
| Rates | `RateBook`: a trade in minute M is stamped with the rate of the latest closed minute before M | CODE `quotes.rs:136-150` |
| Cohorts | `cohorts::Members` per token beside its holder ledger | CODE `cohorts.rs:226-234` |
| The trader rule | The venue's named beneficiary, unless it is a known router, then the transaction sender. For Uniswap v2, v3 and v4 swaps the trader is always the transaction sender | CODE `fold.rs:628-643` |

### 4.2 What is published

**Nothing.** `git grep -n -i "redis\|publish\|pubsub" origin/feat/hood-v3 -- crates/st-indexerd-evm/src/foldv3` returns three lines: two comments in `ws.rs` about the head signal (`ws.rs:2, 130`) and one test assertion in `enrich.rs:3528`. The crate's `foldv3` has no Redis client and no frame type. This confirms the phase 6 audit section 5.1.

### 4.3 What the in-memory state already holds that a card needs

| Card or frame field | In `foldv3` memory today? | Where |
|---|---|---|
| token, curve, quote token, launchpad, launch block, launch time | Yes | `fold.rs:196-212` (`TokenInfo`) |
| creator (the old `deployer`) | Yes | `fold.rs:209` |
| graduation threshold (raw) | Yes | `fold.rs:212` |
| graduated flag, progress | Yes, in the token's state | `state.rs:102-105` |
| last price, last rate, last trade time | Yes | `state.rs:106-109` |
| lifetime trades, buys, sells, volume, fees | Yes | `state.rs:113-121` |
| supply (raw) | Yes | `state.rs:130` |
| holders, top 10, creator balance | Yes, read off the ledger when a state row is written | `state.rs:131-135` |
| sniper, bundler, insider counts with a `known` flag each | Yes | `state.rs:142-150` |
| cohort membership of a wallet (for the four trade flags) | Yes, per token, when its ledger is loaded | `cohorts.rs:231-234` |
| quote asset decimals | Yes, from the verified list | `quotes.rs:18-26` |
| dollar rate | Yes, by the closed-minute rule | `quotes.rs:143` |
| pools and main pool of a token | Yes | `fold.rs:223-256` |
| **token decimals** | **No.** The fold never reads `token_meta`. Only the enrichment worker (another process mode) writes it | `git grep -l token_meta` over `foldv3` on this ref: `config.rs`, `rows.rs`, `enrich.rs`; not `fold.rs` or `state.rs` |
| **name, symbol, image, description, socials** | **No**, same reason | same |
| **5-minute strip, open 1-minute bar** | **No.** Nothing in `foldv3` keeps a live window or bar | no such type in `foldv3` |
| **anything about blocks above the commit depth** | **No.** The fold has not seen them | `window.rs:40-42` |

Three more facts that shape the design:

1. `Fold::decode_log` and `dispatch_log` are `async fn` on `&mut Fold`. They change committed state as they go, and the fold can read ClickHouse while loading a state or a ledger (CODE `fold.rs:1528-1549`, `fold.rs:1379-1381`). A live task cannot call them.
2. The pure decoders underneath are reusable as they are: `pons::parse_pons_log`, `flap::parse_flap_log`, `venues::uniswap_v4` (CODE `fold.rs:5-6, 75-77, 1646, 1657`).
3. A window's rows are available to the caller after the commit: `Committed { rows, .. }` (CODE `run.rs:1105-1112`). That is the natural place to tell a live task what was committed.

## 5. PART 4: comparison

| | Solana (`st-indexer`) | Old Robinhood (`evm-indexer`) | New Robinhood (`evm-fold`) today |
|---|---|---|---|
| Source of live events | gRPC stream of full transactions | WebSocket logs and heads for curve venues. `eth_getLogs` walk for v4 pools | None for the screen. A `newHeads` socket used as a signal only |
| Commitment or depth at publish | `processed` (the head) | Curve lane: the head (socket). v4 pool lane: 8 blocks below the head | Nothing is published. The commit is at depth 8, in windows of 20 |
| Where the card lives | `TokenRegistry` in process memory. Snapshot in Redis every 1 s | `CurveRegistry` plus vitals in process memory. No snapshot | Registry and token state in process memory, committed state only. No head overlay |
| Who builds frames | The registry, in the same call that folds the trade. Rooms build the token-page frames | The indexer loop, in `build_rows`. The `Publisher` serialises | Nobody |
| What the publish waits for | Nothing but the decode and the in-memory fold. Never ClickHouse, never an RPC | The single-owner loop. On the busy shape: one walk step of RPC calls. On the idle shape: a 150 ms sleep. Never the insert of its own row | Not applicable |
| Added delay in code (CONSTANTS, not measurements) | None on the trade path. Redis pipeline batch up to 128 with no timer. Room residual timer 250 ms for clock work only | `LIVE_SETTLE` 150 ms. Poll tick 2 s. Card window 1,000 ms. Pool lane tick 2 s and depth 8. Rate refresh 30 s | Window 20 blocks, depth 8 blocks, `Wait` 250 ms, on the commit path only |
| Durable write relative to the publish | After. Writer channel, batch timer 5,000 ms in production, held until the slot is confirmed | Curve lane: after, in the same loop step. Pool lane: BEFORE the publish | Only path that exists |
| When a block is replaced | Card counters step back, `trades_retracted` frame to the room, late frames withheld, durable rows of abandoned slots dropped. A complete resolver | Trade: nothing. A `removed` log is ignored, the frame stays, the row may be stored. Holder overlay: a `removed` Transfer is taken back | Stored rows are repaired (remove from the fork window, re-fold, new fork epoch). No frame exists to correct |
| Restart | Hydrate cards from the Redis snapshot, rebuild windows from ClickHouse, replay trades since the snapshot, record and heal the gap. New `epoch` | Re-seed the registry (newest launches) and the insert-once set from ClickHouse. Vitals start empty. New `epoch` | Registry from `tokens` and `pools`, active state from `token_board`. No live state to rebuild |

## 6. PART 5: recommendation for `evm-fold`

### 6.1 The rule to copy

Both existing systems follow the same rule, and Solana follows it fully:

1. The screen is fed from memory at the head. The store is fed behind it. Neither waits for the other.
2. A frame is not the system of record. The durable write is the only source of stored rows.
3. What the screen showed and the chain did not keep is taken back, by a detector that cannot miss a case.

The old Robinhood indexer follows rule 1 only in part (section 3.3) and does not follow rule 3 at all. `evm-fold` should copy Solana's shape, with the old publisher's wire format.

### 6.2 The smallest design

One new task, `live`, inside the `evm-fold` process. It is the only thing that publishes.

```
socket (logs + newHeads, one session)
   └─ live task (one owner of the head overlay)
        decode (pure) ─ registry view ─ fold into overlay ─ build frame ─ Publisher.try_send
                                   ▲                                          │
   commit loop ── after each committed window: try_send(CommittedDelta) ──────┘ (reconcile)
        └─ ClickHouse (unchanged, the only writer)
```

**What triggers a publish: the socket message itself.** The live task reads a log, decodes it, folds it into its overlay and queues the frames in the same turn. There is no channel hop to another owner, no tick, no sleep, no RPC call and no ClickHouse call between the read and `Publisher::send`. The only await on the path is the read of the in-memory rate (a `tokio` read lock, `quote_usd.rs:249-251`).

**Where the card lives: in the live task's memory, and nowhere else.** A `HeadCard` per token that traded in the last 10 minutes:

| Part | Content | Comes from |
|---|---|---|
| Identity | curve, creator, quote, launchpad, launch block and time, threshold | A registry view (below) |
| Display facts | token decimals, name, symbol, image, supply | `token_meta` and the committed state, loaded off the publish path (6.4) |
| Committed figures | lifetime counters, holders, cohort figures, graduated, progress, as of a block | The newest `token_state` row the commit loop reported for the token |
| Head figures | last price, last trade time, the open 1-minute bar, the 5-minute strip | Folded from head trades by the live task. Reuse `vitals.rs` as it is |
| Published keys | the `(block number, block hash, log index)` of every frame-producing log above the commit point | The live task itself, for dedup and for reconciliation |

It is not stored in ClickHouse and not in Redis. This matches 04c section 5.4 ("Live bars and the 5-minute strip for the push: not rebuilt. It fills again from live trades") and the old indexer. Solana's Redis snapshot is not needed here: every committed figure can be read back from `token_board`.

**What is sent at the moment of the log:**

| Frame | When |
|---|---|
| `terminal_trade` | Every decoded trade (see 6.5 for the one field that may not be known) |
| `bar` (open) and `bar` (closed, when the trade opens a new minute) | With the trade, as the old code does (`indexer.rs:3350-3357`) |
| `stats` | With the trade, not on a tick. The old tick existed only because the old loop had no other moment |
| `new` | Every decoded launch or first pool, as the old code does (`indexer.rs:1289-1291`) |
| `metadata_update` with live figures (the board card) | The first one for a token at once. See the decision in 6.8 about more than one per second |

**What is sent when the commit loop reports a window** (these are not head events, they are committed facts):

| Frame | Why here |
|---|---|
| `cohort_update` | Holders and cohort figures are computed from the ledger on the commit path (`state.rs:131-150`) |
| `metadata_update` (identity) | Graduation, progress, a name or image that `token_meta` gained |
| `status` | The coverage verdict follows the checkpoint |
| Late `terminal_trade`, `bar`, `stats` | For a committed trade the live task did not publish (socket down, dropped frame). This is the fallback, and it needs no separate code path |
| `resync` | When reconciliation finds a published trade that was not committed (6.6) |

### 6.3 Modules to reuse or port

| Module (on `origin/robinhood` and unchanged on `origin/feat/hood-v3`) | Use |
|---|---|
| `publisher.rs`, whole file | Reuse as it is. The frame structs, `Publisher` (seq under the order lock, boot epoch), the bounded queue, the bridge loop, the resync debt. It needs an `Arc<QuoteUsd>`: construct one and fill it with `QuoteUsd::set` (`quote_usd.rs:265`). Do NOT start the old 30 s refresher (`quote_usd.rs:343`), it makes RPC and Coinbase calls |
| `vitals.rs` | Reuse as it is. It is pure and bounded |
| `board_cards.rs` | Reuse `CardThrottle`, but call `take_due` in the same turn as `offer`, not on a tick |
| `transport.rs` | Reuse the session that carries logs and heads on ONE socket so their order is kept (`run_once_with_heads_and_transfers`). Extend the head frame to carry `hash` and `parentHash`. Make sure the log frame keeps `removed` |
| `venues::pons`, `venues::flap`, `venues::uniswap_v4` | Reuse, they are already shared with the fold |
| `foldv3::fold` meaning layer | PORT, do not copy. Move the pure step "decoded log plus registry gives a trade: token, side, trader, gross, fee, price" out of `dispatch_log` into functions that take a read-only registry view. The fold and the live task both call them. This is the old indexer's own lesson: "The socket and the walk share ONE decode path ... there is no second implementation to drift" (`bin/evm_indexer.rs:31-33`) |
| `foldv3::quotes::quote_info` | Reuse for quote decimals |
| `foldv3::quotes::RateBook` | Reuse the struct in a second instance owned by the live task (6.4) |
| `foldv3::cohorts` pure rules | Reuse for the sniper rule at the head |
| `foldv3::ws.rs` | Keep for the commit loop's head signal, or fold it into the shared session. One socket is better than two |
| Old socket loop in `bin/evm_indexer.rs:627-706` and `apply_live`, `wait_for_tick_or_socket` | Do NOT port. Their shape (channel to a busy owner, settle sleep, tick pushes) is the source of the old delays |
| `pool_lane/tape.rs` | Do NOT port. It publishes after the write |

### 6.4 Where a frame gets what is not in the log

Nothing here may be fetched on the publish path. Each item is in memory before the log arrives, or the frame says "unknown".

| Fact | Source for the live task | If missing |
|---|---|---|
| Registry (token by curve, pool to token and quote, creator) | The live task's own copy. Loaded at boot by the same two reads the fold uses (`fold.rs:917-944`). Kept fresh two ways: from head launch and pool-creation logs it decodes itself, and from the committed delta | A trade on an unknown curve or pool is not published at the head. It is published when its window commits. Count it |
| Quote decimals | `quotes::quote_info`, the verified list | The quote is not verified: no scaled amounts |
| Token decimals, name, symbol, image | A side task reads `token_meta` at boot for the active set and then for tokens the committed delta names. It hands results to the live task over a channel | `Decimals::Unknown`. The old frame shape already handles this: scaled fields are `null`, raw amounts are always present, `decimals_known` is 0 (`publisher.rs:798-802`). Never a guessed 18 |
| Supply | The token's committed state (`state.rs:130`) from the delta | Market cap `null` |
| Dollar rate | A `RateBook` instance in the live task, seeded at boot from `quote_prices_1m` and fed from head swaps of the quote pools. It applies the SAME rule as stored rows (rate of the latest closed minute), so a frame and its later stored row agree. Push the value into `QuoteUsd::set` when a minute closes | USD fields `null`, as today |
| `is_dev` | Trader equals the registry creator | `false` when the token has no creator |
| `is_sniper` | The pure sniper rule on launch block distance, plus committed membership from the delta | `false` |
| `is_bundler`, `is_insider` | Committed membership from the delta only. A bundle is only known when its block is complete | `false`. The frame field is a bool, so "not known" cannot be said. This is the old behaviour too (`pool_lane/tape.rs:74-77`) |
| Block time | The header of the same block from `newHeads` when it has arrived. If the log arrives first, do NOT wait: stamp the frame with the estimate (wall clock, whole seconds) and count it. If the header then puts the trade in another minute, re-send the two affected `bar` frames. This is Solana's rule (`trade_block_time.rs:36-45`). Stored rows always use the real header time |  |

### 6.5 One fact that a log cannot give: the transaction sender

The trader rule of the new schema needs `tx.from` for every Uniswap v2, v3 and v4 swap and for curve trades through a known router (`fold.rs:628-643`). A `logs` subscription does not carry it. Solana does not have this problem because its stream carries whole transactions. The old indexer avoided it: curve frames used the log's payer, and pool swaps were never published at the head.

Options, in my order of preference:

| Option | Effect |
|---|---|
| A. Send `bar`, `stats` and the card at once for every trade. Send `terminal_trade` at once when the trader is in the log under the rule (Pons recipient or Flap trader word that is not a router). For the rest, fetch the block with transactions in a spawned task the moment its first such log arrives, and send those tape rows when it returns | The chart, the header and the board never wait. Only the tape row of a pool swap or routed trade waits for one HTTP call. Measure it separately |
| B. Send every `terminal_trade` at once with an empty `trader` and a pending flag, then a second frame with the trader | Zero wait, but it changes the frame contract and needs frontend work, which T11a rules out |
| C. Find a head source that carries whole transactions (for example a sequencer feed) | NOT VERIFIED that one exists for this chain. Out of scope under decision D3 |

I recommend A. It is the only place in the design where a round trip can sit before a frame, it does not touch price data, and the fact cannot be known earlier from this source. The owner should confirm (see 6.8).

### 6.6 How a frame is corrected when a head block is replaced

Three signals, from fastest to complete:

1. **A log flagged `removed`** on the socket. Act on it. The old code dropped it (`indexer.rs:1235`).
2. **A head ring in the live task.** Keep the hash of the last few hundred heads from `newHeads`. A header whose `parentHash` is not the hash held for the block before it means every block from there on was replaced. The commit loop cannot give this signal in time: it is 8 to 27 blocks behind by construction.
3. **Reconciliation at commit, the complete detector.** For each committed window the commit loop sends the live task the list of committed trade keys `(block number, block hash, log index, tx hash)`. The live task compares with what it published for those blocks:
   - published and committed: drop the key, nothing to do;
   - published and NOT committed: a phantom. Take it back;
   - committed and NOT published: publish it now (the socket-down fallback).

Signal 3 alone is enough for correctness. Signals 1 and 2 only make the correction earlier. This is Solana's lesson: its resolver "re-judges EVERY pending slot" and never relies on a best-effort broadcast (`live_retract.rs:42-47`).

**Taking a trade back**, with the frames that exist today:

| Surface | Action |
|---|---|
| Live bar, ticker, 5-minute strip | Remove the trade from the token's vitals and re-send `bar` and `stats`. Both are full-state frames, so the chart and the header correct themselves |
| Board card | Re-send the card |
| Tape | There is no retraction frame in the Hood vocabulary. Send `resync`, so open screens refetch. The retracted trade was never committed, so the refetch does not return it |
| Dedup | Key by `(block number, block hash, log index)`. After a replacement the same number and index can be a different log |

The existing `resync` is chain-wide: its routing key is empty (`publisher.rs:787-793`) and the relay treats a frame with no mint as a broadcast to every session (`st-ws-server/src/redis_bridge.rs:675-678`, test at `:2562-2565`). A per-token `resync` does not exist. Use the chain-wide one with a new `reason` value (`head_reorg`). The config comment expects replacements to be rare on a chain with one sequencer (COMMENT `config.rs:83-91` on `origin/robinhood`; the real rate is not measured). A per-token `trades_retracted` frame like Solana's (`terminal/rooms.rs:2834`) is the proper fix and needs a frontend task.

A replacement deeper than the commit depth is the fold's own repair (`run.rs:30-39`). Step 9 of 04c section 6.2 says to push a `resync` after it. The fold has no publisher, so the commit loop must tell the live task to send it.

### 6.7 What must NOT be done

1. The live task must not write ClickHouse. No dependency on the writer or on `foldv3::ch`. The old fast path wrote rows at the head (`indexer.rs:3571-3577`); do not copy that.
2. The live task must not hold, read or change the `Fold`, its registry or its states. The fold throws its memory away on any error (`run.rs:12-17`); a shared structure would be lost or half-updated.
3. The commit loop must never wait for the live task. Deltas go by `try_send`. If the channel is full, the live task re-reads what it needs later and sends a `resync`.
4. No RPC call, no ClickHouse call, no sleep and no timer between the socket read and the queue push. No `LIVE_SETTLE`. No waiting for a block header.
5. No publish on a tick for anything a trade causes.
6. Do not tie the frame to the writer's insert-once verdict as the old code did (`indexer.rs:3283-3290`). The writer is 8 or more blocks behind. The live task needs its own dedup.
7. Do not publish history. Keep the old publish floor (`bin/evm_indexer.rs:1264-1277`): no frames for blocks below the boot floor or far behind the head during catch-up.
8. Do not run beside the old `evm-indexer` publisher on the same channel. Two publishers mean two `seq` counters and two epochs on one channel, and the frontend orders by `seq`. Off by default, and the deploy must turn the old one off (`ST_EVM_PUBLISH=0`) in the same change.
9. Do not guess decimals, supply or a creator. Unknown stays `null` or flagged.
10. Do not store or serve any number that came from a frame. Stored rows come only from the commit path.
11. Do not use the push-time 30 s rate of the old publisher. Use the fold's closed-minute rule so live and stored agree.
12. Do not claim a latency that was not measured. Export the histogram and report it.

### 6.8 Decisions the owner must take (I assumed the first answer in each)

| # | Question | My assumption |
|---|---|---|
| 1 | Decision D3 says the QuickNode WebSocket is "a head signal only". The live push needs a `logs` subscription on it. Is that allowed while testing? | Yes: the logs feed frames only, never rows, which keeps D3's intent. If not, there is no head source of events and D8 cannot be met |
| 2 | The tape row of a pool swap or routed trade needs `tx.from` (6.5) | Option A |
| 3 | Board cards: the old code sends at most one card per token per 1,000 ms because a card goes to every session on the chain (`board_cards.rs:1-19`). Strict D8 says no delay at all | Send the first card of a token at once, then at most one more per window carrying the newest state. Trade, bar and stats frames are never throttled. Set the window to 0 to remove the cap |
| 4 | Holder and cohort figures at the head. The old code pushed them from socket `Transfer` logs for the newest 200 tokens. The smallest design pushes them after the commit, which is later than the old code for those tokens | Accept for the first version. A head overlay for holders needs a copy of each ledger in the live task and is a second task |

## 7. Every place where brief `T11a.md` is wrong or incomplete

| # | T11a says | What the code shows | Change to the brief |
|---|---|---|---|
| 1 | Step 1: decode "with the SAME decoders the fold uses" | The pure decoders are shared, but the meaning layer (`dispatch_log`) is `async` on `&mut Fold`, changes committed state, and can read ClickHouse (`fold.rs:1528-1549`) | Add a step: extract the pure "log to trade" functions over a read-only registry view, used by both the fold and the live task. List `fold.rs` under Files |
| 2 | Step 1: publish from each log | A log does not carry `tx.from`, and the new trader rule needs it for every pool swap and routed trade (`fold.rs:628-643`) | Add the rule from 6.5 and its decision |
| 3 | Step 1: publish "the moment it arrives" | The block time is not known from the log alone on this chain (phase 4 audit section 2.2, NOT VERIFIED by me); the old code waited for the header or fetched it (`indexer.rs:3214`) | State the no-wait rule: header time if present, else an estimate that is counted and corrected |
| 4 | Step 2: the overlay is "seeded from committed state, the way the old vitals did" | The old vitals are seeded from nothing. They start empty and fill from live trades (`indexer.rs:2014-2021`, `vitals.rs:13-17`) | Say what is seeded (identity and committed figures) and what is not (bar and strip) |
| 5 | Step 2 and 3: "seeded from committed state", "kept fresh" | No mechanism exists. The fold exposes nothing to another task. `Committed.rows` is the hook (`run.rs:1105-1112`) | Add: after each committed window the commit loop sends a delta by `try_send`. Add `run.rs` hook and the delta type to the work |
| 6 | Step 3: decimals come from "the registry and `token_meta`" | The fold's registry holds no decimals, and the fold never reads `token_meta` (4.3) | Add a side reader of `token_meta` for the live task, off the publish path. Quote decimals come from `quotes::quote_info` |
| 7 | Step 3: "the rate book" | The fold's `RateBook` is owned by the `Fold`. The old publisher used a different rate (30 s, at push time) | Say which rule: a second `RateBook` in the live task with the closed-minute rule, fed into `QuoteUsd::set` |
| 8 | Step 3: "cohort flags" from memory | Cohort members live beside the fold's ledgers and are loaded per token. Bundlers are only known when a block is complete | Say: `is_dev` and the sniper rule at the head, the rest from committed membership, `false` otherwise |
| 9 | Step 4: "A bounded queue; a dropped frame owes a `resync`" | True and already built, including re-sending the resync until Redis acknowledged it (`publisher.rs:804-900`) | Say "reuse `publisher.rs` whole", not "donors 198-506" |
| 10 | Files: "donors: publisher.rs 198-506" | That range is the frame structs only. `Publisher` is at 482-775, the envelope, `resync` and `scale` at 779-802, the bridge loop at 828-900 | Fix the range to the whole file |
| 11 | Files: "the old socket task in crates/st-indexerd-evm/src/indexer.rs" | The socket task is in `bin/evm_indexer.rs:627-706`, the fast path at `:1303-1365`, the socket session in `transport.rs` | Fix the paths, and say the loop shape must NOT be ported (6.3) |
| 12 | Step 5: "When the commit loop sees a hash mismatch ... publish a `resync`" | The commit loop is 8 to 27 blocks behind the head. It sees a head replacement late or never (the replaced block may be gone before it is fetched) | Add the head ring from `newHeads` `parentHash`, and the reconciliation at commit as the complete detector (6.6) |
| 13 | Step 5: "publish a `resync` for the affected tokens" | `resync` has no token. It is chain-wide (`publisher.rs:787-793`, relay `redis_bridge.rs:675-678`) | Say: chain-wide `resync` with reason `head_reorg`, plus corrected `bar`, `stats` and card frames per token. Log the per-token retraction frame as a frontend follow-up |
| 14 | Step 5: de-duplicate "by (block, log index)" | After a replacement the same pair can be a different log | Key by `(block number, block hash, log index)` |
| 15 | Step 5: only `resync` | The overlay itself must be corrected or the next `stats` frame repeats the wrong figures | Add: remove the trade from the vitals, re-send `bar` and `stats` |
| 16 | Step 6: fall back to publishing after the commit when the socket is down | Right, but as a special mode it is a second code path | Replace with the reconciliation rule: a committed trade that was not published is published then. Add the publish floor so catch-up does not push history (`bin/evm_indexer.rs:1264-1277`) |
| 17 | Step 7: one histogram, socket message to Redis publish | Good. Two points are missing | Add a second histogram, socket message to queue push (the part this code controls), and a separate one for tape rows that waited for `tx.from` |
| 18 | Step 8: "Off by default ... so it cannot run beside the old publisher by accident" | Right. The `evm-fold` container also has no `REDIS_URL` today (phase 6 audit section 5.1; `k8s/testing/evm/evm-lane.yaml` on the ref has it only on the other containers, lines 298 and 587) | Add: wire `REDIS_URL` into the `evm-fold` container, and turn the old publisher off in the same manifest change |
| 19 | Not mentioned | `stats`, the closed `bar`, board cards, `cohort_update` and `status` were tick-driven in the old code (3.3) | Say which are sent with the trade (stats, bars, first card) and which with the committed delta (cohort, status, identity) |
| 20 | Not mentioned | Decision D3 limits the WebSocket to a head signal | Add the decision gate (6.8 item 1) |
| 21 | Tests | No test for the reconciliation, the head ring, the publish floor or the two-publisher guard | Add: a published trade missing from the committed window gives a `resync` and corrected `bar` and `stats`; a committed trade never published is published once; a header with a wrong parent retracts the blocks above it; no frame below the floor; the same log in two blocks with different hashes gives two frames |

The original design already said what D8 now requires: 04c section 5.1 step 8, "Publish nothing here: live frames were already pushed from memory when the events were seen at the head." The first T11a draft and the phase 6 audit item 5.1 (d) ("tolerates that the fold commits 20-block windows") read it the other way.

## 8. Where the earlier documents were wrong or stale

| Document | Claim | What I found |
|---|---|---|
| Phase 6 audit, section 5.1 (d) | "the old socket fast path flushed after a 150 ms settle" | True only on the idle loop shape. On the busy shape, which the code comment says is the normal one, there is no settle sleep and the frame waits for a full walk step (3.3) |
| Phase 4 audit, L10 | Same | Same |
| Phase 4 audit, section 2.5 step 2 | `build_rows` "build rows, stage, publish" | Correct, and the important part: the publish is before the flush (`indexer.rs:3283-3289`) |
| `bin/st-indexerd.rs:26962-26968` (Solana, a code comment) | "we run at `confirmed`" | Stale. The default is `processed` (`laser.rs:1308`) and production does not override it |
| Phase 3 traces of the Solana registry | Boards are served from memory | I did not re-verify the request handlers. The registry type and the card are as described (`registry/mod.rs:8380, 5006`) |

## 9. What I could not establish

1. Any latency. Nothing was run.
2. How often blocks are replaced on Robinhood Chain. The code calls depth 8 "conservative until measured" (`config.rs:199` on `origin/robinhood`).
3. Whether the QuickNode plan allows a `logs` subscription and at what cost.
4. Whether socket logs on this chain carry a block timestamp. The phase 4 audit says they do not; I did not query the chain.
5. How the frontend reacts to a chain-wide `resync` on the Hood terminal, and whether it would show a gap between the committed tape and the head frames after a refetch. The frontend is out of scope for T11a, but this decides how visible a retraction is.
6. The Solana browser hop (`st-ws-server`) and frontend handling of `trades_retracted`.
