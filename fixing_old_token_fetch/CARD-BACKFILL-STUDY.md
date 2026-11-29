# Card backfill study: traded mints with no `pulse.token_card` row (TRE-10853, step 3 of TRE-10797)

Measured 2026-11-23 on production ClickHouse, read-only (`clickhouse-client --readonly 1`, `max_threads = 2, max_execution_time = 120`; nothing written). PR: TrenchersAI/solana-terminal#4840 (into `dev`, not merged).

Define once, used below (`M`, the missing set):

```sql
-- M: traded mints (pulse.mint_daily is the universe) with no token_card row
SELECT mint FROM pulse.mint_daily
WHERE mint NOT IN (SELECT mint FROM pulse.token_card WHERE chain = 'solana')
GROUP BY mint
```

Every other query below is `... WHERE mint IN (M)` run ONE table at a time (never three `IN` sets in one statement). `NC` = M minus mints with a `pulse.creates` row.

## Headline

| | Mints |
|---|---|
| Traded mints (`mint_daily`, `uniqExact`) | 6,482,876 |
| Missing a card row (M) | **2,423,623** (37.4 %) |
| of which have a `pulse.creates` row | **2,092,795** (86.4 %) |
| of which have NO `creates` row (NC) | **330,825** (13.6 %) |

(The brief said "about 300k without creation row"; exact is 330.8k.) `token_card` itself: 6,423,516 rows for 4,532,994 distinct mints (unmerged duplicates; only 102 rows are in the reserved backfill band, the rest were written by the live writer / boot hydrate). Latest identity_src per mint: create 4,246,381, unknown 255,297 (the nameless cards), stream 31,319.

## 1. Missing mints by month of last trade

```sql
SELECT toStartOfMonth(last_day) m, count() missing
FROM (SELECT mint, max(day) last_day FROM pulse.mint_daily GROUP BY mint)
WHERE mint NOT IN (SELECT mint FROM pulse.token_card WHERE chain = 'solana')
GROUP BY m ORDER BY m
```

| Last traded | Missing | with `creates` | without (NC) |
|---|---|---|---|
| 2025-05 .. 2026-05 (13 months) | 3,820 total | not split | NC: 502 + 412 + 849 first-day-month rows for Mar-May 2026 |
| 2026-06 | 472,144 | 381,329 | 90,815 |
| 2026-07 | 829,266 | 733,026 | 96,240 |
| 2026-08 | 1,077,401 | 970,078 | 107,321 |
| 2026-09 | 3,851 | 1,327 | 2,524 |
| 2026-10 | 21,641 | 4,393 | 17,247 |
| 2026-11 | 15,600 | 2,639 | 12,960 |

(With-creates split: `SELECT toStartOfMonth(d), count(), countIf(c.mint != '') FROM (SELECT mint, max(day) d FROM pulse.mint_daily WHERE mint IN (M) GROUP BY mint) a LEFT JOIN (SELECT mint FROM pulse.creates WHERE mint IN (M) GROUP BY mint) c ON a.mint = c.mint WHERE d >= '2026-06-01' GROUP BY 1`.) The gap is concentrated in mints whose LAST trade was Jun-Aug 2026 (2.38M of 2.42M): the period the writer was dark. Sept-Nov gaps are small (41k) and mostly mints with no `creates` row (adopted native-pool tokens, dust).

Brief's table is reproduced within drift (e.g. Aug 1,197,471 traded vs 119,939 with cards, 1,077,401 missing).

## 2. By launchpad / venue

Venue is not stored in `token_card` for these mints or in `mint_daily`. It is derived, in order: `pulse.creates.venue` (the launchpad label; covers M with creates), `pulse.pools.venue` (covers NC mints that have a topology row), `pulse.graduations.venue`. `pulse.trades` cannot be used: it has a 30-day TTL and the missing mints last traded 3-5 months ago, so the venue of the other ~300k NC mints is **not determinable** from stored data.

```sql
SELECT venue, count() c, countIf(name = '' AND symbol = '') nameless
FROM (SELECT mint, argMax(venue, block_time) venue, argMax(name, block_time) name, argMax(symbol, block_time) symbol
      FROM pulse.creates WHERE mint IN (M) GROUP BY mint)
GROUP BY venue ORDER BY c DESC
```

| creates.venue | Missing | of which nameless (no name and no symbol) |
|---|---|---|
| pump.fun | 1,861,920 | 568 |
| meteora_dbc | 140,201 | 13 |
| meteora_damm_v2_native | 49,971 | 49,960 |
| orca_native | 22,772 | 22,772 |
| bonk | 5,320 | 8 |
| raydium_cpmm_native | 5,078 | 5,074 |
| raydium_launchpad | 2,199 | 2 |
| bags | 1,787 | 0 |
| sugar | 1,770 | 0 |
| moonshot | 811 | 0 |
| jupiter_studio | 554 | 0 |
| daos_fun / bonkers / printr / moonit / heaven / surge / send_fun / boop / damm_v1_native | 171 / 83 / 76 / 34 / 28 / 6 / 5 / 4 / 5 | 0 (damm_v1_native 5) |

So 89 % of the 2.09M are pump.fun; the `*_native` rows (about 78k) are pool-init rows that carry no name (the pool init dates the pool, not the token: `creation_anchored = 0`).

NC mints by pool venue (`pulse.pools`, 29,713 of 330,825 have any pool row): pump.fun 26,441; meteora_damm_v2 1,463; raydium_cpmm 1,026; bonk 792; raydium_launchpad 356; meteora_dbc 290; raydium_clmm 228; raydium 148; meteora_damm_v1 137; orca 116; moonshot 62; meteora_dlmm 49.

## 3. What each source holds for M

| Source | Mints in M | Supplies |
|---|---|---|
| `pulse.creates` | 2,092,795 (name set 2,014,375; symbol 2,014,347; uri 2,014,805; creator 2,092,795) | name, symbol, uri, creator, `venue` (launchpad), `block_time` (create time), `slot` (create slot). **No decimals, no supply.** |
| `pulse.graduations` | 157,023 | `graduated`, `graduated_at` (an observed migrate instruction, anchored), venue, target dex |
| `pulse.pools` | 55,749 (68,835 rows; 34,585 mints with `base_decimals > 0`; 55,749 with a non-retired row) | pool, venue, quote mint, **`base_decimals`** (decimals for 34.6k mints), sol reserve |
| `pulse.candles_1m_last_close` | 2,345,271 | last close and `last_ts` (money; owned by TRE-10852, not identity) |
| `pulse.mint_price_summary` | 597,255 | `first_ts`, `last_ts`, `ath_high` (not complete for M) |
| `wt.token_identity` (chain `solana`) | 116,443 (name or symbol 116,379; image 70,905; `decimals_known` 116,443; `supply_known` 116,443; token program 116,443); 38,260 of them have no `creates` row | name, symbol, image uri, json uri, decimals, measured supply, token program |
| `pulse.holder_book_meta` | 432,129 (106,536 with `supply_resolved = 1`, supply > 0) | `supply_raw` = the holder book's DECLARED (never lowered by a burn) supply. **Deliberately not a card source** (`token_card_backfill.rs` module doc): the card's supply is the live supply and seeds the market-cap denominator. Not used. |
| `pulse.token_card_history` | does not exist on production (lab-only DDL 0083, applied by hand on the lab) | none |
| `pulse.mint_decimals` | 0 rows | none |
| `pulse.creates_provisional`, `pulse.creates_mint_genesis` | 0 | none |

SQL for each: `SELECT uniqExact(mint) FROM pulse.<t> WHERE mint IN (M)` (`token_identity` with `argMax(..., ver)` per mint, `holder_book_meta` with `supply_resolved = 1 AND supply_raw > 0`).

Card fields `creates` can supply: name, symbol, uri, creator, launchpad, `created_at`, `create_slot`, `creation_anchored` (1 for a launchpad create, 0 for a pool-init label). It cannot supply decimals, supply, image, socials. Add-ons the existing compose already joins: `wt.token_identity` (decimals, supply, token program, image) and `pulse.graduations` (graduated, graduated_at).

## 4. Mints with NO `creates` row (NC = 330,825)

What we know: `mint_daily` days and trade counts, `candles_1m_last_close` for 282,704 of them, `holder_book_meta` for 43,578, a `pools` row for 29,713, a graduation for 1,773, a `wt.token_identity` row for 38,260. First-trade month (`min(day)`): 2026-06 102,319; 07 97,704; 08 95,936; 09 2,482; 10 16,276; 11 11,744; 2026-03..05 1,763. They are tiny: median 2 trades (`quantile(0.5)`), p90 54, **185,114 (56 %) have at most 2 trades**, versus a median 19 trades for mints that do have `creates` (`mint_daily.trades` summed per mint). I.e. mostly dust that the create-observer never saw (created before `creates` coverage, or by a venue it does not follow), plus 38k that `wt.token_identity` already names.

To name them: only chain metadata. The identity tail lane (`token_card_backfill::run_das_unit`) does it via `registry_metadata::resolve_identities_batch`, two standard `getMultipleAccounts` requests per batch of 100 mints (the mint and its Metaplex PDA). Credit model in code: `DAS_CREDITS_PER_CALL = 10` budget units per 100-mint batch (kept from the old Helius DAS price), env `TOKEN_CARD_BACKFILL_CREDITS` (default 0 = lane never runs, clamped 1,000,000), `DAS_BATCH = 100`, rate gate 1 call/s. So 100,000 mints = 1,000 batches = 10,000 budget units, about 17 minutes at 1 batch/s; the 330,825 NC mints would be 3,309 batches, **33,090 budget units**, about 55 minutes. The real RPC calls are metered per `lane = token_card_backfill` at the call. **I called no paid API.** Cheaper first: 38,260 NC mints are already named in `wt.token_identity` (free); about 300k would need RPC. A graduated or pooled NC mint needs the same RPC for a name.

## 5. Backfill size, load and effects

- **Rows**: 2,092,795 (the `creates`-composed set). Another 38k NC mints could be added from `wt.token_identity` later (not in this PR). 330k NC mints keep only the minimal card.
- **Bytes**: `token_card` is 1.67 GiB for 6.42M rows = 279 B/row on disk; 2.09M rows is about 0.55-0.6 GiB on disk (about 600-700 MB uncompressed RowBinary on the wire).
- **How the writer batches**: images go through `WriterEvent::TokenCardDurable` on the shared ClickHouse writer channel. Default batch 5,000 rows (`TOKEN_CARD_BACKFILL_BATCH`, clamp 100..50,000) awaited together; the writer force-commits the `token_card` inserter every 5 s, so throughput is batch / 5 s worst case: 2.09M rows = about 420 batches = **at least about 35 minutes**, plus read time and 250 ms between 58 units. Each send keeps a quarter of the 100,000-event channel free for the live firehose and waits otherwise (`LIVE_RESERVE_DIVISOR`).
- **Reads per unit**: three key-range reads of `mint_daily`, `token_card`, `creates` (+ `token_identity`, `graduations`) over one leading base58 character; unit sizes average 42k missing mints, the largest prefix (`2`) is 172,961 and the smallest 2,817. Prefix timing check: `mint_daily` range + anti-join for prefix `5` (140,191 mints) took 1.9 s.
- **Merges**: new keys only (nothing replaces an existing row: the anti-join excludes mints that have one), `PARTITION BY tuple()` so merges are table-wide but there are no extra duplicate versions to collapse; about 420 new parts for a 1.67 GiB table, ordinary merge work. Rows carry the reserved epoch (ver < 2^40), so any live write outranks them.
- **In-RAM registry**: not touched. The lane only calls `registry.snapshot_state` (a read) to let a live card win field by field; nothing is hydrated or inserted. The serving side confirms cold cards are read from ClickHouse on demand: `cold_card_from_token_card` builds the card per request, and its `hydrate_durable_card` is FILL-ONLY and NON-RESURRECTING (a mint with no live card is skipped, `docs/architecture/st-indexerd.md` "Revival on read"). 2.4M cards are never loaded.

## 6. Why the gap exists, and why the existing backfill did not close it

1. `TOKEN_CARD_WRITER` shipped default OFF and only flipped to ON on 2026-09-08; the table held nothing for traded mints that were cold at the time.
2. The existing backfill (default ON) plans `creates:{YYYYMMDD}` units from `SELECT DISTINCT partition_id FROM system.parts WHERE table = 'creates'`, parsing each as `u32`. Since 0028 `pulse.creates` is one partition: `SELECT partition_id, count(), sum(rows) FROM system.parts WHERE database='pulse' AND table='creates' AND active GROUP BY partition_id` returns `all | 14 | 6,756,403`. `"all".parse::<u32>()` fails, so **zero creates units are planned**. The ledger agrees: `SELECT substring(unit,1,5), count() FROM pulse.token_card_backfill_ledger FINAL GROUP BY 1` = `adopt | 64` and nothing else (64 units, 64,004 rows, all 2026-09-09 12:53-12:57).
3. Not fixing that lane in place on purpose: re-planning by `block_time` day would rewrite the 4.2M cards that already exist. The new lane writes only absent keys.

## 7. How the gap is prevented from reopening

- `TOKEN_CARD_WRITER` is ON by default since 2026-09-08 (opt-out only with `0`/`false`/`off`/`no`; `st_indexer_cold_card_reads_total{outcome="absent"}` was the watch). A mint created while it is ON is written on its first card trigger and on eviction (acked writeback) and by the boot hydrate scan.
- A mint created while it is OFF (or whose write was dropped by `refused_channel`, which is a count, not a retry) has no row until it triggers again. Nothing re-derives a missing row for a dead mint; that is what this lane is for, and the read side now serves the minimal card for it.
- Recommended follow-up (not in this PR): alert on `increase(st_indexer_cold_card_reads_total{arm="token_card",outcome="minimal"}[1d])` after the backfill, and a periodic (weekly) run of the `missing` lane (it is idempotent and reads only what is still missing, so a re-run after clearing its ledger rows is cheap).
- Sept-Nov gap growth since the flip: 40,992 mints missing with last trade in 2026-09..11 (about 0.5 % of those months' traded mints), mostly no-`creates` mints.

## 8. The PR (read this beside the SQL above)

**Minimal card on read** (`cold_minimal_card.rs`, two small hunks in `search_ch.rs`, `/open` tape guard in `http_server.rs`): see the PR description; wire is the additive `minimal: true`; flag `TERMINAL_MINIMAL_COLD_CARD` default ON.

**`missing` lane** (`token_card_backfill.rs`, flag `TOKEN_CARD_BACKFILL_MISSING`, default OFF). Design:
- Unit = leading base58 character (58 units, ledger key `missing:{c}`), ranges `mint >= c AND mint < next(c)` on the leading sort key of `mint_daily`, `token_card` and `creates`.
- Source = `mint_daily` mints in range NOT IN `token_card` (chain solana, same range), composed from `creates` winners (witnessed launchpad CREATE outranks pool-init), `wt.token_identity`, `graduations` through the existing `compose_source_sql` / `CardImage::from_source` / `write_images`, i.e. the same row the creates lane would have written. A live card in RAM wins field by field.
- Identity rank/source: a named create is written `identity_src = create`, rank 3; a nameless create is `unknown`, rank 0 so the identity tail (rank `das` 1) or a later better source can fill it; `stream`(2) and `operator`(4) outrank by existing rank rules. Under `ReplacingMergeTree(ver)` every backfill row is in the reserved ver band (epoch 0), so ANY live full-image write replaces it, and a re-run writes a strictly higher reserved ver.
- Ledgered after durable ack only, resumable (re-run plans unledgered units; also re-reads only still-missing mints), rate-limited by the existing batch, headroom and 250 ms pause, aborts after 5 consecutive unit failures.
- The identity tail lane waits for a run with no pending `missing` unit, as it always waits for every other unit.
- Unit tests added for flag default OFF, unit tiling and stable keys, resume, SQL shape. Not run locally (see PR CI).

## 9. Operator steps (for a LATER approval; none of this has been run)

Prereqs: PR #4840 merged to `dev`, promoted, deployed. `TOKEN_CARD_WRITER` and `TOKEN_CARD_BACKFILL` not opted out. No other heavy ClickHouse work; pick a quiet window (the leader restart is the cost, see Risks).

1. Baseline: `SELECT count() FROM (SELECT mint FROM pulse.mint_daily WHERE mint NOT IN (SELECT mint FROM pulse.token_card WHERE chain='solana') GROUP BY mint)` (expect about 2,42x,xxx) and `SELECT count() FROM pulse.token_card_backfill_ledger FINAL` (expect 64).
2. Set `TOKEN_CARD_BACKFILL_MISSING=1` on the leader `st-indexerd` (SOPS/manifest via PR; optionally `TOKEN_CARD_BACKFILL_BATCH=5000`, the default) and roll the leader. Only the elected leader runs it (`holds_leadership`).
3. Watch the log line `TOKEN_CARD_BACKFILL ... missing_armed = true units = 58` and per unit `token_card backfill: unit done` (`unit = missing:<c>`, `rows`, `pending`). Metrics: `st_indexer_backfill_days_pending{task="token_card"}` falling 58 to 0 (existing materialized series), backfill abort counter `task="token_card"` must stay flat. Expect about 40-60 minutes in total.
4. Watch ingest health while it runs: writer channel headroom, `st_indexer_token_card_writes_total{outcome="refused_channel"}` (live writes dropped = stop), ClickHouse CPU and part counts for `pulse.token_card`.
5. Verify: missing count from step 1 falls to about 330k (the no-`creates` mints) plus the handful of mints created meanwhile; spot check the four test mints `GET /pulse/token/<mint>` returns a full card (no `minimal` key): `DcRFwZpEEVpLxCRG2B7aLKTQZqkW3ihAFmXxb4QEPump` (pump.fun, creates), `5xMtxogUHYbrQAErgGb83F5zY16d3Nbae9TTket69bkz` and `GvXX6cqYGaZMjQm89rtYoMiEaWQfqtk843RtpCh87Hnq` (meteora_dbc), `6pHyGpVhcqRj64i4cVjVsfebdsbJTzTXN7znBstMpump`. `st_indexer_cold_card_reads_total{outcome="minimal"}` rate should fall to the NC-mint share. Sample `SELECT identity_src, count() FROM (SELECT mint, argMax(identity_src, ver) s FROM pulse.token_card GROUP BY mint) ...` shows about +2.0M `create` and about +78k `unknown`.
6. After success set the flag back to unset (off). It is idempotent, so leaving it on only costs a no-op plan, but "off" is the shipped state.

Stop: remove/unset `TOKEN_CARD_BACKFILL_MISSING` (or set `TOKEN_CARD_BACKFILL=0`) and roll the leader: the current unit is abandoned un-ledgered, completed units stay ledgered; a leader change also stops it cleanly. Nothing to repair. Resume: set the flag again; only unledgered prefixes re-run.

Verify idempotency / done: step 5 counts; `SELECT unit, rows_written FROM pulse.token_card_backfill_ledger FINAL WHERE unit LIKE 'missing:%'` shows 58 units.

Undo: the rows are identifiable: reserved band, `ver < 1099511627776` (2^40). Only after a live write replaces a row does it leave the band, so the set shrinks over time. To remove (an operator write, needs its own approval): `DELETE`/lightweight delete from `pulse.token_card` `WHERE ver < 1099511627776 AND identity_src = 'create' AND mint IN (<the missing:{c} range>)`, then delete the `missing:%` ledger rows. Note the 102 pre-existing reserved-band rows (older `adopted` lane) are also in that band, so scope the delete to the prefix list or snapshot their mints first. The minimal-card read path keeps the pages alive after an undo.

## 10. Risks and unknowns

- A leader restart is a 4-5 minute handover gap (`indexerd-knob-flip-handover-gap`); the flag is read at run start, so enabling it needs one. Do it in a window the team accepts.
- Writer-channel pressure: mitigated by the reserve rule, but unmeasured at 2M rows; start with the default batch and watch `refused_channel`.
- 2.09M new rows are mostly `pump.fun` and carry no decimals or supply (`supply_resolved = 0`), so the cold card still shows no market cap for them (honest dash; TRE-10852 owns the money fields). `wt.token_identity` supplies decimals/supply for only about 116k of them. Decimals for pump.fun are protocol-fixed at 6, but this lane does not stamp it (it would change card semantics; decide separately).
- 78k `*_native` and nameless rows are written `unknown`, rank 0: they are cards with no name (as the existing 255k). The identity tail (RPC) is the only source; 330k NC + 78k = about 410k mints need chain reads for a name, about 41,000 budget units by the lane's own model (4,100 batches).
- The first 58-unit run has not been executed anywhere. Staging runs an indexer tee at 25 % and never connects to Helius; a dry run on staging ClickHouse would need its own data and approval.
- `TERMINAL_COLD_CARD_NEG_TTL_SECS` in the docs is not read by code (the real knob is `SEARCH_COLD_UNKNOWN_MINT_TTL_SECS`); the PR corrects the doc note.
- POST `/pulse/tokens` (`token_batch.rs`) does not use the cold card and is unchanged: a mint with no card row is `missing` there; the backfill fixes that, the minimal card does not.
- Not determinable from stored data: venue of about 300k no-`creates` mints (trades past TTL).
