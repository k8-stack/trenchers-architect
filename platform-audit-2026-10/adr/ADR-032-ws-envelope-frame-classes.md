# ADR-032: WebSocket envelope (chain, stream, epoch, seq) on every frame class, coalescing rules, interest routing

**Status:** Proposed (audit 2026-10; accepted when the owner signs)  
**Date:** 2026-10-30  
**Stream:** platform audit 2026-10, document 17 (`../17-target-architecture-roadmap.md`)  
**Supersedes:** nothing; generalises the `/pulse` contract and closes the unnumbered classes  
**Relates to:** ADR-030, ADR-020, ADR-023; doc 08 sections 4 and 5; PA-08-02, PA-08-10, PA-08-15; PA-13-07  
**Rev-2 position:** New. Rev 2's ADR-017 (hot lane) proposed an in-cluster sequenced stream for display and bots; this ADR meets the display requirement with the numbering contract on the existing Redis pub/sub and so retires the hot-lane need for display unless the fold leaves the process.

## Context
- Doc 08: the ws tier is healthy (2 pods, 19-30 sessions, 0.15-0.18 core per pod); slow-client protection sound; the tail users feel is on the client or network (browser p95 2.88 s vs server 43-54 ms, PA-08-13).
- Five frame classes carry no counter (`marks_patch`, `dev_tokens`, `callout`, `terminal_trade`, `status`/`refresh`); Redis pub/sub has no replay; the client accepts `useq` gaps; `RoomSeqTracker` ignores `epoch` (PA-08-02, PA-08-15).
- `bar` frames are the 35% 'unsequenced' (they use `bar_seq`, which the relay does not track) and `ws_room_seq_gap_total` = 0 is silent on bars (PA-13-07).
- Every pod receives the whole `room:events` firehose (about 1.2 k/s) and discards 91% as `no_subscriber`; the scan is O(sessions) per frame on a single task (PA-08-10).
- 92.3% of 425.6 GB per 72 h of egress is uncompressed `pulse` msgpack (PA-08-11); a global `loss` refresh makes every terminal refetch everything (PA-08-06).
- 36% of `/ws` sessions end by server reap after 90 s without a pong, cause unknown (PA-08-04); no total-session cap (PA-08-09).

## Decision
1. **Envelope** on every delivered frame class: `(chain, stream, epoch, seq)`; `stream` names the unit (`board`, `room:{chain}:{mint}`, `bar:{chain}:{mint}:{res}`, `holders:{chain}:{mint}`, `user:{id}`, `signals`, `price:{chain}`); `epoch` changes on every process start or room recreate; `seq` is dense per `(stream, epoch)`.
2. **Recovery contract:** snapshot with the stream's high-water `(epoch, seq)`; deltas numbered after it; a hole or a new epoch resyncs that stream only (not the session, not the terminal); the receiver counts `ev_lost_total{reason=seq_gap}`.
3. **Never coalesced, sampled, reordered or dropped:** trades (`trades`, `terminal_trade`, `pool_trades`, retractions), marks/dev_tokens/callouts, per-user facts, control (a newer same-kind control may replace an older). **May supersede only within a visible chain:** live candles (`bar_seq`), holders (`holder_seq`), board ticks (`tick = cursor+1`). **May coalesce:** replaceable state (price, token stats, discover_top, watch card, fee/blockhash/tip, absolute balances) at 100 ms (250 ms for hidden/off-viewport); cosmetic `metadata_update` at a slower cadence or board-only.
4. **Interest routing:** publish room frames to per-bucket channels (hash of `(chain, mint)`); a pod subscribes only to buckets with watchers (using the existing `room:interest`). Trigger: pods > 2 or sessions per pod > 300.
5. **Compression** of the `pulse` plane behind a client capability; ratio measured by A/B before it is counted as a saving.
6. **Limits:** total-session and per-IP caps with counters; per-chain room budgets (`max_rooms_per_session` 5; warm rooms 2,000 per chain).
7. **Scope the refresh:** a `loss` refresh names the affected stream and is rate-capped.
8. Room and snapshot responses carry the room `seq`/`bar_seq`/`holder_seq` watermarks.
9. One socket remains the answer at this scale; no regional WS fan-out until the browser/network split shows RTT dominates.

## Alternatives considered
- A second socket for critical vs replaceable: already implemented inside one socket (reliable/ordered/latest, control lane); buys nothing measured.
- Per-user shared-room subscriptions: multiplies publishing; wrong direction.
- Hot lane (rev-2 ADR-017) for display: meets a latency target already met in process (publish-to-sent p50 4-25 ms).
- Regional ws fan-out: multiplies the firehose ingress per pod (PA-08-10); no measurement shows network RTT dominates.
- Broker-backed delivery: ADR-019.

## Consequences
- Positive: every loss before the ws pod becomes detectable and repairable per stream.
- Positive: pods can scale out without multiplying ingress.
- Negative: FE changes in `trenchers_fe`; capability negotiation; a measurement period for compression.
- Negative: unnumbered-class numbering adds a counter per room epoch.

## Invariants at risk
- D3 (every live frame reaches the browser or the browser knows it did not), I10 (user-visible facts delivered once), the `useq`/`seq`/`bar_seq` chains.
- Old clients: the envelope must be additive and capability-gated.

## Rollback
- Capability flag; clients that do not advertise the capability get the old frames; the relay tracker change is a counter, not a behaviour change.

## How to validate safely in production
- Dual-publish to shadow channels and compare sequence chains (P7); `ws_room_frames_total{verdict}` baselines (374 M ok, 201 M unsequenced, gap 0, reset 29.1 k) must not regress.
- Extend st-rt-canary to the new classes; inject a hole in the lab cluster and observe `seq_gap`.

## Evidence
- PA-08-02, PA-08-04, PA-08-06, PA-08-09, PA-08-10, PA-08-11, PA-08-13, PA-08-15, PA-08-18, PA-13-07, PA-13-12, FM-WS-04, FM-WS-05; doc 08 4.1 and 4.2; doc 13 7.5.

## Acceptance criteria
- Injected hole in each class in the lab cluster increments `seq_gap` and the client resyncs only that stream.
- `RealtimeRoomFramesUnsequenced` falls to 0 for classes that now carry counters; `ws_room_frames_total{verdict}` baselines do not regress.
- `no_subscriber` share of received frames < 30% after interest routing; ws ingress per pod falls accordingly.
- Compression ratio measured and reported; compressed share >= 80% of pulse bytes where the capability is advertised.
- Total-session and per-IP caps present and counted.

## Revisit when
- Sessions above about 300 per pod (ADR-012 T10) or Redis egress approaches limits (T11 50 MB/s).
- The browser/network split shows RTT dominates (then regional relays).
- The fold leaves the process (then the hot lane returns).
