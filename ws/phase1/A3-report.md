# A3 report — canary (branch `obs/ws-p1-canary`, crate `st-rt-canary`)

**Date:** 2026-10-02 · **PR:** https://github.com/TrenchersAI/solana-terminal/pull/3017 · **task-CI run:** https://github.com/TrenchersAI/solana-terminal/actions/runs/37024829572 (fmt + clippy, tests: completed/success 15:10:49Z, 16 tests passed incl. the 3 new ones)
**Commit:** `28d39fb04` "Measure the canary's post-rotation tape misses (M10-M12)" (one commit, no Co-Authored-By, ends with the Claude-Session line).
**Worktree:** `/tmp/claude-1000/-home-anand-TrenchersAI/8dfacc0e-09be-4705-ad0e-a5b5afbbb1ca/scratchpad/canary` off `origin/dev` (`e5cce63dc`). All `file:line` below are on that branch unless marked `dev`.

Measurement only: `rt_canary_tape_rows_total` and `rt_canary_tape_checks_total` are untouched (same sites, same values; M11 is a NEW family next to them, `main.rs:779-784`). No control flow that can change what the session or the checker does; the only new branches are counter/histogram writes and one `info!`.

## Metrics

### M10 `rt_canary_first_frames_rows_total{signed}`
- **Type:** `IntCounterVec`, labels `signed` ∈ `metrics::SIGNED = ["yes","no"]` (`crates/st-rt-canary/src/metrics.rs:125`).
- **Family:** `metrics.rs:147-158`.
- **Recording site:** `crates/st-rt-canary/src/main.rs:483-493`, inside the room-frame arm of `run_session`, only when `event_type == "room_trades"` (`main.rs:477`); `FirstFrames::observe` (`frames.rs:438-451`) returns `(signed, unsigned)` for each of the first `FIRST_FRAMES_INSPECTED = 5` (`frames.rs:390`) trades frames per mint per rotation (the tracker lives in `MintState::first_frames`, `main.rs:138`, rebuilt at every rotation `main.rs:227`) and `None` after.
- **Why:** the WS-005 hypothesis (w1-g1-design §3.1): the first frames a fresh subscriber receives carry rows without a signature, so the canary's signature-keyed `seen` set never matches the HTTP tape. `no > 0` confirms it from the client side (A2's M8 is the server side).
- **Rotation log:** ONE `info!` per rotation, message `canary: first tape rows after rotation`, field `first_rows` = `<mint> frames=<n> rows=[(ts,<8-char prefix>|<empty>) ...]` for the first `FIRST_ROWS_LOGGED = 3` rows per mint (`frames.rs:392`, `FirstFrames::summary` `frames.rs:459-473`), emitted by `log_first_frames` (`main.rs:317-333`) at the first supervise tick ≥ 60 s after the rotation started (`main.rs:279-285`) or at rotation end if the rotation is shorter (`main.rs:289-291`). Mints in logs only, never in labels.
- **PromQL:** `sum(increase(rt_canary_first_frames_rows_total{signed="no"}[1d])) / sum(increase(rt_canary_first_frames_rows_total[1d]))`.
- **Materialize:** `metrics::materialize` `metrics.rs:220-222`.

### M11 `rt_canary_tape_rows_phase_total{result,phase}`
- **Type:** `IntCounterVec`, `result` ∈ `TAPE_ROW_RESULTS = ["checked","missing"]` (`metrics.rs:131`), `phase` ∈ `TAPE_PHASES = ["post_rotation","steady"]` (`metrics.rs:128`).
- **Family:** `metrics.rs:161-172`.
- **Recording site:** `main.rs:779-784` in `run_tape_checker`, immediately after the unchanged `TAPE_ROWS_TOTAL` writes (`main.rs:771-776`), with the same `checked`/`missing` numbers. `phase` is decided inside the lock before the check (`main.rs:746`) by `frames::tape_phase(window_end, st.subscribed_at_unix)` (`frames.rs:413-418`): `post_rotation` while `window_end − subscribed_at ≤ POST_ROTATION_SECS = 60` (`frames.rs:397`) or while there is no ack yet, else `steady`. `subscribed_at_unix` is stamped at every subscribe ack (`main.rs:527`), so a mid-rotation reconnect's resubscribe also opens a 60 s `post_rotation` band (documented; it is "after a subscribe", which is what the split is for).
- **Why:** split the G4 number into loss right after a subscribe vs steady-state loss; WS-005 predicts the first ≫ the second. A5's `RtCanaryTapeLoss` keeps reading the unsplit counter.
- **PromQL:** `sum by (phase)(increase(rt_canary_tape_rows_phase_total{result="missing"}[1d])) / sum by (phase)(increase(rt_canary_tape_rows_phase_total{result="checked"}[1d]))`.
- **Materialize:** `metrics.rs:223-229` (all 4 combinations).

### M12 `rt_canary_subscribe_to_first_trades_seconds`
- **Type:** plain `Histogram`, no labels, buckets `SUBSCRIBE_TO_FIRST_TRADES_BUCKETS` (`metrics.rs:138-140`) = T48's `WS_SUBSCRIBE_FIRST_FRAME_BUCKETS` (`crates/st-common/src/metrics.rs:5008-5010`, copied because that const is private to st-common and A3 touches only `st-rt-canary`).
- **Family:** `metrics.rs:177-184`.
- **Recording site:** start = the subscribe ack sets `MintState::trades_awaited_since` (`main.rs:528`); observe = the first `room_trades` frame on that connection takes it (`main.rs:479-482`); a socket close clears it without observing (`main.rs:563`) so the next ack starts a fresh wait. Observed at most once per (connection, mint).
- **Why:** the canary-side twin of `ws_subscribe_to_first_frame_seconds{event_type="room_trades"}`: measures the post-subscribe gap directly instead of inferring it from misses; a tail in 15-45 s with `first_frames_rows{signed="no"} = 0` would mean the frames are genuinely late, not mis-keyed.
- **PromQL:** `histogram_quantile(0.5, sum by (le)(rate(rt_canary_subscribe_to_first_trades_seconds_bucket[1h])))` (and 0.95).
- **Materialize:** `metrics.rs:230-233` (`Lazy::force`; an unlabelled histogram is its own only child, so registering it is materializing it: it scrapes with every bucket at 0).

## Tests (all in `st-rt-canary`, run on task-CI)
- `frames::tests::should_count_signed_rows_in_only_the_first_five_trades_frames` (`frames.rs:705`) — M10: five frames counted, sixth ignored, signed/unsigned split, 3-row sample formatting incl. `<empty>`, empty-frame placeholder.
- `frames::tests::should_split_tape_windows_into_post_rotation_and_steady` (`frames.rs:737`) — M11: `None` → post_rotation; 60 s boundary inclusive; 61 s → steady.
- `metrics::tests::should_materialize_phase1_series_at_zero_with_closed_labels` (`metrics.rs:243`) — M10/M11/M12 present at zero after `materialize()` with exactly the closed label sets; histogram bounds equal the T48 copy; `rt_canary_tape_rows_total` still has exactly its 2 series.
- Pre-existing canary tests untouched (incl. `metrics::tests::should_count_only_room_frames_in_the_room_delivery_alert`, which asserts strings in `main.rs` that this PR preserves).

## Docs
`docs/architecture/st-rt-canary.md`, appended at EOF: section "Phase 1 of the WS program: the post-rotation misses (2026-10-02, M10-M12)" — table of the three metrics, the rotation log line, PromQL, materialization, and the two verified facts below.

## Answers

### Q1 — with grace = 10 s and `vouches_after = evicted_through`, can a row that landed before the first received frame still be counted `missing`?

**Yes.** The trace (branch lines; `dev` lines are the same minus the 8-line `MintState` shift for `main.rs` ≥ :133):

1. The grace is anchored to **state construction, not to the ack**: `tape_checked_through = now_unix() + TAPE_SUBSCRIBE_GRACE_SECS` at `main.rs:217` (`:209` on dev), evaluated while building the `Shared` map, BEFORE the session task is spawned (`main.rs:233`), before the socket connects (`main.rs:408`), before `subscribe_room` is sent (`main.rs:435-439`) and before the ack arrives (`main.rs:512-528`). Call that instant T0; the first checkable second is T0+10.
2. The checker's first real tick is at T0+15 (`main.rs:692` consumes the immediate tick, `:694` fires 15 s later); `window_end = now − 15` (`main.rs:703`) = T0 ≤ T0+10 → `skipped` (`:704`). At T0+30 the window is `(T0+10, T0+15]`; at T0+45 `(T0+15, T0+30]`, and so on.
3. `vouches_after()` returns `evicted_through` (`frames.rs:268-270`), which is `i64::MIN` from construction (`frames.rs:235`) and moves ONLY when the 20 000-signature hard cap evicts (`frames.rs:246-259`, `:254`). It knows nothing about the first frame, so the clip at `main.rs:750-755` never raises `window.start` to the first-frame time.
4. `missing_rows` (`frames.rs:313-328`) counts every HTTP row with `window_start < ts ≤ window_end` and a non-empty signature that is not in `seen`. `seen` is filled ONLY from frames received on the socket (`main.rs:475`), and `SeenSignatures::insert` discards an empty signature (`frames.rs:240`).
5. Nothing is replayed at subscribe: the ws-server's `SubscribeRoom` arm inserts the mint and sends the ack, no snapshot (`crates/st-ws/src/manager.rs:4126-4178`), and a `Trades` frame is a DELTA — "new tape rows since the last frame" (`crates/st-indexer/src/terminal/rooms.rs:1252-1256`, built in `drain_frames_with` `:1981-2000` from `pending_trades`, which is cleared on every 250 ms drain).

So any trade with block time `ts` in `(T0+10, window_end]` whose frame was published to Redis **before this session's subscription existed on the ws-server** is in the HTTP tape, is not in `seen`, and is counted `missing` — even though it "landed" before the canary's first received frame. Concretely that is every trade between T0+10 and (ack time − ingest lag). The 10 s grace covers it only when connect + subscribe + ack complete within ~10 s of T0 (the ack deadline alone is 10 s, `main.rs:55`). The same mechanism makes every trade during a mid-rotation reconnect gap `missing` (the ack does not re-arm the grace; only construction does), which is real from a user's point of view but is a connection event, not room loss — M11's `phase` now separates both from steady state, and M12 says how long the ack → first-frame wait actually is. Whether this explains 15-45 s of 100 % misses on warm rooms is NOT shown by the code (an in-cluster connect + ack should take well under a second); that is what M10/M11/M12 are for.

### Q2 — where does the canary's `seen` key come from, and what does the indexer put in a tape row's `signature`?

- **Canary side:** `st.seen.insert(&row.signature, ts)` at `main.rs:475` for every row of every room frame; `row` is `frames::TapeRowProbe` (`frames.rs:25-32`), decoded from the msgpack body with `#[serde(default)]`, so a row whose map has no `signature` key (or an empty one) arrives as `""` and `SeenSignatures::insert` drops it silently (`frames.rs:240`). The check compares against `HttpTradeRow.signature` from `GET /terminal/{mint}/trades` (`frames.rs:290-295`, `main.rs:709-712`), which is ClickHouse's `TradeRow.signature` (`crates/st-indexer/src/terminal/trades.rs:55`).
- **Indexer side (`rooms.rs`):** the wire row is `TapeRow` (`rooms.rs:718`, `signature: String` at `:735`), built by `TapeRow::from_trade` (`rooms.rs:767-788`, `signature: t.signature.clone()` at `:777`) from `RoomTrade.signature` (`rooms.rs:209`), which `RoomTrade::from_detail` copies from `TerminalTradeDetail.signature` (`rooms.rs:314`). Rows enter the room at `self.pending_trades.push(TapeRow::from_trade(t))` (`rooms.rs:1798`) and leave as `RoomFrame::Trades { rows }` (`:1252-1256`, `:1981-2000`), `to_vec_named` msgpack maps (`rooms.rs:1310`, `fanout::room_bridge::wire_room_frame`), so the key on the wire is literally `signature`.
- **What goes into `TerminalTradeDetail.signature`:** the written row's transaction signature: `room_feed::detail_from_record` sets `signature: rec.signature.clone()` (`crates/st-indexer/src/terminal/room_feed.rs:164`) from the `TradeRecord` that is also what ClickHouse stores (so the live key and the HTTP key are the same string by construction); the other live emit site (PumpSwap path) sets `signature: sig.to_string()` (`crates/st-indexer/src/bin/st-indexerd.rs:3244`) and feeds `RoomTrade::from_detail(&detail)` (`:3279`). No site in `rooms.rs` or `room_feed.rs` writes an empty signature on purpose; there is no synthetic/placeholder key. Audit F18 (`architect/websocket-reliability-audit-2026-09-21.md:342`) is about the FE's handling of an empty signature (`room-tape.ts:25` synthesizes `room-${ts}`), not a producer that is known to emit one. Whether an empty one reaches the wire anyway is exactly what M10 measures.

## Open questions
1. Which population explains 15-45 s of 100 % misses on warm rooms: unsigned rows (M10 `no` > 0), a late first frame (M12 tail with M10 `no` = 0), or a mid-rotation disconnect (M11 `post_rotation` with `rt_canary_connection_total{close}` rising)? Read after 48 h.
2. If M10 shows `no` = 0 and M12 is sub-second but M11 still shows post-rotation misses, the remaining suspect is the ws-server's `subscribed_rooms` → routing path for a session that has JUST subscribed (A2's M9/M7 side); that would need a correlated read of both.
3. `subscribed_at_unix`/`phase` use the latest ack; if reconnects turn out to be frequent the lead may want a `reconnect` phase value (closed set change) rather than folding them into `post_rotation`.
4. The 10 s grace anchored at construction rather than at the ack is a design gap in the check (Q1). It is a candidate FIX (not for Phase 1): re-arm `tape_checked_through = max(…, ack_time + grace)` on each ack would stop counting pre-subscription trades as loss. Not changed here (measurement only); logged for the lead.

## Round 2 (2026-10-02, Greptile 4/5 → one thread, main.rs:528 "Late acks lose measurements")

**Finding (correct):** a `subscribed` reply landing after the 10 s ack deadline found its channel already removed from `awaiting` (counted `timeout`), so the ack skipped both new stamps: every later tape window of that mint stayed `post_rotation` (M11) and M12 recorded nothing.

**Fix, commit `1d1a48609`** ("Start the canary's M11/M12 clocks on a late subscribe ack"): the ack's effects are decided by a pure `frames::ack_effects(kind, still_awaited) -> AckEffects { outcome, stamp_subscribe }` (`frames.rs`, just above `FirstFrames`). `outcome` (`acked`/`rejected`) is `Some` only while the ack was still awaited, so the deadline bookkeeping and `rt_canary_subscribe_total` are unchanged and no subscribe is counted twice; `stamp_subscribe` is true for EVERY `subscribed` reply, and the session arm (`main.rs`, `Some(kind @ ("subscribed" | "unsubscribed"))`) sets `subscribed_at_unix` and `trades_awaited_since` whenever `stamp_subscribe` holds and the channel's mint is tracked (`g.get_mut(mint)`), awaited or late; `ws_observing_since`/`OBSERVING_SESSIONS` still move only on an awaited ack, as before. Measurement only.

**Test:** `frames::tests::should_stamp_the_subscribe_clocks_on_a_late_ack` — four cases (`subscribed`/`unsubscribed` × awaited/late); the late `subscribed` case asserts `outcome: None, stamp_subscribe: true`.

**task-CI:** https://github.com/TrenchersAI/solana-terminal/actions/runs/37027583039 — completed/success, 17 passed, the new test `... ok`.

**Label gate:** run in its own step before the push; `autopilot-working` absent (labels `[]`), so pushed `28d39fb04..1d1a48609` to `obs/ws-p1-canary` with `GREPTILE_SKIP=1`. Note for the lead: the gate as written (`... | grep -q null`) does NOT push when the label is absent, because `gh --jq` prints an empty line for a `null` result rather than the string `null`; I re-ran it as `[.labels[].name] | any(. == "autopilot-working")` → `false` and pushed on that.

**Thread reply:** https://github.com/TrenchersAI/solana-terminal/pull/3017#discussion_r4167255891 (comment only; thread left unresolved).
