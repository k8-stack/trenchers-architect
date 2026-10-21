# 14 insider graph: code references

Deployed st-indexerd image (read 2026-10-21): `ghcr.io/trenchersai/solana-terminal/st-indexerd:98d9c5dac2a29ed30fb645ea1ec46ed6e72692b9` (sha is local). All file:line below are at that sha.

Plain env vars on the deployment matching INSIDER / FUNDER / WALLET_LINK: only `CH_WALLET_LINKS_RELAYOUT=1`. No `INSIDER_*`, `FUNDER_MAX_DEGREE`, `WALLET_LINKS_WARM_LIMIT` or `ST_INSIDER_SHAPE_RULE` is set, so every default below is what prod runs.

Pod `st-indexerd-c5679867c-qp9d9` was 6 min old at read time. Prometheus shows 7 distinct prod st-indexerd pods over the last 2 days, so roughly 6 restarts in 48 h. Each restart empties the in-RAM caches (see section 3).

Paths: `ig` = `crates/st-indexer/src/insider_graph.rs`, `rec` = `crates/st-indexer/src/insider_reconciler.rs`, `reg` = `crates/st-indexer/src/registry/mod.rs`, `hl` = `crates/st-indexer/src/holder_ledger.rs`, `shape` = `crates/st-indexer/src/insider_shape.rs`.

## 1. What a "walk" is

There are two levels, and the metric counts the outer one.

**Mint walk** (`st_indexer_insider_graph_walks_total`, counted at rec:407-412): one call of `compute_insider_set` (ig:454) for one mint. Inside it:
- **The creator**: `funder_and_first_seen` (ig:502 -> ig:1026). It checks the DevIntelCache first (ig:1034). It does NOT check the shared funder cache before walking (the funder cache is only a fallback when the walk fails).
- **Each launch-cohort sniper** from `insider_cohort_at` (reg:28013 -> ledger `early_cohort_at`): `funder_of` (ig:534-540).
- **The current top 10 holders** (`INSIDER_TOP_HOLDERS`, default 10, ig:131-141), skipping the creator and wallets already flagged: `funder_of` (ig:550-562). Only Rule A applies to these: the wallet is flagged when the creator funded it, or when it shares the creator's funder (ig:578).
- **Clustering** (ig:301 `cluster`). Rule A: the funder is the creator, or the creator's own funder. Rule B: a non-CEX funder below `FUNDER_MAX_DEGREE` (30) that funded 2 or more early buyers. CEX denylist at ig:112.

**Wallet walk** (`funder_of`, ig:987). On a funder-cache miss it calls `resolve_funder` (ig:1296):
- `getSignaturesForAddress` with limit 1000, paged newest to oldest through the `before` cursor. The cap is `INSIDER_MAX_SIG_PAGES` (default 2, clamped 1..5, ig:81-108). The walk stops early on a short page, which means it reached the wallet's first transaction ("genesis", ig:1397-1438).
- Then ONE `getTransaction` (jsonParsed) of the oldest signature reached (ig:1476).
- **What it learns**: the funder is the fee payer (account 0) of that transaction (ig:1551). It is `None` when the wallet paid its own fee (ig:760). `funded_lamports` and `funded_at` are kept only when the pre-balance was 0, the post-balance is above 0, the walk reached genesis, and the block time is known (`FundingAmount`, ig:655-740).

Cost per wallet walk: 1-2 getSignaturesForAddress + 0-1 getTransaction (none when the wallet has no signatures). All of it is billed to the Helius lane `insider_graph` (ig:1311).

**Write to `pulse.wallet_links`** (`maybe_persist_link`, ig:1096; condition at `persist_link_via` ig:1107-1127). A row is written only when the funder-cache insert was fresh, a funder exists, and the writer channel is on. When the row would land without a funding pair, a point read decides first: `known_funding` (ig:947) reads ClickHouse with the SQL at ig:897. The row is skipped when a pair is already stored (`kept_known_funding`). It is held for retry when the check fails (`HeldLinks`, ig:1170-1290).

## 2. Triggers, cadence, budgets

There is no trigger on events. A mint walk never fires on a launch or a trade. A polling sweep in `start_insider_reconciler` (rec:233) does all the work:
- **Cadence**: every 30 s (`SWEEP_INTERVAL`, rec:98).
- **Which mints**: the visible window, which is 120 mints per column from new, final stretch and migrated, plus 60 per non-pump column (rec:323-331).
- **Arm condition**: `wants_walk = needs_insider || needs_dev_intel || needs_insider_classification` (rec:93, checked at rec:359-367).
  - `needs_insider`: the card's `insider_pct` is None (reg:27995).
  - `needs_dev_intel`: the card's `creator_first_funded_at` is None and the ledger knows the creator (reg:30594).
  - `needs_insider_classification`: the book has a launch cohort and a known creator, and it is not yet `insiders_known`, or a rebuilt cohort means the graph's answer is out of date (hl:6301).
- **Pacing**:
  - The same mint is walked at most once per 600 s (`RECHECK`, rec:103, rec:368-374).
  - At most 30 mint walks per sweep (`BUDGET_PER_SWEEP`, rec:105).
  - 120 ms between mints (rec:107).
  - The ceiling is therefore 30 per 30 s, about 86,400 mint walks/day. Prod's 56,489 is about 65% of that ceiling.
- **Stuck mints**: a mint that does not clear its needs backs off exponentially (rec:272-289). The first retry comes after 600 s, doubling for 6 attempts. After that the mint waits a 24 h cooldown, then the cycle starts again.
- **After a deploy**: the first sweep after boot forces a walk of every visible mint that is not classified, or of every visible mint when `INSIDER_FORCE_RESEED=1` (rec:338-346).
- **Credits**: there is no per-hour credit budget and no queue. The only bounds are the 30 mints per sweep and the per-mint costs (1 creator walk, one per sniper, up to 10 top holders, and 2 signature pages per wallet).

**Walks per token**: there is no counter for this. A mint is walked again every 600 s while any of the three needs stays true, and the shape rule usually fills insider% early. So the module header says dev intel is "usually what keeps a mint in the sweep" (rec:26-31). A creator whose oldest transaction has no blockTime never clears `needs_dev_intel`. Such a creator is re-walked until the stuck-mint backoff runs out, and again after every cooldown (24 h).

## 3. Dedup: are wallets re-walked?

**Funder cache** (`FunderCache`, ig:76): an unbounded in-process DashMap from wallet to `Option<funder>`.
- An answer is cached forever for the life of the process (ig:994, ig:1002), and that includes `None` (no history, or the wallet paid its own fee).
- Failures are never cached (ig:39-75).
- The cache is shared across tokens, so within one process a wallet is walked once.

**Across restarts**: a boot warm-load reads only the newest 50,000 `pulse.wallet_links` rows, using `FINAL ... ORDER BY first_seen DESC LIMIT 50000` (`WALLET_LINKS_WARM_LIMIT`, rec:112-156, rec:296-309). The table held about 2.57 M wallets on 2026-09-21 (rec:132). The comment at ig:850-856 measured the effect: of 69,221 wallets linked in 24 h, 36,701 already had an older row a median 644 h older. Every wallet outside the 50K window is walked again after a restart, and so is every `None` answer, because `None` answers are never persisted. With about 6 restarts in 48 h this is the main repeat path.

**Creator re-walks bypass the funder cache entirely.** `funder_and_first_seen` checks only the DevIntelCache. That cache has a 6 h TTL and holds at most 10,000 creators (ig:148-152, ig:167-258), lives in RAM only, and starts cold after a restart. On a miss the code walks the creator again, both signature pages and getTransaction, even when the funder cache already holds the creator's funder (ig:1034-1068). Such a re-walk finds `fresh=false` and writes nothing, so it spends RPC that leaves no trace in `wallet_link_funding_total`. It recurs every 6 h for any creator whose mint is still being swept.

There is no lookup in `pulse.wallet_links` before a walk. The only ClickHouse read is the `known_funding` check AFTER a walk, and it decides only whether to write.

**Is the funder answer immutable?** On chain, yes: "who paid the fee of the first transaction" never changes. The code's answer is not immutable, because the 2-page cap means the walk reaches genesis only for wallets with fewer than about 2,000 signatures. For a busier wallet the "oldest" signature moves as its history grows, so a later walk can return a different payer. The code calls caching forever "a deliberate trade, not a fact" (ig:44-52, ig:143-147). In practice a fresh sniper or new wallet usually reaches genesis in one page, so its answer is stable. The `pulse.wallet_links` table is `ReplacingMergeTree(first_seen)`, so the newest walk's row wins, guarded so that it never overwrites a stored funding pair with NULLs (ig:841-895).

## 4. What the walk feeds

**The published insider set is the shape rule's, not the walk's.**
- `ST_INSIDER_SHAPE_RULE` is on unless explicitly disabled (shape:155-170). It is unset in prod, so it is on.
- The shape rule (shape:1-145): a wallet is an insider when it received the token in a transaction it did not sign, or when one swap paid out to 2 or more wallets.
- It needs zero RPC. It is folded per transaction from the stream; `st_indexer_insider_shape_total` `tx_applied` / `set_changed` / `cap_hit` count this, against `INSIDER_SET_CAP=4096` (hl:1192).

**The walk's set** goes through `handle_reconciled_insider_set` (reg:26195). Incomplete walks are dropped (reg:26222). With the shape rule on (reg:26256):
- **Recorded beside the published set, never published**: `set_legacy_insider_cohort_on` (reg:26263 -> hl:5318-5360) stores the set as `insiders_legacy` and counts `st_indexer_insider_rule_wallets_total`.
  - Counted once per mint at the first answer in this process (hl:5338). `insiders_legacy_known` lives in RAM only, so a restart counts again.
  - `shape_only` (445,860) = wallets flagged by the shape rule only.
  - `both` (16,862) = wallets both rules agree on.
  - `legacy_only` (8,988) = wallets only the walk found. For born books these are NOT shown anywhere.
- **Unioned into the published set only for books this process did NOT see born** (and that no other path has classified): `settle_unborn_insiders_on` (reg:26285 -> hl:5478; early return for born books at hl:5503). Here, and only here, the walk changes a published insider% and the `pulse.cohorts.insiders` column (written through by `write_through_cohort`, rec:431).

**Downstream consumers:**
- **Bot cap `max_insider_held_pct`** reads the card's insider%, so it sees the walk's verdict only on unborn books (reg:26214-26218 comment).
- **Terminal wallet insider tags** come from the published set, so the same applies.
- **Dev intel the walk alone supplies**: `creator_funded_by` and `creator_first_funded_at` / `creator_wallet_age_secs`, the funder pill and wallet age (ig:521-523, reg:4200-4220, rec:26-31). This is the reason the walk cannot simply be turned off.
- **Top Traders "Funding" / funder column** reads `pulse.wallet_links` (`terminal/traders.rs:1772`). This table has no other writer, and it is the only source of `funded_sol` and `funded_at`.
- **`dev_funded_subset`** (ig:590) has no caller at this sha. It is dead code.

## 5. Env flags and defaults (none set in prod)

| Env | Default | Where |
|---|---|---|
| RPC_URL / ALCHEMY_RPC_URL / HELIUS_RPC_URL + paid-RPC gate | lane disabled if absent | rec:212-222 |
| ST_INSIDER_SHAPE_RULE | on | shape:155 |
| INSIDER_MAX_SIG_PAGES | 2 (clamped 1..5) | ig:81-108 |
| INSIDER_TOP_HOLDERS | 10 (0 disables the late-whale pass) | ig:131-141 |
| FUNDER_MAX_DEGREE | 30 | ig:260 |
| WALLET_LINKS_WARM_LIMIT | 50,000 | rec:112 |
| INSIDER_FORCE_RESEED | off | rec:339 |

Hard-coded: sweep 30 s, RECHECK 600 s, 30 mints per sweep, 120 ms spacing, DevIntel TTL 6 h with 10K entries, RPC timeout 8 s, known-funding check 2 s, HeldLinks 10K entries with 64 retried per sweep.

## 6. git log since 2026-09-20 (at the deployed sha)

insider_graph.rs / insider_shape.rs / insider_reconciler.rs:
```
0a8d55b2d 2026-10-03 fix(indexer): top 10 and holder count exclude only pools, not every program-owned holder
18cc3596b 2026-10-02 Merge branch 'dev' into feat/ch-query-shape-ids
50624c908 2026-10-01 fix(indexer): F-168 cut the cutover's post-transfer boot (shared TLS connector, ...)
8d1820219 2026-10-01 feat(clickhouse): name every statement's family in log_comment (unit P2)
76e7212c4 .. 6b3c7b68a 2026-09-24 (10 commits) walk answer bound to book/cohort, incomplete walk keeps mint in sweep, complete answer settles unborn books, sweep arms from persisted state
d1c89b477 .. ccc7826d0 2026-09-23 (8 commits) known-funding guard, HeldLinks, funding amount needs genesis
d03d59ced / e54e98ddd 2026-09-23 funded_sol / funded_at for Top Traders (migration 0096)
36ec77a32 2026-09-23 feat(st-indexer): the Axiom transaction-shape insider rule (+ 1c9cd4040, 30da50ba1, 27da7b86b, 327897b2c, e4a6358a3)
8ec4745f2 / 8a43b5f02 2026-09-23 unknown ledger creator refuses classification
62e0a6f21 2026-09-22 Merge #2586 parity/funder-column-telemetry
b47fa61c4 2026-09-22 observe pulse.cohorts insider publish/read-back
3e2de1f41 2026-09-22 export Top Traders Funding fill rate
```
holder_ledger.rs / cohort_backfill.rs (insider-related): ed47f2f2b/f7f690479 2026-10-06..09 (plain transfers feed the shape insider set in the launch era), a9b5e7081 2026-10-05, ab7146bbb 2026-09-24, and the 2026-09-23 shape-rule series. The walk logic itself has not changed since 2026-09-24.

## 7. Metrics: what exists and what is missing

Measured over 1 day (Prometheus, queried 2026-10-21):
- **`st_indexer_wallet_link_funding_total{outcome}`** = rows written to `pulse.wallet_links` (fresh insert, funder found): sol_funding 49,330, no_sol_received 8,525, not_first_funding 6,018, truncated 880, for a total of about 64,750. Against 110,859 getTransaction, about 46K wallet walks wrote no row. Those are self-paid `None` answers, creator re-walks with `fresh=false`, or rows skipped by the guard.
- **`st_indexer_wallet_link_funding_guard_total{outcome}`**: kept_known_funding 1,316 (re-walks after a restart of wallets that already have a stored pair, a lower bound on repeats), check_failed 10.

Missing, and needed to measure the repeat share:
- A counter of wallet walks by cache outcome, `{funder_cache_hit, dev_cache_hit, walked}`, split by role `{creator, sniper, top_holder}`. Today there is no hit counter at all.
- A counter of walks whose answer equals what the cache or `wallet_links` already held. Most direct is creator walks where `fresh=false` (ig:1065), plus a count of `known_funding` = Present among all writes.
- Mint walks per mint, either as a histogram or as a counter by arm reason `{needs_insider, needs_dev_intel, needs_classification, forced}` at rec:359. That would show whether dev intel is what keeps re-arming.
- Warm-load size (only logged, rec:303-307) and funder-cache size as gauges.
- Without code changes, a ClickHouse proxy for the repeat share: `SELECT count() - uniqExact(wallet) FROM pulse.wallet_links WHERE first_seen >= now() - INTERVAL 1 DAY` (with no FINAL, unmerged duplicates give a re-write count). Creator and None re-walks are invisible there because they write nothing.
