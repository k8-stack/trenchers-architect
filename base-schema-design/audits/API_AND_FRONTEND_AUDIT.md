# API AND FRONTEND AUDIT

| Field | Value |
|---|---|
| Purpose | Routes that serve Base, the trading path, L1 fee handling end to end, the Permit2 approval skip, live push, and the frontend |
| Summary | Base has trading routes in `st-api` (`/evm/base/trade/*`) but its read routes live in a separate `evm-api` process (`/{chain}/...`) that is single-chain and has no Base deployment. The frontend is hard-wired to Robinhood: no Base page, no Base API URL, and the websocket relay defaults to Robinhood only. L1 fee handling is correct in storage and settlement, but the quote hides it from the displayed max fee. The Permit2 commit is test-only and safe |
| Status | COMPLETE (code audit). Latency, reliability and traffic NOT MEASURED: no Base deployment exists |
| Owner session | Phase 1 audit, reader side and trading path |
| Last updated | 2026-11-25 |
| Sources | `origin/Base` @ 281b81d25a (`crates/st-api/src/hood/*`, `st-evm-exec`, `st-evm-core/src/chain.rs`, `st-db/src/repo_evm_*`, `st-indexerd-evm/src/{http_server,publisher,indexer}.rs`, `st-ws-server/src/redis_bridge.rs`, `k8s/testing/evm/*`, migrations `20261123100001`, `20261123200001`); `trenchers_fe` `origin/ft-1-hood` (no Base or evm branch exists; default is `main`). Read only |
| Open questions | Section 8 |
| Next actions | Phase 7: decide route ownership (new Base reader in `evm-api` or a chain-generic reader), then FE work. Phase 8: measure live path on a Base socket |

## 1. The answer

1. There are two APIs. `st-api` serves only trading and wallet registration for Base. `evm-api` (binary in `st-indexerd-evm`) serves all reads. `/hood/*` is an alias of `/evm/robinhood/*` for the five trade routes only (`hood/mod.rs:620-640`).
2. `evm-api` serves one chain per process, chosen by `ST_EVM_CHAIN` (`bin/evm_api.rs:22-36`). The path `{chain}` must equal it (`check_chain`, `http_server.rs:669`). The test manifest runs only `robinhood`; the Base lines are commented out (`evm-lane.yaml:285-289`, `376-380`).
3. The frontend knows only Robinhood: `HOOD_CHAIN = "robinhood"` (`hood-mint.ts:95`), trade calls are `/hood/trade/*` (`hood-trade-api.ts:477-568`), reads use `VITE_HOOD_API_BASE_URL`. "Base" appears only as an icon in the chain drawer (`drawer-chain-selector.tsx:148`).
4. Base L1 fee: read from the receipt, stored on orders and fills, added to every gas figure. One gap: the quote's displayed max network fee leaves it out.
5. The Permit2 skip in `281b81d25a` changes tests, not the engine. The engine rule already existed and is safe.

## 2. Routes that serve Base

| Route | Process | Reads | Notes |
|---|---|---|---|
| `GET /{chain}/pulse`, `/board`, `/search`, `/tokens/{t}`, `/tokens/{t}/trades` | evm-api | ClickHouse `pulse_evm` | `http_server.rs:3583-3590` |
| `GET /{chain}/terminal/{t}/{overview,trades,candles,holders,top-traders,dev-tokens,marks,status,open,funding}` | evm-api | ClickHouse, plus RPC for reserve and funding | `3593-3604`. Per-route SQL and cost: QUERY_WORKLOAD_AUDIT section 4 |
| `GET /{chain}/wallets/{w}/balances` | evm-api | RPC only (cache 30 s, 2 in flight) | `3605`, `http_server.rs:1725` |
| `GET /evm/{chain}/trade/availability`, `POST .../quote`, `.../swap`, `GET .../orders/{id}`, `POST /evm/{chain}/wallets/register` | st-api | Postgres, ClickHouse point reads, RPC | `hood/mod.rs:634-640`. Unknown chain slug gives 404 |
| `/hood/trade/*`, `/hood/wallets/register` | st-api | same handlers, chain robinhood | `hood/mod.rs:628-632` |

Base is inert by config: nothing trades on 8453 until `ST__EVM_TRADING__BASE__*` exists, and `base_trading_paused` (default false) is a per-chain kill switch (`repo_evm_orders.rs:515-520`, migration 20261123100001).

## 3. Trading path: database reads and writes

| Step | Store | Statement | Evidence |
|---|---|---|---|
| Listing facts | ClickHouse `pulse_evm.tokens` | `LISTING_SQL` point read on `(chain, token)`; reads `launchpad`, `curve`, `graduated_block > 0`, `quote_token` | `adapters.rs:48-54` |
| Curve of token | same | `CURVE_SQL` point read | `adapters.rs:44-46` |
| Pools of token | `pulse_evm.pools` | `POOLS_OF_TOKEN_SQL`: filter `(chain, token, kind)` but key is `(chain, pool_id)`: scans the chain's pools; `LIMIT 9`, more than `MAX_POOLS_READ = 8` refuses (fail closed) | `adapters.rs:57-73` |
| Pool by id | same | point read | `adapters.rs:70-76` |
| Timeout / failure | | 3 s, refuse on failure | `adapters.rs:43` |
| Order, fill, fee, wallet, approval | Postgres `evm_orders`, `evm_trades`, `evm_wallets`, `evm_approvals`, `evm_positions`, `evm_fees` | by `chain_id`; follower reads scoped to one chain | `st-db/src/repo_evm_*.rs`, commit `848a53fa7c` |
| Receipt follower | RPC + Postgres | reads receipt, `l1Fee`, block time; settles | `follower.rs:255-300` |

Postgres changes: `20261123100001` widens `evm_wallets.chain_id` to `(4663, 46630, 56, 8453)` and adds `bsc_trading_paused`, `base_trading_paused`. `20261123200001` adds `l1_fee_wei NUMERIC(78,0) NOT NULL DEFAULT 0 CHECK >= 0` to `evm_orders` and `evm_trades`.

## 4. L1 fee end to end

| Stage | What happens | Evidence |
|---|---|---|
| Chain profile | Base gas policy `L1Fee::OpStack`; Robinhood `Arbitrum` (L1 part inside `gasUsed`); BSC `None` | `st-evm-core/src/chain.rs:82-138` |
| Plan | OpStack: `eth_estimateGas` for L2 gas, plus an L1 fee bound from the GasPriceOracle (`l1_fee_bound`), added into `required_native_wei` | `engine.rs:947-1012`, `1020-1029` |
| Quote response | `max_network_fee_wei` = gas limit x max fee (+ fee tx gas). The L1 bound is NOT in it | `trade.rs:646-679` |
| Balance check | Uses `required_native_wei`, which includes L1 | `trade.rs:663-675` |
| Follower | On OpStack reads receipt `l1Fee`; if unreadable the order does not settle and retries; metric `st_api_evm_l1_fee_unread_total{chain}` | `follower.rs:262-272`, `mod.rs:692-720`, `rpc.rs:333-338` |
| Gas paid | `gas_used x effective_gas_price + l1_fee` | `fill.rs:109-112` |
| Store | `l1_fee_of = gas_paid - gas_used x price`, written on order and fill; refuses a total below receipt gas | `store.rs:229-262`, `552`, `567`; test with real values `store.rs:1016-1060` |
| API | `fill_view` returns `gas_paid_wei = gas_used x price + trade.l1_fee_wei` | `adapters.rs:150-156` |
| Frontend | Prints `order.fill.gas_paid_wei` as ETH (`hood-trade-panel.tsx:199`). No separate L1 line | `trenchers_fe` ft-1-hood |

Findings: unknown L1 fee is never stored as 0 (settlement is refused until read). Before an order lands, the column is the default 0, which the code documents as "0 until the order lands". The quote understates the fee shown to the user. The fee transfer's own gas and L1 fee are bound in the plan, but the follower settles only the trade transaction, so the recorded gas covers the trade tx alone (check that the platform fee tx is tracked elsewhere: open question 3).

## 5. Permit2 MAX approval skip (commit 281b81d25a)

| Question | Answer |
|---|---|
| What changed | `approval.rs`: one new unit test. `tests_fork.rs`, `tests_fork_base.rs`: the fork test helper skips the ERC-20 approval when `allowance >= amount` and checks `>=` not `==`. `docs/architecture/st-evm-exec.md`: 8 lines. No engine code |
| Engine rule | `decide(balance, allowance)`: `NotNeeded` if balance is 0 or `allowance >= balance`, else approve the exact balance (`approval.rs:27-35`). `short_approvals` compares to `request.amount_in_raw` (`engine.rs:824`) |
| Is it correct | Yes. Doppler's DERC20 answers `allowance(owner, Permit2) = MAX` by itself (fork run 45278292452, pool `0x1448b77f...`). Approving again is unnecessary, and an `==` test would queue an approval every time |
| Is it safe | Yes for funds. The platform never grants MAX itself (D15: exact balance only). The second step, Permit2 to router, is still exact and expires in 24 h (`PERMIT2_APPROVAL_TTL_SECS`, `permit2_effective`). Permit2 spends only on a signed transfer. The token's built-in grant is a property of the token, not of this wallet's approvals |
| Residual risk | Evidence is one fork run on one token family. `allowance` is read at plan time, so a token whose allowance changes between plan and send could still revert, which fails safe (revert, no loss). Other Base launchpad tokens (Clanker, Zora, o1) were not shown to behave the same; they take the normal exact-approval path |

## 6. Live push

| Hop | Detail | Evidence |
|---|---|---|
| Source | Socket log of the chain (indexer socket task), plus the walk | `indexer.rs:3573-3582` (`commit_live_fast`) |
| Publish | After `EvmWriter::stage` accepts a row, `try_send` into a 4,096 frame queue, never awaited. Then flush to ClickHouse. A frame is not held for the commit | `publisher.rs:1-60`, `63-65` |
| Channel | `st_common::redis_keys::pulse_events(chain)`. Robinhood is `robinhood:pulse:events`; Base would be `base:pulse:events`. Envelope `mint|{json}` | `publisher.rs:505`, `redis_keys.rs:186` |
| Relay | `st-ws-server` subscribes to extra chains from an env list. Default when unset: `["robinhood"]` only | `redis_bridge.rs:690-700` |
| Frontend | Terminal poll plus push; the frontend filters frames by `chain` | `terminal-source.test.tsx:696` |
| Reorg | No tombstone frame. The old design retracts nothing | 04a section 4, finding F3 |
| Trader | Sent as the decoded value, no "pending" state | not in `publisher.rs` frames |
| Latency | NOT MEASURED. No Base socket, no deployment |  |

## 7. Frontend: what calls Base endpoints

| Item | Fact |
|---|---|
| Branch | `origin/ft-1-hood` is the Hood branch. No branch contains "base" or "evm" for this chain. Default branch `main` |
| Chain constant | `HOOD_CHAIN = "robinhood"` (`src/lib/hood-mint.ts:95`). Route keys are `robinhood:<token>` and `robinhood:board` |
| API base | `VITE_HOOD_API_BASE_URL` (one URL, no per-chain map) (`hood-api.ts:606`) |
| Trade calls | `/hood/trade/availability`, `/quote`, `/swap`, `/orders/{id}`, `/hood/wallets/register` (`hood-trade-api.ts:477-568`) |
| Polling | Terminal fast 4 s, panels 15 s, meta 60 s (`terminal-source.tsx:162-164`); pool stats 5 s then 2 s (`use-terminal-pool-stats.ts:13-20`); trade availability 15 s; wallet and native balance 30 s; dev tokens 60 s; order sync 2 s (`hood-sync.ts:91`) |
| Base in UI | Chain drawer lists "Base" with symbol ETH (`drawer-chain-selector.tsx:148`, `192-194`). No page behind it |
| Unknown vs zero | API fields are optional or null (`hood-api.ts` comments: price, balance, supply, cohort). Reader returns NULL, not 0. This part is fit for reuse |
| Gas display | Whole gas paid as one number; no L1 breakdown |

## 8. Defects

| ID | Severity | Defect | Evidence |
|---|---|---|---|
| B-API-01 | HIGH | No Base read route is deployed or wired. `st-api` has only trade routes; `evm-api` is one process per chain with Base commented out; the frontend has no Base page, URL or chain constant | `hood/mod.rs:620-640`, `evm_api.rs:22-36`, `evm-lane.yaml:285-289`, `hood-mint.ts:95` |
| B-API-02 | MED | `st-ws-server` relays only `robinhood` unless the extra-chains env lists `base`. A Base deployment is silent on the socket by default | `redis_bridge.rs:690-700` |
| B-API-03 | MED | Read API cost is unbounded for Base: uncached header, whole-table scans, no per-token state (see B-QRY-01..06). 125 statements a minute per tab | QUERY_WORKLOAD_AUDIT |
| B-API-04 | MED | No reorg correction on the wire and no pending-trader state; a reorged trade stays on every client until reload | `publisher.rs`, 04a F3 |
| B-API-05 | LOW | `/tokens/{t}/trades` has no caller and allows 1,000 rows | `http_server.rs:777` |
| B-API-06 | LOW | USD is null for any Base quote asset other than ETH, WETH, USDC; correct (unknown), but most Base launch pairs may show no USD | `verified_quotes.rs:173-189` |
| B-TRD-01 | MED | Quote `max_network_fee_wei` omits the Base L1 fee, while the balance check and the settled `gas_paid_wei` include it. The user sees a lower fee than is charged | `trade.rs:646-679`, `engine.rs:346-347`, `1003-1012` |
| B-TRD-02 | LOW | With a fee transfer the L1 bound is counted twice (`bound + fee_tx_bound`), over-reserving native balance; safe but may refuse a trade a wallet can afford | `engine.rs:993-1000` |
| B-TRD-03 | LOW | Follower settles the trade tx only; the platform fee transfer's real gas and L1 fee are not recorded in `evm_trades.l1_fee_wei` (verify where fee tx cost is kept) | `follower.rs:262-272` |
| B-TRD-04 | MED | `POOLS_OF_TOKEN_SQL` scans the chain's pools per quote; more than 8 pools refuses the trade. Robinhood had 8,675 such tokens holding 48.7 percent of trades (Q01). Base count unknown | `adapters.rs:57-73` |
| B-TRD-05 | LOW | `l1_fee_wei` is `NOT NULL DEFAULT 0`: an unlanded order reads 0 beside a landed one with a real fee. Code documents it; schema cannot tell "not landed" from "no L1 fee" | migration 20261123200001 |
| B-TRD-06 | INFO | Permit2 skip (281b81d25a) is test-only and the engine rule is safe | section 5 |
| B-TRD-07 | LOW | `LISTING_SQL` decides graduated from `graduated_block > 0`. On Robinhood no writer set it (04a F9). Not checked for Base v4 launchpads | `adapters.rs:51-52` |

## 9. Open questions

1. Will Base reads run in `evm-api` (one process per chain) or a new chain-generic reader? Needed before FE work.
2. Is the frontend to get a per-chain API URL map, or one gateway?
3. Where is the platform fee transfer's gas and L1 fee recorded?
4. Does a Base writer set `graduated_block` for Doppler, Clanker, Zora and o1 launches?
5. Production ops MCP was unreachable (HTTP 401), so no production traffic was read.
