# FIX6: bring the Robinhood v3 docs and the test manifest up to date with the 2026-11-25 run

Docs and YAML only. No Rust changes.

## Facts to write in (all measured on ft-1, 2026-11-25; source files are under
`/home/anand/TrenchersAI/architect/robinhood-schema-design/evidence/rebuild-2026-11-25/`, read `RESULTS.md` first)

1. `docs/architecture/robinhood-v3/11-live-path.md`: the status line at the top says "never run". Replace it with what was
   measured: live path ran 50 minutes on ft-1 (image 0703426fc9c2) with Redis; socket to queue mean 0.04 ms, socket to Redis
   ack mean 0.26 ms (2,319 frames); 5,176 frames published, 0 dropped, 0 reconnects in the first 10 minutes; trader lookups
   501 ok / 60 not found / 0 failed. Then QuickNode's daily request limit stopped it. Still NOT measured: percentiles over an
   hour, chain-to-client latency against an independent observer (a second QuickNode subscription exhausts the plan), frames vs
   committed rows, socket-drop and Redis-outage recovery, 6 h / 24 h reliability. Keep "the feature is not complete" true.
   Add a "QuickNode limits seen" note: 15 requests/s, batches count per call, HTTP 413 on a 20-block all-logs eth_getLogs,
   a daily request cap.
2. `docs/architecture/robinhood-v3/10-api-reader.md`: replace "no statement of this reader has run against a server" with the
   route run: all 13 routes switched to database `robinhood`, 6 tokens x 12 routes + pulse + search all 200, except candles 503
   until `token_meta` has decimals, and funding 502 from the external Alchemy limit (same on the old schema). ClickHouse read
   times on a 4 vCPU node: 4 to 30 ms, busiest token TT1 108 ms, K5 298 ms (`bench_reads_rebuilt_small_node.tsv`). Comparison
   with pulse_evm (`compare_pulse_evm.txt`): all 8,292,024 keys present, side and token amounts equal, Pons quote = old + fee + tax.
3. `docs/architecture/robinhood-v3/05-ft1-test-results.md`: add a section "Rebuild from Blob on the corrected code (2026-11-25)"
   with the timings and checks from RESULTS.md sections 2, 3, 4 and 5 (tables, short).
4. `k8s/testing/evm/evm-lane.yaml`, evm-fold Deployment: add `ST_EVM_RPC_MAX_RPS: "5"` and `ST_EVM_FOLD_RPC_BATCH: "10"` with a
   comment (public RPC throttles; QuickNode HTTP refuses 20-block all-log windows with 413, so HTTP stays on the public RPC
   and QuickNode is the socket only). Make sure the liveness probe is `/livez` (a `/healthz` probe restarted the fold every few
   minutes while it was behind the head). Add `ST_EVM_FOLD_RAW_ALL_LOGS: "1"` (decision D2).
5. Same file, evm-enrich: the image-store env (`ST_IMAGE_STORE_PUT_BASE`, `ST_IMAGE_STORE_SAS`) points at the production image
   store. In this test manifest leave both out, with a comment saying why, so a test deploy cannot write to production storage.
6. Same file, redis StatefulSet and st-ws-server: add a comment that on ft-1 they were run on the `ft-1-evm` node for the live
   test. Do not change their node selectors.

## Done when
- One PR into `feat/hood-v3`, docs and YAML only. YAML still parses (`python3 -c "import yaml,sys;list(yaml.safe_load_all(open(sys.argv[1])))" k8s/testing/evm/evm-lane.yaml`).
- No secrets, no URLs with keys. Do not run CI (docs-only). Writing style: short plain sentences, tables, no em dashes, measured vs estimate labelled.
