#!/usr/bin/env bash
# Autoscaling GitHub Actions runners (ARC) on AKS, Prakhar's Azure subscription, UAE North.
# Runner pods are ephemeral (one job, then deleted); the runners node pool scales 0..MAX_NODES.
#
#   ci-arc-setup.sh aks              # AKS cluster (free tier) + 1 x D2ps_v6 system node
#   ci-arc-setup.sh pool             # runners pool: E4ps_v6, autoscale 0..MAX_NODES, tainted
#   ci-arc-setup.sh image            # build + push the runner image to ACR (arm64)
#   ci-arc-setup.sh controller       # ARC controller (arc-systems)
#   ci-arc-setup.sh secret APP_ID INSTALLATION_ID KEY.pem   # GitHub App credentials
#   ci-arc-setup.sh scaleset         # scale set trenchers-arm64-k8s (arc-runners)
#   ci-arc-setup.sh max N            # change the node cap (pool max-count + maxRunners)
#   ci-arc-setup.sh cache            # Blob storage for sccache + nextest archives, k8s secret ci-cache
#   ci-arc-setup.sh lightpool        # light pool: 1 x D2ps_v6, tainted ci=light
#   ci-arc-setup.sh light            # scale set trenchers-arm64-light (small pods, no docker, 2 warm)
#
# See ci-runners-arc.md.
set -euo pipefail

export AZURE_CONFIG_DIR=/home/anand/.azure-prakhar
LOC=uaenorth
RG=trenchers-ci
AKS=trenchers-ci-aks
ACR=trenchersci
MAX_NODES=${MAX_NODES:-2}   # 2026-10-29: credit budget cap (was 11)
ARC_VERSION=${ARC_VERSION:-0.15.0}
STORAGE=${STORAGE:-trenchersciblob}
RUNNER_VERSION=${RUNNER_VERSION:-2.338.0}
DIR=$(cd "$(dirname "$0")" && pwd)/ci-arc
CHARTS=oci://ghcr.io/actions/actions-runner-controller-charts

creds() { az aks get-credentials -g $RG -n $AKS --overwrite-existing --file "$DIR/kubeconfig" >/dev/null; export KUBECONFIG=$DIR/kubeconfig; }

aks() {
  az aks create -g $RG -n $AKS -l $LOC \
    --tier free --kubernetes-version 1.34 \
    --nodepool-name system --node-count 1 --node-vm-size Standard_D2ps_v6 \
    --node-osdisk-type Managed --node-osdisk-size 64 \
    --network-plugin azure --network-plugin-mode overlay \
    --enable-managed-identity --attach-acr $ACR \
    --auto-upgrade-channel patch --node-os-upgrade-channel NodeImage \
    --cluster-autoscaler-profile scale-down-unneeded-time=5m scale-down-delay-after-add=2m skip-nodes-with-local-storage=false \
    --generate-ssh-keys -o table
}

pool() {
  az aks nodepool add -g $RG --cluster-name $AKS -n runners \
    --node-vm-size Standard_E4ps_v6 --mode User \
    --node-osdisk-type Managed --node-osdisk-size 128 \
    --enable-cluster-autoscaler --min-count 0 --max-count $MAX_NODES --node-count 0 \
    --node-taints ci=runner:NoSchedule --labels pool=runners -o table
}

image() {
  az acr build -r $ACR --platform linux/arm64 \
    --build-arg RUNNER_VERSION=$RUNNER_VERSION \
    -t actions-runner:$RUNNER_VERSION "$DIR"
}

controller() {
  creds
  helm upgrade --install arc $CHARTS/gha-runner-scale-set-controller --version $ARC_VERSION \
    -n arc-systems --create-namespace --wait
}

secret() {
  local APP_ID=$1 INSTALLATION_ID=$2 KEY=$3
  creds
  kubectl create namespace arc-runners --dry-run=client -o yaml | kubectl apply -f -
  kubectl -n arc-runners create secret generic arc-github-app \
    --from-literal=github_app_id="$APP_ID" \
    --from-literal=github_app_installation_id="$INSTALLATION_ID" \
    --from-file=github_app_private_key="$KEY" \
    --dry-run=client -o yaml | kubectl apply -f -
}

scaleset() {
  creds
  sed "s/RUNNER_TAG/$RUNNER_VERSION/; s/^maxRunners: .*/maxRunners: $MAX_NODES   # = runners node pool max-count/" \
    "$DIR/scale-set-values.yaml" > "$DIR/.values.rendered.yaml"
  helm upgrade --install trenchers-arm64-k8s $CHARTS/gha-runner-scale-set --version $ARC_VERSION \
    -n arc-runners --create-namespace -f "$DIR/.values.rendered.yaml" --wait
}

max() {
  MAX_NODES=$1
  az aks nodepool update -g $RG --cluster-name $AKS -n runners --update-cluster-autoscaler --min-count 0 --max-count $MAX_NODES -o none
  scaleset
}

# One storage account, CI scratch only: nothing in it outlives the lifecycle rules.
#   sccache       compile cache shared by every heavy job; blobs unread for 14 days are deleted
#   ci-artifacts  nextest archives handed from test-build to the shards; deleted after 1 day
# Heavy runner pods get the credentials from secret ci-cache (envFrom, optional), so any job on
# that pool can write here. Accepted: it is a cache, never a release input (build-images.yml
# builds the images without it).
cache() {
  az storage account create -g $RG -n $STORAGE -l $LOC --sku Standard_LRS --kind StorageV2 \
    --min-tls-version TLS1_2 --allow-blob-public-access false -o none
  az storage account blob-service-properties update -g $RG -n $STORAGE --enable-last-access-tracking true -o none
  local KEY CONN EXP SAS
  KEY=$(az storage account keys list -g $RG -n $STORAGE --query '[0].value' -o tsv)
  for c in sccache ci-artifacts; do
    az storage container create --account-name $STORAGE --account-key "$KEY" -n $c -o none
  done
  az storage account management-policy create -g $RG --account-name $STORAGE -o none --policy '{"rules":[
    {"name":"sccache-14d","enabled":true,"type":"Lifecycle","definition":{
      "filters":{"blobTypes":["blockBlob"],"prefixMatch":["sccache/"]},
      "actions":{"baseBlob":{"delete":{"daysAfterLastAccessTimeGreaterThan":14}}}}},
    {"name":"ci-artifacts-1d","enabled":true,"type":"Lifecycle","definition":{
      "filters":{"blobTypes":["blockBlob"],"prefixMatch":["ci-artifacts/"]},
      "actions":{"baseBlob":{"delete":{"daysAfterModificationGreaterThan":1}}}}}]}'
  CONN=$(az storage account show-connection-string -g $RG -n $STORAGE -o tsv)
  EXP=$(date -u -d '+1 year' +%Y-%m-%dT%H:%MZ)
  SAS=$(az storage container generate-sas --account-name $STORAGE --account-key "$KEY" -n ci-artifacts \
    --permissions racwl --expiry "$EXP" --https-only -o tsv)
  creds
  kubectl -n arc-runners create secret generic ci-cache \
    --from-literal=SCCACHE_AZURE_CONNECTION_STRING="$CONN" \
    --from-literal=SCCACHE_AZURE_BLOB_CONTAINER=sccache \
    --from-literal=CI_BLOB_URL="https://$STORAGE.blob.core.windows.net/ci-artifacts" \
    --from-literal=CI_BLOB_SAS="$SAS" \
    --dry-run=client -o yaml | kubectl apply -f -
  echo "ci-artifacts SAS expires $EXP: rerun 'cache' before then (it is idempotent)."
}

lightpool() {
  az aks nodepool add -g $RG --cluster-name $AKS -n light \
    --node-vm-size Standard_D2ps_v6 --mode User \
    --node-osdisk-type Managed --node-osdisk-size 64 \
    --enable-cluster-autoscaler --min-count 1 --max-count 1 --node-count 1 \
    --node-taints ci=light:NoSchedule --labels pool=light -o table
}

light() {
  creds
  sed "s/RUNNER_TAG/$RUNNER_VERSION/" "$DIR/light-set-values.yaml" > "$DIR/.light.rendered.yaml"
  helm upgrade --install trenchers-arm64-light $CHARTS/gha-runner-scale-set --version $ARC_VERSION \
    -n arc-runners --create-namespace -f "$DIR/.light.rendered.yaml" --wait
}

case "${1:-}" in
  aks|pool|image|controller|scaleset|cache|lightpool|light) "$1" ;;
  secret|max) c=$1; shift; $c "$@" ;;
  *) sed -n '2,17p' "$0"; exit 1 ;;
esac
