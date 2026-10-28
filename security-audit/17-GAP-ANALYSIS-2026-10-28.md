# 17 — Gap analysis and audit extension (2026-10-28)

The 2026-10-27 audit (`00`–`16`) is strong on application, infrastructure, edge and supply chain, but it left
whole domains uncovered. Four of them were researched on 2026-10-28:
- adversarial on-chain trading;
- AI coding agents and operator tooling as an attack surface;
- external surface, privacy and vendor continuity;
- what the 10-27/10-28 incident response itself taught about edge controls.

This file is the curated result. Full entries (evidence `path:line`, attack scenario, impact, existing
controls, remediation, verification test, rejected hypotheses) are in the four working files:

| Working file | Prefixes | Findings | Rejected hypotheses |
|---|---|---|---|
| `_work/gap-edge-incident-2026-10-28.md` | CF-014/015, FE-021/022, DOS-016 | 5 | — (status updates instead) |
| `_work/gap-onchain-trading.md` | CHN- | 13 | 15 |
| `_work/gap-agents-governance.md` | AGT-, GOV- | 17 | 11 |
| `_work/gap-external-privacy-vendor.md` | EXT-, PRV-, VND- | 20 | yes (in file) |
| **Total** | | **55** | |

Same rules as the original audit: read-only, no secret values in any file, nothing exploited. The one
production change during the period, deleting Cloudflare rate-limit rule `74a8f190…` on 10-28 07:19Z, was made
by the owner as incident remediation, not by the audit (see CF-015). Live requests made by the external agent
(DNS, crt.sh, single GET/HEAD) are logged in its working file.

Code baseline:
- **CHN-:** `solana-terminal` origin/main `b02340a44`, newer than the audit's `894447ef3`;
- **CF-/FE-/DOS-:** prod `85e6cf16b` and fe `96fd1238a`;
- **AGT-/GOV-:** workstation and repo state on 10-28.

## 1. Lead verification of agent claims

Each headline claim below was re-checked by the lead directly before inclusion.

| Claim | Check | Result |
|---|---|---|
| EXT-002 DMARC not enforcing | `dig TXT _dmarc.trenchers.ai` | `p=none`, `rua` at a GoDaddy-hosted address; SPF `~all` (soft-fail) — confirmed |
| EXT-001 dangling Vercel hosts | `curl https://main.trenchers.ai/`, `https://prakhar.trenchers.ai/` | both `404 DEPLOYMENT_NOT_FOUND` — confirmed (claimability not tested) |
| CHN-002 classic SPL mints unchecked | `crates/st-engine/src/mint_guard.rs:242-248` at origin/main | `if *owner == spl_token::id() { … Ok(Vec::new()) }`: no freeze or mint authority inspection — confirmed |
| AGT-001 credentials inside allow rules | counted in `~/.claude/settings.json`, values not printed | 2,558 allow rules: 44 contain `Bearer`, 26 target `api.cloudflare.com`, 38 contain a `postgres://user:password@` URL, 5 contain an AWS access-key id; file mode `664` (group-writable) — confirmed |
| AGT-002 no deny/ask/hooks, wildcard prod verbs | parsed settings files | `deny`=0, `ask`=0, no hooks; `Bash(kubectl *)` and `Bash(curl *)` in `~/.claude/settings.local.json`, `Bash(gh secret *)` and `Bash(python3 *)` in `~/TrenchersAI/.claude/settings.local.json` — confirmed |
| CF-014 browser volume | Cloudflare GraphQL (by IP × minute) | peak 2,332 `/candles` requests per minute from one real browser — confirmed by the lead's own query |

## 2. Totals (new findings only)

| Severity | Count | IDs |
|---|---|---|
| Critical | 0 | — |
| High | 11 | CF-014, CF-015, AGT-001, AGT-002, AGT-004, GOV-001, PRV-004, VND-001, VND-002, VND-003, VND-004 |
| Medium | 28 | CHN-001…006, AGT-003, 005, 007, 008, 009, 010, GOV-002…005, EXT-001, 002, PRV-001, 002, 005, VND-005…008, FE-021, FE-022, DOS-016 |
| Low | 14 | CHN-007…011, AGT-006, 011, 012, EXT-003…006, PRV-003, 006 |
| Informational | 2 | CHN-012, CHN-013 |
| **Total** | **55** | |

Together with the original 134 canonical findings, the register now holds **189**.

## 3. What changes in the overall picture

1. **The operator workstation and its AI agents are now the shortest path to total compromise.**
   - **What's exposed:** live Cloudflare, database, AWS and bearer credentials sit in plaintext permission
     rules (AGT-001) and in 396 of 747 transcript and memory files (AGT-007).
   - **Who can use them:** every Claude session is pre-approved for cluster-admin `kubectl`, `curl`, `gh secret`
     and `python3` with no deny rules or hooks (AGT-002). An unattended VM runs Claude with
     `--dangerously-skip-permissions` and live GitHub, Claude and Slack tokens on PR content (AGT-004).
   - **How it can be steered:** attacker-controlled text (token names in logs, PR and review comments, support
     chats) reaches sessions that hold these tools (AGT-008).
   - **Why it matters:** this sits beside the original audit's top risk (custody keys everywhere, K8S-001/002).
     A compromised laptop or a successful injection reaches production and funds directly.
2. **Edge rate limiting per IP does not work for this product, and one recommended control was harmful.** The
   terminal's own browser sends about 2,000 `/candles` requests a minute (CF-014, FE-021). The emergency
   40/10 s rule blocked real users for about 19 h, with no canary or alert (CF-015). **`08` E3 and the matching
   `12` task (a 20/10 s per-IP limit) are withdrawn** (§5).
3. **Business continuity has a date on it.**
   - **Hosting:** the Azure startup credit runs out in about 40 days, early December, with no confirmed paid
     fallback (VND-001). Everything runs in one region, one cluster and one vendor (VND-008).
   - **Recovery:** no RTO/RPO, DR runbook or restore test exists, and ClickHouse has no backups (VND-004, INF-004).
4. **Compliance claims exceed controls.** The ToS promises sanctions screening and jurisdiction blocking that
   are not implemented (PRV-004). Analytics and session replay start without consent, and GPC is claimed but
   not honoured (PRV-001).
5. **Trading safety is better than the audit implied, with specific holes.**
   - **What is good:** a solid Token-2022 mint guard covers transfer fee, hook, permanent delegate,
     non-transferable, pausable and default-frozen mints on every venue (CHN REJ-01).
   - **Gaps:**
     - classic SPL freeze and mint authority are never checked on manual or order buys (CHN-002);
     - a scheduled fee hike can block all sells, including stop-losses, for 4–5 days (CHN-001);
     - there is no platform-wide exposure cap or circuit breaker against bots being baited into one mint
       (CHN-003/004).
6. **Governance is the common root cause.**
   - **No source of truth:** the edge has no infrastructure-as-code or audit trail (GOV-001).
   - **No change discipline:** there is no emergency-change procedure (GOV-002).
   - **Tests don't match prod:** tests run with non-production flag values (GOV-003, FE-022).
   - **No lifecycle or ownership:** there is no joiner/mover/leaver process or access review (GOV-004), and
     no security owner or re-audit cadence (GOV-005).

## 4. New register entries

Severity / Confidence / Class use the `05` definitions. Detail: `E` = edge file, `C` = on-chain file,
`A` = agents file, `X` = external/privacy/vendor file.

### 4.1 Edge and client behaviour (from the 10-28 incident)

| ID | Sev / Conf / Class | Title | Detail |
|---|---|---|---|
| CF-014 | High / High / CM | Per-IP edge rate limits cannot separate this platform's browsers from bots (about 2,000 `/candles` per minute per real browser); E3 withdrawn | E |
| CF-015 | High / High / CM | An emergency edge mitigation (40/10 s on `/candles`) blocked real users for about 19 h with no dry run, canary, owner, expiry or alert | E |
| FE-021 | Medium / High / CM | The terminal's own request volume (warm preloads, 1S polls, USD companions, retries) is an availability and abuse liability | E |
| FE-022 | Medium / High / CM | USD charts fail closed with no degraded mode, and tests run with the production flag off (`VITE_USD_LEGS_ONLY`) | E |
| DOS-016 | Medium / High / CM | With R2 gone, `/candles` relies on the DOS-001 brownout-prone permit pool alone | E |

### 4.2 Adversarial on-chain trading (CHN-)

| ID | Sev / Conf / Class | Title | Detail |
|---|---|---|---|
| CHN-001 | Medium / Medium / CM | Mint guard's exit rule uses max(older, newer) transfer fee with no epoch check: a scheduled fee hike blocks all sells, including bot stop-loss, for 4–5 days | C |
| CHN-002 | Medium / High / CM | No freeze-authority or mint-authority check on the swap path for classic SPL mints (manual and order buys exposed; prod bots are pump.fun-only) | C |
| CHN-003 | Medium / Medium / PV | No platform-level aggregate exposure cap or circuit breaker for bots (per-mint caps removed 07-31 by founder decision); per-bot loss controls are opt-in | C |
| CHN-004 | Medium / Medium / PV | Signal classifications (insider, wash, cohort) and anti-rug gates are shape-based and cheap to spoof, so bots can be baited | C |
| CHN-005 | Medium / Medium / PV | Wide MEV envelope: slippage ceiling 50 %, aggressive presets, default MEV mode Off, quiet downgrade of Secure/Reduced to public RPC | C |
| CHN-006 | Medium / Medium / CM | The runtime-config consumer applies rakeback and fee tiers with no bounds (bounds exist only on the admin write path) | C |
| CHN-007 | Low / Low / PV | Legacy `SniperEngine` armed with live buys on an unauthenticated Redis channel | C |
| CHN-008 | Low / Low / PV | Buy and manual swap re-sign on blockhash expiry with weaker "not landed" evidence than the bot-sell path | C |
| CHN-009 | Low / Medium / DD | Jito tip account list trusted from a remote response; tip ceilings optional | C |
| CHN-010 | Low / Medium / DD | SOL/USD oracle has staleness protection but no sanity band or confidence gate; Redis mirror writable by any pod | C |
| CHN-011 | Low / High / DD | `treasury_sweep`: audit-trail gaps and a single-key destination (no fund-redirection flaw found) | C |
| CHN-012 | Info / High / DD | Live copy-trading is not on `main` (paper only); forward-looking risks recorded for `feat/copy-trading` | C |
| CHN-013 | Info / High / DD | Account deletion design verified; one stale doc and one by-design irreversible loss | C |

### 4.3 AI coding agents and operator tooling (AGT-)

| ID | Sev / Conf / Class | Title | Detail |
|---|---|---|---|
| AGT-001 | High / High / CM | Live credentials persisted as plaintext inside Claude Code permission allow-lists (Cloudflare, DB passwords, AWS key, bearer tokens); `~/.ssh`, `~/.aws`, `$HOME` allow-listed | A |
| AGT-002 | High / High / CM | No deny, ask or hook rules; wildcard production verbs (`kubectl *`, `curl *`, `gh secret *`, `python3 *`) pre-approved against a cluster-admin kubeconfig | A |
| AGT-003 | Medium / High / CM | Ops MCP: one full-scope bearer for every session; 36 of 105 tools mutate production; confirmation is advisory; the read-only token is dead, so sessions fall back to full scope | A |
| AGT-004 | High / Medium / CM | Review-autopilot VM runs unattended Claude with `--dangerously-skip-permissions`, a regex deny-list, live GitHub, Claude and Slack credentials, and PR-controlled input | A |
| AGT-005 | Medium / High / CM | Third-party coding agents (Claude, Cursor, Linear Code, Codex apps) hold write and `workflows:write` on repositories; no access review | A |
| AGT-006 | Low / Medium / DD | fe `claude-review-autofix`: protected-path list misses files the push guard executes; app-token ceiling wider than needed | A |
| AGT-007 | Medium / High / CM | Secret-shaped strings in 396 of 747 agent transcript and memory files | A |
| AGT-008 | Medium / Medium / PV | Attacker-controlled text (on-chain names in logs, PR and review comments, support chats, Linear) reaches sessions holding production write tools | A |
| AGT-009 | Medium / High / CM | No per-agent identity: one cluster-admin certificate and one org-owner GitHub identity serve every session; scope limits exist only as prose in memory | A |
| AGT-010 | Medium / Medium / CM | Unpinned and third-party MCP servers run on the workstation with high-privilege tokens | A |
| AGT-011 | Low / Medium / DD | Auto-mode classifier context is generic and wrong for this workspace | A |
| AGT-012 | Low / Medium / DD | One person's long-lived Claude OAuth token powers CI, the autopilot VM and a local file | A |

### 4.4 Governance (GOV-)

| ID | Sev / Conf / Class | Title | Detail |
|---|---|---|---|
| GOV-001 | High / High / CM | Cloudflare configuration has no source of truth: hand-made API calls with no review, owner, expiry or exported audit trail | A |
| GOV-002 | Medium / High / CM | No emergency-change procedure: approver, rollback criteria, real-user canary and expiry absent for edge, cluster and flag changes (CF-015 is the instance) | A |
| GOV-003 | Medium / High / CM | Production feature defaults are not what tests run; no production-parity gate (FE-022 is the instance) | A |
| GOV-004 | Medium / High / CM | No access review and no joiner/mover/leaver process; standing third-party and service access | A |
| GOV-005 | Medium / Medium / CM | No security owner, no re-audit cadence, no closure tracking for audit findings | A |

### 4.5 External surface, privacy and vendors (EXT-, PRV-, VND-)

| ID | Sev / Conf / Class | Title | Detail |
|---|---|---|---|
| EXT-001 | Medium / Medium / PV | Two dangling Vercel hostnames (`main`, `prakhar`) return `DEPLOYMENT_NOT_FOUND`: subdomain-takeover candidates | X |
| EXT-002 | Medium / High / CM | `support@trenchers.ai` can be spoofed: DMARC `p=none`, stale `rua`, SPF soft-fail | X |
| EXT-003 | Low / High / CM | No CAA, MTA-STS, TLS-RPT or BIMI; DNSSEC not active (CF-008); five CAs have issued for the zone | X |
| EXT-004 | Low / High / CM | No `security.txt` or vulnerability disclosure policy (the apex returns the SPA shell with 200) | X |
| EXT-005 | Low / Low / PV | Lookalike domains registered by unknown parties resolve; no brand monitoring | X |
| EXT-006 | Low / High / CM | Stale, personal-name and test hostnames resolve; full app builds are public on non-production Vercel hosts | X |
| PRV-001 | Medium / High / CM | Analytics and session replay start unconditionally: no consent gate, no opt-out, GPC claimed but not implemented | X |
| PRV-002 | Medium / High / CM | Account erasure gaps: 5 of 12 erasure targets are manual with no SLA alarm | X |
| PRV-003 | Low / High / CM | Retention schedule has no concrete periods for the main PII stores | X |
| PRV-004 | High / Medium / PV | No technical sanctions screening or jurisdiction blocking despite ToS promises | X |
| PRV-005 | Medium / Medium / PV | AI chat and support context leave the platform without consent on web (providers include DeepSeek); Phoenix stores prompts with user id | X |
| PRV-006 | Low / Medium / PV | Data-access export covers profile and trades only; other stores are email-request only | X |
| VND-001 | High / Medium / PV | Azure startup credit runs out in about 40 days (early Dec); no confirmed paid fallback for the single hosting provider | X |
| VND-002 | High / Medium / DD | Privy is a hard dependency for login and user-wallet signing, with no fallback or outage plan | X |
| VND-003 | High / Medium / CM | Helius is the only market-data and ingest provider; the LaserStream region is static | X |
| VND-004 | High / High / CM | No RTO/RPO, DR runbook or restore test (with INF-004: no ClickHouse backups) | X |
| VND-005 | Medium / Medium / PV | The previous production Supabase project still holds a full copy of user PII, in an org with overdue invoices | X |
| VND-006 | Medium / Medium / PV | No vendor-status monitoring or vendor-incident runbook | X |
| VND-007 | Medium / Medium / PV | Account ownership and billing sit with individuals, not the company | X |
| VND-008 | Medium / Medium / DD | Single region, cluster, DNS/CDN and hosting vendor for everything | X |

## 5. Corrections to the original documents

| Where | Correction |
|---|---|
| `08` §4 E3, and the `12` task that implements it | **Withdrawn.** A 20/10 s per-IP limit on `/terminal/*` would block real users (CF-014). Replace it with: E6 edge cache for count-mode pages first, then DOS-001 origin fairness (registry-known mints, single-flight, per-client share by `CF-Connecting-IP`), then FE-021 client volume, then OBS-001 alerts. Any future edge limit needs a 7-day analytics dry run (CF-014 verification) |
| `08` §1 live state | Rate limiting now uses **1 of 2** slots (R1 600/10 s). R2 (`74a8f190…`, `/candles` 40/10 s) was deleted 10-28 07:19Z. The duplicate ASN rule (`35ddb065…`) was deleted 10-27. The fingerprint (`cb881fc2…`) and ASN (`ab0584f9…`) rules remain with no owner or expiry (CF-010) |
| `05` OBS-006 | Superseded by CF-014/CF-015: the false positive is confirmed and quantified (38,926 blocks per hour on 10-28) |
| `05` FE-007 | Fix in trenchers_fe#10287, now also guarding count-mode pages (the incident request); `Retry-After` is a floor on backoff; resume happens on input inside the chart iframe; per-view release refcount. CI green on `bbd6dd508`; **not merged** |
| `01` §3 risk ranking | Add the operator workstation and agents (AGT-001/002/004/007) alongside risk 1, and business continuity (VND-001/004) as a new top-five candidate |
| `15` §2 "not examined" | Now examined: `treasury_sweep` body, `account_deletion`, copy-trade (paper only on main), sniper safety, Token-2022 handling (CHN-, sampled where stated). Still not examined: the `feat/copy-trading` branch, the `st-sniper` internals in full, the venue builders in full |

## 6. Roadmap additions (append to `12`)

Acceptance criteria and verification tests are in each finding's detail entry.

### P0: this week

| # | Task | Findings | Done when |
|---|---|---|---|
| G0-1 | Rotate every credential found in agent permission rules and transcripts (Cloudflare tokens, DB passwords, the AWS key, bearer tokens). Remove them from `settings*.json`, `chmod 600` agent state, and stop passing secrets inline in commands (read them from env or helper scripts) | AGT-001, AGT-007, AGT-012 | a regex count of secret shapes in `~/.claude/settings*.json` is 0, and the old values fail authentication |
| G0-2 | Add `deny`/`ask` rules and a PreToolUse hook for destructive production verbs. Remove wildcard `kubectl`, `curl`, `gh secret` and `python3`. Give agents a read-only kubeconfig and a read-only Cloudflare token by default | AGT-002, AGT-009 | `kubectl delete` / `apply` / `edit` and Cloudflare writes from an agent need explicit approval |
| G0-3 | Autopilot VM: remove `--dangerously-skip-permissions` or run it in a sandbox with no production credentials; use scoped, short-lived tokens | AGT-004 | the VM has no token that can merge to `main` or touch production |
| G0-4 | Confirm Azure billing (a funded payment method) before the startup credit ends, and set a budget alert | VND-001 | billing account shows a payment method; a budget alert exists |
| G0-5 | Delete the dangling `main` and `prakhar` DNS records (or claim the hostnames in Vercel) | EXT-001 | both names NXDOMAIN, or owned |
| G0-6 | DMARC to `p=quarantine` (then `reject`) with a working `rua`; SPF `-all` once all senders are listed | EXT-002 | a spoofed test mail to a monitored inbox is quarantined |
| G0-7 | Add a classic SPL freeze- and mint-authority check on manual and order buys | CHN-002 | a buy of a mint with freeze authority set is refused or warned |
| G0-8 | Emergency-change runbook: owner, expiry, dry run, and a real-user canary within 5 min of any edge or flag change. Withdraw E3 | GOV-002, CF-015, CF-014 | the runbook exists, and a staging game-day catches a bad rule within 10 min |

### P1: next 2–4 weeks

| # | Task | Findings |
|---|---|---|
| G1-1 | DR: define RTO/RPO, turn on ClickHouse backups, run a restore test, write the DR runbook | VND-004, INF-004 |
| G1-2 | Sanctions screening and geo-blocking, or correct the ToS (owner and legal decision) | PRV-004 |
| G1-3 | Consent gate for analytics and session replay; honour GPC; mask replay (FE-003) | PRV-001, FE-003 |
| G1-4 | Make the mint-guard exit rule epoch-aware (apply only the fee in effect) | CHN-001 |
| G1-5 | Platform-wide bot exposure cap or circuit breaker per mint and per hour (owner decision recorded either way) | CHN-003, CHN-004 |
| G1-6 | Tighten the MEV defaults (slippage ceiling, default protection on, no quiet downgrade) | CHN-005 |
| G1-7 | Bounds on runtime-config consumers for fees and rakeback | CHN-006 |
| G1-8 | Cloudflare as code (Terraform or the API from a reviewed repo), with an exported audit log | GOV-001, CF-010 |
| G1-9 | Production-parity test runs (flags at production values; matrix for `VITE_USD_LEGS_ONLY`); USD degraded mode plus a metric | GOV-003, FE-022 |
| G1-10 | Edge cache for count-mode `/candles` (E6), DOS-001 fairness, client volume budget; merge fe#10287 | DOS-016, FE-021, FE-007 |
| G1-11 | Ops MCP: per-session scoped tokens, a working read-only token, mandatory confirmation for mutating tools | AGT-003 |
| G1-12 | Review third-party GitHub apps (drop `workflows:write`); access review plus a joiner/mover/leaver process | AGT-005, GOV-004 |
| G1-13 | Prompt-injection hygiene: treat logs, PR comments and chats as data; never pair untrusted-content reads with write tools in unattended runs | AGT-008 |
| G1-14 | Vendor outage plans for Privy, Helius and Cloudflare; vendor status monitoring | VND-002, VND-003, VND-006 |

### P2: later

- EXT-003: CAA records and MTA-STS.
- EXT-004: `security.txt` and a disclosure policy.
- EXT-005: brand monitoring.
- EXT-006: retire stale hosts.
- PRV-002, PRV-003, PRV-005, PRV-006: privacy completeness.
- VND-005: decommission the old Supabase project.
- VND-007: company-owned accounts.
- VND-008: second-region plan.
- CHN-007…011: hardening.
- AGT-006, AGT-010, AGT-011.
- GOV-005: a security owner and a quarterly re-audit with closure tracking.

## 7. Control matrix additions (append to `13`)

| Domain | Expected control | Evidence | State |
|---|---|---|---|
| Operator / agent security | Secrets never in agent config or transcripts; least-privilege agent identities; deny/ask/hooks for production writes | AGT-001/002/007/009 | **Missing** |
| Unattended AI automation | No permission bypass with production credentials; untrusted input isolated from write tools | AGT-004/008 | **Missing** |
| Change management (edge) | Config as code, review, expiry, canary | GOV-001/002, CF-015 | **Missing** |
| Test / prod parity | Tests run production flag values | GOV-003, FE-022 | **Missing** |
| Email / domain | DMARC enforce, CAA, no dangling DNS, disclosure policy | EXT-001…004 | **Partial** (SPF exists) |
| Privacy | Consent, retention periods, complete erasure, DSAR | PRV-001…006 | **Partial** |
| Sanctions / jurisdiction | Screening and geo-blocking as promised in the ToS | PRV-004 | **Missing** |
| Business continuity | RTO/RPO, backups, restore tests, funded hosting, vendor fallbacks | VND-001…008, INF-004 | **Missing** |
| Trading adversaries | Token-2022 guard; freeze-authority check; aggregate exposure breaker; MEV defaults | CHN- | **Partial** (Token-2022 guard strong) |
| Identity lifecycle | Access reviews, offboarding | GOV-004, AGT-005 | **Missing** |

## 8. Still not covered (honest statement)

- No dynamic tests: subdomain claimability (EXT-001), email spoofing delivery (EXT-002) and prompt injection
  (AGT-008) were reasoned about, not executed.
- The `feat/copy-trading` branch, the full `st-sniper` internals and the venue builders in full are still sampled only.
- Whether the credentials found by AGT-001/007 are still valid was not tested. Treat all of them as live until
  rotated.
- Third-party consoles (Privy policies, Onramper, Vercel, Azure billing, GitHub org 2FA) are still not inspected;
  findings that depend on them are marked PV.
- Legal interpretation of the ToS and privacy obligations (PRV-004, PRV-001) needs counsel. This file records
  the technical gap only.
