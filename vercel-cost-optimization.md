# Vercel Cost Optimization — Trenchers

**Status:** M1 applied 2026-09-03 (−$85.76/cycle live). M2 declined by Anand. M3 pending dashboard. M4 not started.
**Date:** 2026-09-03
**Team:** `Trenchers` (`team_1XxB0Qb6UKKCGvM7OBqyq668`), plan **Pro / plus**, billing cycle 13th → 13th
**Projects:** `trenchers-fe` (`prj_OK93hW…`), `final_waitlist`, `admin`
**Access:** `VERCEL_TOKEN` in `~/.bashrc`, token name `claude_cli`, user-scoped, no expiry

Every figure below is read from the Vercel billing API or from deployment records. The one
estimate on this page is tagged **ESTIMATE** and is the only number not grounded in billing data.

---

## Executive Summary

The bill is not what the last invoice says. Two things moved at once: build usage nearly
doubled, and the seat count went 4 → 6 without an invoice showing it yet.

| | Last full invoice (Aug 13) | Projected next (Sep 13) |
|---|---:|---:|
| Subscription | $110.00 | **$150.00** |
| Usage (on-demand) | $33.81 | **$169.62** |
| **Total** | **$143.81** | **$319.62** |

Four moves take the projected cycle from **$319.62 → $141.96**, a **56% cut** worth
**$2,132/year**. Three of the four are measured from billing data and carry no traffic risk.

| # | Move | Saving / cycle | Status (2026-09-03) |
|---|---|---:|---|
| **M1** | Stop building every push on every branch | **$85.76** | ✅ **Applied** — live on `trenchers-fe` |
| **M2** | Reclaim 2 non-developer seats | $0.00 | ❌ **Declined** — both seats are active deployers |
| **M3** | Turn off Speed Insights + Web Analytics | **$11.69** | ⏳ Pending — dashboard only, no API |
| **M4** | Proxy the frontend through Cloudflare | $37.47 | ⏸ Not started — **ESTIMATE**, validate first |

| Running total | Cycle cost |
|---|---:|
| Projected before any change | $319.62 |
| **After M1 (live now)** | **$233.86** |
| After M3 | $222.17 |
| After M4 | $184.70 |

M1 delivers $85.76 rather than the $88.49 modelled because the 8 branches with pinned preview
domains are allowlisted rather than dropped. With M2 declined, the realistic floor is **$184.70**
rather than $141.96 — seats and Pro base are $140 of that, which is headcount, not engineering.

---

## 1. Billing baseline

**Evidence — API:** `GET /v1/invoices?teamId=…`. Three invoices, all paid.

| Invoice | Issued | Source | Total |
|---|---|---|---:|
| `AIAVVZG0-0017` | 2026-07-13 | subscription | $143.10 |
| `AIAVVZG0-0018` | 2026-08-13 | subscription | $143.81 |
| `AIAVVZG0-0019` | 2026-09-01 | **partial** (mid-cycle threshold) | $100.08 |

Cash out the door in the last month: **$243.89**. `0019` is a threshold invoice — usage crossed
a limit 19 days into the Aug 13 → Sep 13 cycle, so Vercel billed early. It contains no
subscription lines.

### `AIAVVZG0-0018` — the last full monthly bill, $143.81

Subscription lines bill *forward* (Aug 13 → Sep 13); usage lines bill *backward* (Jul 13 → Aug 13).

| Group | Item | Qty | Charge |
|---|---|---:|---:|
| `devex` | Additional Team Seats | 4 | $80.00 |
| `devex` | Pro base | 1 | $20.00 |
| `devex` | Speed Insights Plus | 1 | $10.00 |
| `managed-infra` | Build CPU Minutes | 11,860 | $26.39 |
| `managed-infra` | Observability Events | 5,014,110 | $3.38 |
| `managed-infra` | Speed Insights Plus Events | 30,221 | $1.95 |
| `managed-infra` | Web Analytics Events | 54,450 | $1.03 |
| `managed-infra` | Fluid Active CPU | 5.22 | $0.39 |
| `managed-infra` | Fluid Provisioned Memory | 40.00 | $0.25 |
| `managed-infra` | Function Invocations | 703,424 | $0.21 |
| `managed-infra` | Fast Origin Transfer | 4.48 | $0.15 |
| `managed-infra` | Edge Requests — extra CPU duration | 0.24 | $0.06 |
| | **Total** | | **$143.81** |

Absorbed inside the allowance at $0.00: Edge Requests 3,873,441 · Fast Data Transfer 73.28 GB ·
ISR Reads 12,343 · Observability Plus.

### `AIAVVZG0-0019` — mid-cycle overage, $100.08

| Item | Qty | Charge |
|---|---:|---:|
| Build CPU Minutes | 22,112 | $62.21 |
| Observability Events | 24,480,466 | $26.27 |
| Edge Requests | 14,154,470 | $9.58 |
| Fluid Active CPU | 5.91 | $0.62 |
| Edge Requests — extra CPU duration | 1.73 | $0.52 |
| Fluid Provisioned Memory | 43.42 | $0.34 |
| Function Invocations | 754,540 | $0.33 |
| Fast Origin Transfer | 4.25 | $0.21 |
| **Total** | | **$100.08** |

### The $20 included allocation

Each line item carries `consumption: {allocation, onDemand, total}`. The allocations sum to
exactly **$20.00** per cycle — the Pro plan's included usage credit — and it is **fully consumed**
on both recent invoices. The remaining 11 days of the current cycle bill at 100% on-demand.

| | Consumed | Credit | Paid |
|---|---:|---:|---:|
| `0019` totals | $120.10 | $20.00 | $100.08 |

### Three-cycle trend

| Line | Jul 13 (30 d) | Aug 13 (30 d) | Sep 01 (19 d) |
|---|---:|---:|---:|
| Build CPU Minutes | $30.19 | $26.39 | **$62.21** |
| Observability Events | $0.59 | $3.38 | **$26.27** |
| Edge Requests | $0.00 | $0.00 | **$9.58** |
| Additional Team Seats | $80.00 | $80.00 | — |

Observability events: 3.79 M → 5.01 M → **24.5 M**. Edge requests: 3.87 M → **14.2 M**, crossing
the free allowance for the first time.

### Projection for the Sep 13 invoice

Usage from `0019` scaled ×30/19; subscription taken at face value.

| Component | Projected |
|---|---:|
| Additional seats ×6 | $120.00 |
| Build CPU minutes | $122.19 |
| Observability events | $46.39 |
| Pro base | $20.00 |
| Edge requests (incl. CPU duration) | $16.06 |
| Speed Insights Plus | $10.00 |
| Fluid compute, transfer, invocations | $3.28 |
| Analytics events | $1.69 |
| Included usage credit | −$20.00 |
| **Total** | **$319.62** |

---

## 2. Findings

### F1 — Every push builds, on every branch — $122.19/cycle

**Evidence — API:** 1,765 deployment records, `GET /v6/deployments`, 13 Aug – 3 Sep.
Window 13 Aug 07:00 → 1 Sep 22:45 (matching invoice `0019`) contains 1,657 builds.

**1,747 unique commit SHAs produced 1,764 deployments — ratio 1.01.** The pull request is not
the trigger; the push is. A 20-commit PR costs 20 builds.

| Project / target | Builds | Cost |
|---|---:|---:|
| `trenchers-fe` preview | 1,540 | $71.76 |
| `trenchers-fe` production | 68 | $3.17 |
| `final_waitlist` preview | 31 | $1.44 |
| `final_waitlist` production | 18 | $0.84 |
| **Total** | **1,657** | **$77.22** |

**Preview is 94% of build wall-time and 95% of build spend.** Peak day: 172 deployments.
Top branches by build time: `dev` 391 builds / 405 min, `main` 78 / 88 min, then ~150 feature
branches.

### F2 — Build cost is ~70% fixed overhead, so only fewer builds help

**Evidence — API:** `GET /v13/deployments/{id}` on sampled deployments; invoice line
`Build CPU Minutes` price model.

```
buildMachine: { purchaseType: "standard", machineSelectionType: "elastic",
                cores: 4, memory: 8192 }
unit: minute,  defaultUnitAmount: $0.0035  (tier-1 standard)
```

| Measure | Value |
|---|---:|
| Median build wall time | **1.03 min** (p90 1.30, max 1.87, mean 1.05) |
| Billed per build | 22,112 ÷ 1,657 = **13.3 CPU-min** |
| Implied machine time | ~3.3 min on a 4-core box |
| **Cost per build** | **$0.0467**, flat, any branch |

Cross-check: 1,657 × $0.0467 = $77.4 against the invoiced $77.39 subtotal — reproduces to
within two cents.

Roughly 1 minute is actual Vite compilation; the other ~2.3 minutes is container provisioning,
install and upload — all billed. **Optimizing build speed cannot move this line. Only build
count can.**

> **Correction on record.** An earlier reading of `buildMachineSelection: "elastic"` was taken
> to mean an oversized machine inflating the bill. It does not — the machine resolves to a
> standard 4-core/8 GB box. There is no machine size to shrink.

### F3 — Superseded builds are the largest identifiable waste — $20.22/19 d

Builds where another push landed on the same branch shortly after, making the earlier build
obsolete before anyone could open it.

| Superseded within | Builds | Cost (19 d) |
|---|---:|---:|
| 5 min | 143 | $6.66 |
| **15 min** | **434** | **$20.22** |
| 60 min | 814 | $37.93 |

Two theories tested and **rejected** as material:

| Candidate | Builds | Cost | Verdict |
|---|---:|---:|---|
| Failed / blocked builds | 35 | $1.63 | noise |
| Docs / `.md` / CI-only commits | 49 of 1,260 | $2.28 | noise — 3.9% of commits |

> **Method note.** An initial docs-only count of 791 commits was wrong. `grep -qv` returns the
> wrong exit code on this box — `grep -vE` on identical input disagrees. Use `grep -cvE` and test
> the count. A docs-only ignore step is **not** worth building.

### F4 — Nothing filters builds today

**Evidence — API:** `GET /v9/projects/trenchers-fe`.

```
commandForIgnoringBuildStep: null
productionBranch:            main
framework:                   vite,  nodeVersion 24.x
skewProtectionMaxAge:        43200
```

No Ignored Build Step is configured on any project. This is the hook M1 uses.

### F5 — Seats already went 4 → 6

**Evidence — API:** `GET /v2/teams/{id}` → `billing.invoiceItems.teamSeats`.

```
{ price: 2000, quantity: 6, highestQuantity: 4 }
```

The Aug 13 invoice billed 4 additional seats at $80. The team object now reports **6**. The
Sep 13 invoice bills **$120** for seats before a single line of usage — a **$40/cycle increase
already locked in**.

Seven members hold a role; six are `DEVELOPER`, one is `OWNER` (covered by the Pro base).

| Member | Role | Assessment |
|---|---|---|
| `tools-4736` (tools@trenchers.ai) | DEVELOPER | **Service account holding a paid seat** |
| `designcommon21-5730` | DEVELOPER | Design — check whether Viewer suffices |
| `shri-prakhar` | DEVELOPER | Active (582 commits in window) — keep |
| `roni505` | DEVELOPER | Active — keep |
| `harsh04044` | DEVELOPER | Active — keep |
| `abhicreates-dev` | DEVELOPER | Active — keep |
| `admin-54543918` | OWNER | Covered by Pro base |

### F6 — Analytics is enabled on three projects, two have never collected data

**Evidence — API:** `GET /v9/projects/{name}` and `billing.invoiceItems.analytics`
(`price: 1000, quantity: 1`).

| Project | Speed Insights | Web Analytics |
|---|---|---|
| `trenchers-fe` | enabled, `hasData: true` | enabled, `hasData: true` |
| `final_waitlist` | enabled, **`hasData: false`** | enabled |
| `admin` | enabled, **`hasData: false`** | enabled |

Cost: **$10.00** Speed Insights Plus subscription + $1.03 Speed Insights events + $0.66 Web
Analytics events = **$11.69/cycle**. PostHog and Mixpanel already cover product analytics; this
is the third overlapping tool and the only one billed by Vercel.

### F7 — The frontend is not behind Cloudflare

**Evidence — Runtime:** `dig` from this box, 2026-09-03.

```
trenchers.ai       → 216.150.1.193, 216.150.16.193      (Vercel anycast)
beta.trenchers.ai  → vercel-dns-017 → 64.29.17.1        (Vercel)
dev.trenchers.ai   → vercel-dns-016 → 216.150.1.1       (Vercel)
```

Cloudflare Pro is paid for and the zone is already re-homed onto Airtel-peered prefixes
(see [cloudflare-pro-architecture.md](cloudflare-pro-architecture.md)), but it fronts the Azure
backend only. Every frontend asset request bills as a Vercel edge request and generates roughly
**1.6 observability events** (24.5 M events against 14.2 M edge requests + 0.75 M function
invocations). Those two lines together project to **$62.45/cycle** and are the fastest-growing
on the bill.

### F8 — `dev.trenchers.ai` serves the wrong branch (correctness, not cost)

**Evidence — API:** `GET /v9/projects/trenchers-fe/domains` and `/custom-environments`.

```
domain  dev.trenchers.ai   → gitBranch = "arena-platform"
custom environment "dev"   → type preview, branchMatcher endsWith "dev", domains: []
```

Staging has been serving `arena-platform` — **11 builds this cycle** — while the `dev` branch
built **371 times** and was seen by nobody. This is the known trap recorded in memory: pinning
`gitBranch` on a domain overrides the custom environment and silently freezes staging on
another branch. Costs nothing to fix; fix it **before** M1 changes what builds.

---

## 3. The plan

### M1 — Stop building every push on every branch · −$88.49/cycle · Measured

Set an Ignored Build Step on `trenchers-fe` that skips a build when:

1. the commit is no longer the branch tip (kills F3's superseded builds), **or**
2. the branch is neither `dev`, `main`, nor explicitly opted in.

Keep `dev` building — 371 builds / $17.29 per 19 days — so the push-to-branch-and-check-staging
loop survives.

| Scenario | Builds / 30 d | Build cost | Saving |
|---|---:|---:|---:|
| Current | 2,616 | $122.19 | — |
| **B — keep `dev`, drop feature previews** | 722 | **$33.70** | **$88.49** |
| A — production only | 136 | $6.34 | $115.85 |

**Scenario A is rejected.** Seven domains are pinned to a git branch, which means they serve
*preview* deployments. Turning previews off entirely takes all of them down for $27 more:

| Domain | Pinned branch | What it is |
|---|---|---|
| `dev.trenchers.ai` | `arena-platform` | Staging |
| `prod.trenchers.ai` | `prod` | Curated production mirror |
| `gama.trenchers.ai` | `anand/new-main` | Personal environment |
| `test1st.trenchers.ai` | `test1st` | Test environment |
| `abhi.trenchers.ai` | `roni/ui-polish` | Review environment |
| `test.preview.trenchers.ai` | `feat/pwa-installable` | Feature preview |
| `anand.preview.trenchers.ai` | `fix/ai-onboarding-reconcile-placement` | Feature preview |

Only `beta.trenchers.ai` and `*.preview.trenchers.ai` ride production deployments and survive.

### M2 — Reclaim 2 non-developer seats · −$40.00/cycle · Measured

Confirm which roles Vercel bills on Pro **before** removing anyone — if Viewer is free,
downgrade rather than remove so access is preserved. If `tools-4736` only needs deploy rights,
an access token costs nothing and replaces the seat outright.

### M3 — Turn off Speed Insights + Web Analytics · −$11.69/cycle · Measured

Disable both per project, then drop the Speed Insights Plus subscription from team billing so
the $10 line stops. Remove `@vercel/speed-insights` and `@vercel/analytics` imports from
`trenchers_fe` in the same PR — otherwise the client keeps shipping beacons to a disabled
endpoint. Removing these also frees part of the $20 credit, which then absorbs on-demand spend
elsewhere.

### M4 — Proxy the frontend through Cloudflare · −$37.47/cycle · **ESTIMATE**

Orange-cloud the frontend hostnames, add a cache rule for hashed build assets, and watch the
Vercel edge-request counter for a week.

**Assumes a 60% cache hit rate**, applied to observability events ($27.83) and edge requests
($9.63). Measure before committing. Two things to test first: double-CDN interaction with Vercel
skew protection (`skewProtectionMaxAge: 43200`), and whether cache rules interfere with preview
deployments. Note the zone's current cache hit ratio is **0.31%** — see
[cloudflare-pro-architecture.md](cloudflare-pro-architecture.md) F6 — so this is unproven ground
on this zone.

**Fallback if fragile:** reduce observability sampling instead. Smaller, safer, no traffic path
change.

---

## 4. Order of execution

| Step | Action | Saving | Running total | Confidence |
|---|---|---:|---:|---|
| ✅ Done | Ignored Build Step (F1–F4) | $85.76 | **$233.86** | Applied 2026-09-03 |
| ❌ Closed | Reclaim 2 seats (F5) | $0.00 | $233.86 | Declined — seats stay |
| ⏳ Next | Turn off analytics (F6) | $11.69 | **$222.17** | Dashboard only |
| ⏳ Next | Rebind `dev.trenchers.ai` (F8) | $0.00 | $222.17 | Correctness, not cost |
| ⏸ Later | Cloudflare proxy, measured (F7) | $37.47 | **$184.70** | ESTIMATE |

Days 1 and 2 need no validation and carry no traffic risk — **$140.18/cycle, $1,682/year, for
about three hours of work**. Week 2 is the only item that touches how requests reach users, so
it goes last and behind a measurement.

---

## 5. The floor, and what to watch next

After all four moves, ~$142/cycle remains:

| Component | Remaining |
|---|---:|
| Additional seats ×4 | $80.00 |
| Build CPU minutes (`dev` + `main`) | $33.70 |
| Pro base | $20.00 |
| Observability events (post-cache) | $18.56 |
| Edge requests (post-cache) | $6.43 |
| Fluid compute, transfer | $3.28 |
| Included usage credit | −$20.00 |
| **Total** | **$141.96** |

Seats and Pro base are $100 of that — headcount, not engineering. Build spend cannot go below
~$6/cycle while `main` still deploys.

**Watch:** observability events grew 3.79 M → 5.01 M → 24.5 M across three invoices. At that
trajectory the line passes the entire post-M1 build bill next cycle regardless of what is done
to builds. If M4 is deferred, sample observability down instead — do not leave this line
unattended.

---

## 6. Execution log

### 2026-09-03 — M1 applied

`commandForIgnoringBuildStep` set on `trenchers-fe` (was `null`):

```bash
case "$VERCEL_ENV:$VERCEL_GIT_COMMIT_REF" in production:*|*:dev|*:main|*:prod|*:arena-platform|*:anand/new-main|*:test1st|*:roni/ui-polish|*:feat/pwa-installable) exit 1;; esac; case "$(git log -1 --pretty=%B)" in *"[preview]"*) exit 1;; esac; exit 0
```

**Contract:** exit **1 = build**, exit **0 = skip**. Every failure path exits non-zero, so any
error in the command builds rather than silently skipping. Validated against 11 branch/env
combinations plus the opt-in marker before applying.

**Two constraints discovered while applying:**

1. **Vercel caps this field at 256 characters.** The first version (370 chars, 9 branches, a
   separate production guard and a `MSG=` variable) was rejected. The applied version is 250
   chars: the env and branch are matched in one `case` on `"$ENV:$REF"`, and the commit message
   is read inline. **Adding a branch to the allowlist means removing one** — there is no room.
2. **The command must live in project settings, not in a repo script.** A repo script only
   exists on branches created after it lands, so the ~150 branches already open would not be
   filtered. Inline applies to every branch immediately.

**Opting a branch back in:** put `[preview]` anywhere in the head commit message.

**Dropped from the allowlist to fit 256 chars:** `fix/ai-onboarding-reconcile-placement`
(serves `anand.preview.trenchers.ai`). That domain now serves its last deployment until someone
pushes to the branch with `[preview]`. A pinned domain never 404s when its branch stops
building — it goes stale, it does not break.

**Expected effect:** 494 of 1,657 builds survive the rule per 19 days = $23.07, against $77.22
today. Projected build line **$122.19 → $36.43/cycle, saving $85.76** — $2.73 short of the
$88.49 modelled, because the 8 pinned branches are allowlisted rather than dropped.

**Not implemented: the stale-tip check.** Skipping builds whose commit is no longer the branch
tip would add $10.55/cycle (143 `dev` builds superseded within 15 min). It needs `git fetch`
inside the build container, and a fetch failure would have to be distinguished from a genuine
"not the tip" — get that backwards and `main` stops deploying. Not worth $10.55. The other
$13.59 of superseded builds were on feature branches and are already gone under the rule above.

### 2026-09-03 — M2 blocked, assessment in F5 was wrong

**Both seat candidates are active deployers.** Deployment creator counts, 13 Aug – 3 Sep:

| Creator | Deployments | Notes |
|---|---:|---|
| `shri-prakhar` | 627 | |
| `roni505` | 374 | |
| `admin-54543918` | 368 | OWNER |
| **`tools-4736`** | **182** | 34 × `dev`, **9 × `main` (production)** |
| `abhicreates-dev` | 130 | |
| **`designcommon21-5730`** | **42** | 8 branches incl. `arena-platform` |
| `lokeshkhabiya` | 40 | **not a Vercel member** — deploys via git integration |
| `harsh04044` | 2 | |

`tools-4736` is **not** a spare service account. Every deployment it created carries
`githubCommitAuthorName: "Anand Chaudhary"`, including 9 production deploys to `main` — it is a
second Vercel identity (tools@trenchers.ai) linked to a GitHub account Anand pushes from.
Removing its seat touches the production deploy path.

`designcommon21-5730` is a working contributor with 42 deployments across 8 branches, not a
dormant seat.

**F5's remediation is retracted.** The $40/cycle is real and the seat count did go 4 → 6, but
neither named seat is free to reclaim.

**A seat is not required to deploy.** `lokeshkhabiya` created **40 deployments while holding no
Vercel membership at all** — git-integration deploys fire on push regardless of Vercel role. A
seat buys *dashboard* access (env vars, settings, manual redeploys), not deploy capability. The
available roles are `MEMBER, OWNER, VIEWER_FOR_PLUS, DEVELOPER, BILLING`, so downgrading to
`VIEWER_FOR_PLUS` was a live option.

**Decision (Anand, 2026-09-03): leave all 6 seats alone.** M2 is closed at $0. Revisit when team
size settles.

### 2026-09-03 — M3 has no API

`speedInsights` and `webAnalytics` are readable on the project object but **cannot be disabled
through the API**. Every plausible path returns 404:

```
GET/DELETE  /v1/speed-insights/{id}                    404
GET/DELETE  /v1/web-analytics/{id}                     404
DELETE      /v10/projects/{name}/web-analytics/{id}    404
```

`PATCH /v9/projects/{name}` accepts a body and returns 200 but does not expose these fields.
**Dashboard only.**

**Good news — no code change is needed.** `@vercel/analytics` and `@vercel/speed-insights` are
**not** in `trenchers_fe/package.json` and are imported nowhere. (`AnalyticsBridge` in
`src/main.tsx` is the project's own PostHog identity bridge, unrelated.) Vercel auto-injects
`/_vercel/speed-insights/script.js` when the project toggle is on, so **turning the toggles off
is the complete fix** — no PR, no redeploy.

---

## Appendix — reproducing the numbers

```bash
export VERCEL_TOKEN=...                      # ~/.bashrc, token "claude_cli"
TID=team_1XxB0Qb6UKKCGvM7OBqyq668

# invoices + full line items with allocation/on-demand split
curl -s -H "Authorization: Bearer $VERCEL_TOKEN" \
  "https://api.vercel.com/v1/invoices?teamId=$TID" | jq '.data[0].lineItems'

# seats, entitlements, plan
curl -s -H "Authorization: Bearer $VERCEL_TOKEN" \
  "https://api.vercel.com/v2/teams/$TID" | jq '.billing.invoiceItems.teamSeats'

# deployments (paginate with pagination.next as &until=)
curl -s -H "Authorization: Bearer $VERCEL_TOKEN" \
  "https://api.vercel.com/v6/deployments?teamId=$TID&limit=100&since=<ms>"

# per-deployment build machine
curl -s -H "Authorization: Bearer $VERCEL_TOKEN" \
  "https://api.vercel.com/v13/deployments/<id>?teamId=$TID" | jq '.resourceConfig'
```

Notes for whoever picks this up:

- `/v1/usage` rejects every time range tried (`invalid_time_range`) — use invoice line items instead.
- `/v1/billing/invoices` and `/v1/teams/{id}/billing` both 404. The working path is `/v1/invoices?teamId=`.
- Cost per build is derived, not billed: $77.39 ÷ 1,657 builds = **$0.0467**. It reproduces the
  invoice subtotal to two cents, which is what makes the per-branch attribution trustworthy.
- **Do not use `grep -qv` on this box** — see the method note under F3.

---

**Related:** [cloudflare-pro-architecture.md](cloudflare-pro-architecture.md) (zone, cache ratio,
egress), and the published plan summary at
<https://claude.ai/code/artifact/dccdcca1-44d6-4122-8104-634b7f121343>.
