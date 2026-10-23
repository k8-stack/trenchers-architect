#!/usr/bin/env bash
# Self-hosted GitHub Actions runners for TrenchersAI on Prakhar's Azure subscription.
# One runner per VM (one job per machine, as on GitHub-hosted), UAE North.
#
#   ci-runner-setup.sh quota                       # request spot vCPU quota
#   ci-runner-setup.sh vm NAME SIZE LABEL          # create one runner VM
#   PRIORITY=spot ci-runner-setup.sh vm ...        # spot instead of on-demand
#
# Pools (see ci-runners.md):
#   trenchers-arm64          PR/CI jobs, no secrets       3 x Standard_E4ps_v6 (32 GB: Rust test builds swap-thrash in 16 GB)
#   trenchers-arm64-deploy   image builds + deploys        1 x Standard_D8ps_v6
#   trenchers-arm64-ops      drift/soak/retention/canary   1 x Standard_D2ps_v6
set -euo pipefail

export AZURE_CONFIG_DIR=/home/anand/.azure-prakhar
SUB=22464ed9-17a2-4424-b595-cb7c9a27dfef
LOC=uaenorth
RG=trenchers-ci
ORG=TrenchersAI
if [ "${PRIORITY:-regular}" = spot ]; then
  PRIORITY_ARGS="--priority Spot --eviction-policy Deallocate --max-price -1"
else
  PRIORITY_ARGS="--priority Regular"
fi

quota() {
  echo ">> Requesting spot vCPU quota 64 in $LOC"
  az provider register -n Microsoft.Quota --wait
  az rest --method put \
    --url "https://management.azure.com/subscriptions/$SUB/providers/Microsoft.Compute/locations/$LOC/providers/Microsoft.Quota/quotas/lowPriorityCores?api-version=2023-02-01" \
    --body '{"properties":{"limit":{"limitObjectType":"LimitValue","value":64},"name":{"value":"lowPriorityCores"}}}'
  az vm list-usage -l $LOC --query "[?name.value=='lowPriorityCores'].{used:currentValue,limit:limit}" -o table
}

vm() {
  local VM=$1 SIZE=$2 LABEL=$3
  echo ">> $VM ($SIZE, label $LABEL): fetching org runner registration token (valid 1h)"
  local TOKEN
  TOKEN=$(gh api -X POST orgs/$ORG/actions/runners/registration-token -q .token)

  local CI
  CI=$(mktemp)
  cat > "$CI" <<EOF
#cloud-config
package_update: true
packages: [git, jq, curl, unzip, zip, build-essential, pkg-config, libssl-dev, clang, cmake, protobuf-compiler, python3, python3-venv, python3-pip, docker.io, docker-buildx, shellcheck, zstd, rsync, xz-utils, netcat-openbsd, sqlite3, parallel, time, file, wget, tree, bc, dnsutils, gettext-base, postgresql-client, yq, lld]
write_files:
  - path: /opt/runner-hooks/job-cleanup.sh
    permissions: '0755'
    content: |
      #!/bin/sh
      # Runs before and after every job (ACTIONS_RUNNER_HOOK_JOB_STARTED/COMPLETED).
      # The runner keeps HOME and /tmp between jobs; no credential may outlive its job.
      cd / || exit 0
      rm -rf "\$HOME/.kube" "\$HOME/.azure" "\$HOME/.config/gh" "\$HOME/.docker/config.json" \\
             "\$HOME/.netrc" "\$HOME/.git-credentials" "\$HOME/.ssh/id_"* 2>/dev/null
      find /tmp /var/tmp -mindepth 1 -maxdepth 1 -user "\$(id -un)" -exec rm -rf {} + 2>/dev/null
      exit 0
  - path: /etc/cron.daily/runner-cleanup
    permissions: '0755'
    content: |
      #!/bin/sh
      docker system prune -af --filter until=48h >/dev/null 2>&1
      docker builder prune -af --filter until=48h >/dev/null 2>&1
      find /opt/actions-runner/_work -maxdepth 1 -mindepth 1 -type d -mtime +3 -not -name _actions -not -name _tool -exec rm -rf {} + 2>/dev/null
runcmd:
  - fallocate -l 16G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile && echo '/swapfile none swap sw 0 0' >> /etc/fstab
  - echo vm.swappiness=10 > /etc/sysctl.d/90-runner.conf && sysctl -qw vm.swappiness=10
  - useradd -m -s /bin/bash runner || true
  - usermod -aG docker runner
  - systemctl enable --now docker
  - echo 'runner ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/runner && chmod 440 /etc/sudoers.d/runner
  - chgrp runner /usr/local/bin && chmod g+w /usr/local/bin
  - |
    set -e
    mkdir -p -m 755 /etc/apt/keyrings
    curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg -o /etc/apt/keyrings/githubcli-archive-keyring.gpg
    echo "deb [arch=arm64 signed-by=/etc/apt/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" > /etc/apt/sources.list.d/github-cli.list
    apt-get update -q && DEBIAN_FRONTEND=noninteractive apt-get install -y -q gh
    curl -sL https://aka.ms/InstallAzureCLIDeb | bash
  - |
    set -e
    V=\$(curl -s https://api.github.com/repos/actions/runner/releases/latest | jq -r .tag_name | sed 's/^v//')
    D=/opt/actions-runner
    mkdir -p \$D && cd \$D
    curl -sL -o r.tgz https://github.com/actions/runner/releases/download/v\$V/actions-runner-linux-arm64-\$V.tar.gz
    tar xzf r.tgz && rm r.tgz
    printf 'ACTIONS_RUNNER_HOOK_JOB_STARTED=/opt/runner-hooks/job-cleanup.sh\nACTIONS_RUNNER_HOOK_JOB_COMPLETED=/opt/runner-hooks/job-cleanup.sh\n' > \$D/.env
    chown -R runner:runner \$D
    sudo -u runner ./config.sh --unattended --url https://github.com/$ORG --token $TOKEN \
      --name $VM --labels $LABEL --no-default-labels --replace
    ./svc.sh install runner
    U=\$(ls -d /etc/systemd/system/actions.runner.*.service); mkdir -p \$U.d
    printf '[Service]\\nRestart=always\\nRestartSec=5\\n' > \$U.d/restart.conf
    systemctl daemon-reload && ./svc.sh start
EOF

  az group create -n $RG -l $LOC -o none
  az vm create -g $RG -n "$VM" -l $LOC \
    --image Canonical:ubuntu-24_04-lts:server-arm64:latest \
    --size "$SIZE" $PRIORITY_ARGS \
    --storage-sku StandardSSD_LRS --os-disk-size-gb 128 \
    --admin-username azureuser --generate-ssh-keys \
    --nsg-rule NONE --public-ip-sku Standard \
    --custom-data "$CI" -o table
  rm -f "$CI"
}

case "${1:-}" in
  quota) quota ;;
  vm) shift; vm "$@" ;;
  *) sed -n '2,13p' "$0"; exit 1 ;;
esac
