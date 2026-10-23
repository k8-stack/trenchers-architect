#!/usr/bin/env bash
# Retire fixed VM runners replaced by ARC (see ../ci-runners-arc.md).
#   retire-vm-runner.sh RUNNER_ID:VM_NAME ...
# Deregisters the GitHub runner, then deletes the VM and its OS disk, NIC, public IP and NSG.
# A runner that is busy is skipped; run again later.
set -u
export AZURE_CONFIG_DIR=/home/anand/.azure-prakhar
RG=trenchers-ci
for pair in "$@"; do
  id=${pair%%:*}; vm=${pair#*:}
  busy=$(gh api orgs/TrenchersAI/actions/runners/$id -q .busy 2>/dev/null || echo gone)
  [ "$busy" = true ] && { echo "$vm BUSY, skipped"; continue; }
  [ "$busy" != gone ] && gh api -X DELETE orgs/TrenchersAI/actions/runners/$id && echo "$vm runner deregistered"
  disk=$(az vm show -g $RG -n "$vm" --query storageProfile.osDisk.name -o tsv 2>/dev/null)
  az vm delete -g $RG -n "$vm" --yes && echo "$vm vm deleted"
  [ -n "$disk" ] && az disk delete -g $RG -n "$disk" --yes && echo "$vm disk deleted"
  az network nic delete -g $RG -n "${vm}VMNic" && echo "$vm nic deleted"
  az network public-ip delete -g $RG -n "${vm}PublicIP" && echo "$vm pip deleted"
  az network nsg delete -g $RG -n "${vm}NSG" && echo "$vm nsg deleted"
done
