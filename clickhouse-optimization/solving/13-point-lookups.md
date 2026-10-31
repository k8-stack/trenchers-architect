# Issue 13 · Per-token point lookups asked again and again, mostly for answers that never change or do not exist
**Linear:** [TRE-7420](https://linear.app/trenchersai/issue/TRE-7420) (related: TRE-7174 issue 9, TRE-6288 issue 5)

**Status:** LIVE, 24 h CHECKED 2026-10-31: exact (I13-M02, M04 PASS) but bytes NOT down enough (M01 0.20 vs < 0.10, M03 0.164 vs < 0.07, M05 hit share 6 % / 40 %). Next levers: phase 1b (graduation "no row" outlives the 30 min walk retry; cheaper probes by 1,024-row granules on creates/graduations) and phase 3 (cold card + 30-day money read), both needing a design first. Earlier: LIVE IN PRODUCTION 2026-10-30 06:06Z (st-indexerd `6256886c3`, both flags on). Pod since 2026-10-30 14:59Z is `0f502d586` (promotion #4130), flags still on.
**Owner:** Anand · **Opened:** 2026-10-20
**This file is self-contained.** Evidence: `evidence/13-point-lookups/` (start at `00-INDEX.md`; code map in `30-code-references.md`). §11 holds the rules.

**Labels:**
- **MEASURED:** a production number with its query, or code with file:line.
- **INFERRED:** follows from measured facts or code, but not checked directly.
- **ESTIMATE:** arithmetic on measured rates.
- **PROPOSED:** a recommended design.
- **UNKNOWN:** not established; §9 says how to settle it.

**Deployed:** every service runs `a9494336b` (10-20). On 10-19, st-indexerd ran `97913ebbf`. `holder_meta` is issue 9's (M3) and is excluded here.

---

## 1. The problem in plain words

Four small per-token lookups add up to **~1.3 TB a day** and ~490 K calls (10-19). All four run in st-indexerd, **which is also the process that writes the tables they read**, yet none of them caches a found answer.

- **`creates_lookup` and `graduations_lookup`** ask "when was this token created / did it graduate?".
  - The answers never change once they exist, but each token is re-asked about every 31 minutes by background sweeps (migration anchors, age lane, transfer and cohort paths).
  - **8,747 tokens that never get a create row took 86,427 of the 137,339 create lookups.**
  - About 64 % of graduation answers are "no row".
- **`token_card_lookup`** is part of the card *write* path. Before writing a card, the "sticky merge" reads the stored row, even though the same stage holds the last image it wrote. 55 % come back empty (new tokens).
- **`search_mint_in`** is the cold-card read for tokens not in memory.
  - It jumped from ~650-7,400 calls a day to **70,980 on 10-19**, from about 10 evicted tokens read in lockstep every ~6 s (1,457 reads each).
  - The likely source is a browser watchlist polling starred tokens every 10 s (INFERRED; the indexer cannot name the HTTP caller).
  - It has a 10 s negative cache and no positive cache.

All tables are `PARTITION BY tuple()` with several active parts. A point read by the sort key still costs one granule per part: ~9 × 8,192 rows for creates, ~4 × 8,192 for graduations, ~10 × 1,024 for token_card.

---

## 2. Live metrics (MEASURED)

### 2.1 Trend (`02-trend.txt`)

| Shape | TB/day 10-13 → 10-19 | Calls/day 10-13 → 10-19 |
|---|---|---|
| `search_mint_in` | 0.13, 0.02, 0.08, 0.07, 0.43, **0.44** | 5,001, 185, 2,318, 650, 7,417, **70,980** |
| `creates_lookup` | 0.76, 0.42, 0.33, 0.46, 0.57, 0.37 | 241 K, 113 K, 86 K, 112 K, 138 K, 137 K |
| `token_card_lookup` | 0.38, 0.25, 0.20, 0.36, 0.36, 0.35 | 150 K, 137 K, 136 K, 139 K, 137 K, 157 K |
| `graduations_lookup` | 0.34, 0.18, 0.12, 0.18, 0.21, 0.17 | 247 K, 133 K, 82 K, 111 K, 133 K, 125 K |

### 2.2 Per shape, 10-19 (`01-candidates-1019.txt`, `03-repeat-gaps-1019.txt`)

| Shape | Calls | GB | K rows/call | Tokens | Re-ask gap p50 / p90 | Always-empty tokens (their calls) |
|---|---:|---:|---:|---:|---|---|
| `search_mint_in` | 70,980 | 439 | 96 | 318 | 0 s / 6 s | 11 (15) |
| `creates_lookup` | 137,339 | 365 | 49 | 27,748 | 1,861 s / 2,346 s | **8,747 (86,427)** |
| `token_card_lookup` | 156,664 | 350 | 16 | 69,128 | 14 s / 2,889 s | 41,652 (69,491) |
| `graduations_lookup` | 124,991 | 171 | 26 | 25,679 | 1,886 s / 2,465 s | ~16 K tokens with no graduation (the `min()` form returns a row anyway) |

For comparison, the untagged reads (0.32 TB/day) are mostly the ops rollup's own self-checks (`SELECT 'rolled', …` on `ops.ch_query_shapes_hourly`). They are out of scope here; noted for the ops owner.

---

## 3. How it works today (MEASURED; lines in `30-code-references.md`)

- **`creates_lookup`:**
  - The genesis read is 98.8 K calls, 81 % empty. Callers: the migration-anchor sweep (`cohort_backfill.rs:5612`, every 600 s), the age lane (`:5338`) and `curve_age_anchor.rs:1236`. It has a 30-min negative memo, but found rows are often not kept.
  - The create-anchor read is 37 K calls (`hot_transfers.rs:1275`, cohort rebuild), with no cache.
  - `creates_floor` is 1.2 K calls (`ch_bounds.rs:838`).
- **`graduations_lookup`:**
  - `graduation_from_ch` is 92.6 K calls (migration-anchor sweep, `curve_age_anchor.rs:1391`), with a 30-min negative memo.
  - `graduation_slot_from_ch` is 32 K calls (hot_transfers, transfers backfill, cohort scan), with no cache.
- **`token_card_lookup`:** the sticky merge reads every mint's durable row before each card write (`token_card_sticky.rs:656`, `persistence/clickhouse.rs:17075`). Its in-memory `recent` map already holds the last image written.
- **`search_mint_in`:**
  - Callers: `handle_token` (`http_server.rs:6314`), `/pools` (`:6531`), `/open` (`:5564`), `/search` (`:9541`), and the `?pool=` decimals read (`pools.rs:759`, every 120 s).
  - It fires only for tokens not in memory. Each cold card sends 5 statements (`search_ch.rs:2638`): token_card FINAL, `mint_price_summary` ×2, `holder_snapshots`, and the 30-day trades read. The trades read alone is 256 of the 439 GB.
- **Writers:** the indexer's own writer fills `pulse.creates` and `pulse.graduations` (`ch_wal.rs:247/249`), and the token_card stage fills `pulse.token_card`, all in the same process. Boot hydrates already exist.

---

## 4. What must stay exact (invariants)

1. A cached found answer equals the stored row. Creates and graduations are immutable once found; a card is updated through the same in-process write.
2. A cached "no row" answer is dropped the moment the row is written in process, and also when a backfill or repair from outside the process writes it.
3. A cold card shows the stored card plus fresh money fields. The positive cache must not serve stale money fields.

---

## 5. Options, ranked

### 5.1 Phase 1: one per-token map for creates and graduations, written through (PROPOSED)

- A map keyed by mint holding `create_slot/time` and `graduation_slot` once found. It is seeded by the existing boot hydrates and updated by the writer at `ch_wal.rs:247/249`.
- "No row" answers are kept too, and cleared on that same write.
- Rows written from outside the process (backfills, repairs, issue 6's job) clear entries through the existing repair and backfill hooks, or through a short TTL on negatives only (e.g. 30 min, like today's memo).
- **Exact:** found answers are immutable; negatives are invalidated on write (invariants 1-2).
- **Cost (ESTIMATE):** creates 0.37 + graduations 0.17 → ~0.05 TB/day.

### 5.2 Phase 2: the card write uses the image it already holds (PROPOSED)

- The sticky merge reads `recent` first and falls back to ClickHouse only on a miss: a restart, an eviction, or an out-of-process writer.
- **Exact:** every live card write goes through this stage.
- **Cost:** 0.35 → ~0.05 TB/day (ESTIMATE).

### 5.3 Phase 3: the cold card answers repeated asks from memory (PROPOSED)

- Keep a cold-card result for a short positive TTL (e.g. 10 s, the same as the negative cache) and reuse it across concurrent and back-to-back requests (single-flight).
- Or re-admit a token that is asked for repeatedly into the in-memory card set, so it is no longer "cold".
- Money fields stay fresh within the TTL (invariant 3; today's negative cache already uses 10 s).
- **Cost:** a 6-second lockstep poll of ~10 tokens (~60 K calls on 10-19) → ~1 read per token per TTL. **0.44 → < 0.05 TB/day.**
- The FE watchlist polling every 10 s (`use-watchlist.ts`) is the other half; reading cards in batch over the socket would remove it (U1).

### 5.4 Rejected

- **Raise the negative memos' TTL alone:** this does not cache found answers, which are most of the graduation and create-anchor calls.
- **Re-partition these tables:** they are small; the cost is the calls.

---

## 6. The plan, in phases (PROPOSED)

| Phase | What | Depends on |
|---|---|---|
| 1 | Creates and graduations write-through map (positive and negative) | nothing |
| 2 | Card sticky merge reads `recent` first | nothing |
| 3 | Cold-card short positive cache + single-flight (or re-admit hot cold tokens) | U1 |

---

## 7. Expected effect (ESTIMATE, 10-19 rates)

| | 10-19 | After 1-3 |
|---|---:|---:|
| `search_mint_in` | 0.44 | < 0.05 |
| `creates_lookup` | 0.37 | ~0.03 |
| `token_card_lookup` | 0.35 | ~0.05 |
| `graduations_lookup` | 0.17 | ~0.02 |
| **Total** | **~1.33 TB/day** | **~0.15 TB/day** |

---

## 8. Defects found (to be filed in `architect/redesign/FINDINGS.md` only when Anand says)

- **L1.** Found create and graduation rows are not cached, though they are immutable and written by the same process.
- **L2.** 8,747 tokens with no create row took 86 K lookups in a day.
- **L3.** The card write reads its own last write back from ClickHouse.
- **L4.** A cold card polled every ~6 s re-runs 5 statements, including a 30-day trades read, every time.

---

## 9. Unknowns and how each is settled

| # | Unknown | Answer (2026-10-28, `evidence/13-point-lookups/06-u1-u2-settled-1028.md`) |
|---|---|---|
| U1 | Who polls the cold tokens in lockstep | **SETTLED (INFERRED-strong).** The FE navbar watchlist (`use-watchlist.ts`, 10 s poll, GET `/pulse/token/{mint}` per starred mint). 10-27 22-24Z: 7 mints, identical counts and first/last second, gap exactly 10 s. The user is not named (indexer logs no identity; the Postgres `watchlist` read was denied and is not needed). The batch `POST /pulse/tokens` already has a 300 s cold cache that the watchlist does not use. |
| U2 | Out-of-process writers of creates, graduations, cards | **SETTLED (MEASURED).** 8 days of INSERTs: every source is an st-indexerd pod. Repairs and backfills run in process through the writer. The only out-of-process cases are deploy overlap between two indexer pods and the unused `cashback_backfill` bin. So negatives need the commit-hook clear **and** a TTL bound (keep 30 min). |
| U3 | Map memory for ~70 K tokens × 3 small fields | ESTIMATE ~10 MB; confirm after build |

**New baseline 10-27 (MEASURED):** search_mint_in 0.51, creates 0.50, graduations 0.23, token_card 0.19 = **1.43 TB/day**. search_mint_in is now few calls but 2.4 M rows per 30-day money read; the lockstep watchlist is ~0.14-0.18 TB of it. Phase 3 as written removes that part only; the one-off cold-open money read is a separate lever (recorded for phase 3 design).

---

## 10. Product decisions (genuine, for Anand)

None. The cold-card positive TTL keeps the same 10 s freshness the negative cache already uses.

---

## 11. Rules for working on this issue

- Correctness first (C1). Cached found answers come only from immutable rows or in-process writes. Negatives are invalidated on write. Money fields stay fresh.
- **Production is read-only:**
  - ClickHouse: `evidence/13-point-lookups/chq.sh <file> < sql`, or `kubectl --context franktrench-production-admin -n trenchers exec -i clickhouse-0 -c clickhouse -- clickhouse-client --readonly 1 -q "<SELECT>"`.
  - Every data-table read is bounded, with `EXPLAIN ESTIMATE` first, under 2 GB / 20 M rows.
- Code: read-only via `git -C /home/anand/TrenchersAI/solana-terminal show/grep`, or `gh api …/contents?ref=` when the sha is not local. Never checkout, pull, fetch or modify that repo, and never `cd` into it inside a command that writes files. Never run cargo.
- Never read or print secrets.
- Keep this file and the evidence folder current in the same turn. Commit in `/home/anand/TrenchersAI/architect`, no Co-Authored-By Claude trailer.

---

## 12. History

- 2026-10-31: 24 h checks (`evidence/13-point-lookups/08-24h-checks-1031.txt`). Exact: M02 (400 "no row" mints, 0 stale; 68LG9NWJ shows a write cleared a negative inside the TTL) and M04 (200 cards, 0 stale-base regressions) PASS. Bytes, 24 h after vs 24 h before: creates 0.098 -> 0.077, graduations 0.104 -> 0.124, token_card 0.151 -> 0.164, search_mint_in 0.384 -> 0.200 (traffic). Most of the drop from the 10-27 baseline happened before this deploy. Why the phases did not cut more: (1) repeats under 30 min were already few: 76 % of creates mints and 61 % of card mints are asked once; (2) 29,618 of ~30,200 graduation repeats come at 30-40 min = cohort_backfill `WALK_RETRY` 1,800 s vs `NEGATIVE_TTL` 1,800 s; (3) a probe reads one granule per part (creates 9 x 8,192, graduations 8 x 8,192, token_card 12 x 1,024). Card recent share 35 %; 95 K misses are cards not written in process since start.
- 2026-10-30: LIVE. st#4093 + st#4095 merged to dev 10-29 09:12Z, promoted in st#4120 (`6256886c3`), pod started 06:06:45Z with `CH_POINT_LOOKUP_MAP=1` and `TOKEN_CARD_STICKY_RECENT_FIRST=1`. First 23 min: map hits and misses flowing, 0 errors, multi_row 33 of ~25 K misses, sticky merge served 9.2 K bases from memory. Bytes in the first 20 min are warm-up and above yesterday; judge at 24 h (`evidence/13-point-lookups/07-post-deploy-1030.txt`).
- 2026-10-29: Anand asked for both flags ON in production through the PRs. st#4093 `ce5f00169` sets `CH_POINT_LOOKUP_MAP: "1"`, st#4095 `282506552` sets `TOKEN_CARD_STICKY_RECENT_FIRST: "1"` in `k8s/frankfurt/apps/st-indexerd.yaml`; PR bodies have a Production flag section. Code defaults stay off; staging unchanged. On from the deploy that carries the merge.
- 2026-10-28: phase 2 PR **st#4095** to dev (head `6c3e6cbce`), flag `TOKEN_CARD_STICKY_RECENT_FIRST` default OFF, trust TTL 300 s (`TOKEN_CARD_STICKY_RECENT_TTL_SECS`), skip only when the recent image's leadership epoch matches and it is the highest ver known in process. Greptile 5/5 (1 P1 fixed: pin recent entries per batch). Scratch CI green on first commit; PR `test-build` red twice from the runner dying at 15 min (also hit phase 1 st#4093 and ops/holder-snapshots-g256-prod at the same time), not the change. Phase 1 PR st#4093 open, agent still working.
- 2026-10-28: phase 1 PR **st#4093** to dev (head `795b6036b`), flag `CH_POINT_LOOKUP_MAP` default OFF. New `point_lookup_map.rs`: four slots per mint (genesis, anchor, grad_time, grad_slot), each the exact original SQL filter. Stored only when the mint has at most one row (probe `LIMIT 2`), because both tables are ReplacingMergeTree(block_time) and a merge can change the answer of a two-row mint without a write (Greptile P1). Found answers held 6 h, empty 1,800 s, errors never. Every creates/graduations commit (or failure, or WAL replay) clears the slots via `dev_ratio_state::CommitTap`; a probe that raced a commit is not stored. Replaces `genesis_miss_memo`/`graduation_miss_memo` when on. `creates_floor` stays on ClickHouse (no exact slot; ~1.2 K calls/day). Memory ~17 MB at 70 K mints, bound ~33 MB. Scratch CI green on `795b6036b`; Greptile 5/5, 0 open threads; PR `test-build` red from the same runner loss.
- 2026-10-28: Anand go. Phases 1 and 2 building in parallel, one PR to dev each.
- 2026-10-28: TRE-7420 → In Progress. U1, U2 settled read-only; 10-27 baseline measured (1.43 TB/day). Phase 1 plan shown, awaiting go.
- 2026-10-20: research (read-only).
  - Per-shape costs, re-ask gaps and always-empty tokens measured.
  - The code map was written by a sub-agent; it matches the measured always-empty counts, and corrects the graduation "0 % empty" (the `min()` form always returns a row).
  - The `search_mint_in` jump was traced to ~10 cold tokens polled in lockstep from 10-19 19:00Z.
