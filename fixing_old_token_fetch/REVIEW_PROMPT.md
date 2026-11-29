# Prompt: independent review of the old-token fetch research

Copy everything below the line into a new agent session started in
`/home/anand/TrenchersAI`.

---

You are reviewing a piece of research as an independent principal engineer.
Your job is to find what we missed and what we got wrong, and to say whether
our plan is the best one. This is research only: you change no code, no
config and no production data.

## The problem

Trenchers is a Solana trading terminal. When a user opens a token that has
not traded recently, the token page is blank:

- The chart says "No trades yet".
- The header shows no price and no market cap.
- The trades tape is empty.
- The holders list is empty or nearly empty.
- Bubbles and liquidity show nothing.

These tokens did trade and we believe we still store their history. About
3 million of the 4.6 million tokens we have indexed have been silent for more
than 30 days, so most of what we store opens as a blank page.

## What we want

1. A token with recent activity loads fast, as it does today.
2. A token with no recent activity still loads its real history: chart, last
   price, tape, holders. Some extra latency is acceptable. A blank page is
   not.
3. "Empty" means "this token has no data". It never means "we did not look",
   "we refused to look" or "the read failed".
4. We are willing to restructure anything (tables, tiers, the card, the read
   paths) if it makes this better, even by a small amount. We want the best
   design, not the smallest patch.

## What exists already

A first team researched this end to end and wrote
`architect/fixing_old_token_fetch/README.md`. It covers storage, the write
path, the in-memory registry and token cards, every read route, the frontend,
and a ranked list of 12 fixes.

**Do not open that README yet.** We want your conclusions before you see
ours, so that you do not simply confirm them. The work has three phases and
the order matters.

## Phase 1: research it yourself, without reading our README

Trace one token page from storage to pixels and form your own view of why an
old token is blank and what the best fix is. Cover all of this:

- **Storage.** Every ClickHouse table a token page reads: engine, sort key,
  partitions, TTL, storage policy, which disk the parts are on. The tiers:
  local disk and Azure blob. Is each table shaped correctly for per-token
  reads? What is deleted, and when? What is kept forever?
- **Write path.** How trades, candles (every rung and currency), summaries,
  token cards and holders get written. Materialized views, backfills,
  repairs. Where can a token end up with a hole?
- **Registry and token cards.** The in-memory registry: what it holds, when
  it evicts, what it writes on eviction. How a card is rebuilt for a token
  that is no longer in memory. What a "cold" card contains and where each
  field comes from.
- **Every read route** under `/terminal/{mint}/` (candles, trades, marks,
  liquidity, snapshot, open, holders, top-traders, dev-tokens, status,
  first-candle) and `/pulse/token/{mint}`. For each one: the exact SQL, the
  time window and what anchors it, the limits and timeouts, the caches, and
  what it returns when it finds nothing, refuses, or fails.
- **Candle trust.** How a day of candles becomes trusted or untrusted, what
  that does to reads, and whether an untrusted day can ever recover.
- **Frontend.** How the chart decides there is no history, how the header,
  tape and holders handle a cold token, and which empty states the user
  sees.
- **Query cost.** What the per-token queries cost today, from the query log.

For every claim, check it against production. Code tells you what should
happen; production tells you what does. Pick your own test tokens: several
that are active, and several that last traded 30, 60 and 90 or more days ago.
Call the real endpoints for them and record what comes back.

Then design the solution you would build if you owned this. Think about
alternatives seriously, including ones that change the storage layout, and
say why you chose what you chose.

Write your Phase 1 conclusions down before moving on (in your working notes,
not in the repo), so that Phase 2 cannot quietly rewrite them.

## Phase 2: read our README and compare

Now read `architect/fixing_old_token_fetch/README.md` in full. Go through it
claim by claim:

- **Verify.** Re-check every number and every factual claim against
  production and code. Do not trust it because it is written down. Several
  items are marked "inferred"; try to prove or disprove each one.
- **Compare.** Where do your findings match ours? Where do they differ, and
  who is right? Show the evidence.
- **Find the gaps.** What did we miss entirely? Section 9 of the README
  lists what we did not cover; investigate those items. Look especially for
  failure modes on tokens that are neither fully active nor long dead
  (silent 8 to 32 days), tokens older than 13 months, tokens with no card
  row, graduated tokens, and tokens on launchpads other than pump.fun.
- **Challenge the plan.** Is each of the 12 fixes correct, safe and in the
  right order? Would any of them cause a new problem (load on blob, cache
  staleness, wrong prices, a thundering herd)? Is there a simpler or better
  design? We rejected re-sorting `trades` by mint and adding a daily candle
  table; were we right?
- **Check the definition of done.** Would the checks in section 8 actually
  prove the problem is fixed for users?

## Phase 3: write the review

Create `architect/fixing_old_token_fetch/REVIEW.md`. Do not edit
`README.md`. The review must stand on its own for a reader who has only read
the README. Lead with your verdict, then:

1. **Verdict.** Is the README's diagnosis right? Is its plan the best one?
   Two or three sentences.
2. **Confirmed.** Claims you re-verified, briefly.
3. **Wrong or imprecise.** Each claim that did not hold, with the evidence
   and the correct statement.
4. **Missed.** New findings, each with evidence, impact, and how many tokens
   or users it affects.
5. **Your independent design.** What you concluded in Phase 1 before
   reading ours, and how it differs.
6. **Recommended plan.** One merged, ranked list of fixes: ours, yours, and
   any of ours you would drop or reorder, with the reason for every change.
7. **Open questions.** What you could not settle and what would settle it.

Mark every statement as verified on production, verified in code, or
inferred. Give file paths with line numbers, the SQL you ran, and the
endpoints you called, so that someone else can repeat each check.

## How to access things

- **Backend code:** `solana-terminal`. The local checkout is stale. Read
  files with `git -C /home/anand/TrenchersAI/solana-terminal show
  origin/main:<path>` after `git fetch origin main`. Never pull, stash or
  check out in that checkout. The indexer lives in `crates/st-indexer/src/`
  (`http_server.rs`, `terminal/`, `registry/`, `candle_trust.rs`,
  `persistence/`), migrations in `migrations/clickhouse/`, production
  config in `k8s/frankfurt/apps/st-indexerd.yaml`.
- **Frontend code:** `trenchers_fe`, also read from `origin/main`. Start in
  `src/lib/tradingview/` and `src/lib/terminal-*.ts`.
- **Production ClickHouse:** database `pulse`, through the `trenchers-ops`
  MCP tools `ch_query`, `ch_schema`, `ch_tables`. Read-only. The
  `trenchers-ops-ro` server is down; use `trenchers-ops`. Queries
  occasionally flake; retry once. `system.parts`, `system.tables`,
  `system.query_log` and `system.part_log` are readable.
- **Production API:** `https://franktrench-pulse.trenchers.ai`. Send a
  non-empty generic User-Agent such as `audit-probe/1.0`, or the request is
  blocked. Opening a token through the API can warm it into memory and
  change what later calls return, so record the first response.
- **Logs and metrics:** `trenchers-ops` MCP tools `logs_query` and
  `prom_query`.

## Rules

- Read-only everywhere. No code changes, no commits, no pull requests, no
  writes to ClickHouse, no deploys, no flag changes. `main` is production.
- Keep load light on production: bound every query by mint and time, use
  `LIMIT`, and do not run wide scans over `pulse.trades`, which is hundreds
  of GiB on blob storage.
- Do not send the company name, user names or email addresses to any
  outside service.
- This is a large job. Split the reading across subagents by area if you
  can, and verify their key claims yourself before relying on them.
- If something you find looks like an active production risk rather than a
  design gap, put it at the top of the review under its own heading.

The only file you create is `architect/fixing_old_token_fetch/REVIEW.md`.
Finish by summarising, in a few lines, the verdict and the three most
important things we missed.
