#!/usr/bin/env bash
# CI plan phase 3: deploy credentials move from repo-level secrets (readable by any pushed
# branch) into GitHub Environments. See ci-deploy-environments.md. Run the steps in order:
#
#   ci-phase3.sh guard        # staging pod guard -> Deny (it is already applied in Warn mode)
#   ci-phase3.sh accounts     # cluster deploy accounts: gh-deploy-prod (cluster-admin), gh-deploy-staging (staging only)
#   ci-phase3.sh envs         # GitHub Environments: production + wallet-tracker-ops (main only), staging (all branches)
#   ci-phase3.sh sops         # new Azure SPs, each "Key Vault Crypto User" on ONE vault -> env secrets AZURE_SOPS_*
#   ci-phase3.sh kubeconfigs  # kubeconfigs from the deploy accounts -> env secrets KUBECONFIG_FRANKFURT
#   ci-phase3.sh grafana      # live Grafana admin password -> production env secret GRAFANA_ADMIN_PASSWORD
#   ci-phase3.sh verify       # what each environment holds, and what each kubeconfig may do
#   ci-phase3.sh cleanup      # LAST, after a staging and a prod deploy pass via the environments:
#                             # delete the repo-level copies and the unused secrets
#
# No secret value is printed. Manifests come from the solana-terminal checkout below.
set -euo pipefail

ST=${ST:-/home/anand/TrenchersAI/st-wt-self-hosted-runner}
CTX=franktrench-production-admin
REPO=TrenchersAI/solana-terminal
R=repos/$REPO
SUB=9f6c9d94-284e-4dcf-81d0-c03949964b49
KV_PROD=/subscriptions/$SUB/resourceGroups/franktrench-production/providers/Microsoft.KeyVault/vaults/franktrench-prod-kv
KV_STAG=/subscriptions/$SUB/resourceGroups/trenchers-staging/providers/Microsoft.KeyVault/vaults/trenchers-stag-kv
k() { kubectl --context $CTX "$@"; }
setsecret() { local env=$1 name=$2; gh secret set "$name" --env "$env" -R $REPO >/dev/null && echo "  $env/$name set"; }

guard() {
  k apply -f "$ST/k8s/staging/cluster/pod-guard.yaml"
  echo "binding actions: $(k get validatingadmissionpolicybinding staging-pod-guard -o jsonpath='{.spec.validationActions}')"
  echo "negative test (must be refused):"
  k run guardtest-bad -n staging --image=busybox --dry-run=server \
    --overrides='{"spec":{"containers":[{"name":"b","image":"busybox","resources":{"limits":{"memory":"8Mi"},"requests":{"memory":"8Mi"}}}]}}' 2>&1 | head -2 || true
}

accounts() {
  k apply -f "$ST/k8s/frankfurt/cluster/ci-deployer.yaml"
  k apply -f "$ST/k8s/staging/cluster/ci-deployer.yaml"
  for s in ci-deployers/gh-deploy-prod-token staging/gh-deploy-staging-token; do
    for _ in $(seq 20); do
      [ -n "$(k get secret -n "${s%/*}" "${s#*/}" -o jsonpath='{.data.token}')" ] && break; sleep 1
    done
    echo "$s token: $(k get secret -n "${s%/*}" "${s#*/}" -o jsonpath='{.data.token}' | wc -c) bytes"
  done
}

envs() {
  for e in production wallet-tracker-ops; do
    gh api -X PUT $R/environments/$e --input - -q .name <<<'{"deployment_branch_policy":{"protected_branches":false,"custom_branch_policies":true}}'
    gh api $R/environments/$e/deployment-branch-policies -q '.branch_policies[].name' | grep -qx main \
      || gh api -X POST $R/environments/$e/deployment-branch-policies -f name=main -f type=branch -q '"  \(.name) allowed"'
  done
  # Every branch: staging is deployed from feature branches. Its credentials reach only staging.
  gh api -X PUT $R/environments/staging --input - -q .name <<<'{"deployment_branch_policy":null}'
}

sops() {
  local tenant; tenant=$(az account show --query tenantId -o tsv)
  for pair in production:gh-actions-sops-prod:$KV_PROD staging:gh-actions-sops-staging:$KV_STAG; do
    IFS=: read -r env name kv <<<"$pair"
    local out; out=$(az ad sp create-for-rbac --name "$name" --role "Key Vault Crypto User" --scopes "$kv" --years 1 -o json 2>/dev/null)
    printf %s "$(jq -r .appId <<<"$out")" | setsecret "$env" AZURE_SOPS_CLIENT_ID
    printf %s "$(jq -r .password <<<"$out")" | setsecret "$env" AZURE_SOPS_CLIENT_SECRET
    printf %s "$tenant" | setsecret "$env" AZURE_SOPS_TENANT_ID
    echo "  $name: $(az role assignment list --assignee "$(jq -r .appId <<<"$out")" --all --query '[].{r:roleDefinitionName,s:scope}' -o tsv)"
  done
  echo "Secrets expire in 1 year: rerun 'sops' before then."
}

kubeconfig_for() {  # namespace secret -> base64 kubeconfig on stdout
  local server ca token
  server=$(k config view --raw --minify -o jsonpath='{.clusters[0].cluster.server}')
  ca=$(k config view --raw --minify -o jsonpath='{.clusters[0].cluster.certificate-authority-data}')
  token=$(k get secret -n "$1" "$2" -o jsonpath='{.data.token}' | base64 -d)
  cat <<EOF | base64 -w0
apiVersion: v1
kind: Config
clusters: [{name: franktrench-production, cluster: {server: "$server", certificate-authority-data: "$ca"}}]
users: [{name: $3, user: {token: "$token"}}]
contexts: [{name: $3, context: {cluster: franktrench-production, user: $3}}]
current-context: $3
EOF
}

kubeconfigs() {
  kubeconfig_for ci-deployers gh-deploy-prod-token gh-deploy-prod | setsecret production KUBECONFIG_FRANKFURT
  kubeconfig_for ci-deployers gh-deploy-prod-token gh-deploy-prod | setsecret wallet-tracker-ops KUBECONFIG_FRANKFURT
  kubeconfig_for staging gh-deploy-staging-token gh-deploy-staging | setsecret staging KUBECONFIG_FRANKFURT
}

grafana() {
  k get secret -n monitoring monitoring-grafana -o jsonpath='{.data.admin-password}' | base64 -d | setsecret production GRAFANA_ADMIN_PASSWORD
}

verify() {
  for e in production staging wallet-tracker-ops; do
    echo "$e: policy=$(gh api $R/environments/$e -q '.deployment_branch_policy|tojson') branches=$(gh api $R/environments/$e/deployment-branch-policies -q '[.branch_policies[].name]|join(",")' 2>/dev/null) secrets=$(gh api $R/environments/$e/secrets -q '[.secrets[].name]|join(",")')"
  done
  local tmp; tmp=$(mktemp); trap 'rm -f "$tmp"' RETURN
  kubeconfig_for staging gh-deploy-staging-token gh-deploy-staging | base64 -d >"$tmp"
  echo "staging account (expect yes yes no no no):"
  for check in "create deployments -n staging" "patch prometheusrules/consistency-alerts-staging -n monitoring" \
               "get secrets -n trenchers" "create priorityclasses" "patch resourcequotas/staging-memory -n staging"; do
    # shellcheck disable=SC2086
    echo "  $check: $(KUBECONFIG=$tmp kubectl auth can-i $check 2>/dev/null || true)"
  done
}

cleanup() {
  for s in KUBECONFIG_FRANKFURT AZURE_SOPS_CLIENT_ID AZURE_SOPS_CLIENT_SECRET AZURE_SOPS_TENANT_ID \
           GRAFANA_ADMIN_PASSWORD KUBECONFIG_STAGING CLOUDFLARE_API_TOKEN; do
    gh secret delete "$s" -R $REPO && echo "  repo secret $s deleted"
  done
}

case "${1:-}" in
  guard|accounts|envs|sops|kubeconfigs|grafana|verify|cleanup) "$1" ;;
  *) sed -n '2,15p' "$0"; exit 1 ;;
esac
