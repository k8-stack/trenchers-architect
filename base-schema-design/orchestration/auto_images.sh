#!/usr/bin/env bash
# Base: wait until every task is done and the integration build is GREEN on the current tip of
# feat/base-v3, then build the evm-indexer and evm-api images from that commit on GitHub
# (throwaway workflow on branch ci/base-fold-image; images tagged by commit SHA, so nothing
# Robinhood is overwritten). Writes image_ready.json.
cd "$(dirname "$0")"; L=logs/auto_images.log; R=TrenchersAI/solana-terminal; W=/home/anand/TrenchersAI/st-wt-base-image
say(){ echo "[$(date '+%F %T')] $*" | tee -a $L; }
while true; do
  st=$(python3 - <<'PY'
import json
s=json.load(open('state.json')); i=json.load(open('integ.json'))
alldone=all(v.get("state")=="done" for v in s.values())
print("yes" if alldone and not i.get("dirty") and not i.get("building") and i.get("green_sha")==i.get("sha") else "no", i.get("green_sha",""))
PY
)
  set -- $st
  if [ "$1" = "yes" ]; then tip=$2; break; fi
  sleep 120
done
say "all tasks done, integration GREEN at $tip; building images"
[ -d $W ] || git -C /home/anand/TrenchersAI/solana-terminal worktree add -q --detach $W "$tip"
git -C $W fetch -q origin "+refs/heads/ci/hood-fold-image:refs/remotes/origin/ci/hood-fold-image"
git -C $W checkout -q --detach "$tip"
git -C $W show origin/ci/hood-fold-image:.github/workflows/zz-throwaway-evm-fold-image.yml \
  | sed "s#branches: \['ci/hood-fold-image'\]#branches: ['ci/base-fold-image']#; s#Lives only on the ci/hood-fold-image branch#Lives only on the ci/base-fold-image branch#" \
  > $W/.github/workflows/zz-throwaway-evm-fold-image.yml
git -C $W add .github/workflows/zz-throwaway-evm-fold-image.yml
git -C $W -c user.name="Anand Chaudhary" -c user.email="$(git -C $W log -1 --format=%ae $tip)" commit -q -m "ci: throwaway image build for feat/base-v3 at ${tip:0:10} (never merge)"
img=$(git -C $W rev-parse HEAD)
( cd $W && GREPTILE_SKIP=1 git push -q -f origin HEAD:refs/heads/ci/base-fold-image )
say "pushed $img to ci/base-fold-image; waiting for the image build"
sleep 60
while true; do
  r=$(gh run list --repo $R --branch ci/base-fold-image --limit 1 --json status,conclusion,headSha,url -q '.[0]|.status+" "+(.conclusion//"-")+" "+.headSha+" "+.url')
  set -- $r
  if [ "$3" = "$img" ] && [ "$1" = "completed" ]; then
    say "image build $2: $4"
    echo "{\"base\":\"$tip\",\"image_tag\":\"$img\",\"conclusion\":\"$2\",\"url\":\"$4\"}" > image_ready.json
    break
  fi
  sleep 60
done
