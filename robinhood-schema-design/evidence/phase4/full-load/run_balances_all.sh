#!/bin/bash
# Phase B2 for the whole archive: balances by SQL, 4 folders at a time. Resumable (finished folders are skipped).
export KUBECONFIG=/tmp/claude-1000/-home-anand-TrenchersAI/cbefb5cb-e6bc-47dd-b784-366c9913b909/scratchpad/kubeconfig-testing HOOD_DB=robinhood HOOD_BF_THREADS=6 HOOD_BF_SPILL=8000000000
cd /home/anand/TrenchersAI/st-wt-hood-fold
seq 0 1000000 120000000 | xargs -P 4 -I{} sh -c 'scripts/hood/backfill_balances.sh ft-1 {} 2>&1 | grep -E "^OK|FAIL|rror|xception" | sed "s/sig=[A-Za-z0-9%]*/sig=***/g"'
echo "ALL BALANCES DONE"
