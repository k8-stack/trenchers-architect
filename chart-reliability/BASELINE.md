# Production baseline (read 2026-10-31 ~09:00Z, Prometheus, franktrench-production)

All numbers MEASURED unless marked. 24 h window = 2026-10-30 09:00Z to 10-31 09:00Z.
Re-read these after each remediation PR ships (same queries, `08-test-and-validation-results.md`).

## Candle reads (st-indexerd, `/terminal/{mint}/candles` + pages)

| Metric | 24 h | Note |
| --- | --- | --- |
| `st_indexer_candle_requests_total` | 88,554 | HTTP candle requests |
| `st_indexer_candle_reads_total{path=mv_1s}` | 54,464 | 1S MV reads |
| `{path=usd_1s}` | 11,794 | USD leg reads |
| `{path=mv_1m}` | 10,292 | includes the FE history-floor probe (res=60 from=0) |
| `{path=ring_partial}` / `ring_full` | 2,717 / 10 | live ring |
| `{path=trades}` | 1,583 | query-time fallback |
| `st_indexer_candle_page_cache_total{miss}` / `{hit}` | 7,856 / 2 | page cache is effectively never hit |
| `st_indexer_candle_complete_to_lag_seconds` (gauge) | 7 s prod, 3 s staging | |
| `sum(rate(st_indexer_candle_reads_total[10m]))*60` | 24 h mean ~30/min; peak 296/min at 08:01-08:31Z (the window of Anand's 1s session) | |

Per-tab cost measured from Anand's session (logs, 08:00:20-08:03:55Z): 14 rebuild
cycles x 6 reads = 84 candle reads in 3.5 min = 24 reads/min for ONE tab.

## Rooms and live bars (st-indexerd -> Redis -> st-ws-server)

| Metric | 24 h | Note |
| --- | --- | --- |
| `st_indexer_room_bar_finalized_total{via=finals}` | 9,876,737 | closed-bar FINAL frames sent to rooms |
| `{via=bars}` | 4,197,709 | forming-bar frames |
| `{via=reload_finals}` / `{via=reload_bars}` | 480 / 41 | |
| `st_indexer_room_bar_reset_total` by reason | finalize 60, late_trade 94 (24 h; 21 in the second read), retraction 1,360, revision 911, reload_removed 3 | server-initiated `bar_reset` frames fleet-wide: ~2,400/day |
| `st_indexer_room_bar_withheld_total` by reason | before_coverage 74.0M, revised_open 2.61M, unpriced_head 162k | UNKNOWN meaning; for 01a |
| `st_indexer_room_bar_rejected_total` | 0 on every reason (older_bucket, reopened_closed, misaligned_ts, ...) | |
| `st_indexer_room_bar_patch_total` outcomes (INFERRED metric owner) | fed 272, duplicate 590, refresh 2,700 | |
| `st_indexer_room_control_frames_total{outcome=ok}` | 283 | |
| `st_indexer_candle_revisions_total` | routed 59, no_room 141 (cumulative) | |
| `ws_room_frame_route_total` | delivered 8.72M, kicked 733k, no_session 17.4M, no_subscriber 174.8M | 95 % of routed frames have no subscriber |
| `ws_room_frames_total` | 55.7M cumulative; ~1,763 frames/s fleet (1 h rate) | |
| `ws_frames_conflated_total` | 76,962 cumulative | |
| `ws_frames_dropped_total`, `ws_room_seq_gap_total`, `ws_room_resync_total`, `ws_event_loop_lagged_total` | 0 | |
| `ws_room_subscribe_total{accepted}` | 775 | subscriptions/day |
| `rt_client_room_subscribe_total{acked}` / `{lost}` | 348 / 0 | |
| `sum(rt_room_viewers)` | 17 at read time | |

## Marks

| Metric | 24 h |
| --- | --- |
| `st_indexer_marks_reads_total{lane=trades}` | 4,939 |
| `{lane=wallets}` | 4,884 |

Per-tab: ~9 `/marks` + 9 `/marks/wallets` per minute on a live 1s chart (logs, 08:05-08:07Z).

## Browser (Anand's tab, 08:50Z, prod FE 55c958880)

`window.__chartServerBars()` = `resets {older_bucket: 45, reconnect: 1, seq_gap: 1}`,
received 0, unchanged 0, inPlace 0, unread 0, offScreen 0, seqProven 0.
`swaps` and `visibleReloads` not yet captured (asked).

## What is NOT measured anywhere today (gaps)

- Client-side `resetData` count and reason as a metric (only the in-page counter).
- Per-rebuild server read count; floor re-walk count.
- Marks fetched vs painted per view; repaint count.
- End-to-end frame latency publish -> browser.
- Trades-tab freeze (no client telemetry for a stalled tape).

## First production reading of PR-D (backend deployed 12:12Z, read ~12:30Z)

`st_indexer_room_bar_final_changed_total` in ~18 min: `unchanged` 72,152, `close` 4,
`volume` 4, other reasons 0. `..._reload_usd_total` attached 0, missing 0 (no reload
in the window). MEASURED. 99.99 % of the FINAL confirmations carry no value change:
the client `older_bucket` asks were reactions to unchanged confirmations or to a
basis difference on history-drawn buckets (CR-30), not to server corrections.

## Post-deploy read (FE 2a2861b45 live 12:39Z; read 13:15Z)

MEASURED `st_http_candles_total` by caller, per minute fleet-wide:

| window | open | catch_up | scroll_back |
| --- | --- | --- | --- |
| yesterday same hours (2 h mean) | 13.6 | 3.9 | 10.7 |
| 12:45-13:00Z (deploy burst: tabs re-opening on the new bundle + Anand's test) | 248 | 495 | 21.7 |
| 13:00-13:15Z | 12.3 | 14.0 | 7.6 |

The burst was one 15-minute window and the fleet is back at or below yesterday's
rates. In the 13:13-13:14Z log minute, 14 mints were read, each `res=1S span=60`
every ~5 s (`catch_up` caller, pre-existing cadence), and NO 86400 / 518400 /
page / res=60 floor-walk reads appeared for any mint: the per-rebuild floor
re-walk (CR-02) is gone from production traffic in that sample. One-minute
sample; the 24 h re-read is still owed.
