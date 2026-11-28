# Z02: where the unplaced curve trades belong (T06e, TI-035)

Report only. No code was changed. Measured 2026-11-26 on the test ClickHouse
(`clickhouse-evm-0`, namespace `ft-1`), read-only on `robinhood` and
`robinhood_raw`. Scratch work was in `rh_scratch_z02`, dropped at the end.

## Answer in one paragraph

The unplaced trades are real Pons-style curve trades on curves launched by
**other factory contracts**, not by the Pons V2 LaunchFactory
`0x7ed598bc...1ec7e`. Those factories emit the same `TokenLaunched` topic,
and the archive holds every one of those launch logs. The decoder throws
them away on purpose: `parse_pons_log` in
`crates/st-indexerd-evm/src/venues/pons.rs:208-216` returns `None` for a
`TokenLaunched` whose emitter is not `PONS_LAUNCH_FACTORY` (anti-spoof
check). The curve is never put in `registry.by_curve`, so every later
`CurveBuy`/`CurveSell` on it is counted as `orphan_curve_trades`
(`foldv3/fold.rs:1957-1966`) in the backfill and as
`evm_live_skipped_total{why="unknown_market"}` live (`foldv3/live.rs:1078-1086`).
It is not an archive selection gap, not a decoder gap for the trade layout,
not a proxy, and only a tiny ordering effect (see below). The Pons V2
factory itself is complete: zero unplaced trades on any curve it launched.

## Counts (measured)

Method: one scan of `robinhood_raw.logs` copied every log with topic0
`CurveBuy` (`0xec36bf57...`), `CurveSell` (`0x8113d738...`) or
`TokenLaunched` (`0x8d4aad49...`) into scratch: 35,456,068 logs, blocks
up to about 123.26M. A trade is "unplaced" when its emitting address is not
a `curve` of any `robinhood.tokens` row with `launch_kind = 'curve'`.

| Figure | Value |
|---|---:|
| CurveBuy + CurveSell logs | 34,713,948 |
| Unplaced trades | **53,756** (0.155%) |
| Distinct unplaced curve contracts | 2,047 |
| Old figure from the previous load | 53,729 |

The 27 extra trades match the extra blocks since the old load (the 120M
bucket below has 27). The count is stable: this is the same population.

### By cause

| Cause | Trades | Curves |
|---|---:|---:|
| A `TokenLaunched` naming this curve exists, emitted by a non-V2 factory | 51,948 | 1,829 |
| Same, but the launch log is after the first trade (same block, launch has a higher log index) | 38 | 38 |
| No `TokenLaunched` names the curve anywhere in the archive | 1,770 | 188 |

The 38 "ordering" trades are all on curves of non-V2 emitters too
(`c2f62347...`, `d32f3c07...`, four others, 1 to 30 each). They disappear
with the main fix only if the trade is held or the launch in the same
transaction is applied first; they are not worth separate work.

The 1,770 no-launch trades (188 contracts, top ones `ef6c97e3...` 66,
`589749e1...` 63, `f7dee182...` 62) are on contracts that emit the
`CurveBuy`/`CurveSell` topic but were never announced by any
`TokenLaunched`. The cause is unknown: a factory with a different launch
event, or copycat contracts. They stay unplaced after the fix. Recommended:
leave them, the count is already exposed.

### By launching factory (top 10, trades on unplaced curves)

| Factory (emitter of TokenLaunched) | Launches | Unplaced trades | Curves | Trade blocks |
|---|---:|---:|---:|---|
| `0x7e1eabd52ae29598e6483f72dcf1a70b14284db8` | 1,044 | 27,038 | 633 | 24.36M to 121.55M |
| `0x798daaa0707c1e538bb5acf0867ac0e1a84cccf2` | 394 | 15,005 | 331 | 69.86M to 123.11M |
| `0xb45beb38f21be1d29e6b9c6e9dc4222d1c12f1f1` | 88 | 2,655 | 74 | 63.96M to 123.11M |
| `0xed355f423a5158347beb562c250f6095efcdb25b` | 329 | 1,988 | 241 | 55.52M to 116.91M |
| `0xbd07ff9b0dd6f8b4026d2024dec126223fb99cad` | 67 | 1,288 | 61 | 102.09M to 118.66M |
| `0xa4973775b9da95fe8f705d77ac04fb22ee1ddd82` | 45 | 538 | 24 | 70.05M to 93.79M |
| `0xa8788400ece2342f17faf659e2793a06bc4ad140` | 87 | 465 | 21 | 68.30M to 107.96M |
| `0xad45084cf5a542c2ff59b49c85b8a357355bf8cf` | 2 | 255 | 2 | 74.85M to 114.02M |
| `0x182a7992cb8c18abe1f255388a665de5db39d26d` | 16 | 253 | 14 | 90.34M to 101.84M |
| `0x67cdc2e6369e0208fb3841b5bcec5ba93bdd43a2` | 12 | 118 | 4 | 62.24M to 95.27M |

About 190 distinct addresses emitted the topic in total; most have 1 to 10
launches. For contrast, the V2 factory `0x7ed598bc...` has 739,140 launches,
first at block 27,027,321, and none of its curves is unplaced.
`0x411b8fb2...` (73 launches) has a zero curve word and all 73 tokens are
already registered by another path; it is harmless.

The top three factories carry 83% of the unplaced trades. `0x7e1eabd5...`
launched all its 1,044 tokens in blocks 24.36M to 24.67M, just before the V2
factory's first launch at 27.03M: it looks like an earlier Pons deployment.

### By block range (unplaced trades, 10M-block buckets)

| From block | Trades | Curves |
|---|---:|---:|
| 10M | 2 | 1 |
| 20M | 22,728 | 619 |
| 30M | 891 | 67 |
| 40M | 1,680 | 72 |
| 50M | 4,032 | 398 |
| 60M | 3,904 | 379 |
| 70M | 13,024 | 473 |
| 80M | 3,781 | 186 |
| 90M | 1,547 | 205 |
| 100M | 1,283 | 135 |
| 110M | 857 | 85 |
| 120M | 27 | 13 |

### Bytecode (public RPC `eth_getCode`, one sample each)

| Contract | Size (bytes) |
|---|---:|
| V2 factory `0x7ed598...` | 24,177 |
| Factory `0xed355f...` | 24,177 (same size as V2) |
| Factories `0x798daa...`, `0xb45beb...` | 23,095 (same size as each other) |
| Factory `0x7e1eab...` | 22,757 |
| V2 curve (registered) | 10,229 |
| Curve of `0xed355f...` | 10,229 (same size as V2 curve) |
| Curves of `0x798daa...`, `0xb45beb...`, sample `0xc7027d6a...` | 8,639 |
| Curve of `0x7e1eab...` | 9,193 |

Hashes differ (immutables are baked in), so sizes only show the families:
`0xed355f` is a second deployment of the V2 code, `0x798daa`/`0xb45beb` one
other version, `0x7e1eab` an older one. Their trades already decode with the
V2 trade layout (the fold counts them as orphans only after
`parse_curve_trade` succeeded). Who operates these factories (Pons itself
or a fork) is **not verified**: no explorer was reachable from here.

## The fix (for a follow-up task; not done here)

1. `crates/st-indexerd-evm/src/venues/pons.rs`, `parse_pons_log` (lines
   208-222): replace the single `PONS_LAUNCH_FACTORY` check for
   `TOPIC_TOKEN_LAUNCHED` and `TOPIC_POOL_GRADUATED` with membership in a
   small allow-list `PONS_FACTORIES` (V2 plus the verified extra factories,
   start with the top seven above, which cover 49,000 trades or 91%). Keep
   the anti-spoof rule: only listed factories, never "any emitter". Decide
   per factory family whether it is venue `pons-v2` or a new slug (for
   example `pons-v1` for `0x7e1eab...`); the `TokenFact`/`TokenInfo`
   `launchpad` field is built from `pons::VENUE` in `foldv3/fold.rs`
   `on_pons` (`PonsEvent::Launched`, about line 1880) and in
   `foldv3/live.rs` `on_curve_log` (line 1063), so the slug must come from
   the parsed event (add the emitter or venue to `TokenLaunched`'s parsed
   struct) instead of the constant.
2. Graduation for these tokens: `PoolGraduated` is accepted only from the
   same allow-list; the graduation executor and MemeHook constants
   (`PONS_GRADUATION_EXECUTOR`, `PONS_MEME_HOOK`) may differ per family.
   Unverified; if they differ, graduation stays unknown (never zero) for
   those tokens until checked.
3. 343 of the 2,907 tokens launched by non-V2 factories are already in
   `tokens` through a pool path. `on_pons` handles a launch of a known token
   as "a second launch, ignore" unless the pool was registered earlier in the
   same transaction (`known_token`, `first_pool_in_tx`, fold.rs:1781-1797).
   For these the curve would then stay unregistered. The fix must also insert
   `registry.by_curve` for a known token whose launch is a listed factory's,
   or accept that those curves' trades stay orphaned (estimate: a minority of
   the 51,948, not measured).
4. Selection needs no change: `decoder_topics` (`foldv3/select.rs:127`)
   selects the launch and trade topics from any address, and the archive
   already holds all 2,907 launch logs.
5. Tests: a unit test in `venues/pons.rs` that a `TokenLaunched` from a
   listed second factory decodes and one from an unlisted address still
   returns `None`; a fold test that a trade on such a curve is placed.

## What the rebuild will change after the fix

Measured on today's raw: up to 51,986 more curve trades written (51,948 plus
the 38 same-block ones if ordering is handled), on up to 1,867 curves, and
up to 2,564 new curve tokens (2,907 launches minus 343 already known), if all
listed factories are accepted. `orphan_curve_trades` should drop from about
53,756 to about 1,770 (the no-launch contracts). These are upper bounds;
the exact drop depends on which factories are allow-listed.
