# P1 · Backups and restore drill

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** IN PROGRESS (Azure half done; secrets PR #2962 was closed unmerged, so the sidecar secrets are still unset, checked 2026-10-03 with no `ch-backup-api-auth` secret in `trenchers` or `monitoring`; `clickhouse-0` still runs 1 container, no backup sidecar; secrets, rollout and drill are hand steps)
**Evidence folder:** `evidence/2026-10-01-P1/` (commands and outputs below are the evidence; all read-only checks reproducible)

## 1. What it is
Make production ClickHouse recoverable: nightly incremental + daily full backups of every `pulse`/`ops` table to Azure Blob `trenchchcold/ch-backups` via the Altinity `clickhouse-backup` sidecar; Blob soft delete + versioning so a wrong delete is recoverable; a weekly disk snapshot; and a restore drill that proves the whole chain. Design and runbook already exist and are merged: `solana-terminal/docs/architecture/clickhouse-backup-restore.md` (TRE-4220, PR #2527) and the sidecar/PDB/ServiceMonitor in `k8s/frankfurt/data/clickhouse.yaml`; alert rules in `k8s/frankfurt/monitoring/monitoring-alerts-backup.yaml`. None of it had been applied to prod. **This unit is execution of that design, not new design.**

## 2. Current state (2026-10-01 06:50 UTC, before this unit)
| Item | State | Evidence |
|---|---|---|
| backups | none; sidecar not in the running pod (1 container); RPO 65 d hot (snapshot `ch-pre-949-20260727`, 128 GiB), infinite for the 138 GiB Blob-resident trades | `infra.md` §6 of the 09-30 verification; `az` below |
| `ch-backups` container | absent (`az storage container list` → `ch-cold` only) | az 06:52 UTC |
| Blob protection | `deleteRetentionPolicy.enabled=false`, `containerDeleteRetentionPolicy=null`, `isVersioningEnabled=null` | `az storage account blob-service-properties show` 06:52 UTC |
| secrets | `AZURE_BLOB_ACCOUNT`/`AZURE_BLOB_KEY`/`CLICKHOUSE_PASSWORD` present in `secrets.enc.yaml`; `CH_BACKUP_API_USER/PASSWORD` absent; `ch-backup-api-auth` absent from `monitoring-secrets.enc.yaml` | key names grep on `origin/main` |
| alert rules | the 6 `trenchers.clickhouse.backup` rules ARE loaded in Prometheus (`prometheus_rule_group_rules` = 6); `up{endpoint="backup-metrics"}` has no series (nothing to scrape yet) | prom_query 07:13 UTC |
| disk snapshots | `ch-snap-fra` (2026-06-15, 32 GiB), `ch-pre-949-20260727` (128 GiB) | az rest snapshots list |

## 3. Best possible
RPO 1 h (hourly incremental), full daily, 180 remote recovery points (~7.5 days), both hot parts (`backup/`) and cold object-disk parts (`object_disks/`) in the backup, soft-delete + versioning on the account so neither a wrong `DROP` nor a wrong blob delete is final for 14 days, a restore drill logged with its RTO, weekly disk snapshots as the second line. That is what the merged design specifies; nothing better is available without a replica (unit 24).

## 4. The change

### 4a. Done by the agent on 2026-10-01 (Azure, online, no restart, reversible)
```
07:12 UTC  az storage container create --name ch-backups --account-name trenchchcold --auth-mode login            → created: true
07:12 UTC  az storage account blob-service-properties update --account-name trenchchcold -g franktrench-production \
             --enable-delete-retention true --delete-retention-days 14 \
             --enable-container-delete-retention true --container-delete-retention-days 14 --enable-versioning true
           verify: softDelete enabled=true days=14; containerSoftDelete enabled=true days=14; versioning=true
07:14 UTC  snapshot ch-pre-p1-20261001 (incremental, Standard_LRS, provisioningState Succeeded at 07:30 UTC) of disk clickhouse-data-restored (512 GiB) in
           MC_franktrench-production_franktrench-production_germanywestcentral via az rest (api-version 2025-01-02; the
           az CLI's compute extension sends 2025-01-02 for disks and fails on this subscription for `az disk/snapshot` verbs)
07:2x UTC  secrets: branch chore/ch-backup-api-secrets off origin/dev; scripts/sops/set-prod.sh CH_BACKUP_API_USER=chbackup,
           CH_BACKUP_API_PASSWORD=<openssl rand -base64 32>; second document Secret/ch-backup-api-auth (monitoring) appended to
           monitoring-secrets.enc.yaml with the same values; verified by hash (identical), dry-run apply OK → PR to dev (PR #2962 opened then CLOSED unmerged on request: program is in discussion mode; the SOPS steps are re-run by hand at execution time)
```
Rollback of 4a: `az storage account blob-service-properties update ... --enable-versioning false --enable-delete-retention false --enable-container-delete-retention false`; `az storage container delete --name ch-backups`; delete the snapshot; close the PR. None of it affects ClickHouse.

### 4b. Hand steps for Anand (in this order; the agent cannot run kubectl on prod)
1. Merge the secrets PR into `dev`, promote `dev → main`; `deploy-frankfurt.yml` applies both files. Verify:
   `kubectl -n trenchers get secret trenchers-secrets -o json | jq -r '.data | keys[]' | grep CH_BACKUP` (2 keys) and `kubectl -n monitoring get secret ch-backup-api-auth`.
2. Rollout (runbook §5), quiet hour, ~30-60 s ClickHouse blip; the indexer drops rows after ~25 s of unavailability until unit 10, so expect one gap-heal:
   ```
   kubectl describe node -l workload=clickhouse | grep -A6 Allocatable
   kubectl -n trenchers delete statefulset clickhouse --cascade=orphan
   kubectl apply -f k8s/frankfurt/data/clickhouse.yaml
   kubectl -n trenchers delete pod clickhouse-0
   kubectl -n trenchers get pod clickhouse-0 -w            # expect 2/2 within ~1 min
   kubectl -n trenchers get pdb clickhouse
   ```
   If the sidecar crash-loops: remove the `clickhouse-backup` container from the StatefulSet and re-roll; ClickHouse availability outranks backups.
3. First backup (starts immediately on an empty `ch-backups`; expensive first cycle, upload capped at 20 MB/s):
   ```
   CB="-u chbackup:<password from sops --decrypt k8s/frankfurt/secrets/secrets.enc.yaml>"
   kubectl -n trenchers exec clickhouse-0 -c clickhouse-backup -- curl -s $CB localhost:7171/backup/status
   kubectl -n trenchers exec clickhouse-0 -c clickhouse-backup -- curl -s $CB localhost:7171/backup/list/remote
   ```
4. Tell the agent when step 2 is done; the agent runs the acceptance checks (§5 below).
5. Restore drill into staging (runbook §7): temporary `clickhouse-backup-drill` container on `staging/clickhouse-0` (server mode, no `--watch`), download + `restore?rm=1` of the newest full backup, verify counts, record timings in the runbook's drill log, remove the container.

## 5. Measured after (filled as steps complete)
| Measure | Before | After | Source / when |
|---|---|---|---|
| `ch-backups` container | absent | present | az, 2026-10-01 07:12 UTC |
| blob soft delete / container soft delete / versioning | off / off / off | 14 d / 14 d / on | az, 07:12 UTC |
| disk snapshot younger than 7 d | none (last 07-27) | `ch-pre-p1-20261001` | az rest, 07:14 UTC |
| `CH_BACKUP_API_*` in prod secret | absent | PR open | after merge + deploy |
| sidecar running (2/2) | no | | after 4b.2 |
| `clickhouse_backup_last_create_remote_finish` > 0 | no series | | after 4b.3 |
| `ch-backups` prefixes = `backup`, `object_disks` | n/a | | agent: `az storage blob list --container-name ch-backups --account-name trenchchcold --auth-mode login --query "[].name" -o tsv \| cut -d/ -f1 \| sort -u` |
| `up{endpoint="backup-metrics"} == 1`; `ClickHouseBackupNeverSucceeded` not firing after 3 h | no series | | prom_query |
| restore drill: download min / restore min / rows equal | never | | runbook §7 drill log |
| RPO | 65 d | 1 h | |

## 6. Verdict
IN PROGRESS. DONE requires: sidecar 2/2, first full backup with both prefixes, metrics scraped, restore drill passed and logged, weekly snapshot scheduled (agent: `az rest` weekly via a cron on the ops box, or Azure Backup vault — decide in unit 24 context; until then a manual snapshot before every unit that touches a table).

## 7. Final document update
`final-production-clickhouse.md` §K (Operations → Backups) will be marked LIVE with the drill numbers when §6 is DONE; changelog line added at that point.
