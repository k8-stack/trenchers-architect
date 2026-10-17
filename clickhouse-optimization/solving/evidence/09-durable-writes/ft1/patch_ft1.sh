#!/usr/bin/env bash
# Re-apply the e2e configuration on ft-1 after a tenant deploy (the deploy
# re-renders the manifests): extras off, paid RPC and backfill off, 25% tee at
# the prod indexer's current pod IP, durable write log ON with its PVC.
set -e
K="kubectl --context trenchers-testing -n ft-1"
$K scale deploy st-botd st-ai st-ws-server st-api evm-api evm-indexer grafana --replicas=0
IP=$(kubectl --context franktrench-production-admin -n trenchers get pods -l app=st-indexerd -o jsonpath='{.items[0].status.podIP}')
$K patch cm indexer-ingest --type merge -p "{\"data\":{\"ST_TEE_ENDPOINT\":\"http://$IP:50052\"}}"
$K set env deploy/st-indexerd ST_PAID_RPC=off TRADE_BACKFILL_ENABLED=0 ST_TEE_SAMPLE_BPS=2500 CH_DURABLE_LOG=1 CH_DURABLE_LOG_DIR=/var/lib/st-indexerd/chlog CH_DURABLE_LOG_MAX_BYTES=12884901888
if ! $K get deploy st-indexerd -o jsonpath='{.spec.template.spec.volumes[*].name}' | grep -qw chlog; then
  $K patch deploy st-indexerd --type json -p '[{"op":"add","path":"/spec/template/spec/volumes/-","value":{"name":"chlog","persistentVolumeClaim":{"claimName":"st-indexerd-chlog"}}},{"op":"add","path":"/spec/template/spec/containers/0/volumeMounts","value":[{"name":"chlog","mountPath":"/var/lib/st-indexerd/chlog"}]}]'
fi
$K rollout status deploy/st-indexerd --timeout=900s
