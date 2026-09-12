# Ingestion architecture

*How a chain's data enters the platform: provider → chain adapter → durable event log → consumers. This is the boundary the current system lacks. Facts about today's code are from `research/code-trace-solana-lane.md` and `research/code-trace-evm-lane.md`; provider semantics from `research/streaming-redis-multiregion-ingestion.md` §D and `research/competitors-and-data-infra.md` §4.*

---

## 1. What changes, in one table

| | Today (Solana) | Today (Robinhood) | Target (any chain) |
|---|---|---|---|
| Process | `st-indexerd`: ingest + fold + CH write + HTTP + tee | `evm-indexer`: ingest + CH write + Redis publish; `evm-api` reads | `st-adapter-{vm}` ingests and emits; nothing else |
| Output | RAM registry, Redis frames, CH rows, raw-byte tee | CH rows, Redis frames | **canonical `ChainEvent`s + height markers on `evt.{chain}.v1`** |
| Identity | none in the fold; `(slot, signature, event_index)` in CH | `(chain, token, block, tx_hash, log_index)` in CH; in-RAM insert-once set | `event_id` minted once at the decoder; `event_key` for every dedupe set |
| Duplicates | folded twice into cards; CH dedups | in-RAM set (seeded from CH, exit 4 if not) | adapter dedupe window (512 heights) + consumer dedupe by key |
| Finality | `processed`, no markers, no un-apply | `head − 8` walk lag, `removed` skipped, no retraction | per-height `CONFIRMED`/`DEAD`/`FINAL` markers (SVM); `UndoRange` (EVM); consumers choose a `SlotGate` view |
| Backpressure | lanes block the provider socket | pull walk; socket channel drops | byte ring never blocks the socket; ring full ⇒ `CoverageGap` + backfill |
| Replay | re-walk the chain (`gap_heal`), 24 h provider window | re-walk from watermark | log offsets (7 d) + backfill topic beyond |
| Non-home consumers | raw-byte tee, no replay, no auth | none | derived-frame mirror (`rt.{chain}.*`), never raw |

## 2. Chain adapter contract

An adapter is a process with exactly these responsibilities:

1. **Transport**: hold the provider connection(s) with reconnect/backoff, provider failover, and a resume position it owns. Read the socket **unconditionally** into a byte-bounded ring; the socket is never awaited on a downstream consumer.
2. **Decode**: run the venue decoders registered for the chain (from `chains.toml`) over ring items; produce canonical bodies.
3. **Identify**: mint `event_id` and `event_key`; drop re-deliveries inside the dedupe window; pass re-landings with `relanded_from`.
4. **Track finality**: maintain the reversible tail and emit per-height markers (SVM) or `UndoRange`s (EVM).
5. **Produce**: publish to `evt.{chain}.v1` (key = token), `ctl.{chain}.v1` (watermarks, gaps, epoch changes), with `acks=all`, byte-bounded buffers, and a disk spool when the log is unavailable.
6. **Report**: Prometheus metrics with `chain=` on every series; a health plane bound *before* leadership.

It is explicitly **not** a state builder, a database writer, an HTTP server, or a Redis publisher. The tee disappears with it (non-home consumers take derived frames, §7).

### 2.1 `st-adapter-svm` (Solana)

Kept from today: the LaserStream supervisor, the single merged `transactions` filter over the 15-venue registry + CPMM fee receiver + Pyth account, `blocks_meta`, the provider failover, the lanes routed by `(slot, mint)`, the venue parsers, the slot ledger (J1), the resume planner (PR-06b), and the Stream-B holder subscription. Changed:

- **Compression on.** `ChannelOptions::default()` negotiates nothing today; the wire is uncompressed protobuf at ~385 GB/day. Set `accept_compression = ["zstd"]` (Helius documents 70–80 % reduction). This is one line and ~29 % of the Helius bill.
- **Socket never blocks.** Today a full lane awaits (`laser.rs:1550-1560`), which the 2026-08-27 incident showed causes provider disconnects. The ring replaces the await: ring > 80 % alerts; ring full sheds a `CoverageGap(from_slot, to_slot)` to `ctl` and the backfill job fills it as `FINAL`.
- **Slot-status subscription** (`filter_by_commitment=false`) feeding a tail map `{slot → parent, status}`; `CONFIRMED(s)` marker after every lane has flushed `s`; `DEAD(s)` on `SLOT_DEAD` or on a confirmed descendant whose parent chain skips `s` (`not_ancestor`); `FINALIZED` → `Watermark` on `ctl`. The proto carries `SLOT_DEAD` and `parent` (`laserstream-core-proto` 9.4).
- **Identity** = `(signature, top_ix << 16 | inner_ix, sub)`, no slot: a tx from a dead slot commonly re-lands under the same signature, and the protocol processes a signature at most once on the canonical chain. This also retires the `event_index` 14000 collision (CPMM vs DAMM-v1).
- **Dedupe window** keyed by `event_key`, last 512 slots (~3.5 min): same key same slot ⇒ drop (SDK 31-slot rewind, resubscribe band, tee); same key new slot ⇒ pass with `relanded_from` (the old slot must be `DEAD`).
- **The 20-minute provider boundary is handled explicitly**: any adapter gap longer than ~20 min is recovered from LaserStream's finalized-only store, so events in that range are emitted `FINAL` directly and `UNKNOWN` heights are resolved against it. (Helius: "you won't see forked or dropped slots… in that range, even on a processed subscription.")
- **Alpenglow** (activation targeted Oct 2026): confirmed→finalized collapses to ~150 ms; the marker mapping is re-verified against the SDK before activation and the gate becomes almost free. The undo path is kept regardless — it is also what handles restarts and provider disagreement.

### 2.2 `st-adapter-evm` (Robinhood, Base, …)

Kept from today: walk-as-truth (`eth_getLogs` from the durable watermark to `head − depth`, bisect on `RangeTooLarge`, `looks_truncated` guard), the block-time resolver, the Pons decoder, `FlushToken`-style "watermark advances only after durable commit" (now: after the log acks), the counted-drop socket channel. Changed:

- **Hot path = the chain's sequencer feed where one exists.** Robinhood documents `wss://feed.mainnet.chain.robinhood.com`; it is unused today. Alchemy WSS `logs`+`newHeads` stays as the fallback hot path. Either way the walk remains the truth path and the socket is latency only.
- **Head tracker**: every header's `parentHash` compared against the last known hash at `number − 1` (today parsed and never compared). Mismatch at `B'` ⇒ `UndoRange(B'..head)` on the topic, then canonical `NEW`s re-emitted from the walk. `newHeads` gives no undo signal (only duplicate heights), and `removed:true` is per-log and tri-state (absent ≠ false) — so the adapter synthesises block-level undo from parent-hash, never from the provider.
- **Finality levels recorded**: `safe`/`finalized` polled per chain (Orbit chains: soft at sequencer, hard after L1 batch, ~15 min; Base: unsafe → safe → L1-finalized). `CONFIRMED` markers at the configured depth; `FINAL` at the chain's hard finality. Depths are registry config.
- **Identity** = `(tx_hash, log_index, sub)`; block hash and number are attributes. A re-included tx after a reorg may get a different `log_index`, so EVM correctness comes from `UndoRange`, not id stability.
- **One process per chain**, `CHAIN=` from the registry; venue addresses/topics, verified quote assets, DEX factory/fee tiers move from constants to registry `quote_rules`.
- **Post-graduation trading** (Pons tokens move to a Uniswap v4 pool behind `PONS_MEME_HOOK`, not subscribed today) becomes a second venue decoder in the same adapter, once the v4 topic0 and poolId→token mapping are verified. Until then `/status` keeps `following_trades=false` honest.
- **Leader lease** (today: none). Two adapters on one chain would double-produce; the lease + producer epoch make the second one a fenced standby.

## 3. The canonical event

The envelope from the prior design is kept (`research/prior-work.md`); the load-bearing rules:

```proto
message ChainEvent {
  string     chain          = 1;   // registry id
  uint32     schema         = 2;
  EventId    id             = 3;   // {tx bytes, ix_path u32, sub u32} — NO height
  Position   at             = 4;   // {height, hash, parent_hash, tx_index, block_time_ms} — attributes
  Commitment commitment     = 5;   // PROVISIONAL | CONFIRMED | FINAL as observed at emission
  uint64     producer_epoch = 6;   // adapter leadership term; consumers drop lower epochs
  uint64     ingest_ts_us   = 7;
  string     venue          = 8;
  optional uint64 relanded_from = 9;
  oneof body { Swap swap = 20; TokenCreated token_created = 21; PoolCreated pool_created = 22;
               LiquidityChanged liquidity = 23; Graduated graduated = 24; Transfer transfer = 25;
               HeightStatus status = 40; UndoRange undo = 41; Watermark watermark = 42; CoverageGap gap = 43; }
  oneof ext  { SvmExt svm = 60; EvmExt evm = 61; }
}
message Swap { bytes token; bytes pool; bytes trader; bool is_buy; bytes quote_asset; uint32 quote_decimals; bool quote_decimals_known;
               bytes quote_amount_raw /*u128 BE*/; bytes token_amount_raw; uint32 token_decimals; bool token_decimals_known;
               Reserves post_reserves; bytes fee_raw; double price_quote_hint; }
```

- Amounts are raw integers + decimals + explicit quote asset (the EVM lane's `*_known` discipline, applied to Solana too: the "0 decimals means 6" fallback does not exist on the event).
- USD is never on the event.
- Price is derived per `(chain, venue)` in the state builder from `post_reserves`; `price_quote_hint` is convenience only.
- Protobuf via `prost`; a schema-registry CI check fails incompatible changes; semantic changes are a `v2` topic, dual-produced.

## 4. `SlotGate`: one library, two views

Every consumer links `st-events::gate` and chooses a mode:

| Mode | Releases an event when | On `DEAD(h)` / `UndoRange` | Used by |
|---|---|---|---|
| `confirmed` | its height's `CONFIRMED` marker arrives in that partition (or at once if the marker already passed) | discards buffered events for the height; nothing was released | ClickHouse sink, notifications, analytics, wallet writer, backfill |
| `provisional` | immediately | emits `Undo{heights, event_ids}` to the consumer | state builder, bot engine |
| `final` | its height is `FINAL` | as confirmed | ledgers that settle on finality (none today) |

Edge cases: status never arrives ⇒ adapter derives `DEAD(not_ancestor)` from the next confirmed parent chain, or emits `UNKNOWN(h)` after `gate_timeout` (30 s) and resolves it later against finalized replay; late events after `CONFIRMED` release immediately; buffer bound = reversible tail (≤ 32 slots pre-Alpenglow; EVM depth), overflow pauses the consumer (`gate_tail_overflow`) rather than releasing silently; output is a pure function of the partition's messages, so a replay reproduces byte-identical releases.

This is why ClickHouse needs no tombstones and no MV repair for Solana, and why the two latency-sensitive consumers get a precise undo instead.

## 5. The log

- **Topics per chain**: `evt.{chain}.v1` (key = token; partitions per registry: 64 Solana, 16 EVM; 7 d), `ctl.{chain}.v1` (1 partition, 30 d: watermarks, gaps, epochs, provider switches), `evt.{chain}.backfill.v1` (`FINAL` only, 3 d, consumed by the sink and rebuild-mode builders only).
- **Nothing else goes on it**: not raw frames, not board ticks, not registry snapshots, not money rows, not bot outputs.
- **Producer**: idempotent, `acks=all`, zstd, byte-bounded in-memory queue, bounded disk spool (default 20 GiB ≈ a day at today's rate) when the log is unavailable; spool > 50 % pages.
- **Consumer**: commits its cursor only after its side effect is durable; starts from its committed cursor (bots from `latest`).
- **Broker**: NATS JetStream R3 behind the `EventLog` trait (ADR-004). JetStream specifics that matter: one stream per chain (global order within the stream satisfies per-key order); pull consumers with `max_bytes` (byte-bounded — the OOM class this platform has met twice); `max_ack_pending` sized per consumer; mirrors/leaf nodes carry `rt.*` to edges; retention = disk, so 7 d × bytes/s is provisioned per chain (`scaling-and-capacity-model.md` §4: 360 GB at 25 chains).
- **Marker cost**: two markers per height into ≤ 64 partitions ≈ 320 msg/s on Solana — noise.

## 6. Backfill and replay

Two paths, never mixed:

- **Live**: adapter → `evt.{chain}.v1`, provisional → confirmed → final markers.
- **Backfill**: a job → `evt.{chain}.backfill.v1`, `FINAL` only, from LaserStream `from_slot` beyond 20 min (finalized-only), `eth_getLogs` over aligned block ranges (cryo's convention: chunk boundaries snap to 1,000-block multiples so a chunk is idempotently re-runnable and "which ranges are done" is a set of integers), Old Faithful/jetstreamer for deep Solana history, or the nightly Parquet export. Consumed by the sink with the R12 pre-existence probe and by rebuild-mode builders. Live bots and relays never subscribe.

Operations this enables without stopping the platform: add a decoder/fix a parser bug (shadow adapter over the range → backfill topic → sink writes higher `ver`; affected MV buckets rebuilt); rebuild derived state (new builder from empty checkpoint against the log + backfill); rebuild ClickHouse (new table + new sink group from offset 0 + one-time copy; reads cut over per table); consumer bug (reset the group to a timestamp; the sink is idempotent; bots are not replayed).

Targets: sink ≥ 50 k rows/s per instance (7 days ≈ 140 M rows in < 1 h); builder ≥ 20 k events/s/core; checkpoint every 60 s so a boot replays ≤ 1 min.

## 7. Non-home consumers (what replaces the tee)

The tee's topology is right (one provider subscription, N cheap consumers) and its transport is wrong (raw bytes, no replay, no auth, TLS-less). Target:

- **Environments** (staging, ft tenants): consume `evt.{chain}.v1` as ordinary consumers of the home log through a **mirrored stream** (JetStream mirror to the testing cluster over the peering; one crossing, in-cluster fan-out — the same shape as today's `feed` namespace). Replay from cursor, auth by NATS credentials, TLS. Sampling by token becomes a filter subject.
- **Regions**: consume `rt.{chain}.*` (derived frames) only — never `evt.*`. 40–100 KB/s per region.
- **Parser CI**: a scheduled job replays a 24 h capture of raw `SubscribeUpdate`s through the adapter (`st-bench`); this is the only remaining consumer of raw bytes and it reads a file, not a socket.

## 8. Backpressure, end to end

| Stage | Policy |
|---|---|
| Provider → adapter | read unconditionally into a byte ring; decode sized vertically; ring full ⇒ shed to `CoverageGap` + backfill, never block the socket |
| Adapter → log | async producer, byte-bounded; disk spool; pages at 50 % |
| Log → consumers | pull; lag is per consumer. Sink: bigger batches. Builder: it is the conflation point. Bots: critical lane first, discovery latest-wins per token, `min_commitment` honoured |
| Builder → Redis | fixed-cadence ticks of net diffs; a burst changes tick size, not tick count |
| Redis → relays | bounded push sender; overflow = drop + counter + `resync`; readiness drops when ingest lags > 5 s |
| Relay → client | latest-wins per key, bounded reliable lane, kick; per-subscription cadence |
| Priorities | structural facts > money facts > state > tape > scorecards; sampling only in tape and bot discovery; dropping only at relay per-session caps and bounded ingress, always metered |

One policy per hop, every drop metered, no hop able to stall the provider socket.

## 9. Provider strategy

- One subscription per chain per home region; a **second provider per chain** as a second adapter instance with its own producer epoch (consumers dedupe by key), triggered by any provider outage > 10 min or plan > 90 % by day 20 twice.
- Never a per-region feed; never Alchemy WSS as a firehose (bandwidth-priced); Robinhood's sequencer feed and any chain's equivalent are preferred hot paths because they are free and closest to the block producer.
- Credits metered per lane (`helius_credits_*` exists); compression is the single largest lever on the Solana bill today.
