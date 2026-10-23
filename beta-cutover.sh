#!/usr/bin/env bash
# Waits until the beta session bridge is live on the PRODUCTION deployment
# (trenchers.ai/session-bridge.js serves the bridge script, not the SPA
# fallback), then removes the Vercel domain-level redirect on beta so the
# vercel.json rule takes over, verifies it, and rolls back on any failure.
set -u
T=team_1XxB0Qb6UKKCGvM7OBqyq668; P=prj_OK93hWL2xem9MxT913jmN8LLSgQx
API="https://api.vercel.com/v9/projects/$P/domains/beta.trenchers.ai?teamId=$T"
log(){ echo "$(date -u +%FT%TZ) $*"; }
set_redirect(){ curl -s -X PATCH -H "Authorization: Bearer $VERCEL_TOKEN" -H "content-type: application/json" "$API" -d "$1" | python3 -c "import sys,json;d=json.load(sys.stdin);print(d.get('redirect'),d.get('redirectStatusCode'),d.get('error'))"; }
deadline=$(( $(date +%s) + 7*24*3600 ))
while [ "$(date +%s)" -lt "$deadline" ]; do
  if curl -s -m 20 "https://trenchers.ai/session-bridge.js?cb=$(date +%s)" | grep -q "Legacy session bridge"; then
    log "bridge live on production; removing the beta domain redirect"; break
  fi
  sleep 300
done
[ "$(date +%s)" -ge "$deadline" ] && { log "gave up waiting"; exit 1; }
log "PATCH redirect=null -> $(set_redirect '{"redirect":null}')"
sleep 20
ok=1
check(){ # path expected_code expected_location_or_empty
  local out code loc
  out=$(curl -s -o /dev/null -m 20 -w "%{http_code} %{redirect_url}" "https://beta.trenchers.ai$1"); code=${out%% *}; loc=${out#* }
  if [ "$code" != "$2" ] || { [ -n "$3" ] && [ "$loc" != "$3" ]; }; then log "FAIL $1 -> $out (want $2 $3)"; ok=0; else log "ok   $1 -> $out"; fi
}
for i in 1 2 3; do
  ok=1
  check "/" 308 "https://trenchers.ai/"
  check "/discover" 308 "https://trenchers.ai/discover"
  check "/terminal/So11111111111111111111111111111111111111112?ref=x" 308 "https://trenchers.ai/terminal/So11111111111111111111111111111111111111112?ref=x"
  check "/session-bridge.html" 200 ""
  csp=$(curl -s -D - -o /dev/null -m 20 https://beta.trenchers.ai/session-bridge.html | tr -d '\r' | grep -i '^content-security-policy:' || true)
  case "$csp" in *"frame-ancestors https://trenchers.ai"*) log "ok   bridge CSP";; *) log "FAIL bridge CSP: $csp"; ok=0;; esac
  [ $ok = 1 ] && break
  sleep 30
done
if [ $ok = 1 ]; then log "CUTOVER OK: beta now served by the vercel.json rule"; exit 0; fi
log "ROLLBACK -> $(set_redirect '{"redirect":"trenchers.ai","redirectStatusCode":308}')"
exit 2
