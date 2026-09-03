# Greptile — Complete Feature Inventory

**Status:** Reference. Config shipped (st#1837, fe#3361, both 5/5, both unmerged into `dev`)
**Date:** 2026-09-03
**Org:** `TrenchersAI` — Greptile installed on `solana-terminal` and `trenchers_fe` (bot: `greptile-apps[bot]`)
**Config:** `.greptile/config.json` + `.greptile/files.json` at the root of both repos
**Docs:** login-gated at greptile.com/docs, but every page is readable unauthenticated by appending `.md`
(`https://www.greptile.com/docs/<path>.md`); `https://www.greptile.com/docs/llms.txt` is the full index.

Status tags: **LIVE** = in use today. **OFF** = available on our plan, not enabled. **UNKNOWN** = needs a
dashboard check I cannot do from here. Treat `UNKNOWN` as an open question, not a fact.

---

## 0. First, a correction

The three lines that prompted this doc —

> Backward compatibility / Security vulnerabilities / Review-policy enforcement

— are **not Greptile features**. They are the three bullets Harsh wrote in
[TRE-821 "Add layered automated code reviews"](https://linear.app/trenchersai/issue/TRE-821/add-layered-automated-code-reviews),
our own backlog ticket. Greptile quoted them back because it read the issue during review of st#1837.

Mapping that ticket onto what Greptile can actually do:

| TRE-821 item | Greptile covers it? | Feature |
|---|---|---|
| Backward compatibility — API/schema contract testing, breaking-change detection | **Partly** | Graph-based context flags impacted callers; TREX (§6) runs the branch and catches runtime breakage. Neither is true contract testing — that stays our job. |
| Security vulnerabilities — dependency, secret, SAST scanning | **Yes, fully** | Security Check (§6): Opengrep rules + SCA/CVE + AI chained-exploit analysis. **Not enabled.** |
| Review-policy enforcement — required checks, consistent coverage | **Yes** | Custom rules, `statusCheck`, auto-approve, PR filters (§3, §4, §9). This is the bullet st#1837/fe#3361 deliver. |

So one of the three is already shipped, one is a switch away, and one is only half-solvable by Greptile.

---

## 1. What we run today

Everything in this section is verified from live PR data, not from docs.

| Feature | Status | Evidence |
|---|---|---|
| PR review with confidence score + inline comments | **LIVE** | st#1837 reached 5/5 over 3 reviews |
| `.greptile/` repo config (rules, scoped context) | **LIVE** | Review 1 cited `.greptile/config.json` under `Context used:` |
| Custom rules with `id` / `scope` / `severity` | **LIVE** | 7 rules in st, 6 in fe |
| Scoped context files (`files.json`) | **LIVE** | 27 entries in st, 11 in fe |
| `triggerOnUpdates` — re-review every push | **LIVE** (new) | Reviews (2) and (3) fired automatically. **See §11 — this has a cost.** |
| Linear issue context | **LIVE** (2026-09-02) | Verified: Greptile replied *"I can read TRE-821 directly"* and reproduced the issue verbatim |
| Auto-indexed `CLAUDE.md` | **LIVE** | st#1870's `Context used:` cites `CLAUDE.md` off `main` — this worked before we configured anything |
| Fix-in-agent buttons (Claude Code / Cursor / Codex) | **LIVE** | Present on every inline comment |
| Greploop badge ("Fix all") | **LIVE** | Present in the review summary |

---

## 2. The review itself

What Greptile produces on every PR. All of this is on by default.

| Component | What it is | Status |
|---|---|---|
| **PR summary** | Prose summary written into the **PR description**, not the review body | LIVE |
| **Confidence score** | 0–5. 5 = production ready, 4 = minor polish, 3 = implementation issues, 2 = significant bugs, 0–1 = critical | LIVE |
| **Inline comments** | Anchored to file + line | LIVE |
| **Severity badges** | **P0** critical (security, data loss, crashes) · **P1** high (bugs, wrong behavior, edge cases) · **P2** medium (quality, maintainability) | LIVE |
| **Comment types** | `logic`, `syntax`, `style` — we run `["logic","syntax"]`, style off | LIVE |
| **Issues table** | Table of every finding | LIVE (default) |
| **Important Files Changed** | Per-file overview table | LIVE |
| **Diagrams** | Auto-selected: **Sequence** (multi-service/API flows), **Entity Relation** (schema changes), **Class** (hierarchy changes), **Flow** (control/business logic) | LIVE (default; not seen on our config-only PRs) |
| **Review counter** | "Reviews (N)" + last reviewed commit + a **Re-trigger** link | LIVE |
| **Status emoji** | 👀 analyzing (~3 min) · 👍 complete · 😕 failed | LIVE |
| **Source Used / Context used** | Cites what it read (files, issues) | LIVE but **unreliable** — renders inconsistently; see §12 |

---

## 3. Triggering and noise control

| Feature | What it does | Status |
|---|---|---|
| `@greptileai` / `@greptile-apps` | Manually trigger a review from a PR comment. Also bypasses the 100-file limit | LIVE (used to rescue fe#3361) |
| Ask questions inline | `@greptileai check for memory leaks`, `is this thread-safe?` — and it answers about linked Linear issues | LIVE (verified) |
| `triggerOnUpdates` | Review every push, not just PR open. **Default `false`** | LIVE — we turned it on |
| `triggerOnDrafts` | Review draft PRs. Default `false` | OFF |
| `skipReview: "AUTOMATIC"` | Disable auto-review, keep manual triggers | OFF |
| `strictness` | 1 = verbose, 2 = default, 3 = critical only | LIVE at 2 |
| `commentTypes` | Filter `logic` / `syntax` / `style` | LIVE, style off |
| `ignorePatterns` | `.gitignore` syntax, newline-separated string | LIVE |
| `fileChangeLimit` | Skip PRs over N changed files | OFF — but a **100-file default already bites us**, see §12 |
| `labels` / `disabledLabels` | Only/never review PRs with these labels. Globs allowed | OFF |
| `includeAuthors` / `excludeAuthors` | Filter by author. `dependabot[bot]` works literally | OFF |
| `includeBranches` / `excludeBranches` | Filter by target branch | OFF |
| `includeKeywords` / `ignoreKeywords` | Skip/require keywords in title or description | OFF |
| `statusCheck` | Post a **GitHub status check** instead of "X files reviewed" comments. Makes review a **required check** | **OFF — this is what TRE-821's "required checks" asks for** |
| `statusCommentsEnabled` | Toggle the summary comment | OFF |
| `shouldUpdateDescription` | Write summary into PR description vs. a comment | LIVE (effectively on) |
| `updateSummaryOnly` | Summary only, no inline comments | OFF |
| `hideFooter` | Hide the Greptile footer | OFF |
| Section toggles | `summarySection`, `issuesTableSection`, `confidenceScoreSection`, `sequenceDiagramSection` — each takes `included` / `collapsible` / `defaultOpen` | OFF (defaults) |

---

## 4. Context and customization

### Three config surfaces, in precedence order

1. **`.greptile/` folder** — highest. Cascading per-directory, with `disabledRules` by id. **What we use.**
2. **`greptile.json`** — repo root, single file. Superseded by `.greptile/` in the same directory. We have none.
3. **Dashboard** — org-wide defaults. Lowest.

Config is read from the **PR's source branch**, so a branch cut before our PRs merge won't pick it up until it rebases.

### `.greptile/` files

| File | Purpose | Status |
|---|---|---|
| `config.json` | Settings + structured `rules` (with `id`, `scope`, `severity`, `enabled`) + `disabledRules` | LIVE |
| `rules.md` | Free-form markdown rules, scoped to the directory tree. No severity, no disable-by-id | OFF |
| `files.json` | Point the reviewer at existing repo docs, each with optional `scope` globs | LIVE |

### Context sources

| Feature | What it does | Status |
|---|---|---|
| **Graph-based codebase context** | Indexes files, functions, classes, imports, dependencies; reasons about ripple effects beyond the diff | LIVE (automatic) |
| **Auto-indexed rule files** | Picks up `CLAUDE.md`, `AGENTS.md`, `.cursor` rules with no config | LIVE (automatic) |
| **Per-directory cascading config** | `.greptile/` in subdirectories, inheriting and overriding parents — built for monorepos | OFF |
| **Cross-repo context / Repo Clusters** | `context.repos: ["owner/repo"]` — read related repos during review | **OFF — high value for us**, see §13 |
| **`customContext`** (greptile.json form) | `rules`, `files`, and `other` (free-text with scope) arrays | N/A — `.greptile/` equivalent in use |
| **Knowledge bases** | Greptile synthesizes living architecture docs of the repo (`index.md` + `docs/**.md`), readable over MCP | UNKNOWN — may need enabling |
| **Partner context** | Reviews against vendor-supplied guidance for **OpenAI, Vercel, Stripe, PostHog, Datadog, WorkOS, Braintrust, Mintlify**; findings carry the partner logo + doc link | LIVE (automatic) — we use Vercel, PostHog, OpenAI |

---

## 5. Issue trackers

| Feature | What it does | Status |
|---|---|---|
| **Linear** | Finds the issue from PR title, description, or **branch name**; reads description, comments and acceptance criteria; answers follow-up questions about it; cites what it opened | **LIVE — verified 2026-09-03** |
| Linear team scoping | Limit which Linear teams it may read (pencil icon on the Linear row) | OFF — currently the whole workspace |
| Linear instructions field | Tell it how we use Linear, e.g. "acceptance criteria live in the description" | OFF — worth filling in |
| **Jira + Confluence** | Same capability against Atlassian | N/A |

Both are org-level OAuth, admin-only, read-only, and apply to every repo in the org.

---

## 6. Beyond static review — the two big unused products

### TREX (Test, Run, EXecute) — runtime validation · **OFF**

Runs the PR branch in a **sandbox** to find bugs that only appear at runtime.

- Understands the change against our repo, test suite and stack
- Spins up services, dev servers, mocks, API calls, browser agents, or targeted tests
- Writes targeted tests for the PR including edge cases
- Attaches **logs, screenshots, traces, scripts, videos, API output** to the failing PR comment
- Vendor claim: catches ~20% more bugs than review alone
- Costs **3 credits** per review instead of 1
- Configurable: when it runs, and which PRs it runs on

*Relevance:* this is the closest thing to TRE-821's "breaking-change detection", and the only layer that would
catch the class of bug we keep finding in production — the WS reconnect loop, the double-submit money bug,
the cache-leak shapes. Static review cannot see those.

### Security Check · **OFF**

Three scan types on every PR:

1. **Opengrep rule-based scanning** — deterministic pattern matching for dangerous constructs
2. **SCA** — dependency check against known CVE databases
3. **AI chained-exploit analysis** — context-aware, catches what static tools miss

*Relevance:* this **is** TRE-821's "Security vulnerabilities" bullet, in full. GitHub is currently reporting
8 Dependabot vulnerabilities on `solana-terminal`'s default branch (1 high, 4 moderate, 3 low) that nothing
in our pipeline reviews at PR time.

---

## 7. Agent and IDE integration

| Feature | What it does | Status |
|---|---|---|
| **Fix with your Agent** | One-click send of a finding — file, line, suggested code — to **Claude Code, Codex, Cursor, Devin, Conductor** | LIVE (buttons present) |
| **Fix All** | Sends every finding at once from the summary | LIVE |
| **Greploop** | Iteratively fix and re-review until 5/5 with zero unresolved comments. Exactly our CLAUDE.md merge rule, automated | **OFF — installable as a Claude Code skill** |
| **`check-pr` skill** | Claude Code skill to pull and triage a PR's comments | OFF |
| **Greptile MCP server** | Tools for PRs, reviews, comments, custom context, knowledge bases | OFF |
| **Claude Code plugin** | View and resolve review comments in-editor | OFF |
| **Codex plugin** | Same for Codex | OFF |
| Org-wide default agent | Set the team's default "Fix with" target | UNKNOWN |

### MCP tools available

`list_pull_requests` · `get_merge_request` · `list_merge_request_comments` · `list_code_reviews` ·
`get_code_review` · `trigger_code_review` · `search_greptile_comments` · `list_custom_context` ·
`get_custom_context` · `search_custom_context` · `create_custom_context` · `list_knowledge_bases` ·
`list_knowledge_base_documents` · `get_knowledge_base_document` · `search_knowledge_base`

### Greptile CLI · **OFF**

Reviews the **working tree locally — no push, no CI run, no PR**:

```
greptile login / whoami          greptile review --resume
greptile review                  greptile review --diff [--context N]
greptile review --branch main    greptile review --json | --agent
greptile review --instructions "focus on error handling in the retry logic"
greptile review --include .env   # opt in a normally-excluded sensitive file
greptile review show [ID]        greptile review status [--commit SHA]
greptile config [path]           # inspect the *effective* config for a file
greptile settings list|get|set|unset
```

`greptile review status` exit codes: `0` reviewed · `1` no review/signed out · `2` bad invocation ·
`3` running · `4` failed · `5` cancelled.

*Relevance:* `greptile config <path>` would let us verify our `.greptile/` scoping without opening a PR, and
local review would cut credit spend (§11) by catching findings before the PR exists.

---

## 8. Learning and memory · LIVE (automatic), unused deliberately

| Mechanism | What it does |
|---|---|
| **Reactions** | 👍 = more like this · 👎 = stop flagging this · no reaction = weak negative over time |
| **Replies** | Explaining *why* something is our pattern teaches it the rule |
| **Reading team comments** | Learns standards from what humans say on PRs, not just Greptile threads |
| **Commit-based learning** | Watches what actually gets merged |
| **Adaptive noise filtering** | Suppresses categories the team routinely ignores |
| **Learning thresholds** | Needs repeated signal before it changes behavior |
| **Custom Rules Discovery** | **Auto-generates candidate rules from team discussions** and offers them as Suggested Rules to accept |

*Note:* our CLAUDE.md forbids dismissing findings, which means we never 👎 anything. That's a deliberate
policy choice, but it does mean the learning system gets almost no signal from us. Suggested Rules is
worth checking in the dashboard regardless.

---

## 9. Auto-approve PRs · **OFF**

Greptile can **approve** a PR that passes a clean 5/5 review.

- `autoApprove.enabled`, `autoApprove.riskCeiling`: `low` | `medium` | `high` | `critical`
  - **low** = docs, tests, styling, small changes · **medium** = ordinary business logic ·
    **high** = dependency updates, build/runtime config, core shared modules
- `autoApprove.filters`: `excludePaths` (both sides of a rename count), authors, branches, labels,
  keywords, `fileChangeLimit`, repositories
- Cascading merges **strictest-wins**: `enabled` must be true in every touched scope, exclude lists union,
  include lists intersect, numeric limits take the minimum

*Relevance:* a large share of our PR volume is small agent-authored test/doc/refactor commits
(`test(st-indexer): dedup the flag keys through a Vec`). `riskCeiling: "low"` with `excludePaths` on
`migrations/**`, `crates/st-engine/**`, `crates/st-signing/**`, `k8s/**` would clear those automatically.

---

## 10. Org, analytics and deployment

| Feature | What it does | Status |
|---|---|---|
| **Analytics dashboard** | PRs reviewed · critical bugs caught · **addressed rate** · average time to merge · comments, by team/repo/author | UNKNOWN — never looked at |
| Org/team hierarchy + roles | Org roles and team roles, settings inheritance | UNKNOWN |
| Auto-enable new repositories | New repos get review with no setup | UNKNOWN — **we should check; `trenchers-ops`, `admin`, `parser`, `waitlist-v3` have no Greptile** |
| Sync settings across teams | Push one team's config to others | OFF |
| **Self-hosting** | Docker Compose (≤100 devs) or Kubernetes via the `akupara` Helm chart; AWS Terraform one-command path; air-gapped supported | N/A |
| **SSO/SAML** | Enterprise, BoxyHQ Jackson for self-hosted | N/A |
| Network rules | Published IP ranges for allow-listing when the code host blocks public internet | N/A |
| Bring-your-own LLM | Self-hosted installs choose the provider | N/A |

---

## 11. Billing — the thing to check before anything else

**Pro is $30/seat/month and includes 50 credits per seat. 1 credit = 1 standard review. 1 TREX review =
3 credits. Extra credits are $1 each. A "seat" is any developer who got a review that billing period.**

Our measured volume over the last 30 days:

| Repo | PRs created (30d) |
|---|---|
| `solana-terminal` | **767** |
| `trenchers_fe` | **714** |
| **Total** | **~1,481** |

Sampled commits per PR on the last 10 merged st PRs: **2.0**.

At one review per PR that is ~1,481 credits/month. **`triggerOnUpdates: true`, which I enabled in both
configs, reviews every push** — so the realistic figure is somewhere between 1,481 and ~3,000 credits/month.
Covering 1,481 credits from included allowance alone needs ~30 seats. Anything above allowance is $1 each.

**This is the single highest-impact unknown in this document.** Three things to confirm in the dashboard
before touching anything else:

1. What plan are we on, and how many credits are included?
2. What did last month actually cost?
3. Are we already paying overage?

If credits are tight, the levers in priority order are:
- **`excludeAuthors`** for bot-authored PRs, and `disabledLabels` for release/dev-merge PRs
- **Turn `triggerOnUpdates` back off** and rely on `@greptileai` for re-review (costs us the automation, and
  contradicts our 5/5 policy — a real trade-off, not a free win)
- **Greptile CLI locally** — a local review costs nothing against PR credits and catches findings pre-PR
- **`skipReview: "AUTOMATIC"`** on low-value paths

Two discounts we may qualify for and are not using:
- **50% off for pre-Series A startups** with under $2M revenue in the last 12 months
- **Free for qualified OSS** (MIT/Apache, non-commercial) — not us, but worth knowing

---

## 12. Traps — verified, not theoretical

1. **A review can silently never run.** `fe#3361` sat 20 hours with no review while every other FE PR had
   one. Our merge gate treats silence as a pass, so **a skipped review is indistinguishable from a clean
   one**. Check the PR body for a `greptile_comment` block before trusting a green PR.
2. **PRs over 100 changed files are skipped** with a `Too many files changed` comment. This has already
   eaten st#345, #379, #410, #428, #441 — none were ever reviewed despite the 5/5 rule.
3. **`Context used:` renders inconsistently.** Reviews 2 and 3 of st#1837 had no such section yet
   demonstrably used the config. **Never infer "it didn't read X" from a missing citation.** To check
   whether it can see something, reply to an inline comment and ask — it answers.
4. **The summary lives in the PR description, not the review body.** `gh api .../reviews` returns
   `body_len=0` for every Greptile review; that is normal. Read the PR body for the score.
5. **Editing a PR body wholesale wipes Greptile's block.** It re-appends on the next review.
6. **Config is read from the PR's source branch.** Branches cut before st#1837/fe#3361 merge won't get any
   of this until they rebase on `dev`.
7. **`triggerOnUpdates` defaults to `false`.** Before this change, pushed fixes were never re-reviewed
   automatically — our 5/5 policy had been running on manual nudges without anyone noticing.
8. **`trenchers_fe` runs CodeRabbit too** (`coderabbitai[bot]`). Two AI reviewers on the same PRs, both
   billing. TRE-821 is the right place to decide whether that is deliberate.

---

## 13. Recommended next steps, in order

| # | Action | Why | Effort |
|---|---|---|---|
| 1 | **Check plan + last month's bill** (§11) | Everything else depends on it; we may already be in overage | 5 min, dashboard |
| 2 | **Merge st#1837 + fe#3361** into `dev`, then `main` | Both 5/5. Nothing applies to other branches until they merge | 10 min |
| 3 | **Scope Linear to the Engineering team** + fill the Instructions field | Currently readable across the whole workspace | 5 min, dashboard |
| 4 | **Turn on `statusCheck`** | Makes review a required GitHub check — closes TRE-821's "required checks" and fixes trap #1 | 1 line |
| 5 | **Enable Security Check** | Delivers TRE-821's security bullet outright; we have 8 open Dependabot findings | dashboard |
| 6 | **Add `excludeAuthors` for bots** | Direct credit saving | 1 line |
| 7 | **Set `context.repos`** to cross-link `solana-terminal` ↔ `trenchers_fe` | Backend and frontend share wire contracts; today neither review can see the other side. This would catch FE/BE contract drift — the exact "backward compatibility" gap in TRE-821 | 1 line each |
| 8 | **Trial TREX on one repo** | The only layer that catches runtime bugs. 3× credits — trial before committing | dashboard |
| 9 | **Install the greploop skill** | Automates the fix-until-5/5 loop our CLAUDE.md mandates by hand | 1 command |
| 10 | **Consider auto-approve** at `riskCeiling: low` with `excludePaths` on money/migration/k8s paths | Much of our 1,481 PRs/month is small agent-authored churn | 10 lines |
| 11 | **Enable Greptile on `trenchers-ops`** | It deploys straight to production on push to `main` and has no review layer at all | dashboard |
| 12 | **Review Suggested Rules** in the dashboard | Auto-discovered from our own PR discussions | 10 min |

---

## Sources

- [Docs index (llms.txt)](https://www.greptile.com/docs/llms.txt) — every page readable with a `.md` suffix
- [greptile.json Reference](https://www.greptile.com/docs/code-review/greptile-json-reference.md)
- [.greptile/ File Reference](https://www.greptile.com/docs/code-review/greptile-config-reference.md)
- [Linear Integration](https://www.greptile.com/docs/linear-integration.md)
- [Anatomy of a Review](https://www.greptile.com/docs/code-review/first-pr-review.md)
- [Controlling Nitpickiness](https://www.greptile.com/docs/code-review/controlling-nitpickiness.md)
- [Auto-approve PRs](https://www.greptile.com/docs/code-review/auto-approve-prs.md)
- [Memory and Learning](https://www.greptile.com/docs/how-greptile-works/memory-and-learning.md)
- [Greptile CLI](https://www.greptile.com/docs/code-review/greptile-cli.md)
- [MCP Tools Reference](https://www.greptile.com/docs/mcp-v2/tools.md)
- [TREX](https://www.greptile.com/trex.md) · [Security Check](https://www.greptile.com/security-check.md) · [Pricing](https://www.greptile.com/pricing.md)
