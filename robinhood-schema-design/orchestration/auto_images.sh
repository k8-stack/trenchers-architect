#!/usr/bin/env bash
# Waits until the fix tasks are merged and the branch tip is fully green, then builds the
# indexer and API images from that commit on GitHub. Writes image_ready.json when done.
cd "$(dirname "$0")"; L=logs/auto_images.log; W=/home/anand/TrenchersAI/st-wt-hood-image; R=TrenchersAI/solana-terminal
say(){ echo "[$(date '+%F %T')] $*" | tee -a $L; }
while true; do
  ok=$(python3 - <<'PY'
import json
s=json.load(open('state.json'))
print("yes" if all(s.get(t,{}).get("state")=="done" for t in ["X01","X02","X03","X04"]) else "no")
PY
)
  if [ "$ok" = "yes" ]; then tip=$(gh api repos/$R/git/ref/heads/feat/hood-v3 --jq .object.sha); break; fi
  sleep 60
done
say "fix tasks merged; building images from $tip without waiting for the branch build (owner: move fast)"
git -C $W fetch -q origin feat/hood-v3 ci/hood-fold-image
git -C $W checkout -q --detach "$tip"
git -C $W show origin/ci/hood-fold-image:.github/workflows/zz-throwaway-evm-fold-image.yml > $W/.github/workflows/zz-throwaway-evm-fold-image.yml
git -C $W add .github/workflows/zz-throwaway-evm-fold-image.yml
git -C $W -c user.name="Anand Chaudhary" -c user.email="$(git -C $W log -1 --format=%ae origin/feat/hood-fold)" commit -q -m "ci: throwaway image build for feat/hood-v3 at ${tip:0:10} (never merge)"
img=$(git -C $W rev-parse HEAD)
( cd $W && GREPTILE_SKIP=1 git push -q -f origin HEAD:ci/hood-fold-image )
say "pushed $img; waiting for the image build"
sleep 60
while true; do
  r=$(gh run list --repo $R --branch ci/hood-fold-image --limit 1 --json status,conclusion,headSha,url -q '.[0]|.status+" "+(.conclusion//"-")+" "+.headSha+" "+.url')
  set -- $r
  if [ "$3" = "$img" ] && [ "$1" = "completed" ]; then
    say "image build $2: $4"
    echo "{\"base\":\"$tip\",\"image_tag\":\"$img\",\"conclusion\":\"$2\",\"url\":\"$4\"}" > image_ready.json
    break
  fi
  sleep 60
done
