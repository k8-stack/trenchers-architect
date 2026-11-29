# API and frontend audit: what serves and what calls EVM/BNB data

**Purpose.** List every API route that serves EVM or BNB data, what the frontend calls, the trading-path statements, and every place an unknown value is shown as zero.

**Summary.** Two services serve BNB: `evm-api` (reads, `/{chain}/...`) and `st-api` (trading, `/evm/{chain}/trade/*`). The BNB trading path is real and chain-aware; the read path and the frontend are not. The FE on `ft-1-hood` and `hood-v3-fe` is hardwired to Robinhood (`HOOD_CHAIN = "robinhood"`, `/hood/trade/*`), and no BNB branch exists, so no user can reach BNB data today.

**Status.** COMPLETE (phase 1, part A).

**Owner session.** Phase 1 audit agent, part A.

**Last updated.** 2026-11-25.

**Sources.** `origin/BNB` at `444597b2b8` (`crates/st-indexerd-evm/src/http_server.rs`, `read.rs`, `publisher.rs`; `crates/st-api/src/hood/*`; `crates/st-evm-exec/src/*`; `crates/st-ws-server/src/redis_bridge.rs`, unchanged by BNB). Frontend repo `trenchers_fe`, read only with `git show` / `git grep` on `origin/ft-1-hood` (last commit 2026-11-17), `origin/hood-v3-fe`, `origin/main` (default, 2026-11-24). Labels: CODE = read in source; MEASURED = ran a query (see the other two audits); ESTIMATE.

**Open questions.**
1. Is there an unpushed BNB frontend? None of the remote branches names bnb or bsc.
2. Does the BSC RPC endpoint support `alchemy_getAssetTransfers` (funding trail)?
3. Is the ws relay deployed with `ST_WS_EXTRA_CHAINS` (name not checked) containing `bsc`? The default is `robinhood` only.

**Next actions.** Phase 7 designs `/bnb/...` readers on the new database; FE work needs its own brief (not in this repo scope). Defects below go to `open-items/OPEN_ITEMS.md`.

---

## 1. The answer in short

1. `evm-api` serves 17 routes, all chain-scoped by path, but one process serves only the chain in `ST_EVM_CHAIN`; any other slug returns an error (`http_server.rs:675`). BNB therefore needs its own `evm-api` deployment on the same shared tables.
2. `st-api` has 5 trade routes under `/hood/*` (Robinhood) and 5 under `/evm/{chain}/*`. Each chain has own settings, kill switch (`bsc_trading_paused`), allow-list flag (`bsc_trading`), RPC and follower.
3. The FE has no BNB client. Everything reads `HOOD_CHAIN = "robinhood"` and the base `/v2/robinhood`.
4. All Robinhood read-side defects (04a) hold, because `read.rs` is unchanged.
5. Several fields that look zero-safe are not: the FE converts missing values to `0` in the top-traders and holders adapters.

---

## 2. Read API routes (`evm-api`, `http_server.rs:3582-3606`)

| Route | Reader | FE caller (ft-1-hood) | Cost class | BNB note |
|---|---|---|---|---|
| `GET /{chain}/pulse` | Q1 | `fetchHoodPulse` (`hood-api.ts:470`) | heaviest, 1 per 2 s | `?launchpad=` filter; launchpad slugs for BSC come from `ChainProfile::launchpads` |
| `GET /{chain}/board` | Q2 | `fetchHoodBoard` | heavy | diagnostic only per 04a |
| `GET /{chain}/search` | Q12 | search overlay | full tokens scan per distinct query | |
| `GET /{chain}/tokens/{t}` | Q3 | `fetchHoodTokenRow` | whole-chain tokens and mirror per call | |
| `GET /{chain}/tokens/{t}/trades` | Q4 | none | | unused |
| `GET /{chain}/terminal/{t}/overview` | Q6, Q7 | `fetchHoodTerminalOverview` | medium, plus RPC reserve and `pons_curve_reserves` | liquidity never available on BSC (Pons-only call) |
| `.../open` | Q3, Q5-Q9, Q14 | open-in-flight map (`hood-api.ts:684`) | about 12 statements | |
| `.../trades` | Q5 | tape | medium | |
| `.../candles` | Q10 | `hood-datafeed.ts` | ladder or full-history fallback | v2 pair trades missing |
| `.../holders` | Q8 | holders tab | hash of token history | holders unknown for almost all BNB tokens (ledger covers about 1,000) |
| `.../top-traders` | Q9 | traders tab | 3 statements | rollup incomplete for graduated tokens |
| `.../dev-tokens` | Q13 | dev tab | 2 whole-chain scans | |
| `.../marks` | Q11 | chart bubbles | | |
| `.../status` | Q14 | chart | | |
| `.../funding` | RPC | token page | provider specific | `alchemy_getAssetTransfers` unverified on BSC |
| `GET /{chain}/wallets/{w}/balances` | RPC only | balance chip | | native symbol from profile (`BNB`), `native_symbol()` added on BNB |
| `GET /healthz` | | | | |

Live push: indexer `publisher.rs` publishes on `st_common::redis_keys::pulse_events(chain)`; `st-ws-server` relays only chains in its extra-chains list, which defaults to `robinhood` when unset (`redis_bridge.rs:693-705`, test at line 3312). BNB frames are dropped until deployment config adds `bsc` (CODE; deployment config not read).

---

## 3. Trading path

### 3.1 HTTP routes (`st-api/src/hood/mod.rs:624-645`)

| Route | Handler | Guards (CODE, `trade.rs`) |
|---|---|---|
| `GET /evm/{chain}/trade/availability` | `evm_availability` | allow-list flag (`bsc_trading`), kill switch, ready, venue route, curve state and snipe tax (curve routes only), decimals |
| `POST /evm/{chain}/trade/quote` | `evm_quote` | same, plus slippage shape |
| `POST /evm/{chain}/trade/swap` | `evm_swap` | same, plus rate limit, per-trade and daily caps (inside the insert transaction), client order id |
| `GET /evm/{chain}/trade/orders/{id}` | `evm_order` | owner only |
| `POST /evm/{chain}/wallets/register` | `evm_register` | chain id must fit; Postgres CHECK allows 4663, 46630, 56, 8453 |

Settings have no defaults; a missing one keeps trading off (503). Each chain's engine is built alone, so BNB missing config does not disable Robinhood.

### 3.2 Statements on the trading path

| Statement | Store | Where | Note |
|---|---|---|---|
| T1 to T5 (curve, listing, v4 pools of token, pool by id, v2 pairs of token) | ClickHouse over HTTP, 3 s timeout, fail closed | `adapters.rs:44-123` | T2, T3, T5 scan by token on tables not keyed by token (see QUERY audit 3.2) |
| `evm_orders`, `evm_trades` insert, claim, follow, finality | Postgres | `store.rs`, `st-db repo_evm_*` | `l1_fee_wei` column added (default 0; BSC has no L1 fee, `BSC_GAS.l1_fee = None`) |
| `system_flags.bsc_trading_paused`, `base_trading_paused` | Postgres | migration `20261123100001` | defaults false |
| Route resolution for BSC | pure | `route.rs` | four-meme (native BNB) -> `FourMeme`; flap -> `Flap`/`FlapDex`; four-meme/openfour graduated -> `V2Router` only if an indexed WBNB pair exists; else refused |
| Graduated test | `adapters.rs:75-90` | BSC: `graduated flag OR graduated_block > 0 OR a v2_pairs row`; Robinhood: block only (known bug left) |
| Engine (`st-evm-exec`) | RPC | `engine.rs`, `follower.rs`, `routes/{four_meme,pcs_v2,flap_dex,openfour}.rs` | quotes and simulation come from the chain by `eth_call`, not from ClickHouse; the indexer is used only for route facts |

Trading-path risks:
- A v2 pair is considered live from the `v2_pairs` row, whose `evicted_until` is not read by `V2_PAIRS_OF_TOKEN_SQL`: only `is_deleted = 0` is tested (`adapters.rs:118-123`). An evicted pair the lane no longer follows is still offered as a route (CODE).
- The v2 lane writes the graduation proof only for the newest 5,000 graduated tokens (`PAIR_CAP`); older graduates are refused `graduated_venue_not_supported` even though they trade (CODE: `v2_lane.rs:84`, `route.rs` table).
- The listing read is the only guard against an unknown launchpad; a token with no `tokens` row is refused, which is correct (unknown is not guessed).
- `landed_record` maps a missing receipt gas or price to `U256::ZERO` (`store.rs:240-241`): bounded by the `landed_block` check, and commented as not used for payment, but it is an unknown stored as zero.
- `loaded_row` maps a wallet mismatch to an empty `privy_wallet_id` (`store.rs:609`), which then fails at the signer; fail-closed but an obscure error.

---

## 4. Frontend (read only, `trenchers_fe`)

| Item | Finding | Evidence |
|---|---|---|
| Chain constant | `HOOD_CHAIN = "robinhood"`; every read is `/${HOOD_CHAIN}/...` | `origin/ft-1-hood:src/lib/hood-mint.ts:95`, `hood-api.ts:439-666` |
| API base | `https://hood-api.trenchers.ai` plus `/v2/robinhood` | `hood-env.ts:19-21` |
| Trade client | `/hood/trade/availability|quote|swap|orders`, `/hood/wallets/register`, never `/evm/{chain}/...` | `hood-trade-api.ts:477-568` |
| BNB mentions | only deposit selectors (`drawer-chain-selector.tsx`, `drawer-asset-selector.tsx`) and a comment that BSC venues are unmappable in discover filters | `git grep -iw bnb|bsc` on three branches |
| Chain switch | the trenches board "can show two chains"; scoped to its page | `chain-switch.tsx:5-7` |
| Native asset | `ETH` labels and the zero address mapped to `ETH` | `hood-api.ts:504`, `hood-mint.ts:65` |
| Branch state | `ft-1-hood` last commit 2026-11-17, `main` 2026-11-24; `hood-v3-fe` exists for Robinhood v3. No BNB branch | `git branch -r` |

So the FE for BNB does not exist; its design is a phase 7 task, not a patch.

### 4.1 Unknown shown as zero

| # | Where | What happens | Severity |
|---|---|---|---|
| Z1 | FE `hood-terminal-adapter.ts:933-967`, `986-1023` | top-traders and holders rows: `?? 0` for `first_ts`, `last_ts`, `solBalance`, `boughtUsd`, `soldUsd`, `buy/sellTradeCount`, `realizedPnlUsd`, `remainingUsd`, `remainingPct`, `unrealizedPnlUsd` | high |
| Z2 | FE `hood-terminal-adapter.ts:1032-1048` | tape rows: `ts_ms ?? 0`, `marketCapUsd: mc ?? 0`, `athUsd: ath ?? 0` | high |
| Z3 | API `read.rs` trades/terminal reads: `ifNull(price, 0) AS price_quote` with `priceable` flag | zero price on the wire when decimals unknown; a flag exists, but a client ignoring it shows 0 | med |
| Z4 | DB `value_usd_e6`, `quote_usd_e6` = 0 on every v2 and pool lane row | 0 means "never priced" | med |
| Z5 | API pulse `agg`: `ifNull(argMax(price), 0) AS last_price_quote` | same pattern, flag `priceable` | med |
| Z6 | `trader_daily`/`candles` views silently omit unknown-decimal trades, so the totals read as small instead of "incomplete" | no signal on the wire | high (for v2 graduates) |
| Z7 | `st-api store.rs:240-241` | gas used and price default to 0 | low |
| Z8 | Holders: `holder_count` and cohort figures exist for about 1,000 tokens; for others the board carries `null` together with `ledger_complete` flags | handled as null (good); FE adapter may then show 0 via Z1 | med |

---

## Defects

| ID | Item | Severity | Evidence |
|---|---|---|---|
| API-01 | No BNB frontend: every FE call is hardwired to `robinhood` (`/v2/robinhood`, `/hood/trade/*`); BNB data and trading are unreachable by users | high | `hood-mint.ts:95`, `hood-env.ts:21`, `hood-trade-api.ts:477-568`; no bnb/bsc branch |
| API-02 | `evm-api` serves one chain per process but reads shared Robinhood tables; BNB needs its own deployment and inherits all Robinhood read cost (QRY-01 to QRY-05) | high | `evm_api.rs`, `http_server.rs:675`, `read.rs` unchanged |
| API-03 | FE converts nulls to 0 in top traders, holders and tape (Z1, Z2) | high | `hood-terminal-adapter.ts:933-1048` |
| API-04 | v2 pair trades invisible to candles, top traders, volume and price: a graduated BNB token's chart and PnL end at graduation | high | `v2_lane.rs:337-343`, `candles.rs:307`; see SCH-04 |
| API-05 | Live push for BNB is off by default: ws relay subscribes only to `robinhood` unless configured | med | `redis_bridge.rs:693-705` |
| API-06 | `/overview` liquidity uses Pons-only `pons_curve_reserves`; BNB venues (four.meme, Flap, PancakeSwap v2) have no liquidity source | med | `http_server.rs:1119-1156`, `http_rpc.rs:611` |
| API-07 | Funding trail needs `alchemy_getAssetTransfers`; BSC support unverified | med | `http_rpc.rs:588-607` |
| API-08 | Trading path offers an evicted v2 pair as live (`evicted_until` not read) and refuses graduates beyond the newest 5,000 | med | `adapters.rs:118-123`, `v2_lane.rs:84` |
| API-09 | Trading-path directory reads scan `pools` and `v2_pairs` per quote under a 3 s fail-closed timeout | med | `adapters.rs:62-123` |
| API-10 | Robinhood graduated test left broken on purpose (`graduated_block > 0` only) in a shared function | low | `adapters.rs:75-90` |
| API-11 | Gas and receipt fields default to 0 in `landed_record` | low | `store.rs:240-241` |
| API-12 | `/pulse`, `/tokens/{t}`, holders, search and dev-tokens are unbounded in cost per request and polled by the FE; no per-IP or per-route limit was found in `evm-api` (CORS layer only) | med | `http_server.rs:3582-3606` |
| API-13 | `volume_quote` sums mixed BSC quote assets under one label | med | see QRY-06 |
