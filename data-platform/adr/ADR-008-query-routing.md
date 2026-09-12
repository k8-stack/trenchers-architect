# ADR-008: Query routing and serving

**Status:** Accepted 2026-09-12

## Context
Three serving surfaces (st-api, st-indexerd HTTP, evm-api) with different auth/CORS/rate-limit postures; the FE holds four base URLs; board/terminal are served by the singleton ingest process (60–90 s blackout per deploy); the EVM board is a chain-wide query per poll; three services read ClickHouse directly with inconsistent guards; the AI relay forwards model SQL uninspected; no freshness headers.

## Decision
- **One gateway shape** `/{chain}/…` (Solana aliases kept), path-routed at Cloudflare/nginx to `st-serve-{chain}`; a chain registry check at the gateway; chain-neutral wire fields.
- **Serving out of the ingest process**: `st-serve-{chain}` (stateless) answers board/card/snapshot/search from the builder's snapshot and history through chproxy; `evm-api` merges into it; `st-api` keeps users/money/bots with reads regionalizable and writes home-only; `st-ws-server` unchanged (per-chain subscriptions).
- **chproxy in front of every ClickHouse reader**: per-consumer users, quotas, `KILL` on overrun, replica selection (sink vs read replica), response cache; workload classes `interactive`/`background`/`ai`; every statement guarded.
- **Freshness headers** on every serving response (`X-Data-Height`, `X-Data-Age-Ms`, `X-Board-Epoch/Tick`, `X-Settled-Through`) and per-chain SLOs.
- **Caching by data class**: board/cards/aligned candles at Cloudflare and in serve (seconds); per-user data never.
- Read-path debts (mint-first `trades_v2`, decimals-aware `trader_pnl_daily`, candle MV trust boundary, `creates(creator)` index, bounded `wt.fills`) closed as part of Stage 5.

## Alternatives considered
- A new unified gateway service in Rust: unnecessary; the three origins share a query grammar and path routing suffices.
- Keep serving inside the adapter for RAM locality: the builder's snapshot is the RAM; serve reads a copy; the blackout and coupling are not worth the locality.
- Direct ClickHouse access with per-service guards: today's shape; three unguarded statements exist; rejected.

## Why
Users must never notice an ingest deploy; a chain must be addressable by name, not by address shape; ClickHouse must be protected from its readers as a policy, not per query.

## Consequences
`st-serve` per chain; FE on `/chains`; chproxy as a required component; evm-api retired; Cloudflare rate rules in the repo.

## Revisit when
Serve-side merges across sharded builders are needed (elephant chain trigger).
