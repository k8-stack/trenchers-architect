# F03: naming historic v4 pools. What is missing, and how to recover it

Task R05, report only. Written 2026-11-25. No code was changed, no cluster and no ClickHouse was touched.

Labels: MEASURED = observed in this task (the method is given). PRIOR = measured by an earlier phase, file cited. CODE = read in the code. ESTIMATE = derived from a sample. UNKNOWN = not established.

Code was read at `/home/anand/TrenchersAI/st-wt-hood-integ`, commit `edf8aff83e` (line numbers below are from that commit; they moved since the audit commit `86252d654c`).

## 1. The answer in short

1. **Nothing is missing from the version 1 archive for today's naming rule.** `classify_v4_launch` reads five inputs. All five are in the archive: the three pool-key fields come from the `Initialize` log, the transaction `to` is a column of `transactions`, and every contract whose presence in the transaction the rule tests is one of the 49 archived launchpad addresses, so every log of those contracts is in `logs`. Measured on 1,649 pools: the archive's content gives the same name as the full rule for all 1,649 (section 4).
2. **What is missing is in the readers, not in the data.** The parallel backfill's registry pass keeps only nine event topics and drops the launcher logs. Both history readers build windows with no transaction rows, so `to` is never passed. That is why the name falls back to the hook (section 3).
3. **The hook-only rule misnames about 10.5% of all v4 pools** (ESTIMATE, weighted sample), about 123,000 of 1,169,644. Four launchpads are hit, not two: Long.xyz becomes `doppler`, Pools Instant becomes `uniswap`, Clanker becomes `unknown`, part of Letscash becomes `unknown`. Pools CCA becomes `uniswap` too, but it is rare (section 4).
4. **Recovery: a naming pass from data already in the archive (option b), done inside the rebuild's registry pass.** It needs no RPC call. Option (a), receipts by RPC, would cost about 1.16 million calls and adds nothing the archive does not hold. Use a small RPC sample and the old `pulse_evm.pools.venue` only as checks (section 5, section 7).
5. **Going forward the gap is real.** The live fold writes `raw_logs` with a narrower selection than the archive (three contracts, not 49). A rebuild from live-written raw rows cannot name these pools. Decision D2 (archive everything) closes it. Until that ships, the live selection must at least include the eight evidence contracts (section 6).

The review's F03 text says a replay window "holds only selected logs and no transaction `to`". That is true of the window the code builds. It is not true of the archive. The fold's own test comment ("Version 1 of the archive is such a selection", `fold.rs:5086-5088`) is wrong for the same reason: the test filters with the fold's `is_selected`, which is narrower than the archive's selection.

## 2. What `classify_v4_launch` uses, and where each input is

Source: `crates/st-evm-core/src/launchpads.rs:837-876` (CODE). Archive schema: `evidence/phase6/raw-archive-provenance-and-infra.md` section 4 (PRIOR, read from Parquet footers) and `evidence/phase4/archive/meta.json` (the frozen selection, read in this task).

| # | Input | Used for | In the version 1 archive? | Where |
|---|---|---|---|---|
| 1 | `hooks` | Rung 1: hook table. Rung 3: hookless or unknown | Yes | `Initialize` log data, word 2. Every PoolManager event is archived (`selection.pool_manager`) |
| 2 | `fee` | Pools Instant rule (2,500) | Yes | `Initialize` log data, word 0 |
| 3 | `tick_spacing` | Pools Instant rule (25) | Yes | `Initialize` log data, word 1 |
| 4 | `tx_log_emitters`: the emitter of every log of the creating transaction, repeats kept | Only two tests: is one of eight named contracts among them, and how many logs did the Doppler Airlock emit | Yes for every test the rule makes. Not as a full list | `logs.address` joined on `(block_number, transaction_index)`. All eight contracts are in `selection.launchpad_addresses` (checked one by one below), so all their logs are archived. The Airlock log count is therefore exact |
| 5 | `tx_to` | Counts as "in the transaction" for the same eight contracts | Yes | `transactions.to` (nullable binary, 20 bytes). The loader stores it as `raw_transactions.to_addr` (`scripts/hood/load_archive_folder.sh:81-95`) |

The rule never reads calldata, the sender, a trace or a log outside the eight contracts. So calldata and the unselected logs, which the archive does lack, are not inputs of this rule.

The eight evidence contracts, each checked against `meta.json` `selection.launchpad_addresses` (MEASURED, by reading the file):

| Contract | Address | Role in the rule | In the 49? |
|---|---|---|---|
| Long.xyz factory | `0x1eef016f22a943abc7dd11422edee9d235942104` | launcher rung 1, shared-hook refinement | yes |
| Doppler Airlock | `0xeb7c034704ef8dcd2d32324c1545f62fb4ad0862` | launcher rung 2, and the "exactly one Airlock log" test | yes |
| Clanker factory | `0xd3f2cc1731b7fd17f28798835c2e02f0a1839a94` | launcher rung 3 | yes |
| Klik factory | `0x16cf6788b762ee8969744586ed16fc5705140dd7` | launcher rung 4 | yes |
| Letscash factory | `0x5bd1fbe78a78fe8236fa00cf48fbeba74ae34661` | launcher rung 5 | yes |
| Pools CCA strategy | `0xbf1ab81f7d534b2cc0da76fcf4d541322bb0e000` | launcher rung 6 | yes |
| Pools LiquidityLauncher | `0x0000ffffbe8efe702c8703ae3477ff5de3d319c0` | Pools Instant rule | yes |
| Pools token factory | `0x000000e200088d55c39a11f609e5f667729ad49b` | Pools Instant rule | yes |

Proof that the address selection was really applied, not only declared (MEASURED): I counted every log of three Pools contracts on the public RPC over blocks 0 to 120,626,215 (121 `eth_getLogs` calls per contract, one per 1,000,000 blocks) and compared with the whole-archive counts in `evidence/phase4/archive/topic_counts.tsv` (PRIOR, counted in ClickHouse). None of these topics is in the archive's topic lists, so they can only be there through the address selection.

| Contract | topic0 | Chain (RPC, this task) | Archive (`topic_counts.tsv`) |
|---|---|---:|---:|
| Pools token factory | `0x4ef8284e...` | 75,094 | 75,094 |
| Pools LiquidityLauncher | `0x2e2b3f61...` | 64,580 | 64,580 |
| Pools LiquidityLauncher | `0x67226bac...` | 90,088 | 90,088 |
| Pools CCA strategy | six topics | 653 in 557 transactions | below the file's cut-off, not comparable |

The three counts match exactly. Not checked the same way: the other five contracts. For them the evidence is the selection file plus the sample of section 4.

## 3. Why history is named by the hook today

All CODE, read at `edf8aff83e`.

| Path | What it gives the classifier | Result |
|---|---|---|
| Live window | `fetch.rs` asks for every log of the window in one unfiltered `eth_getLogs`, and the block's transactions. `init_txs_of` (`fold.rs:270-299`) collects all emitters and `to` | Full rule |
| Parallel backfill, registry pass (the path the full rebuild uses, design section 12.1) | `registry_filter()` (`backfill.rs:83-97`) keeps nine topics: Pons and Flap launch topics, v4 `Initialize`, v3 `PoolCreated`, v2 `PairCreated`. No launcher log passes. `window_of` builds blocks with `txs: Vec::new()` (`backfill.rs:204-237`), so `to` is `None` | Hook rule |
| Sequential replay from `raw_logs` | `read_window` (`replay.rs:232-290`) reads ALL `raw_logs` rows of the window, so the launcher logs are present when the table was loaded from the archive. It reads only `from_addr` from `raw_transactions`, and `txs: Vec::new()`, so `to` is `None` | By reading: the emitter evidence is there, only `to` is missing. In the sample of section 4 that already equals the full rule. NOT executed |
| Replay of `raw_logs` written by the live fold | `is_selected` (`select.rs:140-173`) writes logs of three contracts only (Pons factory, Flap Portal, PoolManager) plus topic-selected logs. None of the eight evidence contracts' logs is written | Hook rule. This is the case the unit test `without_the_creating_transactions_logs_the_name_is_the_hook_rule` (`fold.rs:5086-5109`) really models |

So the statement "replay equals live" fails for two separate reasons: the registry filter and the missing `to` for archive data, and the narrow live selection for live-written raw rows.

Where a wrong name lands (CODE): `pools.venue`, the first-pool `tokens.launchpad` (it copies the pool's slug), `trades.venue` for every trade of the pool, and what the board and the trading path read from them. A pool already in the registry is never renamed, so the name must be right when the registry is built.

## 4. How much is wrong: measured sample

Method (MEASURED). Read-only calls to `https://rpc.mainnet.chain.robinhood.com` with a generic User-Agent, paced under 8 calls a second. 2,486 calls in total: 8 probes, 650 for the per-launchpad sample, 1,445 for the random sample, 383 for the counts of section 2. For each sampled transaction one `eth_getTransactionReceipt` (it carries `to` and every log). `classify_v4_launch` was ported by hand to Python and run on each `Initialize` in the receipt under five evidence sets:

- **full**: every log's emitter, and `to`. What a live window has.
- **hook only**: no emitters, no `to`. What F03 describes.
- **registry pass**: emitters of logs whose topic passes `registry_filter()`, no `to`. What the parallel backfill has.
- **archive, no `to`**: emitters of logs that pass the archive selection of `meta.json`, no `to`. What the sequential replay has.
- **archive**: the same plus `to`. What the archive can give.

Scripts, raw results and the printed analysis are in `review/F03-evidence/`. The Python port is a hand copy of the Rust rule and its tables. It was not run against the Rust unit tests.

### 4.1 Per launchpad

For each of the eight contracts: its logs in 35 of the 121 archive folders (every fourth folder plus the last six), then 45 transactions drawn at random (fixed seed). "No pool" means the receipt held no `Initialize` (a failed receipt call would count the same; none was seen where all 45 returned a pool).

| Sampled by logs of | Txs | Pools | Full rule | Hook only | Registry pass | Archive, no `to` | Archive |
|---|---:|---:|---|---|---|---|---|
| Long.xyz factory | 45 | 45 | `long-xyz` 45 | `doppler` 45 | `doppler` 45 | `long-xyz` 45 | `long-xyz` 45 |
| Doppler Airlock | 45 | 45 | `doppler` 37, `long-xyz` 8 | `doppler` 45 | `doppler` 45 | same as full | same as full |
| Pools LiquidityLauncher | 45 (5 no pool) | 40 | `pools-instant` 38, `uniswap` 2 | `uniswap` 40 | `uniswap` 40 | same as full | same as full |
| Pools token factory | 45 (6 no pool) | 39 | `pools-instant` 30, `uniswap` 9 | `uniswap` 39 | `uniswap` 39 | same as full | same as full |
| Pools CCA strategy | 45 (34 no pool) | 11 | `pools-cca` 11 | `uniswap` 11 | `uniswap` 11 | same as full | same as full |
| Clanker factory | 45 | 46 | `clanker` 46 | `unknown` 45, `uniswap` 1 | same as hook only | `clanker` 46 | `clanker` 46 |
| Klik factory | 45 | 45 | `klik` 45 | `klik` 45 | `klik` 45 | `klik` 45 | `klik` 45 |
| Letscash factory | 45 | 45 | `letscash` 45 | `letscash` 39, `unknown` 6 | same as hook only | `letscash` 45 | `letscash` 45 |

316 distinct pools. Hook only differs from the full rule on 184. The registry pass differs on the same 184. Both archive rules differ on 0.

Blocks covered by these samples: 4,593,737 to 118,462,836.

### 4.2 Random sample of all v4 pools

One window of 3,000 blocks at a seeded random offset in each of the 121 archive folders (363,000 blocks, 0.30% of the range). The windows held 3,446 `Initialize` logs in 3,407 transactions. Up to 12 transactions per window were drawn: 1,324 transactions, 1,333 pools. All receipts returned. No pool overlaps the 316 of section 4.1.

Check of the sample itself: 3,446 logs in 363,000 blocks scales to about 1,145,000 for the archive range (ESTIMATE). The archive holds 1,169,644 `Initialize` logs (PRIOR, `topic_counts.tsv`, topic `0xdd466e67...`). The two agree within 2%.

| Full rule says | Hook only says | Pools in sample | Share, weighted by window (ESTIMATE) | Scaled to 1,169,644 pools (ESTIMATE) |
|---|---|---:|---:|---:|
| `long-xyz` | `doppler` | 83 | 5.05% | about 59,100 |
| `pools-instant` | `uniswap` | 41 | 3.82% | about 44,700 |
| `clanker` | `unknown` | 20 | 1.09% | about 12,700 |
| `letscash` | `unknown` | 6 | 0.52% | about 6,100 |
| any | different | 150 of 1,333 (11.3% unweighted) | 10.5% | about 123,000 |
| any | archive rule different, with or without `to` | 0 of 1,333 | 0% | 0 seen |

The weighting gives each sampled pool the weight (transactions in its window / transactions drawn). It is a cluster sample of 121 windows, so the shares are estimates with wide error. One independent check: the Long.xyz factory's own launch events number 59,225 and 59,221 in the archive (PRIOR, topics `0xed933ec5...` and `0x04c10fe2...`, one emitter each), against the estimate of 59,100 Long.xyz pools.

Pools CCA did not appear in the random sample. The CCA strategy emitted in 557 transactions in the whole archive range (MEASURED) and 11 of 45 sampled ones created a pool, so the number of `pools-cca` pools is on the order of 140 (ESTIMATE).

The full rule's own split of the random sample (weighted, ESTIMATE): `uniswap` 59.6%, `doppler` 16.6%, `unknown` 8.4%, `long-xyz` 5.1%, `pools-instant` 3.8%, `letscash` 1.3%, `clanker` 1.1%, the rest under 1% each.

### 4.3 What `to` adds

In all 1,649 pools the archive rule gave the same name with and without `to`. Every contract that named a pool also emitted a log in the transaction. So `to` is a safety input, not a deciding one, in this sample. It is in the archive anyway and costs nothing to pass.

### 4.4 Limits of this measurement

- A sample, not a census. A rare transaction shape that the archive rule gets wrong would not show in 1,649 pools.
- It compares the archive's content with the full rule. It does not prove the full rule is right about the launchpad.
- It did not read the Blob or any ClickHouse. The archive side is computed from the selection in `meta.json` applied to RPC receipts, plus the exact count match of section 2.
- Blocks after the archive end (120,626,216 onward) were not sampled.

## 5. Recovery options for history

| Option | What it needs | Cost | Risk |
|---|---|---|---|
| **(a) Fetch the creating transaction's receipt of every v4 pool by RPC** | The list of creating transactions (from the archive's `Initialize` logs, no calls). One `eth_getTransactionReceipt` each; the receipt carries `to`, so no second call | 1,169,644 pools (PRIOR). A few transactions create two pools (the sampled windows held 3,446 `Initialize` logs in 3,407 transactions, MEASURED), so about **1,156,000 calls** (ESTIMATE). At the 10 calls a second ceiling that is about 32 hours; at 8 a second about 40 hours. Two calls per pool (transaction and receipt apart) would be about 2.31 million. Narrowing to pools the hook cannot settle saves almost nothing: hookless, Doppler-hook and unknown-hook pools are about 95% of all pools (ESTIMATE from 4.2) | The public endpoint throttles receipts (decision D3). A day and a half on a free endpoint with no service promise. It builds a side table that is not in the archive, so the next rebuild needs it again or repeats the calls. It returns nothing the archive does not already hold for this rule |
| **(b) Naming pass from data already in the archive** | For each `Initialize`: the logs of the same `(block, transaction index)` emitted by the eight evidence contracts, and the transaction's `to`. All in version 1 | **Zero RPC calls.** The extra rows are small: the three Pools contracts emitted 230,415 logs in the whole range (MEASURED); the Long.xyz factory at most 209,442 and the Airlock at most 246,287 (PRIOR, sums of the topic counts of the topics each was seen to emit); Clanker, Klik and Letscash together 13,523 in the 35 folders scanned (MEASURED), so on the order of 50,000 in all (ESTIMATE). Well under one million rows next to 1.17 million `Initialize` logs. Time is not measured; one full read of all 2.76 billion logs took about 14 minutes (PRIOR, design 4.1), so minutes (ESTIMATE). Needs a code change in the two readers (section 7), which is a separate task | The same transaction-wide scope as the live rule, no worse. Residual: a case the sample did not hit. A future rule that tests a contract outside the 49 could not be served this way |
| **(c) Re-download history with wider content** | The operator's tool and provider plan, both outside the repo. All logs and calldata for 120.6 million blocks | UNKNOWN size and cost (design 4.3 and 12.6 say the same). Version 1 is 141.97 GB with a selection | Not needed for this defect. It is the right answer to a different question: decoders for contracts outside the 49, or decoders that need calldata |
| **(d) Derive from the old `pulse_evm` database** | `pulse_evm.pools.venue`, which the old pool lane filled from receipts with the same rule (`pool_lane.rs:496-505`) | One read of a table. Coverage UNKNOWN: the old lane's first block was never read (the handoff's queries were not run, and this task queried no cluster) | Covers only pools the old lane saw. Names were given by whatever version of the rule ran that day (the Pools rows date from 2026-11-19). Cannot be the source for the whole history |

If a history load already exists and is meant to be kept, option (b) also has a correction form: recompute the name per pool and rewrite `pools.venue`, the first-pool `tokens.launchpad`, and `trades.venue` for the pools that change (about 10.5% of v4 pools; their share of the 195.9 million v4 trades is UNKNOWN), by the scoped delete-and-rewrite procedure of design section 10.3, which does not exist yet. Rebuilding is simpler than correcting.

## 6. What the archive must contain from now on

Decision D2 (2026-11-24) already says: every log, full calldata, and the transaction and block metadata. That is a superset of what naming needs. For this defect specifically, the needs are:

| Need | Why | State today |
|---|---|---|
| Every log of a transaction that holds a v4 `Initialize`, with its emitter, in order, repeats kept | The rule tests emitters and counts Airlock logs. A new launchpad will be tested by a contract nobody lists today, so a fixed address list is never enough | Version 1: only the selection (enough for today's rule). Live `raw_logs`: three contracts plus topics, NOT enough (`select.rs:140-173`). Version 2 design section 4.2: every log |
| The transaction's `to` | Input 5 | In version 1 and in live `raw_transactions.to_addr` |
| Calldata (`input`) | Not used by today's rule. A launch through a router or a bundle names its target only in calldata | Not in version 1. In the version 2 design |
| Total log count per block | Lets a reader prove a segment holds every log, so "contract absent from the transaction" is a fact and not a selection effect | Not in version 1. In the version 2 design |
| The selection or content version on every segment | So a reader knows whether "absent" can be trusted for a given range | `meta.json` for version 1; `SELECTION_VERSION` in `ingest_log` for live |

Three things follow that the version 2 design does not yet say in so many words:

1. **Interim.** Until "every log" is live, the live selection is narrower than the archive it claims to match (`select.rs:1-2` says "the same selection as the archive"; it is 3 contracts against 49, and it lacks the Doppler and Long.xyz topics that are in the archive's 29). Every block archived from live `raw_logs` in that state has the F03 hole for good. The live selection should be widened to at least the archive's 49 addresses and 29 topics, with `SELECTION_VERSION` raised, before any live-written raw rows are exported as archive.
2. **The gap.** Blocks 120,626,216 to the first live block must come from a source with at least the version 1 selection. The operator's tool with the unchanged selection is enough for naming.
3. **The readers.** Archiving the evidence is not enough; the replay and backfill readers must pass it. A test must pin "replay names equal live names" on the recorded fixtures, using the archive's real selection and `to`, in place of the test that today pins the hook rule.

## 7. Recommendation

**Option (b), applied where the registry is built, before any history load that is kept.** One approach, no RPC dependency, exact for every pool sampled, and it repairs every later rebuild as well as this one.

What it consists of (described, not implemented):

1. The parallel backfill's registry pass also reads the logs of the eight evidence contracts (better: of every address in `launchpads::V4_LAUNCHERS`, `POOLS_LIQUIDITY_LAUNCHER`, `POOLS_TOKEN_FACTORY` and `SHARED_HOOK_FRONTENDS`, taken from those tables so the two cannot drift) and the transaction `to`, and hands them to `init_txs_of`. The sequential replay reads `to_addr` as well as `from_addr`.
2. The unit test that pins the hook rule for replay is replaced by one that pins equality with live for the five recorded fixtures.
3. Check before trusting it: (i) in ClickHouse, the per-contract log counts for all eight contracts against the chain, as section 2 did for three; (ii) a few thousand creating transactions by RPC receipt, compared name by name (the scripts in `review/F03-evidence/` do this; 2,000 pools is 2,000 calls); (iii) `pools.venue` old against new for every pool in both databases (option d as a check, as the review asks).

Cost: zero RPC calls for the repair. About 2,000 to 5,000 calls for check (ii). The read is under one million extra log rows plus one `to` per creating transaction (ESTIMATE, section 5). The code change is small and is a separate task; its size was not estimated here.

Not recommended: (a) as the repair, because it costs about 1.16 million throttled calls to fetch what the archive holds; (c) for this defect; (d) as a source.

What option (b) does not fix, so nobody expects it to:

- Pools the full rule itself calls `unknown`: 8.4% of v4 pools (ESTIMATE). The most frequent unknown hooks in the sample are listed in section 8.
- Flap tokens (F01) and v2 or v3 pools: other code paths, not this rule.
- Any launchpad whose evidence is a contract outside the 49 archived addresses, or calldata.

## 8. Other things seen (not fixed, outside this task)

| # | What | Evidence |
|---|---|---|
| 1 | F03 understates the damage: Clanker and part of Letscash are also misnamed by the hook rule, as `unknown`, and Pools CCA as `uniswap` | Section 4 |
| 2 | Clanker pools carry one hook, `0x48b8f6ad3a1b4aa477314c9a23035b8f84dde8cc` (65 of 66 sampled Clanker pools), and the Letscash pools the hook table misses carry `0xefe669814e5eec33406bd50ffa8331618d076aec` (12 of 12). Neither is in the hook table. Adding them would name those pools from the hook alone. Whether other launchpads share these hooks was not checked | `review/F03-evidence/inspect_output.txt` |
| 3 | Transactions with BOTH Pools contracts and a hookless pool whose key is not fee 2,500 and spacing 25 are named `uniswap` by the full rule: 2 of 40 sampled launcher pools (fee 10,000, spacing 200, blocks 28,652,903 and 28,670,282, `to` = `0xfb3158a0463f45181d2b6aa1c341c7b0ca2e51eb`). Possibly early Pools launches with another key. Not investigated | same file |
| 4 | The Pools token factory also emits in pool-creating transactions without the LiquidityLauncher (9 of 39), with `to` = `0x00004c4ccc709ef590f7c81102c0689f0263d4e9` and others. They are named `uniswap` under every rule. Whether they are a Pools product is UNKNOWN | same file |
| 5 | The most frequent hooks the full rule calls `unknown` in the random sample: `0x2c668601193e4a081dd82604785e436aff6a2acc` (14 pools), `0x5cf8e499c7c466c7e2cf127bdf129f57151e65dc` (8), `0x0af57f62982d03066ef917acad87f771c06528ec` (8), `0xb091ec27074c7a0c1ba896c063cc677f89202888` (7), `0x8aa375f7186f86bbac7b13ab01db189ebe50c0c4` (6) | `review/F03-evidence/analyse_output.txt` |
| 6 | `select.rs:1-2` says the live selection is "the same selection as the archive". It is not: 3 contracts against 49, and fewer topics | Section 3 |
| 7 | The test comment at `fold.rs:5086-5088` says version 1 of the archive is the selection the test models. It is not | Section 3 |

## 9. Numbers used, and where each comes from

| Number | Value | Source |
|---|---|---|
| v4 pools in the archive | 1,169,644 | PRIOR: `evidence/phase4/archive/topic_counts.tsv`, topic `0xdd466e67...` (the hash was confirmed as `Initialize` by an RPC query on the PoolManager in this task) |
| Archive range | blocks 0 to 120,626,215 | PRIOR: `meta.json` |
| Archive selection | 49 addresses, 29 topics, PoolManager, 4 v3 topics, 5 v2 topics, Transfer | MEASURED: read from `meta.json` |
| RPC calls made by this task | 2,486 | MEASURED: counted by the scripts |
| Pools sampled | 316 targeted, 1,333 random, no overlap | MEASURED |
| Hook-only misnaming share | 10.5% weighted, 11.3% unweighted | ESTIMATE from the random sample |
| Calls for option (a) | about 1,156,000 | ESTIMATE: 1,169,644 x 3,407 / 3,446 |
| Logs of the three Pools contracts, whole range | 75,094 + 154,668 + 653 | MEASURED by RPC; the first two equal the archive's counts |
