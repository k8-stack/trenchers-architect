# Wallet tracker counters from production Prometheus

Read on 2026-11-23 about 13:35 UTC through the ops console's Prometheus tool (read-only). Values are sums over all pods of a role.

## A. Six days of the old builds

Query form: `sum by (...) (increase(<metric>{namespace="trenchers"}[6d] offset 14h))`. The window is about 2026-11-17 00:00 to 2026-11-22 23:30 UTC. `increase()` extrapolates, so values are not whole numbers; they are rounded here.

### Summary writes (`wt_card_writes_total`)

| kind | outcome | 6 days |
|---|---|---:|
| invalidate | no_card | 4,049,420 |
| invalidate | written | 319,038 |
| advance | refused | 38,710 |
| full_fold | written | 27,860 |
| advance | written | 22,571 |
| full_hot | written | 17,432 |
| advance | missed | 3,828 |
| full_fold | refused | 3,091 |
| coverage | refused | 515 |

### Large-wallet catch-ups (`wt_ckpt_advance_total`)

| outcome | 6 days |
|---|---:|
| coalesced | 11,799,028 |
| no_lineage | 3,392,690 |
| waited_rate | 1,078 |
| advanced | 122 |

### Checkpoint lineage builds (`wt_ckpt_lineage_total`)

| outcome | 6 days |
|---|---:|
| withheld | 21,653 |
| rebuild | 3,852 |
| error | 2,333 |
| no_room | 1,262 |
| written | 20 |

### In-memory state seeds (`wt_ui_hot_seeds_total`)

| outcome | 6 days |
|---|---:|
| failed | 110,062 |
| ready | 56,215 |
| too_big | 10,242 |

### Rebuilds (`wt_rebuild_total`)

| outcome | reason | 6 days |
|---|---|---:|
| skipped | queue_full | 89,627 |
| withheld | usd_not_final | 37,445 |
| ok | none | 27,094 |
| skipped | usd_not_final | 4,466 |
| skipped | coalesced | 2,537 |
| refused | none | 2,443 |
| error | none | 538 |
| skipped | none | 326 |

### Walker jobs finished (`wt_walk_jobs_total`)

| kind | 6 days |
|---|---:|
| heal | 99,513 |
| tail | 3,451 |
| rederive | 2,733 |
| arm_bridge | 827 |
| initial | 67 |

### API fold cache (`wt_fold_cache_total`)

| outcome | 6 days |
|---|---:|
| eviction | 2,513 |
| miss | 429 |
| hit | 24 |

## B. Gauges at 2026-11-23 13:35 UTC (new build, deployed 10:17 UTC)

Sums over pods. Where two pods of a role each report the same gauge, the sum is double the real value; those are marked.

| Gauge | Value | Note |
|---|---:|---|
| `wt_desired_set_size{lane="w1"}` | 6,348 | wallets subscribed on the stream, lane W1 |
| `wt_desired_set_size{lane="w2"}` | 4,423 | lane W2 |
| `wt_ui_hot_wallets` | 31 | wallets held in the writer's in-memory book |
| `wt_ui_hot_positions` | 49,770 | positions held; the budget is 50,000 |
| `wt_kol_armed` | 5,188 | |
| `wt_copy_armed_leaders` | 23 | |
| `wt_walk_armed_wallets` | 21,539 | sum of two walker pods (INFERRED: about 10,770 each) |
| `wt_rebuild_request_queue_depth` | 64 | sum over pods |
| `wt_rebuild_request_oldest_age_seconds` | 1,856,939 | sum over pods. If two pods report it, the oldest request is about 10.7 days old |
| `wt_governor_level` | 4 | sum over pods |

## C. Counters since the new build started (about 3.3 hours, 10:17 to 13:35 UTC)

Raw counter values, not increases.

| Metric | Labels | Value |
|---|---|---:|
| `wt_ckpt_advance_total` | coalesced | 6,030 |
| `wt_ckpt_advance_total` | no_lineage | 2,033 |
| `wt_ckpt_advance_total` | advanced | 0 |
| `wt_card_writes_total` | invalidate, no_card | 1,865 |
| `wt_card_writes_total` | invalidate, written | 749 |
| `wt_card_writes_total` | full_hot, written | 65 |
| `wt_card_writes_total` | advance, missed | 30 |
| `wt_card_writes_total` | advance, written | 22 |
| `wt_card_writes_total` | pending, refused | 35 |
| `wt_ui_hot_seeds_total` | ready | 229 |
| `wt_ui_hot_seeds_total` | too_big | 187 |
| `wt_rebuild_total` | ok | 20 |
| `wt_ckpt_lineage_total` | rebuild / written / withheld / error | 15 / 14 / 5 / 3 |
| `wt_fold_paged_total` | folded / cut_to_card | 10 / 8 |
| `wt_stream_reconnects_total` | | 2 |

## D. Pods (7 days)

| | Value |
|---|---|
| Container restarts | writer 1, API 2 on one pod and 1 on another |
| Memory, maximum working set | writer 2.12 GiB (limit 3 GiB), API 2.91 GiB (limit 4 GiB), walker 1.67 GiB (limit 2 GiB) |
| CPU, average cores | writer 0.07, API 0.007, walker 0.22 |
| ClickHouse, average cores | 1.91 of 4 |

## E. Queues and limits (the same 6-day window)

| Measure | Value |
|---|---:|
| Walker job queue, highest seen: queued | 10,451 |
| Walker job queue, highest seen: running | 141 |
| Walker job queue, highest seen: waiting for provider budget | 120 |
| Queries refused by the tracker's own per-lane limit, walker | 2,215 |
| Queries refused by the tracker's own per-lane limit, API | 43 |
| Queries refused by the tracker's own per-lane limit, writer | 0 |
| Highest queries in flight per pod: writer / API / walker | 7 / 5 / 4 |
| Average rebuild duration | 15.3 s |

The queue figures are sums of per-series maxima, so they are upper bounds.

## F. What metrics exist

246 metric names start with `wt_` or `st_api_wt_`. They were listed with the ops console's discovery tool; the list was not saved to a file.
