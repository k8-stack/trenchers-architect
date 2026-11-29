#!/usr/bin/env bash
# TRE-10076: clear BONK's corrupt all-time high on production.
# Runbook: solana-terminal docs/runbooks/ath-reset.md (sections 2, 3, 8).
#
# Why: BONK's card ATH is $11.7T (ath_price_sol 0.0011, ~35,000x the real
# price). It came from junk backfill rows (ingested 2026-09-13 and 09-19,
# trades dated 08-20..08-24 and 09-18) priced at an assumed 6 decimals.
# `ath_out_of_range` is the ONLY blocking reason on the card; the
# `holder_book_untrusted` reason only flags holders and never blocks.
#
# IRREVERSIBLE: the peak is gone and the card fences history re-seeding
# (ath_reset_slot). The ATH rebuilds from live trades only. Approved by Anand
# 2026-11-18 ("lets go fix it properly").
#
# Run as someone with the franktrench-production-admin context and access to
# INDEXER_ADMIN_TOKEN (secret st-indexerd-secrets). Every step stops on error.
set -euo pipefail

CTX=franktrench-production-admin
NS=trenchers
MINT=DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263
PORT=18082

: "${INDEXER_ADMIN_TOKEN:?export INDEXER_ADMIN_TOKEN first (key INDEXER_ADMIN_TOKEN in secret st-indexerd-secrets)}"
command -v jq >/dev/null || { echo "jq is required"; exit 1; }

POD=$(kubectl --context "$CTX" -n "$NS" get pod -l app=st-indexerd \
  -o jsonpath='{.items[0].metadata.name}')
[ -n "$POD" ] || { echo "no st-indexerd pod found"; exit 1; }
echo "pod: $POD"

kubectl --context "$CTX" -n "$NS" port-forward "$POD" "$PORT:8082" >/tmp/tre10076-pf.log 2>&1 &
PF=$!
trap 'kill $PF 2>/dev/null || true' EXIT
for _ in $(seq 1 20); do
  curl -sf -o /dev/null "http://127.0.0.1:$PORT/pulse/token/$MINT" && break
  sleep 1
done

# 1. PRE-FLIGHT (refuse unless the warm card carries the corrupt peak).
BEFORE=$(curl -sf "http://127.0.0.1:$PORT/pulse/token/$MINT")
echo "$BEFORE" | jq '{ath_market_cap_usd, ath_reset_slot, market_cap_usd, last_slot, data_quality}' | tee /tmp/tre10076-before.json
ATH=$(echo "$BEFORE" | jq -r '.ath_market_cap_usd // empty')
MC=$(echo "$BEFORE" | jq -r '.market_cap_usd // empty')
SLOT=$(echo "$BEFORE" | jq -r '.last_slot // empty')
[ -n "$SLOT" ] || { echo "REFUSE: no last_slot, this is not the warm registry card"; exit 1; }
[ -n "$ATH" ] && [ -n "$MC" ] || { echo "REFUSE: ATH or market cap missing (a null peak is a no-op)"; exit 1; }
awk -v a="$ATH" -v m="$MC" 'BEGIN { exit !(a > m * 1000) }' \
  || { echo "REFUSE: ATH $ATH is not >1000x market cap $MC; re-check before clearing"; exit 1; }

# 2. CLEAR (202 = queued, not done).
CODE=$(curl -s -o /tmp/tre10076-resp.json -w '%{http_code}' -X POST \
  -H "X-Admin-Token: $INDEXER_ADMIN_TOKEN" \
  "http://127.0.0.1:$PORT/admin/recompute?fields=ath_reset&mints=$MINT")
cat /tmp/tre10076-resp.json; echo
[ "$CODE" = "202" ] || { echo "FAILED: HTTP $CODE (401 = wrong token, 400 = refused scope)"; exit 1; }

# 3. VERIFY on the card itself, never from the response body.
for _ in $(seq 1 30); do
  AFTER=$(curl -sf "http://127.0.0.1:$PORT/pulse/token/$MINT")
  if [ "$(echo "$AFTER" | jq -r '.ath_reset_slot // empty')" != "" ]; then
    echo "$AFTER" | jq '{ath_market_cap_usd, ath_reset_slot, market_cap_usd, data_quality}' | tee /tmp/tre10076-after.json
    echo "OK: peak cleared and fenced. The banner lifts after data_quality's clean window."
    exit 0
  fi
  sleep 2
done
echo "NOT CONFIRMED: ath_reset_slot still unset after 60s; check the pod log line for the recompute run (runbook section 8)"
exit 1
