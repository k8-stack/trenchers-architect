# TRE-7464: DBC configs of 1,128 bytes (ConfigWithTransferHook)

Status 2026-10-25: PR st#3948 (branch `fix/tre-7464-dbc-config-1128`, clone `/home/anand/TrenchersAI/st-wt-dbc-config-1128`, head `d148419db`) MERGED to dev 07:41:59Z by k8-stack (merge `ad3245438`). Not on staging/prod verified, not promoted. CI and Greptile: see the end.

## Answer

The 1,128-byte accounts are not a longer PoolConfig. They are a second account type, `ConfigWithTransferHook`, added in Meteora DBC 0.2.0 (MeteoraAg/dynamic-bonding-curve PR #193, 2026-06-03) for Token-2022 base mints with a transfer hook. It wraps a PoolConfig at the same offsets and appends 80 bytes. The resolver checked `len == 1048` (and the PoolConfig discriminator), so every token on such a config stayed unresolved. The fix accepts exactly two (discriminator, length) pairs.

## Layout (source + real bytes)

| Item | Value | Label |
| --- | --- | --- |
| Source | `programs/dynamic-bonding-curve/src/state/config.rs` @ 0.2.2: `struct ConfigWithTransferHook { config: PoolConfig, transfer_hook_program: Pubkey, padding_0: [u64; 6] }`, `const_assert_eq!(PoolConfig::INIT_SPACE, 1040)`, `const_assert_eq!(ConfigWithTransferHook::INIT_SPACE, 1120)` | CODE (Meteora repo) |
| Discriminators | PoolConfig `[26,108,14,123,116,230,129,43]`; ConfigWithTransferHook `[40,220,194,251,41,199,123,253]` (sha256 of `account:<name>`) | MEASURED (hash + real bytes) |
| BqKXYi3U.. (1,128) | disc = ConfigWithTransferHook; quote_mint@8 pSYRpD..; token_decimal@235 6; version@236 1; token_type@237 1 (Token-2022); swap_base_amount@256 996,847,690,816,740; migration_sqrt_price@280 2^64; sqrt_start_price@392 58,333,726,687,131,224; 1 curve point @408 ending at migration sqrt; transfer_hook_program@1048 37N7Dexk..; bytes 1080..1128 all zero | MEASURED (public RPC slot 461149139) |
| 4LSQHXmh.. (1,048) | disc = PoolConfig; quote CmQJNJ..pump; token_decimal 6; 2 curve points, last >= migration sqrt; same offsets as before | MEASURED (slot 461149146) |
| All 1,128-byte DBC accounts | 3,865 (`getProgramAccounts` dataSize 1128) | MEASURED |
| Stuck shells' configs | 22 distinct configs from prod `config unresolved` log lines (37 mints; Loki read was truncated, so partial): all 1,128 bytes; quotes wSOL 13, pSYRpD.. 9 | MEASURED |
| 439dMgG4.. (stuck at $0) | NOT this bug: config B7vKeH85.. is 1,048 bytes; reason `quote unpriced` (quote mint 3F48CMew.., SPL, labelled "sol" in the log) | MEASURED |
| Parsers | create (`initialize_virtual_pool_with_token2022_transfer_hook`) and swap (`swap2_with_transfer_hook`, `EvtSwap2WithTransferHook`) already decoded | CODE |

## Other places that hard-code 1048

| Place | Behaviour | Action |
| --- | --- | --- |
| `st-indexer-core/src/dbc_curve_params.rs` `validate_config_account` | refused 1,128 | FIXED (allow-list) |
| `st-indexer/src/mc_reconciler.rs` | reads only `curve_params.get(config)` (sqrt_start); decimals and quote come from the create | fixed through the resolver |
| genesis bar (`installed_endpoints`) and fill pre-price (`installed_shape`) | read the same cache | fixed through the resolver |
| `st-indexer/src/dbc_pool_snapshot.rs:344` | `config.data.len() != 1048` + PoolConfig disc | KEPT: execution snapshot only |
| `st-engine` `PoolConfig::decode`, `dbc_simulation.rs:43` | PoolConfig disc / len 1048 | KEPT: hook pools need extra accounts to swap; not in scope |

## Fix (CODE)

`KNOWN_CONFIG_LAYOUTS = [(PoolConfig disc, 1048), (ConfigWithTransferHook disc, 1128)]`; `is_known_config_layout` needs both the discriminator and the exact length of the same entry. Used by the RPC path and the v3 Redis hydrate path. Docs: `st-indexerd.md` section "DBC config layouts: 1048 and 1128 bytes (TRE-7464, 2026-10-25)".

Tests (failing first in `350516dee`, real-bytes fixtures `crates/st-indexer-core/src/fixtures/meteora_dbc_hook_config_1128_BqKX.json`, `meteora_dbc_pool_config_1048_4LSQ.json`):
- `should_resolve_real_1128_byte_transfer_hook_config`
- `should_still_resolve_real_1048_byte_pool_config`
- `should_reject_unknown_config_layouts`
- `should_restore_persisted_1128_byte_config`

## Launch price vs reality (MEASURED)

Sample: mints created and traded on DBC-family venues in the last 7 days (prod `pulse.trades` joined to `pulse.token_card.created_at`, 14 x 12 h windows, each EXPLAIN-estimated ~10.5 M rows + 4.1 M token_card): 17,916 mints; 13,195 Token-2022; 126 with a TransferHook extension.

| Step | Count |
| --- | --- |
| hook mints | 126 |
| first fill tx not returned by public RPC (transaction version 1) | 8 |
| non-wSOL quote (skipped) | 2 |
| checked (wSOL, first fill a full buy) | 116, on 58 distinct configs, all 1,128 bytes |
| on-chain pre-swap price of the first fill == launch price from config `sqrt_start_price@392` | **116 / 116 within 1e-9 relative** |
| prod stored `pre_price_sol` == `post_price_sol` (no shape, no walk-back) | 112 / 116 |
| prod stored `pre_price_sol` within 1e-6 of launch price | 5 / 116 |

Method: decode the first fill's `EvtSwap2`/`EvtSwap2WithTransferHook` (event CPI) at the parser offsets, walk `next_sqrt_price` back by the curve amounts (`pre_swap_sqrt_price` rule: fee on input, base out), exact rational math, compare the squared ratio with `sqrt_start_price`. Scripts and data: scratchpad `dbc1128_scripts/` and `dbc1128/raw/` (session fb470376).

So the first fill's open on prod today is the POST-swap price for these tokens (up to 1.75x the launch price in the sample). After the fix the shape resolves, the open walks back to the launch price, and the genesis bar uses the same value.

## Left / follow-ups

- Already-written fills of hook tokens keep `pre_price_sol == post` (stored rows). A repair is a separate decision (not done here; prod is read-only for this work).
- pSYRpD.. quoted shells (9 of 22 configs) may then stop at `quote unpriced` if the quote book has no pSYR rate. UNKNOWN until deployed.
- 8 first fills were transaction version 1, which the public RPC refuses under `maxSupportedTransactionVersion: 0`. Whether the indexer's own lanes handle v1 transactions is UNKNOWN (not checked here).
- Execution on transfer-hook DBC pools (engine + snapshot) stays off.

## CI and review

| Check | State |
| --- | --- |
| Local `greptile review -b dev` and pre-push hook | 5/5, no findings |
| Hosted Greptile Review | pass, Confidence 5/5, 0 inline comments |
| Scratch CI `ci/tre-7464-dbc-1128` (full workspace build + default + ignored tests + doctests) | success 07:30Z |
| PR CI | lint, test-build, safety, python, bugfix-ships-with-a-test pass; test-shard still pending when the PR was merged |
| `greptile 5/5` gate | failure "No open supported PR still uses this head": the gate re-ran after the merge closed the PR (not a review finding) |

Post-ship checks: `clickhouse-optimization/solving/solved-todo-later.md`, section "TRE-7464 DBC 1,128-byte configs".
