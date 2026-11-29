# Base lane on the testing cluster (ft-1): runbook as actually done

| Field | Value |
|---|---|
| Purpose | Deploy and operate the Base (chain 8453) lane on ft-1 exactly as it was done on 2026-11-25 and 2026-11-26, so another engineer can repeat it |
| Summary | Create databases `base`, `base_raw`, `base_scratch` by hand; apply `migrations/clickhouse-base/*.sql` one file at a time (never `migrate.sh`); create three Secrets; render `base-lane.yaml` with the reduced D6-1 resources; run `base-fold` and `base-api`; seed pools with a checkpointed Job; check data with the queries in section 7; obey the stop rule |
| Status | COMPLETE for the state of 2026-11-26 17:00 IST. Redeploy steps (section 9) are written but not yet run |
| Owner session | closing documentation session (sub-session of the main orchestrator) |
| Last updated | 2026-11-26 |
| Sources | DECISIONS.md (D6-1 to D6-6), evidence/phase5/* (rendered manifests, migrate log, data checks, API probes, seed ranges), evidence/phase8/restart-test.txt, `k8s/testing/evm/{base-lane.yaml,base-seed-pools-job.yaml,migrate.sh,README.md}` and `docs/architecture/base-v3/runbook-testing.md` on `origin/feat/base-v3`, the data-check SQL files used on 2026-11-26 (copied into section 7), live read-only look at ft-1 on 2026-11-26 |
| Open questions | Which paid RPC replaces the free ones (ROLLOUT_PLAN)? Fold memory at head is not recorded |
| Next actions | Run section 9 (redeploy) after R09 and R10 merge; save the new data-check output as `evidence/phase5/data-checks-<date>.txt` |

Labels: MEASURED, ESTIMATE. Jargon: a window is a batch of 10 blocks the fold processes at once; the writer lease is a row in `base.checkpoints` that lets only one writer touch the database; a checkpoint is a stored position.

## 1. Facts and rules

| Item | Value |
|---|---|
| Cluster | AKS `staging`, resource group `trenchers-testing`, kubeconfig `~/.kube/hood-testing` (`export KUBECONFIG=~/.kube/hood-testing`) |
| Namespace and node | `ft-1`, one node `aks-ft1evm-*` (Standard_D4ps_v6, 15.5 GiB, autoscale off). ClickHouse pod `clickhouse-evm-0` (8 Gi limit) is shared with the Robinhood and BNB lanes |
| Our objects | Databases `base`, `base_raw`, `base_scratch`. Deployments `base-fold`, `base-api`, `base-enrich` (0 replicas), Service `base-api`, Job `base-seed-pools`. All labelled `app.kubernetes.io/part-of: base-lane` |
| Never touch | `robinhood`, `robinhood_raw`, `pulse_evm`, `bnb*`, any `evm-*` or `bnb-*` deployment |
| Image | `ghcr.io/trenchersai/solana-terminal/evm-indexer:<sha>` (fold, enrich, seed) and `.../evm-api:<sha>`. Tag in use on 2026-11-26 17:00: `acba4dc009930431da051f8900146ab5c02a966f` (GitHub run 45784697759). Earlier: `0529dc09...` (run 45709543611) |
| Build | On GitHub only. Never build locally. The shared clone `~/TrenchersAI/solana-terminal` is read with `git show origin/feat/base-v3:<path>`; never checkout, pull or stash it |
| Node memory | MEASURED 80 percent (12.3 GiB of 15.5 GiB) at 16:57 IST with every lane running |
| Stop rule (D6-1) | If node real memory is above 90 percent, or `clickhouse-evm-0` restarts, scale every `base-*` Deployment to 0 at once and write down why |

## 2. Databases and migrations, file by file

Why not `migrate.sh ft-1 base`: that script first applies the legacy `pulse_evm` migrations (0051 to 0197) into the shared `pulse_evm` database, which this program must not touch, and only then the Base folder. The repo runbook describes it as a no-op; it is not on a cluster that has not run it. Apply the Base files yourself.

```bash
export KUBECONFIG=~/.kube/hood-testing
ch() { kubectl -n ft-1 exec -i clickhouse-evm-0 -- sh -c \
  'clickhouse-client --user "$CLICKHOUSE_USER" --password "$CLICKHOUSE_PASSWORD" --multiquery'; }
# 1. databases
echo "CREATE DATABASE IF NOT EXISTS base; CREATE DATABASE IF NOT EXISTS base_raw; CREATE DATABASE IF NOT EXISTS base_scratch" | ch
# 2. migrations, in name order, read straight from the branch (no checkout)
REF=origin/feat/base-v3
for f in $(git -C ~/TrenchersAI/solana-terminal ls-tree --name-only $REF migrations/clickhouse-base/ | sort); do
  echo "== $(basename $f)"
  git -C ~/TrenchersAI/solana-terminal show $REF:$f | ch
done
# 3. check
echo "SELECT count() FROM system.tables WHERE database='base'" | ch      # 30 on 2026-11-26 (0001 to 0011)
echo "SELECT count() FROM base.quote_assets" | ch                        # 11
```

Every statement is `IF NOT EXISTS` or an idempotent `MODIFY`, so re-running is safe. Applied on ft-1: 0001 to 0011 (evidence/phase5/migrate-base-2026-11-26.log). The branch has 0012 (`trader_step` gains `unknown`, from R04) which is NOT applied on ft-1 as of 17:00 IST. Apply it before the next redeploy (section 9).

Rules: run on ClickHouse 25.3 (ft-1 is 25.3.8.10042, same as CI). Production is recorded as 24.8 (B-INH-09); test there before rollout.

## 3. Secrets and the RPC

Never print a value. Three Secrets in `ft-1`:

| Secret | Keys | How it was made | Used by |
|---|---|---|---|
| `base-fold-secrets` | `ST_EVM_FOLD_HTTP_URL` (required), `ST_EVM_FOLD_WSS_URL` (optional) | `kubectl -n ft-1 create secret generic base-fold-secrets --from-literal=ST_EVM_FOLD_HTTP_URL=<url>`. To change the URL later, delete and recreate the Secret, then restart the fold | `base-fold`, `base-enrich` |
| `base-api-clickhouse` | `CH_USER`, `CH_PASSWORD` | A copy of the existing writer Secret `evm-clickhouse` (D6-2; see below). Command below | `base-api` |
| `base-seed-rpc` | `url` | `kubectl -n ft-1 create secret generic base-seed-rpc --from-literal=url=https://base.drpc.org` | Job `base-seed-pools` |

Copy `evm-clickhouse` without printing it:

```bash
kubectl -n ft-1 get secret evm-clickhouse -o json | python3 -c '
import sys, json
d = json.load(sys.stdin)
print(json.dumps({"apiVersion": "v1", "kind": "Secret", "type": "Opaque",
                  "metadata": {"name": "base-api-clickhouse"}, "data": d["data"]}))' \
  | kubectl -n ft-1 apply -f -
```

Why shared credentials (D6-2): the `evm` ClickHouse user has no CREATE USER grant, and adding a read-only user needs a shared ClickHouse config change and a restart. A `base_ro` user is a production item. Also, a `readonly = 1` user would refuse the reader settings the API sends as URL parameters (B-P20-02), so production needs `readonly = 2`.

`base-blob` (Blob archive, endpoint, container, SAS) is only for backfill Jobs and was never created.

### RPC findings (MEASURED 2026-11-25 and 2026-11-26)

The fold needs JSON-RPC batches (`ST_EVM_FOLD_RPC_BATCH=5`; a batch of N counts as N toward `ST_EVM_RPC_MAX_RPS`) and `eth_getLogs`. The seed needs `eth_getLogs` over old ranges.

| Endpoint | Works | Does not work | Use |
|---|---|---|---|
| `https://base-mainnet.public.blastapi.io` | Batches and `getLogs` at head | `getLogs` range limit 10 blocks for old data | Live fold since 2026-11-26 11:13 IST. Gives about 3 blocks a second |
| `https://base.drpc.org` | `getLogs` with topics; archive ranges up to 100 blocks | Refuses JSON-RPC batches (0 of 5 answered); 429 at 5 calls a second on the seed | Seed Job only (2 calls a second, chunk 100) |
| `https://mainnet.base.org` | Blocks and receipts at 3.3 requests a second, 0 of 8,000 refused | `eth_getLogs` always HTTP 429 code -32011, even for one block | Not for the fold. Good for the reorg watch and for fetching fixtures |
| `https://base-rpc.publicnode.com` | HTTP and WSS; `getLogs` with an address filter, up to 50,000 blocks and 8 addresses; returns `blockTimestamp` and `transactionIndex` | `getLogs` without an address (error -32701); old ranges answer 403 "Archive requests require a personal token"; follows the head at only 1 to 2.5 blocks a second | Fixtures and short ranges |
| `https://1rpc.io/base` | `getLogs` with topics | 50-block range limit | Spare |
| Tenderly public | topic `getLogs` verified once | not tested further | Spare |
| `https://base.llamarpc.com` | none | HTTP 525 | Do not use |
| meowrpc | none | no `eth_getLogs` | Do not use |

Decision D6-3: the free lane lags the head. Correctness checks run on it; head lag and live latency are measured only with a paid RPC.

## 4. Render and apply `base-lane.yaml`

The file in the repo has placeholders `__NS__` and `__SHA__` and the Robinhood-sized resources. On ft-1 the resources were lowered by hand (D6-1) because the node is shared.

```bash
SHA=<image tag>            # e.g. acba4dc009930431da051f8900146ab5c02a966f
OUT=~/TrenchersAI/architect/base-schema-design/evidence/phase5/base-lane.ft-1.$SHA.yaml
git -C ~/TrenchersAI/solana-terminal show origin/feat/base-v3:k8s/testing/evm/base-lane.yaml \
 | sed -e 's/__NS__/ft-1/g' -e "s/__SHA__/$SHA/g" \
       -e 's/requests: { cpu: "500m", memory: 1Gi }/requests: { cpu: "100m", memory: 512Mi }/' \
       -e 's/limits:   { cpu: "2",    memory: 4Gi }/limits:   { cpu: "1",    memory: 1536Mi }/' \
       -e 's/requests: { cpu: "250m", memory: 512Mi }/requests: { cpu: "50m", memory: 256Mi }/' \
       -e 's/limits:   { cpu: "1",    memory: 1Gi }/limits:   { cpu: "500m", memory: 512Mi }/' > $OUT
grep -n 'memory:' $OUT         # fold 512Mi / 1536Mi, enrich 256Mi / 512Mi, api 256Mi / 512Mi
kubectl -n ft-1 apply -f $OUT
kubectl -n ft-1 rollout status deploy/base-fold deploy/base-api
```

Resources as run (D6-1):

| Deployment | Replicas | Requests | Limits | Port |
|---|---|---|---|---|
| `base-fold` (strategy Recreate, one writer) | 1 | 100m CPU, 512 Mi | 1 CPU, 1,536 Mi | 8794 (`/livez`, `/readyz`, `/metrics`) |
| `base-api` | 1 | 50m, 256 Mi | 500m, 512 Mi | 8796, Service port 80, no Ingress |
| `base-enrich` | 0 (keep at 0; it would share the public RPC) | 100m, 256 Mi | 500m, 512 Mi | 8795 |

Fold settings that matter (all in the manifest): `ST_EVM_CHAIN=base`, `ST_EVM_FOLD_DB=base`, `HOOD_RAW_DB=base_raw`, `ST_EVM_RPC_MAX_RPS=5`, `ST_EVM_FOLD_RPC_BATCH=5`, `ST_EVM_FOLD_RAW_ALL_LOGS=1` (writes every log; accepted for the test lane as CR-09, MEASURED 2.5 GiB a day of raw tables), `ST_EVM_FOLD_LIVE=0` (live push off). `base-api` serves 14 routes: `pulse,tokens,overview,holders,top-traders,dev-tokens,search,funding,balances,trades,candles,marks,status,board`, with `ST_EVM_READ_SETTINGS` capping a statement at 512 MiB.

The rendered copies that ran are in evidence/phase5/: `base-lane.ft-1.yaml` (tag 0529dc09, no `board` route) and `base-lane.ft-1.<acba4dc>.yaml` (current). Diff a new render against the last one; only the image tag should differ.

Known header mistake: the manifest header comment still says requests 600m and 1.25Gi. Ignore it.

## 5. Operate: start, stop, scale, look

```bash
export KUBECONFIG=~/.kube/hood-testing
# before scaling up: node memory (stop rule)
kubectl top node | grep ft1evm            # above 90 percent: do not start
# scale up
kubectl -n ft-1 scale deploy/base-fold deploy/base-api --replicas=1
# scale down (the data stays; never drop databases to stop)
kubectl -n ft-1 scale deploy/base-fold deploy/base-api deploy/base-enrich --replicas=0
# look
kubectl -n ft-1 get pods -l app.kubernetes.io/part-of=base-lane
kubectl -n ft-1 logs deploy/base-fold --tail=50      # lines "window committed window=... blocks=10 logs=... trades=..."
kubectl -n ft-1 get pod -l app=base-fold -o jsonpath='{.items[0].spec.containers[0].resources}'
```

| Signal | Healthy | Action |
|---|---|---|
| `window committed` lines advance | window start rises by 10 | none |
| HTTP 429 in the log | rare | lower `ST_EVM_RPC_MAX_RPS` in the manifest and re-apply, or change RPC |
| `/readyz` 503, pod 0/1 | normal when far behind head: it is behind, not broken. `/livez` stays 200 so the pod is not restarted | none |
| `the writer lease on database ... is held` | another writer (seed Job, old pod) is alive | scale the other writer to 0; a killed pod's lease runs out after 60 s, a restarted pod waits up to 125 s |
| `base_code_failures` counter rising | `eth_getCode` batches failing; R04 makes the window fail and retry | check the RPC |
| Head lag | `head - max(base.blocks.number)`; get the head with `eth_blockNumber` on `mainnet.base.org` | note it: 186,648 blocks on 2026-11-26 16:59 IST |

When the fold is far behind head, sizes: 3 blocks a second against 5 needed (MEASURED). It will not catch up on a free RPC.

Read-only checks used on 2026-11-26:

```bash
echo "SELECT min(number), max(number), count() FROM base.blocks" | ch
echo "SELECT count() FROM base.trades" | ch
echo "SELECT table, sum(rows) r, formatReadableSize(sum(bytes_on_disk)) s FROM system.parts WHERE database IN ('base','base_raw') AND active GROUP BY table ORDER BY sum(bytes_on_disk) DESC LIMIT 8" | ch
```

## 6. The pool seed Job and its checkpoint trick

Why: a fold started at the head knows no older pool, so it skips their swaps (1,114 v4 swaps, 1 `Initialize`, 0 trades in 1,080 blocks, MEASURED, B-DEP-02). `ST_EVM_FOLD_MODE=seed_pools` (P29) reads pool-creation events of 11 contracts and writes only `base.pools`. Sources: v4 PoolManager `0x498581ff...`, Uniswap v3 factory `0x33128a8f...`, v2 factory `0x8909dc15...`, Aerodrome v2 `0x420dd381...`, and the v3-style factories `0x5e7bb104...`, `0xf8f2eb49...`, `0xade65c38...`, `0x9cb22058...`, `0x0bfbcf9f...`, `0xc35dadb6...`, `0x70fe4a44...`. Full addresses are in the checkpoint SQL below.

Limits: free RPCs cap archive `eth_getLogs` at 10 to 100 blocks. A full-history seed is about 6.8 M calls (ESTIMATE), not feasible, so ft-1 seeds only recent hours (D6-4 to D6-6). The rest comes from the archive.

Steps as run:

1. Scale the fold to 0 (the seed and the fold cannot hold the writer lease together): `kubectl -n ft-1 scale deploy/base-fold --replicas=0`.
2. Pick the range. `until` is the first block NOT read. It must be the fold's first block, because pools created after the fold started are already seen by the fold (mistake B-CHK-03: the 6 h range 62,355,902 to 62,463,902 was after the fold's start 62,270,650, so it added only duplicates).
3. Render the Job from the branch file, then edit for free RPC limits (evidence/phase5/base-seed-pools-job.ft-1.6h.yaml is the one that ran):

```bash
git -C ~/TrenchersAI/solana-terminal show origin/feat/base-v3:k8s/testing/evm/base-seed-pools-job.yaml \
 | sed -e 's/__NS__/ft-1/g' -e "s/__SHA__/$SHA/g" -e 's/__UNTIL__/62463902/g' \
       -e 's/ST_EVM_SEED_CHUNK, value: "10000"/ST_EVM_SEED_CHUNK, value: "100"/' \
       -e 's/ST_EVM_RPC_MAX_RPS, value: "5"/ST_EVM_RPC_MAX_RPS, value: "2"/' \
       -e 's/backoffLimit: 3/backoffLimit: 200/' > /tmp/base-seed.yaml
kubectl -n ft-1 apply -f /tmp/base-seed.yaml
```

Chunk 100 fits drpc's 100-block limit; 2 calls a second and `backoffLimit: 200` (with `restartPolicy: OnFailure`) let it ride out 429 restarts. The Job reads its RPC from Secret `base-seed-rpc`, key `url`.

4. Checkpoint trick: the Job normally starts at each source's deployment block. To start near the head, insert one `checkpoints` row per source lane `seed_pools:<address>` set to `from - 1` BEFORE the Job starts. The Job resumes after the last checkpoint. Example for a 6 h window (from 62,355,902; the file used was `seed_ckpt6h.sql`):

```sql
INSERT INTO base.checkpoints (lane, seq, block_number, block_hash, fork_epoch, written_at) VALUES
('seed_pools:498581ff718922c3f8e6a244956af099b2652b2b', 62355901, 62355901, unhex(repeat('00',32)), 0, now64(3)),
('seed_pools:33128a8fc17869897dce68ed026d694621f6fdfd', 62355901, 62355901, unhex(repeat('00',32)), 0, now64(3)),
('seed_pools:8909dc15e40173ff4699343b6eb8132c65e18ec6', 62355901, 62355901, unhex(repeat('00',32)), 0, now64(3)),
('seed_pools:420dd381b31aef6683db6b902084cb0ffece40da', 62355901, 62355901, unhex(repeat('00',32)), 0, now64(3)),
('seed_pools:5e7bb104d84c7cb9b682aac2f3d509f5f406809a', 62355901, 62355901, unhex(repeat('00',32)), 0, now64(3)),
('seed_pools:f8f2eb4940cfe7d13603dddd87f123820fc061ef', 62355901, 62355901, unhex(repeat('00',32)), 0, now64(3)),
('seed_pools:ade65c38cd4849adba595a4323a8c7ddfe89716a', 62355901, 62355901, unhex(repeat('00',32)), 0, now64(3)),
('seed_pools:9cb220581b91b0c83223012fe69688b92ad07a76', 62355901, 62355901, unhex(repeat('00',32)), 0, now64(3)),
('seed_pools:0bfbcf9fa4f9c56b0f40a671ad40e0805a091865', 62355901, 62355901, unhex(repeat('00',32)), 0, now64(3)),
('seed_pools:c35dadb65012ec5796536bd9864ed8773abc74c4', 62355901, 62355901, unhex(repeat('00',32)), 0, now64(3)),
('seed_pools:70fe4a44ea505cfa3a57b95cf2862d4fd5f0f687', 62355901, 62355901, unhex(repeat('00',32)), 0, now64(3));
```

A 24 h range used from 62,031,902 (checkpoint 62,031,901) with `until` 62,463,902 (evidence/phase5/seed-range.txt: `62463902 62031902`, `62463902 62355902 (6h)`).

5. Watch: `kubectl -n ft-1 logs -f job/base-seed-pools`. Rate seen: about 0.6 calls a second on drpc, 6 rate-limit restarts, 74,500 v4 blocks in 21 minutes (MEASURED). The v4 PoolManager source matters most (all Base launchpads launch on v4); D6-6 says stop when it completes, then restart the fold. The other 10 sources resume from their checkpoints later.
6. Restart the fold after the seed: `kubectl -n ft-1 scale deploy/base-fold --replicas=1`. It boots with the seeded pools. Re-running the Job adds nothing (insert token `seed_pools:<address>:<from>-<to>` plus the table engine).

## 7. API routes and data check queries

### API

`kubectl -n ft-1 port-forward svc/base-api 8796:80` then `curl localhost:8796/healthz`. All Base routes are under `/base/`:

| Route | Meaning |
|---|---|
| `/healthz` | liveness |
| `/base/board` | trenches board (v3 reader since P30) |
| `/base/pulse` | pulse feed |
| `/base/search?q=<text>` | token search (prefix of at least 2 letters, or an address) |
| `/base/tokens/<0xtoken>` and `/trades` | token page and recent trades |
| `/base/terminal/<0xtoken>/{candles,holders,top-traders,overview,status,marks,early-buyers,dev-tokens}` | terminal panels |

Probe set of 2026-11-26 (evidence/phase5/api-routes-2026-11-26.txt), using WETH `0x4200000000000000000000000000000000000006`, which is a quote asset and has no traded-token page, as the sample address: board 502 (fixed since), pulse 200, search 200, tokens 404 (`no visible trades for that token`), trades 200 `[]`, candles 200, holders 200 with `count: null`, top-traders 200, overview 404, status 200 (`adoption: unseen`), marks 200, early-buyers 200, dev-tokens 404. A 404 or null for an unseen token is correct (unknown is not zero). Answers take about 0.6 s through the port-forward; most of that is the tunnel (`/healthz` takes 0.59 s too), so these times prove nothing about read cost.

### Data checks (run each statement through `ch`; tables are in database `base`)

These are the statements used on 2026-11-26 (the evidence file holds the results, not the SQL).

```sql
-- C1 trades stored equal decoded; C1b no duplicate keys
SELECT 'C1' c, (SELECT count() FROM base.trades) stored, (SELECT sum(rows) FROM base.ingest_log WHERE table_name='trades') logged;
SELECT 'C1b' c, count() FROM (SELECT block_number, log_index, count() n FROM base.trades GROUP BY 1,2 HAVING n>1);
-- C2 bars and trader totals carry the trade count (expect three equal numbers)
SELECT 'C2' c, (SELECT sum(trades) FROM base.candles_1m) bars, (SELECT count() FROM base.trades) trades;
SELECT 'C2b' c, (SELECT sum(buys+sells) FROM base.token_trader_stats) ts, (SELECT count() FROM base.trades) trades;
-- C3 token state equals recount (expect 0; also C3b expect 0)
SELECT 'C3' c, count() FROM (SELECT s.token, s.st, r.n FROM (SELECT token, argMax(trades,version) st FROM base.token_state GROUP BY token) s LEFT JOIN (SELECT token, count() n FROM base.trades GROUP BY token) r ON s.token=r.token WHERE s.st != ifNull(r.n,0));
SELECT 'C3b' c, count() FROM (SELECT DISTINCT token FROM base.trades) t LEFT ANTI JOIN (SELECT DISTINCT token FROM base.token_state) s ON t.token=s.token;
-- C3 detail, which tokens differ
SELECT 'C3 detail' c, hex(s.token), s.st, r.n, s.ab FROM (SELECT token, argMax(trades,version) st, argMax(as_of_block,version) ab FROM base.token_state GROUP BY token) s LEFT JOIN (SELECT token, count() n FROM base.trades GROUP BY token) r ON s.token=r.token WHERE s.st != ifNull(r.n,0);
-- C5 every launchpad token has a launch event (expect empty). The naive check on tokens.launchpad != '' also counts pool tokens registered at first trade; use asset_kind
SELECT 'C5' c, groupArray((launchpad, n)) FROM (SELECT t.launchpad, count() n FROM (SELECT token, launchpad, asset_kind FROM base.tokens FINAL) t LEFT ANTI JOIN (SELECT DISTINCT token FROM base.token_events WHERE kind='launch') e ON t.token=e.token WHERE t.asset_kind = 'launchpad_token' GROUP BY t.launchpad);
SELECT 'C5b' c, groupArray((launchpad, n)) FROM (SELECT launchpad, count() n FROM base.tokens FINAL GROUP BY launchpad);
-- C6 trader steps and zero trader (expect zero_trader = 0)
SELECT 'C6' c, countIf(trader = unhex(repeat('00',20))) zero_trader, countIf(trader_step='unknown') unknown FROM base.trades;
SELECT 'C6b' c, groupArray((trader_step, n)) FROM (SELECT trader_step, count() n FROM base.trades GROUP BY 1);
-- C7 unknown USD stored as NULL, never zero (expect bad = 0)
SELECT 'C7' c, countIf(usd_source='none' AND usd_per_quote_raw IS NOT NULL) bad, countIf(usd_source='none') unpriced, count() total FROM base.trades;
-- C8 blocks contiguous and once (expect n = u = span)
SELECT 'C8' c, count() n, uniqExact(number) u, min(number) lo, max(number) hi, max(number)-min(number)+1 span FROM base.blocks;
```

Holder check C4 (expect 0 differing). It excludes the pool contracts, the PoolManager, hooks, the curve, the token itself and the Flap Portal. The Flap Portal literal must be cast to FixedString(20) with `toFixedString`, otherwise the `NOT IN` never matches (this produced the false count of 49 on 2026-11-26):

```sql
WITH excl AS (
  SELECT token, hooks AS a FROM base.pools_by_token
  UNION ALL SELECT token, toFixedString(unhex('498581ff718922c3f8e6a244956af099b2652b2b'),20) FROM base.pools_by_token
  UNION ALL SELECT token, curve FROM base.tokens FINAL WHERE curve != unhex(repeat('00',20))
  UNION ALL SELECT token, token FROM base.tokens FINAL
  UNION ALL SELECT token, toFixedString(unhex('0000bc1c4fd15dd79029af8f5d77d68ae4490000'),20) FROM base.tokens FINAL),
st AS (SELECT token, argMax(holders,version) h, argMax(balances_known,version) bk FROM base.token_state GROUP BY token HAVING bk=1),
pos AS (SELECT token, holder FROM (SELECT token, holder, sum(delta_raw) bal FROM base.balances GROUP BY token, holder) WHERE bal>0 AND (token, holder) NOT IN (SELECT token, a FROM excl)),
cnt AS (SELECT token, count() p FROM pos GROUP BY token)
SELECT 'C4' c, countIf(st.h != ifNull(cnt.p,0)) differing, count() tokens FROM st LEFT JOIN cnt ON st.token=cnt.token;
```

Only tokens with `balances_known = 1` are checked (158 of 204 on 2026-11-26). Launch-known tokens only.

Router-as-trader check C6c (replaces the vacuous one of 2026-11-26). WRITTEN FROM THE 0001 COLUMN LIST AND NOT YET RUN: a trader equal to the transaction's `to` address, when the sender is a different address, means a contract or router was stored as the trader. Expect a small number, each one explained (a user who calls their own smart wallet is the legitimate case). Run it, look at the rows, and write the result next to C6:

```sql
SELECT 'C6c' c, count() trader_is_tx_to FROM base.trades t
INNER JOIN base.raw_transactions x ON x.block_number = t.block_number AND x.tx_hash = t.tx_hash
WHERE t.trader = x.to_addr AND x.to_addr != x.from_addr;
```

Results of 2026-11-26 (34,100 blocks): see FINAL_REPORT.md section 4. Compare with the chain too: pick 3 blocks, fetch `eth_getBlockReceipts` from `mainnet.base.org`, count Swap logs of known pools, and compare with `count() FROM base.trades WHERE block_number = <n>`. This RPC recount has NOT been done.

## 8. Restart test and reorg watch

Restart test (done 2026-11-26 16:53 to 16:56 IST, evidence/phase8/restart-test.txt):

```bash
echo "<rt.sql>" | ch        # blocks, uniq, lo, hi, span; trades, logged, dups; blocks seen twice
kubectl -n ft-1 delete pod <base-fold pod> --grace-period=0 --force     # kill by NAME, mid-window
# wait for the new pod; read the log for: "the window in doubt has no raw_logs stored ... folding it as a normal window"
# run the same three statements again
```

Statements (`rt.sql`):

```sql
SELECT count() blocks, uniqExact(number) uniq, min(number) lo, max(number) hi, max(number)-min(number)+1 span FROM base.blocks;
SELECT count() trades, (SELECT sum(rows) FROM base.ingest_log WHERE table_name='trades') logged, (SELECT count() FROM (SELECT block_number, log_index, count() n FROM base.trades GROUP BY 1,2 HAVING n>1)) dups FROM base.trades;
SELECT count() FROM (SELECT number, count() n FROM base.blocks GROUP BY number HAVING n>1);
```

Pass: blocks equal unique equal span; dups 0; trades equal logged after the restart. Result: before 52,940 blocks and 5,464 trades (5,463 logged); after 53,260 blocks and 5,515 trades (5,515 logged); 0 duplicates; contiguous.

Reorg watch (BR-07): `evidence/phase8/reorg_watch.py`, stdlib Python, read-only, polls `mainnet.base.org` every 2 s, rechecks each block hash after 30 s, 5 min and 30 min, and writes a line to `reorg_watch.jsonl` for every replaced block and a progress line every 10 minutes. Started 2026-11-26 16:53 IST for 21,600 s (6 h). Start it again with `cd evidence/phase8 && nohup python3 -I reorg_watch.py 21600 reorg_watch.jsonl > reorg_watch.out 2>&1 &` and note the PID. Stop it by PID.

## 9. Redeploy (not yet run; pending R09, R10)

1. Wait for the green integration build on the branch tip (both schemas, real ClickHouse, and the Base-profile step). Find the image-build run and its tag (`orchestration/image_ready.json` holds the last one).
2. Scale the lane to 0 (section 5). Apply migration 0012 (section 2 loop; it is idempotent). Check `SELECT type FROM system.columns WHERE database='base' AND table='trades' AND name='trader_step'` now lists `'unknown' = 5`. On 2026-11-26 17:00 it listed only 0 to 4 while the deployed image contains R04, which can write step 5.
3. Render with the new tag (section 4), diff against the last render (only the tag should differ), apply.
4. Scale up after the memory check. Read the log for the restart-guard line and windows advancing.
5. Re-run section 7 on a fresh span. Expect C3 and C4 to pass for the two Clanker tokens (0xE8BD18689F0DF66D32CB0DCBACB1791703B75B07 and 0x1BA451DE47EE9EA4FB47355AA3295CDA7DB56B07, their state rows are as of blocks 62,286,859 and 62,288,739) and C6c to be explained. Probe all 14 routes. Save the output as `evidence/phase5/data-checks-<date>.txt` and update FINAL_REPORT.md section 8.

## 10. Mistakes recorded (do not repeat)

| # | What happened | Rule |
|---|---|---|
| 1 | `pkill -f <text>` from a command that contains the same text kills your own shell (PROMPT.md section 7) | Kill by PID or pod name. The reorg watch PID is in `evidence/phase8/reorg_watch.pid` |
| 2 | `CREATE USER base_ro IDENTIFIED BY '<generated>'` failed (the evm user has no grant) and ClickHouse echoed the generated password in the error. The user was never created and the Secret holding the password was deleted, so it grants nothing (D6-2) | Never put a secret in a statement text. Use shared credentials on ft-1; a real read-only user is a production step done with an admin |
| 3 | The repo runbook says `migrate.sh ft-1 base`; it also applies legacy files to shared `pulse_evm` | Apply the Base folder file by file (section 2) |
| 4 | RPC choices: `mainnet.base.org` refuses `getLogs` (429); `base.drpc.org` refuses batches; publicnode needs a token for old ranges. The lane was paused at night with the result after the switch to drpc unobserved | Check the RPC table (section 3) first; observe the first windows after any RPC change |
| 5 | Seed range placed after the fold's first block (B-CHK-03) | `until` is the fold's first block |
| 6 | The seed on drpc failed at 5 calls a second (429 at chunk 71) | 2 calls a second, chunk 100, `backoffLimit` 200 |
| 7 | Data-check queries: a `NOT IN` against an `unhex(...)` literal never matched a FixedString column (false 49 differing holders); a router check built with `AND 0` was always 0; a column name `pool_contract` does not exist in `pools_by_token`; a syntax error from a stray `FROM` | Use `toFixedString(unhex(..),20)`; print an expected non-zero control; read column names from `system.columns` |
| 8 | Fix agents reported done without seeing the task CI result (FIX2, FIX4) and one merged on task CI while the real ClickHouse gate was red | A change counts only when the real ClickHouse gate is green on its head (D5-3) |
| 9 | Node request memory at 91 percent when the lane was first added; limits sum above allocatable | Reduced resources (section 4), stop rule (section 1) |
| 10 | The deployed image did not get migration 0012 | Apply migrations before the image (section 9 step 2) |
