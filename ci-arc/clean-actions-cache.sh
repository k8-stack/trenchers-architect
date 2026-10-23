#!/usr/bin/env bash
# Delete disposable solana-terminal Actions caches: Task CI (refs/heads/ci/*) and
# per-PR rust-golden. Both rebuild on demand; they evicted the gate-check Rust cache
# (repo was 10.5 GB of the 10 GB limit on 2026-10-21). Prints what it deletes.
set -euo pipefail
R=TrenchersAI/solana-terminal
gh cache list -R $R -L 1000 --json id,key,ref,sizeInBytes \
  -q '.[]|select((.ref|startswith("refs/heads/ci/")) or (.key|startswith("v0-rust-rust-golden")))|"\(.id) \(.sizeInBytes/1048576|floor)MB \(.ref) \(.key)"' |
while read -r id size ref key; do
  gh cache delete -R $R "$id" >/dev/null && echo "deleted $size $ref $key"
done
echo "repo cache now: $(gh cache list -R $R -L 1000 --json sizeInBytes -q '[.[].sizeInBytes]|add // 0|./1048576|floor') MB"
