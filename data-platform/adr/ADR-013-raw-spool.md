# ADR-013: Raw spool in object storage

**Status:** Accepted, rev 2 (2026-09-14). New; reverses rev 1's "raw-frame data lake: do not build".

## Context
- **Prod ingest recovery:** prod resubscribes at the live edge on every break (resume disabled). Holes are healed into ClickHouse by RPC walks, never into RAM or the tee consumers (B §1.2).
- **Provider replay:** the LaserStream fork-true window is ~20 min; replay ~24 h and finalized-only (E §2.9). Robinhood's public sequencer feed replays only a short backlog on connect (E §2.13).
- **Testing environments:** fed by a plaintext tee with no replay, and they lose 4–10 % of trades (D §5).
- **Decoder correctness:** parser drift (program/IDL upgrades) needs re-decoding of past frames (memory: parser-drift-detection-research).
- **Industry pattern** (E §3.1): Firehose merged-block files, Coinbase ChainStorage (S3 + DynamoDB), Old Faithful CAR archives and Goldsky's ClickHouse lake all keep raw data in object storage and use the broker only for the tip.
- **Our volume:** Solana's subscribed-filter stream is ~5.8 MB/s uncompressed (504 GB/day, D §9). Robinhood's sequencer feed is ~120 KB/s of JSON.

## Decision
1. The ingest process writes provider frames for **every subscription it holds** (transactions, holder-account stream B, oracle accounts, EVM feed and receipts), from the socket tap before decoding, into **height-bundled objects**. **Subscription filter changes** are recorded in the manifest, because the Solana filter is dynamic (B §1.1):
   - path `raw/{chain}/{yyyy}/{mm}/{dd}/{from_height}-{to_height}.{format}.zst`, zstd-compressed;
   - **byte-driven bundling**: close an object at ≤ 64 MB or ≤ 60 s, whichever comes first (today ~57 MB per 100 Solana slots, rising with 200 ms slots);
   - a manifest entry per object (height range, frame count, content hash, filter version) in a **Blob index**, not Postgres.
2. Frames that cannot be height-assigned at receipt (pre-slot-status updates) are written with receipt order and slot, and bundled by slot.
3. **Uses:**
   - re-decode after decoder fixes;
   - replay when the log's retention is exceeded;
   - bootstrapping testing environments and standby regions;
   - reconciliation (row-count parity per height range);
   - reproducing incidents.
4. **Retention:** 7 days hot, 30 days cool (ADR-010).
5. **Integrity:** the writer is best-effort relative to the socket, and never blocks it. Gaps are recorded as `CoverageGap` markers. **Stage 2a ships the best-effort tap, manifest and gap records only.** A 99.99 % completeness SLO with automated gap-fill (provider replay or RPC `getBlock`/`eth_getBlockReceipts` into the same layout) is deferred until a consumer depends on the spool (standby home, tenant seeding).
6. **Limits stated plainly:**
   - re-decode parity holds only because enrichment inputs are logged events (ADR-014);
   - a new venue cannot be backfilled from a spool recorded under an older filter;
   - history older than retention requires provider archive or RPC walks, whose cost must be stated at venue onboarding.

## Alternatives considered
- **Rely on provider replay:** windows too short, and finalized-only on Solana beyond 20 min.
- **Broker with long retention as the raw store:** costly retention, and slow per-message backfill.
- **Store only decoded events:** cannot recover from decoder bugs.
- **Full-chain archive** (Old Faithful-class): orders of magnitude more data than our filter needs (Solana raw history ~166 TiB compressed in CryptoHouse; E §2.8).

## Why
It is the cheapest durable source that we own, it decouples recovery from providers, and it is what every serious indexer converges on.

## Consequences
- **Cost estimate** (derived): Solana ~157 GB/day compressed (504 GB at ~3.2×) → ~1.1 TB in Hot for 7 d (~$20/month) plus ~3.6 TB Cool for 23 d (~$36/month at an ASSUMED ~$0.01/GB; Cool pricing was not verified in F), plus ~2–3 k PUTs/day (negligible).
- A deterministic re-decode test: spool → canonical events → identical `event_id` set.

## Revisit when
- A provider product with durable cursors covering our filter (e.g. Fumarole's 4-day window) proves cheaper and sufficient.
- A regulatory requirement demands longer raw retention.
