#!/bin/bash
# Phases A1, A2, B1 for the whole archive (balances already loaded). Resumable.
export KUBECONFIG=/tmp/claude-1000/-home-anand-TrenchersAI/cbefb5cb-e6bc-47dd-b784-366c9913b909/scratchpad/kubeconfig-testing HOOD_IMAGE_SHA=ee688aa6561822e4360e24c8d360e77ffa222f33 HOOD_DB=robinhood HOOD_BF_SKIP_BALANCES=1
cd /home/anand/TrenchersAI/st-wt-hood-fold
exec scripts/hood/backfill_parallel.sh ft-1 6
