# Verification of F-159..F-166 and the independent review's §24 positions (2026-10-01)

Scope: read-only. Source opened at `/home/anand/TrenchersAI/st-wt-chaudit2` = solana-terminal `99a7270df`
(merge of #2923, 2026-09-30 12:40 UTC). Crate source at `~/.cargo/registry/src/index.crates.io-1949cf8c6b5b557f/clickhouse-0.13.3`
and `yellowstone-grpc-proto-12.4.0`. Prod numbers via `mcp__trenchers-ops-ro__ch_query` (7 executed queries, 2 proxy 503s retried).
Every `file:line` below was opened by me unless marked "(review's cite, not re-opened)".

Verdict vocabulary: CONFIRMED = code and/or prod re-checked by me agree with the claim; INFERRED = mechanism verified in code but the
production number comes only from the review's evidence (not re-measured here); REFUTED = a cited line or number is wrong;
UNVERIFIABLE = cannot be settled from repo + read-only SQL.

---

## F-159 · transfers-backfill traded-scope filter fails 100 % with Code 164

**Claim.** `transfers_backfill::traded_filter_sql` (`:352-355`) inlines a `mint IN (...)` list per `creates` page; the long statement
makes `clickhouse-rs` 0.13.3 POST with `readonly=1` (`query.rs:158-162`), under which "the guard settings are rejected"; 8,506
rejections in 7 d, 7,236 in the 20 h after 09-29 18:00, every call.

**Review evidence.** `query-forensics.md` §8(c); `code-trace.md` E2(14) (which itself flags "whether 24.8 also rejects the
URL-parameter settings under `readonly=1` is the remaining question the code cannot settle").

**Code check.**
- `crates/st-indexer/src/transfers_backfill.rs:352-355` — CONFIRMED as the caller, but note what it reads:
  ```rust
  pub(crate) fn traded_filter_sql() -> String {
      "SELECT mint FROM pulse.mint_daily WHERE mint IN ? \
       GROUP BY mint HAVING sum(trades) >= toUInt64(?)"
  ```
  The statement carries **no `SETTINGS` clause** at this commit. The bound list is inlined client-side (`.bind(mints)` at `:831-833`;
  the crate substitutes `?` into the SQL text), so "inlines" is true at the wire level.
- `clickhouse-0.13.3/src/query.rs:16` `const MAX_QUERY_LEN_TO_USE_GET: usize = 8192;` and `:158-165`
  ```rust
  let use_post = !read_only || query.len() > MAX_QUERY_LEN_TO_USE_GET;
  ... if read_only { pairs.append_pair("readonly", "1"); }
  ```
  CONFIRMED: a read > 8 KiB goes by POST with `readonly=1`.
- The file's own comments (`transfers_backfill.rs:469-480`, test `:1791-1831`) describe the prod failure and the fix: "The `clickhouse`
  crate sends a read longer than 8 KiB by POST with `readonly=1`, and under `readonly=1` an in-statement `SETTINGS` is Code 164 ...
  URL options are checked against the profile instead, so they hold on both paths ... on prod (2026-09-29) every one of those reads
  died on Code 164". The test `the_lane_reads_carry_their_guard_as_options_not_settings` asserts no `SETTINGS` in the lane's SQL.
- `git log -S` shows that fix landed in `506617379` (2026-09-29 18:31 UTC), i.e. **after** the 09-29 18:00 deploy that started the
  storm, and is inside `99a7270df`. So the ledger's cite of `:352-355` at `99a7270df` points at the *fixed* statement; the failing
  statement on prod was the pre-`506617379` one with an in-statement `SETTINGS` clause. `trade_backfill.rs:1636-1650` documents the
  ft-1 25.3 proof that URL settings are accepted under `readonly=1` while in-statement `SETTINGS` are not.

**Prod re-check (Q2, `system.query_log`, `exception_code = 164`, last 2 days, per hour).** 358-362 failures/h from 09-29 18:00 through
09-30 13:00, 41 in the 09-30 14:00 hour, **0 afterwards**; in every hour `countIf(position(query,'SETTINGS')>0)` equalled the failure
count (all failing statements carried the clause); exception text `Cannot modify 'max_threads' setting in readonly mode`; sample text
`SELECT mint FROM pulse.mint_daily WHERE mint IN ['2mNEu8...`. The 18:00 hour's first sample is a different statement
(`SELECT mint, newest_pool AS pool FROM (...)`), so the storm had a second family in its first hour.

**Verdict.** CONFIRMED as a defect for 09-29 18:00 → 09-30 ~14:10 UTC; **now resolved on prod** by the deploy of `99a7270df`
(URL-option guards are accepted by 24.8.14.39 under `readonly=1`, which also answers `code-trace.md` E2(14)'s open question).
The ledger sentence "under which the guard settings are rejected" is only true of the pre-fix in-statement clause; the entry should
say so and should not cite `:352-355` at `99a7270df` as the failing code.

**Architectural consequence.** Client/query-path rule, not storage: any reader that inlines a long `IN` list must carry its guards as
URL/profile settings (the review's lane users + `<min>` constraints + `log_comment` shape ids are the right generalisation).

---

## F-160 · both copies of a fork-replayed trade are stored and folded; the writer keeps the fork copy

**Claim.** 210 same-signature/different-slot pairs on 09-28/29; `trade_key_breaks.fork_reinclusion` shows the writer keeps the
first (fork-slot) copy (`kept=1`) and rejects the confirmed one, which lands anyway via a heal; `phantom_finalized` 3,763 open since
09-10, none closed; named phantom signatures still present 16.5 h later.

**Review evidence.** `correctness.md` §6 (SQL A-D: 79 + 131 surplus `(signature, event_index)` keys, 0 exact-key duplicates, 6
episodes, second copy 8 min-1 h 44 min later, `sol_amount_lamports` differs in most pairs) and §7 (SQL A/B/C/E/F).

**Code check.**
- Door semantics `persistence/clickhouse.rs:16042-16053`:
  ```
  /// * **Fork re-inclusion** (the same signature at another slot): the FIRST
  ///   copy seen is kept and every later one dropped, inside a batch and against
  ///   a committed key alike ... both copies go to the ledger (`kind = 'fork_reinclusion'`, `kept = 1` / `kept = 0`). Which
  ///   inclusion is canonical cannot be read off the slots ... so the door does not guess
  ```
  and `:16116-16121` `R::ForkReinclusion => { // First seen wins here too: neither slot is known canonical. keep[i] = false; ...`.
  CONFIRMED: under Processed commitment the first-seen copy is the fork block's by construction, so `kept = 1` on the fork slot is
  the designed behaviour, not a bug in the door.
- Window is process memory, 400 k keys / 15 min (`code-trace.md` A2.4, audit-ingestion §2.2.c; not re-opened) — which is why a heal
  1.5 h later can write the confirmed copy anyway.
- `recount.rs:38-42`: "processed-fork PHANTOM: a row from an abandoned fork that nothing removes today (a ReplacingMergeTree cannot
  dedup a unique WRONG row)"; `:44-45` the purge "waits on" the measured phantom rate. CONFIRMED record-only.
- No production statement deletes from `pulse.trades`: repo grep for `DELETE FROM (pulse.)?trades` / `ALTER TABLE trades DELETE|UPDATE`
  hits only `unpriced_reprice/tests.rs:2107` (a printed operator recipe in a test) and `quote_scale_repair/*/tests.rs` (UPDATE of
  quote columns, not phantom removal). CONFIRMED.
- Prod key is `(slot, signature, event_index)` (`CH_TRADES_MINT_ORDERED: "0"`, `st-indexerd.yaml:592-593`), so two slots = two keys.

**Prod re-check (Q3).** `ingest_breaks FINAL kind='phantom_finalized'`: 3,763 rows, all `open`, first 09-10 05:04:30, last 09-30
05:14:00 (no other status exists). `trade_key_breaks kind='fork_reinclusion'`: 445 / 800 / 524 rows each for `kept=0` and `kept=1`
on 09-28 / 09-29 / 09-30 (09-30 detections 13:25-17:42 UTC, i.e. still happening after the 09-30 deploy). The 210 physical pairs and
the "named phantom signatures still present" check were not re-run (full-day GROUP BY over `trades`; review SQL C/F stand).

**Verdict.** CONFIRMED.

**Architectural consequence.** Fork handling: a slot-keyed RMT (prod's or the proposal's `(mint, slot, sig_hash, event_index)`)
can never collapse a fork copy, and every AMT target folds it; the only options are exclusion before INSERT or a tombstone row written
under the fork-slot key (which `trade_key_breaks` already records). Also forces the repair queue design (9,689 of the 13k queued
candle repairs are `phantom_finalized`).

---

## F-161 · the 45 GiB Blob cache is dead weight on the saturated P20

**Claim.** 42.45 TB served from cache vs 10.06 TB read from Blob in 7 d but ~22 GB written into the cache; the background lane sets
`read_from_filesystem_cache_if_exists_otherwise_bypass_cache=1`, the interactive lane reads 0.05 % of Blob bytes; cache 99.9 % full.

**Review evidence.** `infra.md` §3 (Prometheus 7 d), `storage-and-data.md` §1.4, `system.filesystem_cache_settings`.

**Code/config check.**
- `k8s/frankfurt/data/clickhouse.yaml:150-155`: `<blob_cached><type>cache</type><disk>blob</disk> ... <max_size>45Gi</max_size>
  <cache_on_write_operations>1</cache_on_write_operations>`. CONFIRMED.
- `:798-811` (inside the profile with `<max_threads>1</max_threads>`, i.e. `st_background` per `code-trace.md` G `:736-849`):
  `<read_from_filesystem_cache_if_exists_otherwise_bypass_cache>1</...>` with the comment "background queries may READ whatever the
  blob cache already holds, but never INSERT into it". CONFIRMED the background lane bypasses cache fills by design (2026-08-06).
- The indexer also sets that setting per query on its background reads (`trade_backfill.rs:1682`).

**Prod re-check (Q7).** `system.filesystem_cache_settings`: `blob_cached` max 45.00 GiB, current 44.96 GiB, 13,927 elements,
`cache_on_write_operations = 1`. CONFIRMED full. The 7-day byte ratios (served / Blob / written) are Prometheus-only and were not
re-measured: **UNKNOWN from my seat**.

**Verdict.** CONFIRMED on configuration and fullness; INFERRED on "nobody re-reads what it holds" (the review's Prometheus arithmetic
is consistent with the config: the only lane allowed to fill the cache is the one that rarely reads Blob).

**Architectural consequence.** Storage tiering: with the background lane forbidden from warming the cache and the interactive lane
kept off Blob, a Blob cache cannot pay for itself; either serve from local disk (review's single tier) or let the interactive lane read
Blob through the cache (which the 2026-08-06 scan-proofing deliberately prevents).

---

## F-162 · no timeout on the live insert; stop arm abandons the channel; grace 60 s vs 120 s assumed; no preStop

**Review evidence.** `code-trace.md` A2.5-A2.7, `infra.md` §4.

**Code check.**
- Client: `clickhouse.rs:5211-5215` `Client::default().with_url(..).with_user(..).with_password(..).with_database(..)` — no timeout API
  used; `:5224-5226` folds only `INSERT_SETTINGS` (`max_insert_threads`, `max_insert_block_size`).
- The live attempt `:17243-17249`:
  ```rust
  let attempt = async {
      let mut insert = insert_client.insert::<TradeRow>("trades")?;
      for row in rows { insert.write(row).await?; }
      insert.end().await
  };
  match attempt.await {
  ```
  Bare `await`; no `tokio::time::timeout` and no `with_timeouts` anywhere in the file (grep: every `tokio::time::timeout` in
  `clickhouse.rs` wraps probes or the old lane, `:1499, :1975, :2215, :2438, :2747, :3451, :4037, :4176, :4394, :4468`). CONFIRMED.
- `:1598-1601` is a comment on `OLD_PROBE_TIMEOUT`, not on the live client: "`Query::fetch_one` has no timeout of its own and the
  crate's socket timeouts default to disabled". The cite supports the *crate default* half of the claim; the live-insert half is
  `:17243-17249`. Minor cite imprecision, claim holds.
- Select loop `:18151-18157`:
  ```rust
  let ev = tokio::select! {
      biased;
      _ = stop.changed() => None,
      ev = rx.recv() => ev,
  ```
  CONFIRMED stop-first. `awk` over `:18158-19900` finds no `rx.recv`, `rx.try_recv`, `rx.close` or `while let Some(..) = rx` — the
  final arm never drains the channel. CONFIRMED.
- Grace: `:1620` "The pod's `terminationGracePeriodSeconds` is 120s and the small-table flushes run first" vs
  `k8s/frankfurt/apps/st-indexerd.yaml:47` `terminationGracePeriodSeconds: 60   # drain ClickHouse writer + snapshot`. CONFIRMED
  mismatch. Note the same file *also* knows the truth at `:4030-4031`: "OLD_INSERT_TIMEOUT is 120s and the pod gets
  terminationGracePeriodSeconds: 60, so one slow flush ... would otherwise run past the grace period and be SIGKILLed" — the two comments
  contradict each other; the `OLD_SHUTDOWN_BUDGET` sizing at `:1620-1626` is the stale one.
- `grep preStop|lifecycle` in the manifest: none (the only `lifecycle` hits are comments about a "lifecycle bound"). CONFIRMED.
- Retries exhausted `:16796-16824`: `error!(... "trades batch lost after bounded retries; persist frontier regresses so the gap healer
  replays it from the chain")`, `stats.trades_dropped += self.rows.len()`, `frontier.note_flush_lost(..)`, then `self.rows.clear()`.
  CONFIRMED rows are cleared from RAM and recovery is the chain, not a spill.

**Prod re-check.** Not applicable (manifest + code). The 5.70 M dropped rows / 7 d (F-156 cross-ref) is a Prometheus number, not
re-measured.

**Verdict.** CONFIRMED.

**Architectural consequence.** Writer/deploy contract: INSERT timeouts, a drained stop path (preStop + grace ≥ drain budget) and a
durable spill are required before "0 rows lost" can be claimed; the small-table `Inserter`s (no token, buffer discarded on failed
commit) are the part the gap healer cannot recover.

---

## F-163 · the insert dedup token is a content hash, so it cannot make a replay idempotent; small inserters carry no token

**Review evidence.** `code-trace.md` A2.5, `storage-and-data.md` §1.7, `system.events`.

**Code check.**
- `clickhouse.rs:7370-7387`:
  ```rust
  fn canonical_batch_token<R>(family: &str, rows: &[R], update_row: ...) -> Option<String> {
      ... hash_canonical_field(&mut hasher, b"st-indexer-insert-identity-v2"); ... for row in rows { update_row(row, &mut hasher); }
      Some(format!("{family}:{:x}:{}", hasher.finalize(), rows.len()))
  fn trade_batch_token_of(rows: &[TradeRow]) -> Option<String> { canonical_batch_token("tb2", rows, TradeRow::update_batch_identity) }
  ```
  The doc at `:7389-7391` says it outright: "Exact retries keep the same token; changing an interior row, changing any persisted
  value, or reordering rows changes it." CONFIRMED content hash.
- `:7424-7437` `trade_insert_options` returns `insert_deduplication_token`, `deduplicate_blocks_in_dependent_materialized_views=1`,
  `query_id`, `log_comment`; folded onto the client at `:17233-17235`. CONFIRMED.
- Small-table inserters: `build<T>(c: &Client, table, batch_size, period) -> Inserter<T>` at `:17646-17648` takes the plain insert
  client; no `with_option("insert_deduplication_token", ..)` on that path (the earlier audit's §2 table row 5 records the same:
  "INSERT_SETTINGS only — no dedup token"). CONFIRMED.
- Server window: `dedup_window_ddl` `:7542-7546` = `ALTER TABLE pulse.{table} MODIFY SETTING non_replicated_deduplication_window =
  {window}`; prod `candles_1m` shows `non_replicated_deduplication_window = 1000` (Q1 DDL), so the token only protects an exact
  re-send within the last 1,000 blocks (~1.4 h at 5 s cadence).

**Prod re-check (Q4, `system.events`).** `DuplicatedInsertedBlocks` = 38, `InsertQuery` = 12,092,739, `FailedInsertQuery` = 6,362,
`InsertedRows` = 10.81 G since the server started. CONFIRMED (38 dedup hits against 12 M inserts).

**Verdict.** CONFIRMED. (The "re-sealed after a restart → folded again" consequence is the mechanism behind F-041, which the ledger
still carries as INFERRED; this finding does not upgrade F-041's evidence.)

**Architectural consequence.** Dedup/idempotency: tokens must be a durable sequence (`epoch:lane:table:chunk_seq`) fixed *before*
the block is sealed, applied on every inserter, with the MV setting in the writer profile and a window ≥ the longest possible replay
(review proposes 10,000). Also a cross-check for the earlier audit: `audit-ingestion.md` §2.2.b does document the `tb2:` token, so
the review's line "AUD's 'no token' ... is wrong" (§20.1) overstates; AUD's error is the invented `retain_first_keys` name
(`audit-ingestion.md:711`, also in `clickhouse-deep-audit-and-redesign-2026-09-30.md:720,800`), which does not exist in the tree.

---

## F-164 · 42 % of rollup answers are refused although the folds are exact

**Claim.** `st_indexer_rollup_answer_total` 7 d: ok 716,926 / gate_closed 314,865 / zero_flag_off 204,702; refused calls fall to the
raw counter shape; `mint_daily` 15/15 x 10 fields, `trader_pnl_daily` 5/5 bit-exact, `candles_1m` = `candles_1s` 9,724/9,724.

**Review evidence.** `infra.md` §4 (Prometheus), `correctness.md` §1-4.

**Code check.**
- `crates/st-common/src/metrics.rs:10593-10709`: the `st_indexer_rollup_answer_total` counter with outcome labels including
  `gate_closed` (`:10695`) and `zero_flag_off` (`:10697`). CONFIRMED the labels exist as the review names them.
- The gate path `mint_daily::fetch_one` → `rollup_verdict(ch).admits(tier)` → `trust_token` → `still_trusted`
  (`code-trace.md` E2(10), `mint_daily.rs:2754-2790`; review's cite, not re-opened).
- The fee tier being gated closed by construction (`fee_model_current = 0`, cutover 08-07 < 08-14) is from review §7 row 1; not
  re-opened.

**Prod re-check.** The counts are Prometheus (`prom_query`), outside the SQL budget: **UNKNOWN from my seat**. The correctness matches
are the review's own SQL (§1-4) and were not re-run; my Q1 confirms the 1s→1m MV text they recomputed against.

**Verdict.** INFERRED (mechanism and labels verified; the 42 % and the 15/15, 5/5, 9,724/9,724 numbers rest on the review's
evidence alone).

**Architectural consequence.** Read path / rollup trust: the gate exists because inserts are not idempotent and phantoms are folded;
once F-160 and F-163 are fixed at ingest, the gate should become a parity alarm, not the default routing decision (review D11).

---

## F-165 · no candle day since 2026-08-26 is trusted or seeded; history is a patchwork of eight formulas

**Review evidence.** `correctness.md` §2 (H1-H3, L1-L3 recompute with the exact 0127 body), §12 (SQL B-D).

**Code/DDL check.**
- Q1: `candles_1m_mv` `metadata_modification_time` = **2026-07-25 11:05:29** (never rewritten by a formula migration);
  `candles_1m` re-created **2026-09-29 18:00:28** with `TTL ts + 365 DAY`, day partitions, `non_replicated_deduplication_window = 1000`.
  This matches the review's account that the 09-29 18:00:27 `MODIFY QUERY`/re-create is the formula boundary in §2.
- The 1 m rung inherits its formula from `candles_1s` states (Q1 body: `argMinMergeState(open)` ... `FROM pulse.candles_1s`), so a
  1 s repair does not propagate to 1 m by itself (insert-triggered MV): review §10.3 item 4 is correct by construction.
- The "eight formulas" list (0024, 0030, 0031, 0039, 0101, 0122, 0125, 0127) was not individually re-opened; the boot-application
  table in `audit-ingestion.md` §3.1.3 row 12 lists 0024/0030/0031/0039/0101/0122/0125/0127 as the candle-MV renders, consistent.

**Prod re-check (Q5).** `candle_day_trust FINAL` max day **20260826**; `candles_1m_backfill_ledger FINAL state='done'` max day
**20260826**; `mint_daily_backfill_ledger` max day **20260813**; `candle_repair_queue FINAL`: queued **13,135** (12,978 with
`attempts = 0`), failed **1,543**, done **85**. The queue grew by 57 queued / 64 failed since the review's 09-30 15:24Z read; done is
unchanged at 85. CONFIRMED and still degrading.

**Verdict.** CONFIRMED.

**Architectural consequence.** Candles: every rung needs a `formula_version` and a rebuild primitive that does not depend on a queue
that never drains (partition swap from a scratch table); phantom exclusion at ingest removes the 9,689 `phantom_finalized` entries'
reason for existing.

---

## F-166 · the 09-28 01:00 → 09-29 18:00 SELECT p95 plateau was a query-text swap, not the candle deletes

**Review evidence.** `query-forensics.md` Part 7 (hourly p95, delete/mutation rates, family hashes).

**Prod re-check (Q6, `system.query_log` 09-29 14:00-22:00, `QueryFinish`, `Select`, per hour).**

| hour | selects | p95 ms | unbounded pair (h9599…, h4173…) | bounded pair (h1980…, h11405…) |
|---|---|---|---|---|
| 14:00 | 51,914 | 712 | 2,558 | 0 |
| 15:00 | 47,647 | 647 | 2,279 | 0 |
| 16:00 | 51,947 | 725 | 2,774 | 0 |
| 17:00 | 46,471 | 753 | 2,614 | 0 |
| 18:00 | 74,398 | 192 | 0 | 761 |
| 19:00 | 75,393 | 90 | 0 | 1,141 |
| 20:00 | 81,993 | 147 | 0 | 2,998 |
| 21:00 | 69,646 | 189 | 0 | 3,163 |

The swap is exact at the 18:00 hour and p95 fell 4-8x with it, with 40-60 % *more* SELECTs per hour afterwards. Caveat: 18:00:27 was
also the deploy that re-created the candle tables (Q1), so the text swap is a deploy artefact; the review's claim that deletes and
mutations ran at the same rate before/during/after, and the 09-28 01:00 onset, were **not re-measured** here.

**Verdict.** CONFIRMED for the end boundary and the family attribution; INFERRED for the onset and the delete-insensitivity.

**Architectural consequence.** Prioritisation: delete removal is hygiene (mutations, part churn), not the p95 lever; and the bounded vs
unbounded text of the counter/exec-fee family is worth 500+ ms of p95 on the slot-first key even though bounding removes at most ~22 %
of bytes (D9) — both statements are consistent (latency vs bytes), so rollup coverage that stops issuing the shape is the real fix.

---

# §24 positions

## (1) Fork filtering before ingestion (Confirmed gate) vs judge-and-tombstone (D5, §33.1)

**What the code does today at Processed.**
- `laser.rs:1006-1010`: `pub const DEFAULT_PUMP_COMMITMENT: CommitmentLevel = CommitmentLevel::Processed;` with the doc "Keep
  `ST_PUMP_COMMITMENT=processed` in prod ... `confirmed`/`finalized` add ~1–13s of uniform delivery lag to every event."
  `ST_PUMP_COMMITMENT` is absent from `st-indexerd.yaml` (grep: 0 hits) → Processed on prod. CONFIRMED.
- `build_stream_a_request` `laser.rs:1912-1966`: sets `transactions`, `commitment`, and (unless minimal) `blocks_meta` + `accounts`
  (Pyth, program_data). No `slots` field; the import block `:19-24` has no `SubscribeRequestFilterSlots`; repo-wide grep for
  `SubscribeRequestFilterSlots|SlotStatus|filter_by_commitment` in `crates/` = 0 hits. So no slot-status frame ever arrives. CONFIRMED
  (the review cites `:1913-1966`; the function body starts at `:1912`, fine).
- The only consumer of a `Slot` frame is `update_slot()` `laser.rs:2436-2443` (`Some(UpdateOneof::Slot(s)) => s.slot`), used for
  lag/ordering; the router arms at `:2536`, `:2601`, `:2602`, `:2606` handle Transaction/BlockMeta/Account only. CONFIRMED.
- Writer: rows enter `TradeBatchState::push` `:16267-16283` and leave on `should_flush` `:16286-16288`
  (`rows.len() >= batch_size || opened.elapsed() >= max_age`) or the 5 s idle tick; nothing looks at commitment. CONFIRMED.
- Door: first-seen-wins on fork re-inclusion (`:16042-16053`, `:16116-16121`), i.e. the fork copy is the survivor under Processed.

**What the finalized replay judges.** `recount.rs:26-27` "Data older than roughly 20 minutes replays FINALIZED (Helius LaserStream
historical replay), so one pass answers two questions at once"; `:174-176` the two break kinds (`recount_delta`, `phantom_finalized`);
`:148` `const PHANTOM_SLOTS: u64 = 300;` (phantom leg over a bounded head slice, "reports a RATE, not a total"); `fold_phantoms`
`:403-410`. J7 runs one sampled hour/day at 05:00 UTC by default (review B2.3; env absent from the manifest). It records only:
`:41-45` "The phantom rate is the measurement the reserved slot-status purge waits on". Q3: 3,763 `phantom_finalized` rows, 100 % open,
last detected 09-30 05:14. The only consumer is `candle_repair` re-queuing `(day, mint)` rebuilds from the same rows (`code-trace.md`
B2.1; review's cite, not re-opened) — so the judge cannot remove anything. CONFIRMED.

**What a Confirmed/Finalized gate would add in latency.**
- Measured Processed→Confirmed lag on this tee: **UNKNOWN** (no metric; nothing subscribes to slot status). The code's own author
  estimate is "~1–13 s" for confirmed/finalized delivery (`laser.rs:1008-1009`); Solana's optimistic confirmation is typically ~1-2 s
  behind processed on a healthy cluster, finalized ~13 s (32 slots). The review's "typically 1-2 s" is plausible for Confirmed; the
  5 s live batch age absorbs it only when lag ≤ batch age, otherwise candles/rollups lag by up to lag − 5 s (worst case ~8 s at the
  13 s figure), bounded by the proposed 30 s fail-open.
- Memory for a per-slot hold: at 18.2 M rows/day (~210 rows/s average) a 13 s hold is ~3 k rows; bursts are unmeasured (§43 #7) but
  the 100 k channel already holds ~25 s of trades, so the hold is not the constraint.
- Proto support: `yellowstone-grpc-proto-12.4.0/proto/geyser.proto:28-36` `enum SlotStatus { SLOT_PROCESSED = 0; SLOT_CONFIRMED = 1;
  SLOT_FINALIZED = 2; ... SLOT_DEAD = 6; }` (`helius-laserstream 0.4.1` re-exports it). So a fork can be *explicitly* signalled
  (`SLOT_DEAD`) as well as by never reaching `SLOT_CONFIRMED`; `code-trace.md` B2.4 item 3's "forks appear as Processed slots that never
  reach Confirmed" is the necessary rule, and `SLOT_DEAD` is an earlier trigger for the same eviction.

**Assessment.** The review's diagnosis is CONFIRMED by code and prod: nothing prevents a fork row from reaching `trades`, the
after-the-fact judge only records, and its ledger has never closed a row. Its recommendation (gate the ClickHouse live lane on
Confirmed, keep Processed for Redis/WS, tombstones only for the fail-open residual) is the only design in which the AMT targets never
see a phantom; the tombstone-only design (PROP) has to rebuild partitions because AMT states cannot subtract. The latency price is
unmeasured and the code's own estimate is wider (up to 13 s) than the review's "1-2 s"; Phase 0's log-only measurement is the correct
gate for the decision.

## (2) The 1 s → 1 m cascade "already works"

CONFIRMED. `migrations/clickhouse/0015_candles_1m.sql:59-82`:
```sql
CREATE MATERIALIZED VIEW IF NOT EXISTS pulse.candles_1m_mv TO pulse.candles_1m AS
SELECT mint, bucket AS ts, argMinMergeState(open) AS open, max(high) AS high, min(low) AS low, argMaxMergeState(close) AS close,
       sum(vol_sol) ..., sum(trades) ..., sum(buys) ..., sum(sells) ...
FROM ( SELECT mint, toStartOfInterval(ts, INTERVAL 1 MINUTE) AS bucket, ... FROM pulse.candles_1s ) GROUP BY mint, bucket;
```
Prod (Q1) `create_table_query` for `pulse.candles_1m_mv` is the same statement token for token (`... FROM (SELECT mint,
toStartOfInterval(ts, toIntervalMinute(1)) AS bucket, ... FROM pulse.candles_1s) GROUP BY mint, bucket`), engine `MaterializedView`,
`metadata_modification_time` 2026-07-25 11:05:29; the target `pulse.candles_1m` is `AggregatingMergeTree PARTITION BY toYYYYMMDD(ts)
ORDER BY (mint, ts) TTL ts + 365 DAY`. The read side is on (`TERMINAL_CANDLE_1M_READ: "1"`, `st-indexerd.yaml:1158-1159`). The review's
correctness check (#1, 9,724/9,724) was not re-run. Whether PROP/AUD "describe it as new" was not checked (out of scope); the chain
itself is real and live.

## (3) `ReplacingMergeTree(ingest_version, is_deleted)` / `sig_hash` / `FixedString`

The review does **not** claim these are wrong: §44.1 adopts the key and `RMT(ingest_version, is_deleted)` ("PROP: agreed"), D8 only
*defers* `FixedString` ("coupling a boundary-encoding change across five services to the one migration that already needs a 6-8 h
copy ... multiplies the blast radius"), and D1 argues the `Merge` reader view breaks the semantics ("`FINAL` through a `Merge` view is
accepted but applied per member only ... an `is_deleted = 1` tombstone in one member does not remove the older row in the other, and
per-member `FINAL` strips the tombstone before any `argMax` can see it; read-in-order is not used through `Merge`", measured on ft-1
25.3 T3). Evaluation against ClickHouse 24.8:

- `is_deleted` requires a version column (`ReplacingMergeTree([ver [, is_deleted]])`; `is_deleted` is UInt8 0/1 and only valid with
  `ver`). The proposal's `(ingest_version, is_deleted)` satisfies that. Under `SELECT ... FINAL` rows whose winning version has
  `is_deleted = 1` are filtered out; physical removal needs `OPTIMIZE ... FINAL CLEANUP` (experimental flag in 24.x) or a merge; the
  design does not depend on physical removal. `_row_exists` is the lightweight-DELETE mask and is orthogonal; the review's "no
  mutations" rule means it is never used, so no interaction.
- `Merge` engine + `FINAL`: `FINAL` is pushed into each underlying table and never deduplicates across members; read-in-order
  optimisation is not applied through `Merge`. The ft-1 measurement is therefore the documented behaviour, and D1's rejection of the
  `Merge` view as the reader surface is sound.
- One trap in the review's own reader recipe (§32 "readers: `LIMIT 1 BY (mint, sig_hash, event_index) ORDER BY ingest_version DESC`",
  §21 "one visible row per key after `LIMIT 1 BY` with `is_deleted = 0`"): the `is_deleted = 0` filter must be applied **after** the
  newest-version pick (subquery), not in the `WHERE` before `LIMIT 1 BY`, or the tombstone is dropped first and the older live row is
  resurrected — exactly the effect D1 measured through `Merge`. Worth pinning by test.
- `sig_hash = cityHash64(signature)` in the key: 64-bit collisions within one `(mint, slot)` are negligible; the writer must compute it
  (a `MATERIALIZED` column in `ORDER BY` also works, the review says so). Because `slot` is in the key, a fork copy at another slot is a
  distinct key and can only be removed by the gate (design (1)) or a tombstone written under the fork-slot key.
- `ingest_version = (writer_epoch << 32) | chunk_seq`: monotonic only if `writer_epoch` is monotonic across leaders; prod epochs seen
  in the data (1,048,608-1,048,612, `correctness.md` §6/§12) fit in 32 bits.
- `FixedString(32/64)`: no semantic objection; the ~27 % saving on `signature`/`trader` (64 raw bytes vs 87-88 base58 chars) is real,
  and the review's deferral is a risk judgement, reasonable given every reader exchanges base58 today (E2(15): st-api uses plain
  reqwest strings).
- Open proof the review itself flags (§42, §33.1): token dedup through *chained* MVs on non-replicated 24.8 tables is documented
  (`deduplicate_blocks_in_dependent_materialized_views` + `non_replicated_deduplication_window` on each target — prod already sets the
  latter, Q1 shows 1000 on `candles_1m`) but not proven end-to-end on a 24.8 image; Phase 0 gate is right.

## (4) `trades_recent` / slot-window readers (D2, §30.2, §44.3)

- `crates/st-indexer/src/trades_recent.rs:1-30` is the single routing decision the review describes: readers F5 slot-landed audit, J3,
  J7 recount, gap-heal coverage probe, shed re-drive, boot 24 h window, restart catch-up; routed only when the window starts inside
  ~2.5 days of the 3-day TTL. CONFIRMED.
- `migrations/clickhouse/0093_trades_recent.sql:167-217`: `ENGINE = ReplacingMergeTree(block_time) PARTITION BY toYYYYMMDD(block_time)
  ORDER BY (slot, signature, event_index) TTL toDateTime(block_time) + toIntervalDay(3) DELETE`, fed by `trades_recent_mv` (`:222`).
  So the review's "Exactly migration 0093: same columns, `ReplacingMergeTree(ingest_version, is_deleted)` ... `ORDER BY (slot, sig_hash,
  event_index)`" is **not** exactly 0093 — 0093 is `RMT(block_time)` keyed on `signature`; the review means "0093 re-keyed to the new
  row model". Minor wording defect in §30.2.
- Prod: `CH_TRADES_RECENT`, `CH_TRADES_RECENT_READ`, `CH_TRADES_RECENT_SEED` all `"0"` (`st-indexerd.yaml:599-609`, `:733-734`) and
  `CH_TRADES_MINT_ORDERED: "0"` (`:592-593`), so today's slot-first prod table serves those readers natively and the table does not
  exist on prod (consistent with `code-trace.md` G).
- Position assessment: sound. The mint-first key makes the slot-window shapes 30-50x worse (runbook §5.3 cited in the module doc; not
  re-measured), the routed set is enumerable and already coded, and the cost is one extra part per flush (+~17 k parts/day at 5 s)
  plus ~10 GiB. Making it unconditional (§44.3) is the right call once 0092 lands.

## (5) Durable spill queue and preStop drain (§33.1 Backpressure/Deploy, §21)

- Today: one hard-coded bounded channel, `channel_capacity: 100_000` (`clickhouse.rs:161`); no spill of any kind (`grep -i spill` in
  `clickhouse.rs` hits only an unrelated comment at `:27116`); the live hot path drops on a full channel and regresses the frontier
  (`code-trace.md` A2.1, `bin/st-indexerd.rs:247`, `:2021-2033`; review's cite, not re-opened); exhausted retries clear the rows and
  hand recovery to the gap healer (`:16803-16806` quoted under F-162); stop arm abandons the channel (`:18152-18157`); no `preStop`;
  grace 60 s vs the 120 s the shutdown budget assumes (`:1620`, `yaml:47`), while `:4030-4031` already sizes for 60 s. All CONFIRMED.
- Position assessment: evidence-backed. Two design notes the review does not spell out: (a) a spill of *sealed* chunks would already
  be idempotent under the existing content-hash token (exact re-send); the sequence token is needed for the re-seal case (restart
  replay, F-041), so spill and token design are separable; (b) the deploy is a RollingUpdate with a shadow-standby handover
  (`ST_STANDBY_SHADOW=1`, `ST_CUTOVER_2C=1`; `code-trace.md` A2.7), so a preStop drain runs *concurrently* with the new leader and must
  respect the slot-gate ceiling (`slot_gate.rs`, audit-ingestion §2.3) to avoid two writers racing on the same slots — the review's
  "persist cursors (chunk_seq, confirmed slot) → exit" step should name that ceiling.

---

# Summary table

| F-ID | Claim (one line) | Verdict | Consequence |
|---|---|---|---|
| F-159 | transfers-backfill traded filter died 100 % on Code 164 (POST + `readonly=1`) | CONFIRMED for 09-29 18:00 → 09-30 ~14:10 UTC; resolved on prod by `506617379` (in `99a7270df`); ledger cites the fixed code and mis-states the mechanism (in-statement `SETTINGS`, not URL guards) | Query-path rule: guards as URL/profile settings for any long inlined `IN` list |
| F-160 | fork copy kept, confirmed copy lands later, both folded; phantom ledger never closes | CONFIRMED (code + Q3: 3,763 open, forks still detected 09-30 17:42) | Fork handling must be pre-INSERT (gate) or a fork-slot-key tombstone; AMT rollups cannot subtract |
| F-161 | 45 GiB Blob cache is full of data nobody re-reads | CONFIRMED (config + Q7 44.96/45 GiB); byte ratios INFERRED | Tiering: single local tier or let the interactive lane use the cache |
| F-162 | no live-insert timeout, stop arm abandons channel, grace 60 vs 120, no preStop | CONFIRMED (bonus: `:4030` already knows it is 60) | Writer/deploy contract: timeouts, drained stop, spill |
| F-163 | content-hash token is not replay-idempotent; small inserters tokenless; 38 dedup hits | CONFIRMED (code + Q4: 38 / 12.09 M inserts) | Sequence tokens durable before seal, on every inserter, larger window |
| F-164 | 42 % of rollup answers refused while folds are exact | INFERRED (labels + gate path in code; Prometheus and parity numbers not re-measured) | Retire the gate as default routing once ingest is idempotent |
| F-165 | no trusted/seeded candle day since 08-26; repair queue not draining; eight formulas | CONFIRMED (Q1 MV dates, Q5: 13,135 queued / 12,978 unattempted / 1,543 failed / 85 done) | `formula_version` + partition-swap repair; phantom exclusion shrinks the queue |
| F-166 | 09-28/29 p95 plateau was a bounded→unbounded text swap, not deletes | CONFIRMED at the 18:00 end (Q6: 647-753 → 90-192 ms, exact family swap); onset and delete-insensitivity INFERRED | Delete removal is hygiene; rollup coverage that stops the shape is the p95 lever |

Positions: (1) Confirmed gate — diagnosis CONFIRMED, latency UNKNOWN (code says up to 13 s, review says 1-2 s), `SLOT_DEAD` exists in
the proto; (2) 1s→1m chain — CONFIRMED live and identical to 0015; (3) RMT/`sig_hash`/`FixedString` — review agrees with PROP, its
`Merge`+`FINAL` objection matches 24.8 semantics, one reader-recipe trap (filter `is_deleted` after the version pick); (4)
`trades_recent` — sound, "exactly 0093" is a wording error (0093 is `RMT(block_time)` on `signature`), not on prod; (5) spill +
preStop — evidence-backed, note the shadow-standby slot-gate interaction and that a sealed-chunk spill is already token-idempotent.
