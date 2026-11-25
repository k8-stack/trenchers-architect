#!/bin/bash
# Full archive replay into database robinhood on ft-1. Resumable: rerun the same command.
export KUBECONFIG=/tmp/claude-1000/-home-anand-TrenchersAI/cbefb5cb-e6bc-47dd-b784-366c9913b909/scratchpad/kubeconfig-testing HOOD_IMAGE_SHA=0b677268c310b1336e3e020545a709dd55b57408 HOOD_DB=robinhood
cd /home/anand/TrenchersAI/st-wt-hood-fold
exec scripts/hood/replay_archive.sh ft-1 0 120000000
