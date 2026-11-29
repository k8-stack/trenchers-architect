# Integrate Candle (candle.tv): session prompt

You are a new Claude Code session. Your only job is to integrate **Candle (candle.tv)**
END TO END, into the Trenchers indexer (`solana-terminal`) AND the frontend
(`trenchers_fe`), following every check in this
file. Work on your own, and stop only at the "Stop and ask" points.

## Goal
A new parser for Candle's `gated_bonding_curve`: create, swap and two-step graduation to Meteora DAMM v2.

## Your assignments
- **Event-index band:** `candle` = **34_000**
- **Research file:** `architect/parser-integration/research/launchpads-B.md`, section on Candle (candle.tv).
- **Model it on:** `parsers/sugar.rs` for emit_cpi events, and the DBC-to-DAMM v2 graduation handling for the migrate side.
- **Notes folder:** write recon and findings to `architect/parser-integration/candle/recon.md`.

## Facts from research (2026-11-20). Re-verify each one on chain.
- **Program:** `6wXTwJwdtA5RhNu6VyYnBzrV51TbsMpTbo5kZv2zdssG`, upgradeable. Last upgraded 2026-11-05, so pin the IDL version.
- **Indexer docs:** https://docs.candle.tv/ecosystem-integrations/solana-market-identification.md. Candle wrote these for Axiom, GMGN and Fomo.
- **IDL:**
  - On chain: `J3jFy9rBfH7YTQJabNrUAFb6Nj9pgf1godrUWkF2GkGY`.
  - Hosted: https://docs.candle.tv/idl/gated_bonding_curve.json
  - Local copy: `architect/parser-integration/idl/candle_gated_bonding_curve.json`.
- **Attribution signer:** `CNDLVYCkAw5agDbwpSDKiagdyqBdbSgxP4kmysbt24Y2`, read-only, on every launch.
- **Discriminators:**

  | Name | Kind | Bytes |
  |---|---|---|
  | `initialize_pool` | instruction | [95,180,10,172,84,174,232,40] |
  | `buy` | instruction | [58,30,190,32,188,101,164,184] |
  | `sell` | instruction | [19,60,200,100,34,177,72,204] |
  | `SwapExecuted` | event | [150,166,26,225,28,89,38,79] |
  | `PoolInitialized` | event | [100,118,173,87,12,198,254,229] |
  | `PoolMigrated` | event | [250,204,24,195,37,253,152,6] |
  | `Pool` | account | [241,154,109,4,17,177,109,188] |

- **Events:** emitted with `emit_cpi`. `SwapExecuted` carries pool, user, amounts, fee, is_buy, reserves and migration_threshold.
- **Name, symbol and uri:** from the Metaplex metadata in the create tx.
- **Curve:** two-segment concentrated liquidity in Q64 sqrt price. Tokens are SPL Token. About 85% of supply sells on the curve.
- **Quote:** SOL, USDC or CNDL (`9dXSV8VWuYvGfTzqvkBeoFwH9ihVTybDuWo5VaJPCNDL`).
- **Graduation, in two steps:**
  1. The threshold buy sets `is_migrated` and emits `PoolMigrated`.
  2. Candle's service then calls `withdraw_for_migration` (`MigrationWithdrawn`) and creates a Meteora DAMM v2 pool.

  There is no on-chain graduate instruction that names the pool.
- **Evidence txs:**
  - Create: `3b8qrSBDhpvwZhZk6iZiyp3yFhEVkXfMYxufeCWS8Ci46t6wWHvpif9YTd24qaN7GH6u7wAqXbjMwZCqBVTpJ5fA` and `48FAKusdN2wCDbWFriS1TU4AzyS45oj7tXHhGAm71xnuMRZsV8XGZotdAr1BaNdNKGdx7aNDQcgKJz8AuKvFgVVd`
  - Buy: `K4NNuTjeu1iWPPR4phbYpg8BmVfSHTFoKzmSenodQssdVR2WDhnQ2S2u88r1goz1CPQKRbQgqA29Wd6hA93HLC3`
- **Activity:** low, about 3 to 4 tx per day.

## Protocol-specific risks (on top of the general checklist)
- **Link the graduation pool.** The DAMM v2 pool appears in a LATER tx. Link it to the Candle token by mint plus the `MigrationWithdrawn` evidence. It must NOT be adopted as a fresh `meteora_damm_v2_native` token. `migrated_at` = the `PoolMigrated` block time (witnessed).
- **Curve price:** price from the concentrated curve's sqrt price, not x*y=k. Prove it exactly on fixtures.
- **CNDL quote:** CNDL-quoted pools will be quarantined unless the quote book can price CNDL. Measure the share and report it.
- **Low volume:** use the 50/24h flatline floor, and keep it from paging all night. If 50 is too high for 3 to 4 tx a day, tune it with a reason.

## How to work (read fully before touching code)

You are one of several parallel Claude sessions. Each session integrates ONE
protocol into the Trenchers indexer. Other sessions are editing the same
files (`venue.rs`, the `Venue` enum, the band registry, `st-indexerd.rs`)
at the same time. Keep your diff narrow and expect to rebase.

### Read first, in this order
1. `~/TrenchersAI/architect/parser-integration/README.md`. Read your section
   and the "already supported" list.
2. `~/TrenchersAI/architect/parser-integration/new-parser-checklist.md`.
   **Every item applies to you.** Tick it off in your PR description.
3. `~/TrenchersAI/architect/parser-integration/research/`. The raw research
   notes, with sources and tx signatures. Your protocol is in the file named
   under "Research file" below.
4. The trenchers-context repo, cloned at `~/TrenchersAI/trenchers-context`,
   or clone it with `gh repo clone TrenchersAI/trenchers-context`. In
   `memory/`, read at least:
   - `project_parser_venue_audit_sep24.md`
   - `project_launchpad_lifecycle_audit_sep28.md`
   - `project_cpmm_unpaired_swap_events.md`
   - `project_foreign_quoted_pools_are_quarantined.md`
   - `project_send_trench_launchpads.md`
   - `project_migrated_phantom_flood.md`
   - `feedback_page_every_idl_alert.md`
5. The closest existing parser in `solana-terminal`, named under "Model it
   on" below. Read it end to end, with its tests and fixtures.

### Repo, branch, build
- **Repo:** `~/TrenchersAI/solana-terminal`. Treat the local clone as possibly
  stale. Read code with `git fetch origin && git show origin/dev:<path>`.
- **Worktree:** create your own and never work in the shared tree:
  `git worktree add ../st-wt-parser-<name> -b feat/parser-<name> origin/dev`.
  Use your own `CARGO_TARGET_DIR`, because a shared target dir
  cross-contaminates between sessions.
- **Flow:** open the PR into **`dev`** first. Promotion to `main`, which is
  production, happens later and is not your job.
- **Commits:** no Claude co-author trailer. Commit and push per logical step.
- **Builds:** keep local builds to the crates you touch (`cargo check -p ...`,
  `cargo test -p ...`). Let CI (gate-check) run the full build.
- **Network:**
  - Use only the public RPC `https://api.mainnet-beta.solana.com` for chain
    reads. Never wire Helius into staging.
  - For a live stream test, use the existing LaserStream rig described in
    `project_send_trench_launchpads.md`. Ask Anand for the key and never print
    it.
  - Never paste keys into output.

### Shared registries: avoid collisions with the other sessions
- **Event-index band:** use ONLY the band assigned to you below. The registry
  is `EVENT_INDEX_BANDS` in `crates/st-indexer-core/src/venue.rs` on `dev`.
  - `pump_fun_post_complete` is at 30_000 and `EVENT_INDEX_BANDS_END` is
    31_000.
  - The new bands run 31_000..38_000, so set `EVENT_INDEX_BANDS_END = 39_000`.
    Every session uses this same value, so the rebase conflict is trivial.
  - Keep the `event_index_bands_are_distinct_and_wide_enough` test green.
- **Venue enum:**
  - Add exactly one variant. Choose a snake_case wire label that is not
    already used.
  - Bump `Venue::COUNT`.
  - Wire `as_str` and `from_source`.
- **Rebase:** before you open the PR, rebase on the latest `origin/dev` and
  resolve the enum, COUNT and band conflicts by keeping everyone's lines.

### Process
1. **Recon:**
   - Re-verify on chain every fact in "Facts" below: program ID executable,
     IDL bytes, discriminators, and one create, buy, sell and migrate tx each.
   - Anything marked UNVERIFIED must be proven or explicitly scoped out.
   - Write what you find to `~/TrenchersAI/architect/parser-integration/<name>/recon.md`.
2. **Fixtures:**
   - Collect real mainnet txs into the parsers' `fixtures/` dir: create, buy,
     sell, migrate if any, a FAILED tx, and a router or CPI-nested tx.
   - Commit the IDL to `docs/idl/<name>/`.
3. **Parser:** decoders and `build_trades`, following the checklist sections
   on decoding, quote assets and lifecycle.
4. **Wiring:**
   - Live lane in `st-indexerd`.
   - Every repair lane: chain_catchup, gap_heal, redrive and backfill. They
     must build identical rows and skip `meta.err`.
   - Create lane, migration lane, and registry or card handling.
5. **Monitoring:**
   - Add the program to `program_watch` WATCHED, reading the programdata
     address from chain.
   - Add unknown-discriminator and decode-failure metrics with alerts set to
     `pager: call`.
   - Add a flatline alert with a floor of 50 tx per 24h.
6. **Tests:**
   - Replay tests on the fixtures, matching chain exactly: amounts, reserves,
     price, decimals, trader and quote mint.
   - A failed-tx test.
   - A foreign-event-rejected test.
7. **Live check:** stream the program for 5 to 10 minutes. Compare price, MC
   and volume for a few mints against chain or DexScreener, and put the
   numbers in the PR.
8. **PR into dev:**
   - Tick the checklist.
   - List what was verified and what was not.
   - Do not resolve Greptile threads: fix, reply, and leave them open.
9. **After the PR is open:** log it in the ops Fixes tracker (`fixes_add`)
   with a 3-day check. Expected result: `pulse.trades` rows for the new venue
   on prod after deploy, with 0 unknown-discriminator events.

### Done means
- **The FE PR is open into `dev` and the end-to-end check below passes.** Backend-only does not count as done.
- The parser decodes create, trade and migrate (where they exist) for real
  mainnet txs, with exact values.
- Tokens appear in Pulse with the correct `source` label and the correct age,
  supply, decimals and quote.
- Graduation, if any, links the new pool, and the token keeps its label.
- Monitoring and alerts are added. CI is green. The PR is open into `dev` with
  evidence.
- Report back with a short summary covering the PR link, what is verified,
  what is not, and open questions.

### Stop and ask Anand if
- The protocol turns out to be a brand on an existing rail. That means a
  config entry only, so say so and shrink the scope.
- Axiom's label does not match the program you found.
- A fix needs a shared-code change outside your venue: the registry,
  adoption rules, or the quote book. Propose it; don't land it alone.

## Frontend: this is end to end, not backend only

The work is **not done until the new protocol works in the UI**. A user must
be able to filter for it in Pulse, see its icon and label on token rows and
in the token page header, and open its tokens with correct price, MC, chart,
age and bonding or graduation state. That matches how Axiom shows it.

### Repo and flow
- **Repo:** `~/TrenchersAI/trenchers_fe`. Read with
  `git fetch origin && git show origin/dev:<path>`.
- **Worktree:** `git worktree add ../fe-wt-parser-<name> -b feat/protocol-<name> origin/dev`.
- **PR:** a separate FE PR into **`dev`**. Link it to the backend PR, and
  link the backend PR back to it.
- **Type-check:** use `pnpm build`. That is the type-check; do not rely on
  `tsc` alone.

### Where the protocol lives in the FE
Copy how StonkFun or another existing brand is wired: run
`git grep -il stonkfun origin/dev -- src`. The main files are:

- **Protocol ids and filter:**
  - `src/lib/trenches-protocol.ts`
  - `src/lib/trenches-protocol-row-defs.ts`
  - `src/components/trenches/trenches-filters-constants.ts`
  - `src/lib/apply-trenches-stage-filters.ts`

  Add the protocol to the Pulse "Protocols" filter on New, Final Stretch and
  Migrated, wherever it applies.
- **Wire label to protocol mapping:** `src/lib/pulse.ts`. It must map the
  backend `source` / `active_venue` wire label you added to the protocol id.
- **Badge, URL and icon:**
  - `src/lib/launchpad-badge.ts`
  - `src/lib/launchpad-url.ts`, which links to the launchpad's own page for
    the token.
  - `src/ui/icons/protocols/protocol-icon-aliases.ts`
  - The icon file in `src/assets/protocols/`. Read its README.md. Add a
    `-grad` variant if tokens graduate.
- **Token page:**
  - `src/components/terminal/terminal-token-header.tsx`, which shows the
    venue label.
  - The bonding panel. It is gated on PHASE, not on `source`.
  - `quote-pair-badge.tsx`, if the protocol has non-SOL quotes.
- **Bots:** `src/lib/bot-launchpads.ts` and `docs/bot-launchpads.md`, if bots
  should be able to target the launchpad.
- **i18n:** add every new string to ALL locale files in
  `src/locales/*/terminal.json`. There are 10 locales.
- **Tests and vectors:**
  - Update `src/test/launchpads/validation-vectors.jsonl`.
  - Update `docs/trenches-filters-checklist.md`.
  - Add tests next to the files you change.

### FE checks
- [ ] **Filter:** selecting only your protocol in the Pulse filter shows only
  its tokens, on every column where it applies. Unselecting it hides them.
- [ ] **Shared filter links:** filter export, import and share still
  round-trip with the new protocol id.
- [ ] **Rows:** the icon and label render on Pulse rows. A graduated token
  shows the graduated icon and the right `migration_target_dex`.
- [ ] **Token page:**
  - The header label is right.
  - The chart has candles.
  - Price, MC and liquidity match the backend card.
  - The bonding % shows only while the token is on its curve.
- [ ] **Unknown values:** a wire label or quote the FE doesn't know falls
  back gracefully and never crashes.
- [ ] **Screenshots:** add before and after screenshots to the FE PR,
  side by side with Axiom for the same token.

### End-to-end verification (both PRs)
Run this on the dev preview or staging, after both PRs are on `dev`:

1. Pick 3 live tokens of this protocol. Include a graduated one if
   graduation exists.
2. For each token, compare our Pulse row and token page against Axiom and the
   chain: label, age, price, MC, volume, liquidity and holders.
3. Put the comparison table in the FE PR.

Remember that dev and staging fronts sample only 25% of creates, so a missing
token there is not by itself a bug. Check the backend card directly first.
