# Phase 2: recover known missing candle data

**2026-10-20 update:** rebased on current dev and opened as PR st#3705 (TRE-7442, stacked on #3704). Not merged or deployed.

Status 2026-10-20: the tooling is built, tested on scratch ClickHouse, and dry-run against prod (read-only). **Nothing was applied to production.** Every apply step needs Anand's go, and Phase 1 (TRE-7406, migration 0179) must be deployed first.

- Branch: `fix/candle-recover-tooling` in `/home/anand/TrenchersAI/st-wt-candle-recover`, from `fix/candle-repair-staged-swap` (`d507f667e`)
- Commit: `5f3450985`, not pushed
- Files: `scripts/candle-recover.sh` (new); `docs/architecture/candle-data-model-and-repair.md` section 5.6 (new)

## The tool

`scripts/candle-recover.sh <case> <yyyymmdd> [...] [--apply]`. It is dry run by default. `--apply` refuses (exit 3) unless `pulse.candle_repair_publish` (0179) exists. It only writes `queued` rows to `pulse.candle_repair_queue`; the Phase 1 worker does every rebuild.

| Case | Queues | For |
| --- | --- | --- |
| `failed-day` | keys whose newest row is `failed`, except `invalid key` and `no partition` | 10-10 (K1) |
| `minutes HH:MM,...` | every mint with a trade in those UTC minutes (a superset; rebuilding a correct key is a no-op) | 10-16 (K2) |
| `usd-unpriced` | every mint with a `sol_usd = 0` trade that day | 10-18 (K3) |
| `verify` | nothing; prints queue state, mints without candles, minute shortfall, `sol_usd = 0` rows | all |

## Scratch test (MEASURED, ClickHouse 24.8.14.39 in ft-1; pod deleted after)

Inputs: prod DDL, migrations 0105 and 0179, and seeded data for all three cases. Outputs are in `evidence/p2-scratch-run1.txt` and `p2-scratch-run2.txt`.

| Check | Result |
| --- | --- |
| `verify` finds the seeded K1 hole | 2 of 4 mints without candles, 3 failed keys |
| `failed-day` picks only rebuildable keys | 1 key (the `invalid key` and `no partition` keys are excluded) |
| `--apply` without 0179 | refused, exit 3, nothing written |
| bad day or minute input | exit 2 |
| `verify --apply` | refused (usage), exit 2 |
| `minutes 17:56,17:57` | queued exactly the 2 mints that traded there (not the third) |
| `usd-unpriced` | queued the 1 mint with `sol_usd = 0` rows |
| queue rows | `queued`, attempts 0, reason `recovery_<case>`, version outranks the `failed` rows; newest state is `queued` |
| rerun after apply | 0 keys (idempotent) |

`shellcheck` is not installed; `bash -n` passes.

## Prod dry run (MEASURED, read-only, 2026-10-20)

Each day partition is 19.1 M rows (EXPLAIN ESTIMATE). The script's `FINAL` reads pull `signature` (1.53 GiB uncompressed plus the other key columns), which is over 2 GB, so I ran them **without `FINAL`**. The numbers below may count duplicate rows. Raw output: `evidence/p2-prod-dryrun.txt`.

| Day | Finding | Numbers |
| --- | --- | --- |
| 10-10 (K1) | still broken | 1,429 failed keys, all "a statement kept failing" (0 invalid, 0 no partition); 1,429 of 84,050 mints have no `candles_1m` rows; every minute of the day is short (1,440 minutes, 5,261,814 trade rows) |
| 10-16 (K2) | **already repaired today** | an `operator` queued 2,166 keys at 2026-10-20 10:16:38 UTC and all are `done`. The four K2 minutes now match in `candles_1m` and `candles_1s` (17:56 13,263; 17:57 14,071; 19:03 18,064; 20:00 13,801); USD 1m and USD 1s match too except 19:03 at 18,065 (+1; the non-FINAL trades count can only overcount, so the USD rungs hold at least one extra fold there: INFERRED double fold of 1 trade, which `minutes 20261016 19:03` would rebuild). Who ran it: UNKNOWN (not this session). |
| 10-18 (K3) | still broken | 14,042 trade rows on 607 mints with `sol_usd = 0`, all in 17:12 to 17:20 UTC (4 minutes); the ClickHouse mirror `pulse.sol_usd_minute` has only 1 of them rated. 395 USD 1m bars on 372 of those mints have trades and SOL volume but zero USD volume. |
| 10-18 rates | fixable | Postgres `sol_usd_minute` has every minute 17:10 to 17:21 (17:13 to 17:20 `source = coinbase`). The worker copies these into ClickHouse before the USD rebuild, so the repair will price the rows. |
| 10-19 (N2) | still held out | `trades_unpriced` exotic_quote: 3NZ9JMVB... 30,233 rows / 317 mints, 9EPLeQHT... 9,127 / 1, WLFinEv6... 4,520 / 87, CHWYHz2z... 3,451 / 67, Ez7eEs53... 2,657 / 20, 8NfX91yv... 2,487 / 25; 0 repriced |

Key counts each case would queue:

| Case | Keys |
| --- | --- |
| `failed-day 20261010` | 1,429 |
| `minutes 20261016 17:56,17:57,19:03,20:00` | 2,201 (59,199 trades); **no longer needed** |
| `usd-unpriced 20261018` | 607 |

Note on the report's "4,961 unpriced USD buckets" on 10-18: my bar-level check (USD 1m bars with trades, SOL volume and zero USD volume) gives 395 bars. The two queries measure different things; the 4,961 figure is unverified.

## Apply plan (each step needs Anand's go)

| Step | Command (with a port-forward and writer credentials) | Preconditions | Check after |
| --- | --- | --- | --- |
| 0 | deploy Phase 1 (TRE-7406, 0179) | merged and promoted; `system.tables` shows the 7 new tables | `st_indexer_candle_repair_stage_checks_total` moves |
| 1 | `scripts/candle-recover.sh failed-day 20261010 --apply` | step 0 | `verify 20261010`: 0 failed keys, 0 mints without candles; queue drains at 256 per pass (about 6 batches); `publish_pending` stays 0 |
| 2 | `scripts/candle-recover.sh usd-unpriced 20261018 --apply` | step 0; Postgres has the minutes (verified today) | the 395 zero-USD bars query returns 0 |
| 3 | 10-16: none (already repaired today) | none | optional: rerun the exact D-reg SQL for 10-16 to confirm |
| 4 | 10-19: `unpriced_reprice` dry run, then apply (below) | separate go; uses Helius RPC | `trades_unpriced` rows marked repriced; the live views fold the written rows |

Memory risk for step 1 (INFERRED): the 10-10 hole came from a 1,429-mint INSERT hitting the 3.73 GiB limit. Prod now pins `CANDLE_REPAIR_BATCH_MINTS=256` (MEASURED from the deployment env), and with Phase 1 a failure at that size leaves the live rows untouched.

## 10-19 exotic quote (N2): dry-run plan (CODE; not run)

The tool is `crates/st-indexer/src/bin/unpriced_reprice.rs` (runbook `docs/runbooks/paired-quote-reprice.md`). It re-prices each held row at the quote's price at the row's own time, and writes it to `pulse.trades` through the live insert path, so the candle views fold it with no candle repair needed.

```bash
CLICKHOUSE_URL=... CLICKHOUSE_USER=... CLICKHOUSE_PASSWORD=... CLICKHOUSE_DATABASE=pulse \
RPC_URL=<Helius> \
  cargo run -p st-indexer --bin unpriced_reprice -- \
    --since 2026-10-19T00:00:00Z --until 2026-10-20T00:00:00Z \
    --quote-mint 3NZ9JMVBmGAqocybic2c7LQCJScmgsAZ6vQqTDzcqmJh
# then WLFinEv6..., CHWYHz2z..., one quote per run; read the dry-run summary,
# then the same with --apply --summary <file>
```

Needs (CODE, runbook section 0):

- **RPC on every run, dry runs included.** It does `getSlot` + `getBlocks` per page of nearby slots, metered `helius_rpc_calls_total{lane="unpriced_reprice"}`, and is refused under `ST_PAID_RPC=off`. Cost: about one `getBlocks` per page; class B adds one `getTransaction` per row. That is UNKNOWN in credits until a dry run.
- **Writer credentials.** It must be run from a machine with a Rust build; under the no-local-cargo rule, use a CI job or a pod with the binary.
- **`QUARANTINE_REPLAY_ENABLED`** is not set on prod st-indexerd, so it defaults ON (MEASURED: absent from the deployment env). The runbook asks for it to be off while re-pricing a window, so the replay sweep does not write the rows first at today's price. That is a manifest PR, a separate go.

Expected coverage is UNKNOWN. A row is priced only if `quote_price_log` or the quote's own SOL-pool fills cover its minute. 3NZ9 is the 3rd most traded mint of 10-19 with SOL candles, so it is likely priceable. Run the runbook's step 1 coverage SQL first (read-only).

## Not covered here

- **N4 (own fills missing from `pulse.trades`):** 2 fills; cause UNKNOWN; it needs a different source (chain fetch). Not started.
- **Other failed keys:** the 3,228 failed keys on other days (K8) can use `failed-day` per day after step 1 proves out.
