# Base build: live progress

Generated 2026-11-27 10:39 by `orchestration/progress.py` from the live state. Do not edit by hand.

## Summary

| State | Tasks |
|---|---|
| done | 50 |

Last green integration build (build AND real-ClickHouse job): `195b6de037`. Build in progress: False.

## Every task

| Task | Phase | Title | State | Tries | Pull request | Waits for |
|---|---|---|---|---|---|---|
| P01 | 5 | Bring evm-fold onto feat/base-v3: merge feat/hood-v3, keep Base trading | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5011 |  |
| P02 | 5 | Make evm-fold chain-generic: a chain profile, no Robinhood hard-wiring | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5015 |  |
| P03 | 5 | Base pools on the existing v2, v3 and v4 decoders | done | 3 | https://github.com/TrenchersAI/solana-terminal/pull/5023 |  |
| P04 | 5 | Base launchpads in the fold: Zora, Clanker v4/v5, Doppler, o1, Flaunch | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5021 |  |
| P05 | 5 | Aerodrome v2 and Slipstream decoders | done | 2 | https://github.com/TrenchersAI/solana-terminal/pull/5022 |  |
| P06 | 5 | Base quote assets and the USD book | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5026 |  |
| P07 | 5 | Base trader rule: router list from data and ERC-4337 senders | done | 2 | https://github.com/TrenchersAI/solana-terminal/pull/5029 |  |
| P08 | 5 | Base ClickHouse schema folder and per-chain test harness | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5019 |  |
| P09 | 5 | Trading: Base L1 fee in the quote bound and fee-transfer accounting | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5025 |  |
| P10 | 5 | Base lane on the testing cluster: manifests and runbook | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5024 |  |
| P11 | 5 | Read API and live relay for Base | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5027 |  |
| F01 | 5 | Frontend: Base chain parity with the Robinhood terminal | done | 1 | https://github.com/TrenchersAI/trenchers_fe/pull/13615 |  |
| P12 | 5 | Base Transfers: balances and holders for registered tokens (R-22) | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5032 |  |
| P13 | 5 | Base launchpads: Flaunch and Virtuals | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5031 |  |
| P14 | 5 | Base USD book follow-ups: quote seed migration, unknown not zero, depeg check, unregistered-pool ETH path | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5033 |  |
| P15 | 5 | Base API lane manifest | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5028 |  |
| P16 | 5 | Base restart guard gap and launchpad custody holder exclusions | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5035 |  |
| P17 | 5 | Base v3-style factories: venue from the pool's factory, decode the unlisted Slipstream-style factories | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5036 |  |
| P18 | 5 | Base trader rule from data, not only a router list; exclude deposit transactions | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5043 |  |
| P19 | 5 | Base schema migrations 0005 to 0009 and the fold writes for them | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5053 |  |
| P20 | 5 | Base read statements: board B1-Base, marks, holders/top traders, creator tokens, search, early buyers, active-set boot | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5067 |  |
| P21 | 5 | Trading path reads for Base: chain database, every venue, pool choice by liquidity (Q24, Q25, R-30) | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5037 |  |
| P22 | 5 | Base Flap curve and Zora creator-coin quotes | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5041 |  |
| P23 | 5 | Time rules in seconds across Base's two eras; trading token with more than 64 pools | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5047 |  |
| P24 | 5 | No Robinhood-only decoder on the Base path: live.rs v4 swap and a crate-wide sweep | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5054 |  |
| P25 | 5 | R-01 token registration on Base: launchpad tokens at launch, other tokens at first trade against a verified quote | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5071 |  |
| P26 | 5 | Trading core constants on Base: v4_fill and Universal Router legs | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5057 |  |
| P27 | 5 | Read API custodians for Base: the read process sets its chain; Base PoolManager, hooks and launchpad custody never shown as holders | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5070 |  |
| P28 | 5 | Base trading: Flap pair from the Base profile (or refused), quote target from the profile | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5062 |  |
| R01 | 5 | Make the real ClickHouse gate green on both schemas (five known causes) | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5092 |  |
| R02 | 5 | Restart with the on-demand registry must give the same token_state as a clean run | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5105 |  |
| P29 | 6 | Seed the Base pool registry from on-chain creation events (cold start without history) | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5124 |  |
| P30 | 7 | Serve /{chain}/board from the v3 reader (Base trenches board 502s today) | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5120 |  |
| R03 | 9 | Review 2 reader fixes: Base state columns on the token page, supply when balances unknown, creator order, bounded search | done | 2 | https://github.com/TrenchersAI/solana-terminal/pull/5125 |  |
| R04 | 9 | Review 2 trader fixes: no unverified router stored as trader, no zero-address trader | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5122 |  |
| R05 | 9 | Review 2 fold fixes: registry reads per window, Flap curve cache, guard ordering, boot pools, health in seconds | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5128 |  |
| R06 | 9 | Restart guard's main balances insert must not land before raw_logs (sibling of CR-05) | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5132 |  |
| R07 | 10 | Clanker launch-transaction ordering: activity before the launch event must reach token state, holders and cohorts | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5136 |  |
| R08 | 9 | A real-ClickHouse CI test target that runs the fold with the BASE chain profile | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5140 |  |
| R09 | 9 | Base restart on the Clanker launch window: token_state and token_board must equal a clean write | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5144 |  |
| R10 | 9 | Real Base fixtures for Aerodrome v2, Slipstream and PancakeSwap v3 in the Base-profile ClickHouse test | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5154 |  |
| R11 | 10 | Flap curve trades on Base use the Base trader rule (a contract is never the trader) | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5152 |  |
| R12 | 6 | Base history replay from base_raw (multi-pass Blob load) into base, in parallel folders | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5181 |  |
| R13 | 6 | Base launchpad labels: Doppler integrators, Pools Instant vs CCA, majors excluded, cbBTC partial | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5182 |  |
| R14 | 10 | History replay speed: no per-key ClickHouse lookups (balances, tokens, pools) when replaying from base_raw | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5189 |  |
| FIX1 | 0 | Fix the integration build | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5049 |  |
| FIX2 | 0 | Fix the integration build | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5060 |  |
| FIX3 | 0 | Fix the integration build | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5076 |  |
| FIX4 | 0 | Fix the integration build | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5082 |  |
| FIX5 | 0 | Fix the integration build | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5131 |  |

## Decisions

| Key | Answer |
|---|---|
| D0-4_autonomy | yes |

## Open items reported by the agents

Collected from every status file, so nothing an agent left undone is lost. Each needs a task or a decision.

### Not done (in the brief, not finished)

| Task | Item |
|---|---|
| F01 | Local vitest and tsc not run: no node_modules in the worktree and about 2 GB of free memory; the brief also says to rely on PR CI. |
| F01 | The hood.v2 contract modules (hood-types.ts, hood-v2-api.ts, hood-env.ts) stay Robinhood only; they have no live reader (hood-sync.ts is dead per its own docs). |
| FIX2 | Did not see the task CI result and did not run task-ci clean. Waiting needs sleep, background jobs or Monitor, and each one required approval nobody was there to give. |
| FIX4 | Did not see the task CI result: the run was queued and a foreground wait loop was not permitted in this session. task-ci.sh clean base-fix4 not run for the same reason. |
| P04 | Flaunch and Virtuals: the old code has no launch proof for them and I did not verify a factory event layout on chain, so they are left out as the brief allows. |
| P04 | Names and symbols from the launch event are not written: the fold's tokens row has no name or symbol column (enrichment owns them). |
| P04 | There is no launch_known column in the fold schema. A launchpad token is 'launch known' because it has asset_kind launchpad token and a launch event row (R-04). No schema change was made. |
| P06 | trades.usd_per_quote_raw stays Float64 0.0 beside usd_source = none (the flag) when unpriced; it is not Nullable. migrations/clickhouse-base does not exist on this branch yet, and the column type belongs to the Base schema task. Readers must treat usd_source none as unknown. |
| P06 | The depeg check (a peg holds only while the chain price agrees) is not built; the stables are pegged unconditionally, as Robinhood's USDG is. |
| P06 | Pool ranking used 1,200 sampled blocks across a day, not a full day of 432,000 blocks: the public RPC refused larger multi-address getLogs. The ranking gap between the first and second pool is large for every pair except DEGEN (9 vs 1) and ZORA (11 vs 3). |
| P08 | I used two steps in one job instead of a matrix. A matrix would rename the required check hood-fold-clickhouse. |
| P10 | API lane not added: evm-api has no reader for the v3 base database, it reads pulse_evm only. |
| P12 | The exact count of registered-token Transfers per window was not measured: it needs the Base tokens table, and this task may not query the cluster. Only the upper bound (11,640 per 1,000 blocks) is reported. |
| P13 | Older Flaunch hook versions (0x51bb...afdc, 0xf785...efdc, 0xb903...6fdc, 0x2332...2fdc, 0x2ad4...25dc, 0x8dc3...e5dc, 0x6ea0...25dc, 0xe753...25dc) are not registered: none logged PoolCreated in the recent range I could read, and the public RPCs refused older ranges (publicnode: archive needs a token; mainnet.base.org: request limit). Their launch topics are unverified, so they are not added. Matters for the Blob history backfill. |
| P13 | Older Virtuals bonding contract 0xf66dea7b...3259 (Launched(address,address,uint256), topic 0x714aa393...) not added: no logs in the readable range, so not verified on chain. |
| P13 | Virtuals curve trades and graduation are not decoded (out of scope). The FPair is recorded as the token's curve only. |
| P13 | Flaunch deployer is not set: the params creator in the recorded launch is the zap contract (tx.to), not the user. |
| P17 | fold.rs was edited (on_v3_pool_created, about 10 lines) although the brief lists only aerodrome.rs, base_venues.rs, select.rs, chain.rs: the Uniswap-layout factories (Pancake, Sushi, 0x70fe4a44) are decoded there. chain.rs was not changed: the list lives in aerodrome.rs like CL_FACTORY. |
| P17 | Names of 0x9cb22058 and 0x70fe4a44 not verified (no verified source read); labelled by behaviour. |
| P18 | Replay windows carry no transaction rows, so on replay tx.to and the tx type are unknown: deposits are not excluded there and the tx.to signal is missing. Fixing it needs raw_transactions read into replay windows. |
| P18 | The Rust code was not compiled or run here (agent rules); the measured share comes from the script's mirror of the rule. |
| P19 | No ClickHouse test of a whole bar where every trade is unpriced (usd_trades 0 in a real view). The unit tests hold the view text and the refill text together, but the stored-row check needs the server run. Returning null for such a bar is a read, which belongs to P20. |
| P19 | Design schema generator: there is none in the Base design folder, so nothing to update. |
| P19 | BR-14 'refill reads only the corrected range' is impossible for whole-life trader totals (min, max and sums over all of a pair's trades). Implemented the review's own fix instead: only the touched (token, trader) pairs are deleted and refilled. |
| P20 | No measurement on ft-1 of any statement (BM-2, BM-3, BM-6, BM-7): all rows-read figures below are ESTIMATES from QUERY_DESIGN section 2 formulas. |
| P20 | The ClickHouse reader settings profile itself is not in the repo (the base-api reader user is made by hand), so the settings are sent as URL parameters from base-lane.yaml instead. If that user is readonly=1, ClickHouse refuses URL settings and the same values must go into its profile. |
| P20 | Zero creator for zap launches: not changed here. The fold already writes creator_known (0007) and dev tokens answers 404 for a zero creator; a decoder change was out of this task's files. |
| P21 | Reading v2, v3, Aerodrome and Slipstream pools: the engine cannot route them (ExecRoute has V4, curve and Flap only), so per the brief they are filtered out (kind = 'v4'), not read and dropped. |
| P22 | The Flap fixture test pre-registers the token in the registry, as load_boot would. A real Base Flap launch tx could not be found: no TokenCreated or TokenQuoteSet in blocks 60,967,266 to 61,049,999, and no mint of token 0x7beba7...7777 in 1,000,000 blocks back. So a Base launch (TokenCreated plus TokenQuoteSet) is decoded by the existing code but is not tested on a real Base fixture. |
| P22 | The priced path of a content-coin trade (creator coin with a direct USD price) is not tested with Base data: the fixture window holds no registered creator-coin trade. The one-hop rule itself is the existing FIX7 test in quotes.rs. |
| P23 | Fold window and commit depth are not switched per era in the run loop. Helpers window_at and commit_depth_at exist and equal the fixed live values in the live era. The window walk keeps one stride so stored windows and correction windows stay aligned, and commit depth only applies at the head, which is always the live era. |
| P25 | The share of new non-launchpad pools that trade is not in the phase 2 sample, so the daily estimate is a range, not a point. |
| P26 | On-chain eth_getCode check of the Base addresses was not run: the shell command needed approval that this session could not get. The chain.rs comments cite real Base transactions for these addresses, and router_v4_base.rs replays a real receipt. |
| P28 | A Base Flap fork test was not added. No BASE_FORK_RPC_URL is available in CI, so Base Flap stays refused, as the brief asks. |
| P29 | No ESTIMATE was written down before the measurement; only the MEASURED slice and the derived full-run ESTIMATE are reported. |
| P29 | config.rs and backfill.rs were edited although not listed: the mode needs a Mode variant, and progress_max was made pub(super) to reuse the checkpoint reader. |
| P29 | The full seed was not run: no cluster action is allowed, and it needs an archive node (see found). |
| R01 | Base step not fully green: a sixth failure appeared once cause 2 stopped the earlier panic. It is a difference in fold output (token_state) after a restart with an on-demand registry, which is fold behaviour outside this brief's five causes and files, so it is recorded under found and not fixed here. |
| R04 | Task CI (scripts/ci/task-ci.sh) was not run. The session rules say not to run CI here, and the integration build covers it. |
| R04 | Did not wait for hood-fold-clickhouse to finish. It was still in progress at the end of the session. |
| R05 | The curve miss cache in ensure_registry has no ClickHouse test of its own; the key count is proven by the unit test on registry_candidates only. |
| R07 | The harness test is not in fold_clickhouse.rs against real ClickHouse: that binary runs only the Robinhood chain profile (process-global), so it cannot fold a Base Clanker launch. The test folds the real fixture in its own Base test binary instead. |
| R08 | The Base-profile step is red: the restart defect on the R07 Clanker window is not fixed. Finding its cause needs a ClickHouse to diff the token_state columns, and the fix is not obviously small. Per the brief it is reported, and the test is not weakened. |
| R08 | Aerodrome, Slipstream and Pancake are not folded: tests/fixtures/base/ has no committed fixture for them. |
| R09 | The R08 edge (first-trade registration, then a second pool, then a later launch in the same window) has no fixture; launch_later_in_block covers it by the same rule (launch later in the block), but it is not proven by a test. |
| R10 | fold.rs was changed although the brief lists only the fixtures and the test: the new Aerodrome v2 fixture made the existing kill tests fail on a real restart defect, and the brief requires the run green without weakening a test. The fix is the smallest one (skip a Sync for a token registered after it). |
| R12 | Parallel folders: not done. The Robinhood parallel phases (registry, prices, backfill_trades) filter Pons and Flap topics only and do not know the Base venues or launchpads. The full fold's state (registry, token state, balances) crosses folders. Making them Base-aware is a decoder design change, not a source change. The Base decode is one ordered replay. |
| R12 | Balances by SQL: not done. The ordered replay computes balances in the fold itself, under the Base transfer rule (registered tokens only), so there is nothing to backfill by SQL. |
| R12 | cbBTC: skipped rather than marked partial. It is a quote asset and never a registered token, so the fold writes no balance for it. The finish step refuses if any cbBTC balances row exists. |
| R12 | The decode was not run on clickhouse-base: starting Jobs is out of bounds for agents. |
| R13 | Feel.cash and Stonx integrators are not labelled. The other 28 recent Airlock launches name integrator 0x18b94bdc6319705bbde92c5b8060ea14652a2117 (an EOA, sent through contract 0xe70247afed4be56e912c74c546dc90142bf96bed). Their metadata on turbo-gateway names no launchpad, so the integrator cannot be tied to a name on chain. The pass1 Feel.cash address 0x3879... is a 61-byte contract and is not an integrator in that window. No Stonx address exists in the pass1 list. |
| R13 | Pools Instant vs Pools CCA on Base is not built. On Base the Robinhood Pools token factory 0x000000e2... and CCA strategy 0xbf1ab81f... have no code, and the shared LiquidityLauncher 0x0000ffff... logged 0 events in blocks 62,646,371..62,686,371. No Pools launch exists to label, and the majors that the pass1 list labelled Pools CCA are excluded by BASE_NOT_LAUNCHED. |
| R13 | Task CI (ci.yml for st-indexerd-evm) was not watched. Only hood-fold-clickhouse ran on the branch, and that run compiled the crate's tests. |
| R14 | Speed target (under 6 h, decode node above 60 percent CPU) not measured: needs a decode run on the test cluster, which this task may not start. |
| R14 | After a restart (checkpoint present) state and ledgers are not bulk-loaded and made authoritative; they keep the existing batched reads plus fallback. A bulk load of all balances would be very large; only the registry is bulk-loaded. A restart from an empty-database run is a rare case. |

### Follow-ups

| Task | Item |
|---|---|
| F01 | Set VITE_BASE_API_BASE_URL in the dev and preview Vercel envs once the Base evm-api host exists. |
| F01 | Confirm the Base trade route sends l1_fee_wei under that name; the frontend reads it as optional. |
| F01 | Decide whether the buy-max reserve should add l1_fee_wei on top of max_network_fee_wei (today it uses max_network_fee_wei only). |
| F01 | Tokens keyed by bare 0x address with no chain: a long-term fix is a chain part in token routes and caches; today one EVM chain is active at a time. |
| F01 | A Base brand icon for the chain pill (the ETH mark stands in). |
| F01 | Test mocks of ./env without importOriginal would miss activeEvmApiBaseUrl if they reach an EVM fetch; CI will show any. |
| FIX1 | st-indexerd-evm/tests/fold_clickhouse.rs test a_commit_whose_stored_insert_was_reported_failed_ends_equal_to_a_clean_single_write shows up as an unregistered ignored test in the ungated backlog. |
| FIX2 | The writer guard in live.rs matches substrings, so any name that starts with ch under super:: trips it. A word-boundary match would avoid this. |
| FIX3 | DECODER_VERSION 3 marks windows folded by version 2 as older output; decide whether Base windows already folded need a refold. |
| FIX3 | The statements counter does not include the schema probe; if probe traffic should be visible, count it in V3Reader::base. |
| FIX4 | Run scripts/ci/task-ci.sh status base-fix4, then clean base-fix4 once green. |
| FIX5 | read_v3::tests::should_propagate_a_failed_read_and_never_cache_it now expects 3 statements (T2, T2, B1) after answering the probe, and separately asserts 0 before it. |
| P01 | BSC and Base quote rows have empty names except the native; read name() on chain if the seed for those chains needs them. |
| P02 | INVENTORY (file:line at 5fc667a1a2 -> new source): database `robinhood` foldv3/config.rs:475 -> FoldChain.db; raw db `robinhood_raw` foldv3/backfill.rs:157 -> FoldChain.raw_db; chain slug crate::CHAIN_ROBINHOOD foldv3/run.rs:1544,1547 (live Redis channel) -> FoldChain.slug; chain id 4663 is not read by the fold (st-evm-core chain.rs:54) -> FoldChain.chain_id; quote assets ROBINHOOD_QUOTE_ASSETS foldv3/quotes.rs:35,113 -> FoldChain.quote_assets; routers KNOWN_ROUTERS foldv3/meaning.rs:42,83 -> FoldChain.routers; venues/decoders: Pons factory, Flap portal, Robinhood POOL_MANAGER, ARCHIVE_V1_EMITTERS/TOPICS in foldv3/select.rs:163-200 via is_selected:304 -> gated by FoldChain.robinhood_venues; window DEFAULT_WINDOW foldv3/config.rs:8 -> FoldChain.window; commit depth DEFAULT_COMMIT_DEPTH foldv3/config.rs:10 -> FoldChain.commit_depth; sniper window SNIPER_WINDOW_BLOCKS foldv3/cohorts.rs:52,140 -> FoldChain.sniper_window_blocks. |
| P02 | NOT moved, still Robinhood-only (unused on Base because no log is selected there): POOL_MANAGER in foldv3/fold.rs:50 and foldv3/live.rs:96, FLAP_TAX_PROCESSOR foldv3/meaning.rs:80, PEG_WINDOW and the USDG peg rows (on Base the peg anchor resolves to USDC), COLD_LOOKBACK 2000 and HEALTH_MAX_LAG 600 in config.rs (block counts tuned for Robinhood block time), block time and staleness: not found as fold constants. The Blob endpoint/container defaults and HOOD_* env names in backfill.rs are Robinhood-named. |
| P02 | Dedup tokens and checkpoint keys do not carry the chain id; isolation relies on each chain having its own database, now enforced by the mismatch refusal. |
| P02 | Migration-check messages in foldv3/run.rs name migrations/clickhouse-robinhood/; Base needs its own migration folder wording when its schema lands. |
| P02 | Integration test for ST_EVM_CHAIN=base against ClickHouse (blocks written, no decoded rows) is missing. |
| P03 | Aerodrome selects its Swap/Sync/Mint/Burn topics from any contract on Base, and base_venues selects Uniswap topics only from Base's Uniswap contracts. If any topic is shared, a log can match both rules. That is harmless for selection, but someone should check the two decoders together to make sure one log never makes two trades. Not checked in this merge. |
| P04 | SELECTION_VERSION and DECODER_VERSION were not raised. Robinhood output is unchanged and Base had no decoded windows before. Raise them on the first Base-wide selection or decoder change, once Base windows carry a version. |
| P04 | The Base PoolManager Initialize is selected but not yet decoded (P03). Until then it is counted as undecoded, and the launch's pools row comes from P03. |
| P04 | Integration test in crates/st-indexerd-evm/tests/fold_clickhouse.rs for a Base launch window written to ClickHouse. |
| P04 | Bankr launches read as doppler (no log tells them apart without an eth_call), as in st-evm-core. |
| P05 | Liquidity values for Aerodrome pools are out of scope (R-06). |
| P05 | Add a ClickHouse integration test for Aerodrome rows in crates/st-indexerd-evm/tests/fold_clickhouse.rs. |
| P06 | R-18: AERO, ZORA, DEGEN, VIRTUAL are class crypto, so token_and_quote gives no token for a pool where they meet WETH or USDC (both sides verified, lower side not a stock). They need a project-token rule to also get a token page. |
| P06 | Peg rows in quote_prices_1m are written only for the anchor (USDC); USDbC, DAI, USDT are pegged in rate_for but get no book rows. |
| P06 | Uniswap v4 and Aerodrome v2 WETH/USDC pools were not measured as ETH sources; only v3-style (Uniswap v3, Slipstream) pools emit the Swap the book reads. |
| P06 | Chained hops to depth 2 for Zora content coins (out of scope). |
| P07 | Wire base_trader into the Base venue decoders in fold.rs/base_venues.rs if the integration branch does not already call it per swap. |
| P07 | Integration test against the real ClickHouse harness for a Base window storing tx_from and router_list_version 1. |
| P08 | The Base design folder has no schema generator yet (PHYSICAL_SCHEMA_DESIGN.md is a stub), so there was nothing to update. |
| P08 | On the base schema the fold still runs the Robinhood chain profile against Robinhood fixtures. Base fixtures and a base-profile fold test come with the Base decoders. |
| P08 | Nothing writes l1_fee_wei / l1_fee_known yet. The fetch and TxRow work belongs to the indexer task for B-IDX-10. |
| P08 | Risk: the base seed holds only ETH, USDC and WETH (Base addresses), so a read-API test that expects a Robinhood quote asset in quote_assets could behave differently on the base step. The existing test treats the seed as conditional. |
| P09 | When the fee-transfer sender is built, sign the fee tx with the plan's fee_tx_gas_limit and check the landed fee order's l1_fee_wei on Base testing. |
| P09 | An API reader that shows evm_orders.l1_fee_wei must render NULL as unknown, not 0. |
| P10 | Measure base-fold memory and CPU on Base and replace the estimated resource figures. |
| P10 | Add a base API Deployment when the v3 reader supports a chain. |
| P10 | Confirm whether migrations/clickhouse-base creates base_raw and base_scratch; the runbook creates them by hand with IF NOT EXISTS. |
| P10 | Fill the Base Blob account, container and archive prefixes into the base-blob Secret and runbook once known. |
| P10 | The backfill code names env vars HOOD_*; a chain-neutral name would be clearer. |
| P11 | Set WS_CHAINS=robinhood,base and ST_EVM_CHAIN=base plus ST_EVM_API_V3_ROUTES in the Base testing manifests. |
| P11 | Integration test of evm-api against a real base database. |
| P12 | Integration test in crates/st-indexerd-evm/tests (ClickHouse): Base restart guard and reorg undo give the same balance rows as the fold under the registry rule. |
| P12 | Measure registered-token Transfers per window on the base database once the fold has run for a day. |
| P13 | Verify older Flaunch hook versions and the old Virtuals bonding contract against archive data (the Blob history) and add their topics. |
| P13 | Virtuals curve trade decoding on the FPair and graduation to the Uniswap v2 pool. |
| P13 | Virtuals tokens are registered with launch_kind curve, which marks them as new curve tokens with an empty starting ledger; the 1B mint to the Bonding contract comes before PreLaunched in the tx, so the holder ledger misses it. Check that ledger_ok ends up 0 for these tokens, or register from the mint. |
| P13 | Flaunch deployer: take params.creator when it equals tx.from. |
| P13 | Integration test in crates/st-indexerd-evm/tests/ against ClickHouse for the new rows. |
| P14 | No stable/anchor pool (USDbC/USDC, DAI/USDC, USDT/USDC) is in BASE_USD_POOLS, so the depeg check has no Base measurement yet and every stable stays pegged. The pools need measuring and adding. |
| P14 | A depegged trade is stamped usd_source onchain although the asset's usd_method is peg. That is the rule the brief asked for, but it relaxes review finding F31 (source equals the asset's method). |
| P14 | 0004 uses ALTER TABLE ... MODIFY QUERY on TO-views and a view FROM a subquery. Both are untested on the testing cluster's ClickHouse version. The fold_clickhouse base leg will show it. |
| P14 | k8s/testing/evm/migrate.sh does not list migrations/clickhouse-base; how the base files are applied on the cluster is outside this task. |
| P14 | A depeg integration test over ClickHouse (a stable trade folded while its pool is off peg) is not written. |
| P15 | Check that evm-api with ST_EVM_CHAIN=base boots without the legacy pulse_evm reader (routes not on v3, such as /board, may still query pulse_evm, which the read-only base_ro user cannot read). |
| P15 | Create the base_ro ClickHouse user and the base-api-clickhouse Secret on ft-1 before applying (runbook section). |
| P15 | Add an Ingress hostname for base-api when the frontend needs it. |
| P16 | The harness test sets the Base rule on a Robinhood-profile fold with Robinhood fixtures (as P12's unit test does); a test on recorded Base windows with the Base profile would be stronger once the harness can switch profile. |
| P16 | Custody list covers addresses seen in the recorded launches. Other Clanker v4 extensions (airdrop, dev-buy, other vault versions) and older Zora hooks may exist; scan Clanker TokenCreated extension fields over a longer range to extend it. |
| P17 | Sample is 200 blocks (714 swaps); a larger sample on the test cluster would firm up the shares near 0.5 percent (0x0fd83557 and 0xf4502a98 were 0.3 percent each). |
| P17 | PancakeSwap v3 Mint/Burn assumed to have Uniswap's topics and layout (not checked); pool liquidity of Pancake pools depends on it. |
| P17 | Integration test with ClickHouse for the new venues (fixtures in tests/fixtures like the P03 venues) not added. |
| P17 | Check any non-fold live decoder (live.rs) that may filter v3 swaps by topic, for the PancakeSwap Swap topic. |
| P18 | Export base_code_calls, base_code_addresses, base_code_failures and base_deposit_swaps_skipped as Prometheus counters. |
| P18 | eth_getCode answers depend on node availability: a failed batch leaves addresses unknown for that window, so a re-fold can name a different trader. Consider storing the learned classes. |
| P18 | A trades.trader_rule column per row was not added; the version is per window in ingest_log.router_list_version as before. |
| P18 | ClickHouse integration test of the rule over a real window in tests/fold_clickhouse.rs. |
| P19 | BR-09: read the Aerodrome pool fee (getFee on the factory or pool) and set fee_known = 1. |
| P19 | R-08 option c: a per-token backfill should set trades_history_known and balances_known on its own. Today both equal launch_known. |
| P19 | Fill trader_step for curve trades (Flap, Zora) if the board needs it. They are 'unset' now. |
| P19 | BR-20: partition keys (toYYYYMM(block_time), toYear(bucket)) still use the server zone and cannot be altered. Add a deploy check that SELECT timezone() returns UTC on ft-1. |
| P19 | Integration harness case: a correction on the base schema checks usd_trades on refilled bars and the trader-scoped token_trader_stats refill. |
| P19 | live.rs feeds its own RateBook with on_quote_swap (direct). If the live task ever writes quote_prices_1m rows, pass the via there too. |
| P20 | Expected rows read (ESTIMATE, QUERY_DESIGN formula rows = parts x granule + own rows): B1-Base 30 k to 360 k (whole token_board FINAL); H2 6.5 k to 32 k; HO2 0.2 M to 0.5 M worst; TT1 all trader rows of the token, busiest 3 M; D1 1.3 k to 10 k read in key order even for a contract creator; EB1 up to 26 k (months x 512 + 20 k); S1 1 M to 3 M rows of two token_meta columns plus keyed reads of the candidates, up to about 2.6 M worst for a 2-letter prefix, typical under 0.1 M; M1 7 days of the busiest token, about 1.4 M before the bloom and under 0.3 M after; boot tokens 30 k to 120 k keys instead of 1 M to 3 M rows. |
| P20 | Choose the B1-Base active floors (10 trades, 500 dollars) again from the measured active-token count (workload open item Q1). |
| P20 | stage_of (single-token overview) still uses the Robinhood rule; align it with B1-Base if the token page must show 'active'. |
| P20 | S1 for a 2-letter prefix can match up to about 10 percent of token_meta; gate on BM-6 at 3 M and 10 M rows and consider a candidate cap if it is slow. |
| P20 | ensure_registry adds one keyed read per window for unknown addresses; measure its cost per window on Base live traffic, and the negative cache size (cap 1 M each). |
| P20 | The wire keeps 'about' for the graduating stage and adds 'active'; confirm the Base frontend shows 'active'. |
| P21 | Run POOL_VOLUME_SQL (V1) in the fold ClickHouse harness on real rows; it is not in TRADING_STATEMENTS so the harness's ran == all check is unchanged. |
| P21 | The resolver still refuses AmbiguousPool when a token has two pools of its venue. R-30 says quote against the best; changing that to take the first (deepest) pool is a routing decision left for its owner. |
| P21 | Ranking uses 24 h dollar volume; an unpriced quote counts 0. Ranking by validated liquidity needs pool_state (0011), which does not exist. |
| P21 | tokens_schema value 'robinhood' selects the new schema on any chain; a Base config sets tokens_schema=robinhood and reads base.*. A clearer name (for example 'v3') could be added. |
| P22 | D4-6 and the workload doc say Flap emits 6.1k logs a day on Base. Measured now: 20 Portal logs in about 50k blocks (about 28 hours), and 0 in the last 20k blocks. The 6.1k figure covered 4 addresses labelled Flap. The other three (0x00003877..., 0x777782e7..., 0x0000fdc1...) emitted no log in blocks 62,131,467 to 62,151,467 or 61,000,384 to 61,049,999. Re-measure before relying on it. |
| P22 | Find a real Base Flap launch tx and add it as a fixture (launch registration on Base). |
| P22 | The live head lane (live.rs) now decodes the Base Portal. Whether its log subscription includes the Base Portal and Zora content pools was not checked. |
| P22 | A ClickHouse integration test of a creator-coin trade followed by a content-coin trade, to prove the one-hop USD price end to end. |
| P23 | Measure Base reorg depth and replace the 1.6 s commit depth estimate. |
| P23 | If the history backfill needs a 2 s-era fold window, wire window_at into run.rs window_len with alignment handled in correct::window_start_of. |
| P23 | Bump SNIPER_DETECTOR_VERSION if Base cohort rows were already written with the 10-block window for pre-switch launches. |
| P23 | The old pulse_evm reader in adapters.rs still uses LIMIT 65 and fails closed above 64 pools. |
| P24 | SWEEP (file:line / Base path / changed): foldv3/live.rs:96,618 registry::POOL_MANAGER in pool_manager() / yes / yes, replaced by profile field |
| P24 | SWEEP: foldv3/live.rs:1173 v4::decode_swap / yes / yes, decode_swap_at(profile PoolManager) |
| P24 | SWEEP: foldv3/live.rs tests WETH const (Robinhood WETH) / test only / no |
| P24 | SWEEP: foldv3/fold.rs decode_swap_at/decode_initialize_at / yes / no, already profile (FIX1) |
| P24 | SWEEP: foldv3/fold.rs:56 KNOWN_ROUTERS import, tests only use it directly; production goes through chain profile routers / no / no |
| P24 | SWEEP: foldv3/chain.rs:96,112 KNOWN_ROUTERS and onchain_quotes::V3_FACTORY in the ROBINHOOD profile / Robinhood profile only / no |
| P24 | SWEEP: foldv3/select.rs:188 registry::POOL_MANAGER in decoder_emitters / no, used by the Robinhood branch of is_selected and is_selected_v1; Base selects via base_venues / no |
| P24 | SWEEP: foldv3/base_venues.rs:65,178-189 registry::POOL_MANAGER / Robinhood venues and tests / no |
| P24 | SWEEP: foldv3/quotes.rs:679-680 onchain_quotes WETH/USDG / test only / no |
| P24 | SWEEP: read_v3.rs:758 chain_custodians uses registry::POOL_MANAGER / yes if the read API serves base / no, see found |
| P24 | SWEEP: onchain_quotes.rs:240,607,926,933 V3_FACTORY, USDG, WETH / no, the legacy indexer quote scan (indexer.rs); foldv3 uses profile_anchors and chain usd_pools / no |
| P24 | SWEEP: pool_lane.rs:64,368,895,1647,1668 registry::POOL_MANAGER / no, legacy Robinhood pool lane / no |
| P24 | SWEEP: venues/uniswap_v4.rs:211,255 decode_initialize/decode_swap definitions (Robinhood wrappers) / definitions / no |
| P24 | SWEEP: http_rpc.rs:1660,1680 USDG / tests / no |
| P24 | SWEEP: st-evm-core chain.rs ROBINHOOD profile uses registry::POOL_MANAGER, doppler::AIRLOCK / Robinhood profile / no; Base profile uses BASE_POOL_MANAGER, BASE_DOPPLER_AIRLOCK |
| P24 | SWEEP: st-evm-core abi/doppler.rs:73 decode uses AIRLOCK; long_xyz.rs:225 doppler::AIRLOCK / Robinhood decoders; Base uses base_launch prove_launch(BASE_DOPPLER_AIRLOCK) / no |
| P24 | SWEEP: st-evm-core launchpads.rs:541,685,896,919,1019 doppler::AIRLOCK, registry::POOL_MANAGER / Robinhood identifier tables; Base entries use BASE_* constants / no |
| P24 | SWEEP: st-evm-core v4_fill.rs:55,70 registry POOL_MANAGER/UNIVERSAL_ROUTER/WETH / execution fill path, not the Base indexer / no |
| P24 | SWEEP: st-evm-core abi/universal_router.rs:137 Leg::of uses Robinhood WETH / execution, not the Base indexer / no |
| P25 | Read the counters pools_token_unregistered and registered_at_first_trade on the testing cluster to replace the estimate with a measurement. |
| P25 | launch_kind for a first-trade token reuses LAUNCH_FIRST_POOL (3). A separate first-trade kind would need a schema enum change. |
| P25 | Phased backfill: a FoldKind::Registry pass on Base no longer registers pool tokens; they register in the Trades pass. Check that the Trades pass commits tokens rows. |
| P25 | Integration test in crates/st-indexerd-evm/tests/ for a first-trade registration across two windows and a refold. |
| P27 | Integration test on a base database that the holders route never returns the Base PoolManager. |
| P28 | Add a Base fork test for a Flap curve and graduated trade, then flip BASE_FLAP_FORK_PROVEN and flap_listed_on for Base. |
| P29 | v4 venue: the fold names a v4 pool from all emitters of the creating tx; the seed sees only Initialize, so launcher-named pools (not hook-named) get the hook rule's name. Fetching the receipt of each Initialize tx would close it (about 8,000 receipts per 1M blocks). |
| P29 | The harness test runs on the Robinhood fixtures (v2, v3, v4 creation events). A Base fixture with Aerodrome and Slipstream PoolCreated would also cover those layouts end to end. |
| P29 | The live fold must be rebooted after the seed so its registry boot reads the seeded pools. |
| P30 | Integration test against a real base schema (crates/st-indexerd-evm/tests/) that GETs /base/board and checks the rows. |
| R01 | New task for the token_state mismatch in a_restart_on_a_window_touching_an_inactive_token_keeps_its_balances (fold_clickhouse.rs, the assert after the restart): find which token_state columns differ (likely launch or creator fields when the registry is read on demand by Fold::ensure_registry). |
| R02 | Databases already built on Base with a boot that landed on a launch window may hold doubled balance rows for tokens registered in that first window. A check query: tokens whose positive balance sum exceeds a plausible supply, or a rebuild of the affected window. Not measured. |
| R04 | token_trader_stats and the candles uniq(trader) still get one row or value for the unknown zero bytes. A later migration could filter trader_step = 'unknown' in those views, together with the matching correct.rs refill text. |
| R04 | With no RPC configured, unsettled addresses are still judged by behaviour only. Consider failing Base windows in that mode too. |
| R04 | Alert on base_code_failures, which now counts failed windows. |
| R04 | Knowledge.learn_contract is or_insert, so a CREATE2 address first seen as an EOA stays an EOA (CR-02 point 4). Not changed. |
| R05 | Measure state_loads and load_queries on a real 10-block Base window to report the key count before and after (review suggested it). |
| R07 | Let fold_clickhouse run a Base-profile process (separate test binary in the workflow) so Base launch windows can be committed to real ClickHouse. |
| R07 | Re-run the ft-1 section 8 checks (token_state.trades vs recount, holders vs positive balances) after this lands and the base database is refolded; stored rows of the two tokens stay wrong until refolded. |
| R07 | The holders-one-short finding was not reproduced in the fold (balances are netted at window end from the launch block); if it persists after refold, compare the check's exclusion list with excluded_addrs. |
| R08 | Fix the token_state difference after a restart on the R07 Clanker window, then re-run hood-fold-clickhouse. Start from replace_first_pool / register_at_trade: after the reboot, the boot read holds the tokens row (launch at log 50) that the failed attempt stored, so the first trade at log 42 no longer registers the token fresh. |
| R08 | Commit real Aerodrome, Slipstream and Pancake create+swap fixtures. The new target folds every file in tests/fixtures/base automatically. |
| R08 | The kill-test fingerprint prints only table hashes. A per-column diff would name the differing column at once. |
| R09 | Unit test for launch_later_in_block and the guard-token filter with the in-memory test store. |
| R09 | A committed fixture for the R08 second-pool edge. |
| R10 | The fixture windows carry no tx rows (BlockData.txs is empty), so the fold never sees tx.to and the trader rule's tx.to exclusion is not exercised by this test. Feeding TxRow from the receipts would cover bot contracts that are the tx.to; it changes how every existing fixture folds, so it was left out. |
| R10 | v3 Mint/Burn liquidity of a token registered later in the same block may have the same restart difference as the v2 Sync; no fixture holds that case yet. |
| R11 | The fixture's tx rows carry tx_type 2 and zero gas fields; only to and from are real. |
| R12 | Measure the replay speed on base_raw (rows_per_s in the logs) and size the Job. The resources in the manifest are an estimate. |
| R12 | If one ordered replay is too slow: make backfill phases A1/B1 Base-aware (filters from select::is_selected plus base_launch::selects, and tx.to joined into the logs query), then run them per 1M-block folder. |
| R12 | FINAL over 10k-block windows of a 2.1B-row table: check query time. If it is slow, use argMax per key with do_not_merge_across_partitions_select_final. |
| R12 | A window whose last block is missing from base_raw checkpoints a zero hash. Only the final hand-over needs the real hash, and the finish step ensures it. |
| R13 | Name integrator 0x18b94bdc...2117 once someone can tie it to a launchpad (it may be Stonx: its tokens are oil and reserve themed). Then add one row to DOPPLER_INTEGRATORS. |
| R13 | An older live path (wire naming, docs section 'Base launch naming (base-wire)') still names Bankr launches doppler. Only the foldv3 path reads the integrator. |
| R13 | A ClickHouse integration test for the Bankr label on a real Bankr launch window with calldata, in fold_clickhouse_base.rs. |
| R14 | Measure the 34M decode trial again with this build: windows per minute, balance query count in system.query_log, decode pod CPU. |
| R14 | Restart path: tokens first registered in the window under the Base Transfer rule cannot have earlier balance rows outside the window in doubt, so ensure_ledger could skip the read for them on all paths (live too). |
| R14 | Whole registry in memory at the end of history is about 6.7 GiB at 2.21M tokens (B-INH-03 figure); within the 30 GiB budget but worth watching in the per-window log. |

### Defects found outside the task's scope

| Task | Item |
|---|---|
| FIX1 | crates/st-indexerd-evm/src/foldv3/live.rs:1173 still calls v4::decode_swap, which only accepts Robinhood's PoolManager. If the live lane runs on Base, it ignores Base v4 swaps. Not changed here because no test failed on it. |
| FIX3 | base_schema_from_count error text still says migrations 0005 to 0009, but BASE_SCHEMA_COLUMNS now includes 0011 columns. |
| FIX3 | Tests changed: three tests had expectations that later merges made stale (Base Flap refusal, schema probe before B1). They were updated to the intended behaviour, not weakened; the mutant guards (coalescer fetch count, other routes unchanged) remain. |
| FIX4 | The 60 KB log tail may hide other failing jobs; only the base-schema fold_clickhouse job was visible. |
| P03 | P05 raised the shared select::SELECTION_VERSION for a Base-only change, which would have changed Robinhood's ingest_log version. This merge undoes that by moving the bump to BASE_SELECTION_VERSION. |
| P04 | On Base, is_selected selected nothing before this change, so Transfer logs are not selected or decoded on Base either: no balances or holders for Base tokens yet. That is outside P04. |
| P06 | onchain_quotes::prices_eth and eth_usd_from_pool (used by fold.rs on_v3_swap_unregistered) compare against Robinhood's WETH/USDG constants, so the unregistered-pool ETH path never fires on Base. |
| P09 | No code path creates an OrderKind::Fee order yet (only st-db tests do), so the platform fee transfer is never sent; evm_fee_ledger rows stay owed. |
| P12 | Restart guard gap on Base: settle_window_in_doubt asks the fold's registry BEFORE folding the window in doubt, so a token first registered in that same window has its Transfers missing from the guard's rows. The fold's later insert carries the same dedup token and is dropped, so those balance rows would be lost. This only happens on a restart that lands on a window where a token was launched. Robinhood is not affected. |
| P12 | Fee-on-transfer and rebasing tokens on Base: as on Robinhood, balances are summed from Transfer events, so a rebasing token's balances drift from balanceOf. No Base-specific handling exists and none was added. |
| P12 | Base launchpad custody contracts (for example a Clanker locker, a Zora or Doppler contract holding supply) count as holders unless they are the token's curve or a pool contract. excluded_addrs has no Base launchpad list. |
| P12 | The brief says Robinhood selects Transfer by emitter = known token. The code selects every Transfer by topic and keeps ledgers only for registered tokens. |
| P13 | st-evm-core launchpads.rs lists 'virtuals' as Unknown/Unproven (Robinhood L9 list) and has no 'flaunch' entry; not changed. |
| P14 | evm-fold --print-quote-assets-seed prints only the Robinhood seed; there is no flag for the Base seed (base_seed_sql exists now). |
| P14 | fold.rs still matches PoolCreated against the Robinhood V3_FACTORY constant (the registered-pool path), so Base v3 pools are never registered from a factory event. |
| P16 | If a window both first-registers a token by first pool and the launch that replaces it changes its launch block, the guard rows for pre-registered tokens are unaffected but this was not separately tested. |
| P17 | base-rpc.publicnode.com answered HTTP 403 after a few historic-block calls; mainnet.base.org serves historic eth_getCode and eth_getBlockReceipts, which were used instead. |
| P17 | BASE_CHAIN_WORKLOAD 6.2 does not list PancakeSwap v3 because its pools emit a different Swap topic; it is 14.4 percent of v3-style swaps in this sample. |
| P18 | cargo fmt reformats crates/st-indexerd-evm/src/foldv3/aerodrome.rs on the integration branch (it is not formatted); left untouched. |
| P18 | gh pr create failed with GraphQL 502 at the time; the PR was created by the REST call anyway. |
| P19 | R-01 (register a pool token at its first trade, not at pool creation) is not implemented: add_pool still registers every pool token at creation. So the BR-16 guard changes nothing today. It will hold when R-01 lands. |
| P19 | The design's 0010 (raw_logs bloom index, gated on BM-5) must take the next free number: 0010 is now the dedup window. |
| P20 | Robinhood statements changed too where strictly better: D1 order, EB1 10,000, S1 ranking and current version, minimum prefix 2, M1 ifNull and the 7-day bound. B1, H2, HO2, TT1 and the fold boot are unchanged on Robinhood. |
| P20 | Before 0011, a Base sell whose fee plus tax exceeded the quote amount stored about 2^256 in received_quote_raw (toUInt256 of a wrapped subtraction); 0011 fixes it for new rows only, so a database loaded before 0011 must be reloaded. |
| P22 | cargo fmt --all reformats crates/st-indexerd-evm/src/foldv3/aerodrome.rs on the integration branch: it is not formatted. I reverted that change to stay in scope. |
| P23 | The old EVM lane (indexer.rs, config.rs ST_EVM_SNIPER_WINDOW_BLOCKS) still uses a fixed block count, not era-aware. |
| P24 | read_v3.rs:758 chain_custodians() leaves Robinhood's PoolManager out of the holders list. If the read API serves the base database, Base's PoolManager 0x4985...2b2b is not excluded and shows as a top holder. The read process does not call foldv3::chain::set_active, so a fix needs the read API to know its chain first. |
| P24 | st-evm-core v4_fill.rs and abi/universal_router.rs Leg::of hard-code Robinhood POOL_MANAGER, UNIVERSAL_ROUTER and WETH; a Base execution path would need profile values. |
| P26 | st-api hood/trade.rs:944: the quote response reports market.route.target(), and that is Robinhood-only (routes/mod.rs:126-132 returns the registry UNIVERSAL_ROUTER for V4). On Base the quote target field would show the Robinhood router. It should use route.target_on(chain.profile()). Display only: the signed tx uses the adapter. |
| P26 | st-api hood/route.rs:234 uses ExecRoute::flap_dex(token), which derives the pair from Robinhood WETH (routes/mod.rs:101-106). It is harmless on Base today only because Base has no Flap Portal, and adapter_on refuses the route then. |
| P28 | flap_listed_on returns false for Base, so the engine store would also refuse a Base Flap route. This must change together with the fork-test flip. |
| P29 | Free base-rpc.publicnode.com answers 403 'Archive requests require a personal token' to eth_getLogs and eth_getCode on old ranges (block 1,371,680 refused; recent 1M blocks served). mainnet.base.org serves archive eth_getCode but answers 429 to eth_getLogs. The seed job needs an archive-capable node URL in Secret base-seed-rpc. |
| P29 | Base block time is not a constant 2 s from genesis: block 62,000,000 has timestamp 1,795,590,375, not genesis plus 2 s per block. Any code that derives Base time from the block number is wrong. |
| R01 | a_restart_on_a_window_touching_an_inactive_token_keeps_its_balances fails on base: token_state after the restart has 5 rows like the clean run but a different hash (6132338654770387588 vs 3406614850155389148). This was hidden before because the test panicked earlier on the NULL hash. Balances matched (that assert passed first). |
| R01 | Why the changed tests' old expectations were wrong: the schema test ignored that views expose columns in system.columns; the seed test assumed every schema starts at list version 1; the correction test hard-coded Robinhood's 20 trade columns. None was weakened: each still fails on any other difference. |
| R02 | The brief names origin/Base as the task CI base; I used origin/feat/base-v3, the integration branch in the header. |
| R04 | CR-04 root cause: Base replay windows without raw_transactions have no tx.from at all (B-P18-01). With this fix such trades are stored as unknown traders, but tx_from is still stored as zero bytes. |
| R05 | The restart guard's main balances insert (settle_window_in_doubt) also lands before raw_logs when the first attempt stopped after blocks only; a reorg undo then finds no raw_logs and leaves those rows. Same class as CR-05, not fixed here. |
| R06 | After a reorg undo, a re-fold of the same window start with the same fork epoch would have its balances insert dropped by the in-doubt token the undo stored; whether the epoch always bumps was not checked. |
| R07 | replace_first_pool behaviour change also applies to Robinhood Flap launches after a first-pool Initialize in the same tx: rows are equal unless a swap sits between them, which is now counted instead of dropped. |
| R08 | FIXED (fold.rs add_pool): on Base, a restart on a window that registers a token after its pool's creation log (o1: pool, then Launched) wrote an extra pool_created event and a different ingest_log row count. The boot read already held the token. Run 45798618610. |
| R08 | OPEN: on Base, a commit of the R07 Clanker window (block 62,286,851) stopped after 3 inserts (BeforeSend) or 2 inserts (AfterSend), then rebooted and redone, leaves token_state and token_board with the same row count but different content from the clean write. Run 45802286040. |
| R08 | Small remaining edge of the pool_created fix: a token registered at its first trade, then given a second pool, then re-registered by a later launch in the same window, would still differ after a restart. Not seen in the fixtures. |
| R10 | With tx.to unknown, the fold names a bot contract that is the swap recipient and the tx.to as the trader (seen on 5 real swaps in run 45820829595). In production windows tx rows are present, so this is likely only a test-harness gap; not verified on live data. |
| R10 | The doc comment in aerodrome.rs says the real v2 PoolCreated is at block 61,999,082; its hex 0x3ae17ea is 61,741,034, which is where the log is. |
| R12 | A log or transaction in base_raw whose block has no blocks row fails its window by design. If some pass loaded logs without the block rows, the decode stops at that window. The plan step does not count such orphans yet. |
| R13 | mainnet.base.org refuses python urllib requests with 403 and then 429. base-rpc.publicnode.com works. |

## Blocked or failed

| Task | State | Problem |
|---|---|---|

## Reports

- `review/REVIEW-1-design.md`
- `review/REVIEW-2-code.md`

## Where things are

- Briefs: `orchestration/briefs/`. Agent status: `orchestration/status/`. Master log: `orchestration/logs/master.log`.
- Plan source: `orchestration/build_briefs.py`. Decisions: `orchestration/decisions.json`.
