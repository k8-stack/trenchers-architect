# Detecting upstream program and IDL drift in st-indexerd

**Status:** research, 2026-09-13. Nothing here is implemented yet.
**Question (Anand):** "we parse through the IDL but the IDL keeps changing and we started getting very bad data. Is there any way to know? How do big tech companies do it?"
**Short answer:** yes. A Solana program upgrade is a public, multi-step on-chain process, and each step can be watched. The best teams stack three layers:

1. **Pre-upgrade warning.** Watch the upgrade being staged (buffer, Squads proposal), devnet deploys, and the teams' docs and changelogs.
2. **At-upgrade alarm.** Watch the ProgramData header's `slot` field. This catches every upgrade and is exact to the slot.
3. **Data-level checks.** Count every undecoded instruction or event instead of dropping it, and reconcile every decoded trade against the tx's own balance changes. Reconciliation is the only check that catches semantic drift.

We currently have a weak version of (3a) and nothing else. The plan is in §7.

Code audited: `solana-terminal` origin/main `1d290c25c` (2026-09-12). On-chain facts were checked against mainnet and devnet RPC on 2026-09-12/13.

---

## 1. Live issue: the pump.fun holder-rewards upgrade (2026-09-12)

**What was upgraded.** pump, PumpSwap and pump_fees were upgraded at 15:23 PumpSwap, 15:24 pump (slot 446462760, tx `SgEwKjomLvZgYWZVHkqLZAzB7LHtyQo7hWu5VgYKoVb82jqtz3fum7sAaCB7yzL2GNks5BwRB5wvpuyy4CKFbQV`) and 15:41 pump_fees (UTC).

**What changed:**
- `TradeEvent`, and PumpSwap `BuyEvent`/`SellEvent`, gained two trailing fields: `holder_rewards_bps: u64` and `holder_rewards: u64`.
- `CreateEvent` gained `creator_fee_bps` and `is_holder_reward`.
- `BondingCurve` and `Pool` gained `creator_fee_bps`, `can_edit_creator_fee` and `is_holder_reward`.
- New instructions include `distribute_fee_to_holders` (`62 36 91 61 02 46 ad 2b`), `add_quote_control_mint` (`02 0e 3d 8a aa 8e 0e 5f`), `admin_cto` and `update_holder_reward_config`.

**Event size, measured on-chain.** The `TradeEvent` body went from 350/351 to 366/367 bytes. That is 358 → 374 bytes including the discriminator.

**Announcement came after the upgrade.** pump-public-docs PR #45 (IDL refresh `e0687ae`) merged at 15:58, **34 minutes after** the upgrade, and said "no trade interface changes".

**What our indexer did:**
- The `coverage.rs` WARN fired, and nobody was paged. In a one-hour prod sample (16:04–16:59 UTC) it logged 1,756 pump.fun txs that decoded nothing, about 1.3% of pump traffic.
- Top instruction discriminators in those txs:

| Discriminator | Hits |
|---|---|
| `EVENT_IX_TAG` | 1,998 |
| `buy_v2` | 720 |
| `62369161…` = `distribute_fee_to_holders` (new) | 544 |
| `buy_exact_quote_in_v2` | 418 |
| `close_user_volume_accumulator` | 101 |
| `020e3d8a…` = `add_quote_control_mint` (new) | 47 |

- DBC showed 171 hits of `swap2_with_transfer_hook`, known and undecoded since 07-31.

**Does our decoder still work?**
- `src/parsers/pump_fun_event.rs` needs at least 355 bytes, walks the variable tail through `real_quote_reserves`, and ignores trailing bytes. So the appended holder-rewards fields are safe.
- A sample of 164 recent mainnet pump.fun trades covering every buy/sell variant including v2: every one carried `TradeEvent` both in the `Program data:` logs and as an `emit_cpi` inner instruction, and every one passes our acceptance rule.
- **Open question:** why do ~1.3% of pump txs, many of them `buy_v2`, still yield no `TradeEvent`? Candidates are 10KB log truncation in router-heavy txs (the event would survive only in the `emit_cpi` inner instruction, which we don't read for trades), or a tail shape our strict walk rejects. A 1,000-tx follow-up sample was killed by host memory pressure. The WARN logs no signatures, so the fastest route is to ship plan item 2 (sample signatures) and read a few.

---

## 2. Why Solana parsers fail silently

- **Discriminators hash only the name.** Instructions use `sha256("global:<name>")[..8]` and events use `sha256("event:<Name>")[..8]` ([Anchor IDL docs](https://www.anchor-lang.com/docs/basics/idl)). Field changes never change the ID.
- **Borsh is untagged** ([borsh.io](https://borsh.io/)). Insert a field in the middle and every later offset shifts, with nothing in the bytes to show it.
- **EVM is different.** The event topic0 hashes the full typed signature, so a changed event becomes "undecoded" rather than "wrongly decoded" ([Solidity docs](https://docs.soliditylang.org/en/latest/contracts.html)).
- **Protobuf and Avro are different too.** They carry field numbers or names.
- Detection therefore has to come from outside the bytes.

---

## 3. Our current exposure (audit of origin/main)

### 3.1 Decoding model

- **Hardcoded program IDs:** `crates/st-indexer/src/laser.rs:610-671`.
- **Hardcoded discriminators**, each paired with a sha256 unit test: `src/discriminators.rs:92-106` and `parser/src/discriminators.rs:40-47`.
- **Fixed Borsh offsets.** The rule is "at least N bytes, ignore trailing" (`parser/README.md` step 5).
- **The checked-in IDLs (`parser/idls/*.json`, 10 venues) are reference only.** `build.rs` compiles only `tee.proto`. The files are frozen since 06-15/08-05, and `heaven_v0.2.0.json` carries a different program's address.
- **pump.fun `TradeEvent`:**
  - It is extracted from **every** `Program data:` line in the tx, not scoped to the emitting program (`bin/st-indexerd.rs:2391`).
  - Its event discriminator `bddb7fd34ee661ee` is shared with LaunchLab, Moonit, Heaven and Sugar, and they are told apart only by length (≥355).
  - There is no `emit_cpi` fallback.
- **Account positions** are selected by v1/v2 discriminator and checked only by account count (`src/parsers/pump_fun.rs:106-147,244`).

### 3.2 Existing detection

| Mechanism | State | Gap |
|---|---|---|
| `coverage.rs` touched-but-unparsed | 60s `warn!` to Loki (`st-indexerd.rs:9922-9957`) | No metric, no alert, no signature. Only flags txs where the venue decoded *nothing*. PumpSwap and DEX venues excluded. Loki alerts match ERROR only; GlitchTip gets `error!` only. |
| `audit_idl` bin | Manual | pump.fun only, compares names only, not in CI. It reads the on-chain IDL, which is **stale since 05-14** (see §4.2), so it is blind to four months of changes. |
| `probe.rs` balance cross-check | Manual, needs `probe` feature | Right idea; not in CI or on the live path. Last touched 06-15. |
| Registry price band (0.02–50×) | Live | Accepts the new level after 3 consecutive misses (`registry/mod.rs:270,4469,8255`). |
| PumpSwap `virtual_quote_reserves` 0.5–2× check | Live | The only in-parser sanity check. |
| `StIndexerdVenueFeedFlatlined` | Live | Measures delivery, not decode. Needs ~4h of zeros and a >50 tx/day floor. |
| `st_indexer_ingest_parse_suspect_slots_total` | Metric, no alert | Only flags slots with zero rows, so too coarse. |
| Program-upgrade detection | **None** | No reference to the loader or ProgramData in `crates/`. |
| Live balance reconciliation | **None** | Same-length drift is invisible. |
| Golden fixtures | ~40 single payloads, 0–5 per venue | Frozen, so they only catch regressions in our code, never upstream drift. |

### 3.3 History

- About 50 data-quality incidents since the 05-18 import. About 7 were upstream-driven; **none was first detected by our tooling**. Detection came from user reports, Axiom or DexScreener comparisons, engine `simulateTransaction` failures, or audits.

| Date | Venue | Upstream change | Found by | Impact |
|---|---|---|---|---|
| 06-06 `950e5f91a` | pump.fun | `create_v2` metadata moved to the Token-2022 extension | Unresolved names | Missing names |
| 07-08 `e8f116d38` | DBC | Legacy `EvtSwap` mirror event | Blank candles | Unpriceable rows |
| 07-09 `e970c3234` | pump.fun | Deployed program ≠ IDL (revert 6062) | Engine simulation | Execution broken |
| 08-11 `b33e41f52` | PumpSwap | Undocumented `virtual_quote_reserves` | Router work | Prices up to 4.4× low, TTD ~66 days |
| 09-01 `cee4bafd7` | pump.fun | USDC-quoted v2 curves | Engine routing | Token with no trades or price |
| 09-09 `9b3d44b59` | LaunchLab | StonkFun migration, 261 quote mints | Investigation | Unpriced tokens |
| 09-11 `d65d9184b` | DBC | 43 new quote mints in 3h | User report | Market cap "—" |
| 09-12 `8506eb1c2` | PumpSwap | PUMP-quoted pool | User report | $50.6m vs $6.9m mcap, 161,761 rows (repair `138b84b1d` unmerged) |

### 3.4 What would go undetected today

- Same-length field reorders or meaning changes, including gross/net fee switches.
- Account-list reorders. pump.fun has reshuffled them 4+ times, including the 04-28 fee-recipient remaining account, which is in no IDL.
- A new instruction on PumpSwap or any DEX venue.
- A new instruction in a partly-decoded tx.
- A new quote mint or launchpad config, which is quarantined with a counter but no alert.
- A venue moving to a new program ID.
- Log truncation at 10KB, which is unmeasured.

---

## 4. Solana on-chain change signals

### 4.1 Upgradeable loader v3

**Layouts** ([state.rs](https://github.com/anza-xyz/solana-sdk/blob/master/loader-v3-interface/src/state.rs)). Bincode encoding: u32 LE enum tag, u8 Option tag.

| Account | Bytes | Field |
|---|---|---|
| Program (36 B) | 0..4 | tag `02 00 00 00` |
| | 4..36 | `programdata_address` |
| ProgramData (45 B header + ELF) | 0..4 | tag `03 00 00 00` |
| | 4..12 | `slot: u64` (last deploy) |
| | 12 | authority Option tag |
| | 13..45 | upgrade authority |
| | 45.. | ELF |
| Buffer (37 B header) | 0..4 | tag `01 00 00 00` |
| | 4 | Option tag |
| | 5..37 | authority |
| | 37.. | ELF |

**Address and activation.**
- `programdata = find_program_address([program_id], BPFLoaderUpgradeab1e11111111111111111111111)`.
- New code is live from `slot + 1` ([deployment docs](https://solana.com/docs/core/programs/program-deployment)).

**Instructions** (u32 LE discriminant):

| # | Instruction |
|---|---|
| 0 | InitializeBuffer |
| 1 | Write |
| 2 | DeployWithMaxDataLen |
| 3 | Upgrade (accounts `[programdata, program, buffer, spill, rent, clock, authority]`) |
| 4 | SetAuthority |
| 5 | Close |
| 6 | ExtendProgram |
| 7 | SetAuthorityChecked |

- SIMD-0430 lets Upgrade data be 4 or 5 bytes, so match on the first 4 bytes only.
- **Loader v4** builtin was abandoned (agave#11470, #11990). All our programs are on v3.

**Streaming it.**
- Pass `accounts_data_slice` = `[{offset:0,length:45}]`. It applies **subscription-wide** ([filter.rs](https://github.com/rpcpool/yellowstone-grpc/blob/master/yellowstone-grpc-geyser/src/plugin/filter/filter.rs)), so use a **separate** LaserStream subscription.
- pump, PumpSwap and Whirlpool ProgramData accounts are ~10 MiB, so an unsliced update is ~10 MiB.
- Alternative: a tx filter with `account_required: [programdata, loader]` plus the `Upgraded program <id>` log line.

**Fingerprinting.** Use `sha256(programdata[45..] with trailing zeros trimmed)`, the same convention as `solana-verify` and the OtterSec API.

**Closed-source diff.** Anchor dispatch embeds `Instruction: <Name>` strings in the ELF. The live pump ELF yields 54 names, including the new `DistributeFeeToHolders`, `AdminCto` and `UpdateHolderRewardConfig`. This also works on a **buffer before execution**.

### 4.2 On-chain IDL accounts (mostly unreliable)

**Legacy Anchor IDL account.**
- Address: `create_with_seed(find_program_address([], pid), "anchor:idl", pid)`.
- Layout: `[0..8]` disc `18 46 62 bf 3a 90 7b 9e`, `[8..40]` authority, `[40..44]` len, `[44..]` zlib JSON.
- Instruction tag `40 f4 bc 78 a7 e9 69 0a` followed by a variant: 3 = SetBuffer.
- Anchor 1.0.0 (2026-04) removed these instructions from programs ([#3798](https://github.com/solana-foundation/anchor/pull/3798)).

**How well each target keeps it current:**
- **pump / PumpSwap / pump_fees:** stale since 05-14. The live binary has 8 instructions missing from it.
- **Meteora DBC and DAMM v2:** frozen at 0.1.10 and 0.2.0, and the new binaries have no IDL instructions, so they can never be updated.
- **LaunchLab:** tracked until 09-11, now on Anchor 1.0, so it has stopped.
- **CLMM:** tracks.

**Program Metadata Program** `ProgM6JCCvbYkfKqJYHePx4xxSUSqJp7rh8Lyv7nk7S` ([repo](https://github.com/solana-program/program-metadata)).
- Only Raydium CPMM (updated 09-08 and 09-11) and Orca Whirlpool publish canonical IDLs there.

**Verified builds** ([docs](https://solana.com/docs/programs/verified-builds)).
- None of our programs is currently verified.
- The OtterSec `/status` `on_chain_hash` does track upgrades, so it is useful as a post-hoc cross-check only.

### 4.3 Governance and measured lead times

| Protocol | Multisig | Timelock |
|---|---|---|
| pump / PumpSwap / pump_fees | Squads v4 `2yMoQqQrtbhq3nQ3wFoQQawWS65qcqUXcwHEYha4rshW`, 3-of-4 | 0 |
| Raydium | Squads v4 `tr8rgazUrZzgdkfc6Q622nVJHMMzh29trdBE2uBHb4u`, 3-of-4 | 0 |
| Meteora | Squads v3 `CoEsykatDegLB7pcMJia79JSriDdi71nPnjgeSfw623k`, 4-of-7 | none (v3 has no timelock) |
| Orca | Squads v4 `BQsDWkL417U4tVE2sDnPks469pKdm6YzFgKH77doiEjF`, 5-of-13 | **24h** |

pump averages about 2.8 upgrades a month (36 from 2025-08 to 2026-09).

| Upgrade | Buffer staged (authority → vault) | Proposal created | Executed |
|---|---|---|---|
| pump 09-12 | 13:21:43 (−2h02m) | 14:31:25 (−53m) | 15:24:04 |
| pump 09-09 | — | 18:28 (−62m) | 19:30 |
| LaunchLab 09-11 | 09-10 13:48 (−28.4h) | 09-10 13:50 | 09-11 18:11 |
| DBC 09-09 | 09-07 09:03 | 09-07 09:08 (−42h) | 09-09 03:02 |

**Devnet runs ahead on the same program IDs:**
- pump: devnet 09-09 13:38 → mainnet 19:30.
- DBC: devnet 09-07 10:14 → mainnet 09-09 03:02.
- DAMM v2: devnet 09-07 06:26 → mainnet 09-08 03:00.
- Devnet ELF hashes differ from mainnet, so compare extracted names, not hashes.

**Announcement channels:**
- **pump:** [pump-public-docs](https://github.com/pump-fun/pump-public-docs) and [t.me/s/pump_tech_updates](https://t.me/s/pump_tech_updates). Account-list breaks get 3–6 days' notice, e.g. [BREAKING_FEE_RECIPIENT.md](https://github.com/pump-fun/pump-public-docs/blob/main/docs/BREAKING_FEE_RECIPIENT.md) with devnet example txs. Event appends get none.
- **Raydium:** [changelog](https://docs.raydium.io/reference/changelog), same day to ~2 days ahead.
- **Meteora:** repo CHANGELOG.md "Breaking Changes" sections ([DBC](https://github.com/MeteoraAg/dynamic-bonding-curve/blob/main/CHANGELOG.md), [DAMM v2](https://github.com/MeteoraAg/damm-v2/blob/main/CHANGELOG.md)).

**Third-party monitors:** Sec3 WatchTower ContractUpdateMonitor, Range and Hypernative all work post-upgrade. We found no free public feed of *pending* Squads upgrade proposals.

### 4.4 pump / PumpSwap breaking-change history (from pump-public-docs)

| Date | Change |
|---|---|
| 2025-05-12 | Creator fees (buy account slot repurposed, +2 PumpSwap accounts, TradeEvent +6 fields) |
| 2025-07-26 to 08-07 | Volume accumulators (+2 accounts) |
| 2025-09-01 | `fee_config` / `fee_program` mandatory; TradeEvent +5 fields |
| 2025-10-17 | `buy_exact_*_in`; TradeEvent `ix_name` |
| 2025-11-04 | PumpSwap pool account became mutable |
| 2025-11-12 | `create_v2` Token-2022 and mayhem mode |
| 2026-01-09 | Creator-fee sharing |
| 2026-02-17 | Cashback (remaining accounts) |
| 2026-04-28 | Fee-recipient remaining account (**not in any IDL**) |
| 2026-05-07 | `buy_v2` / `sell_v2` / `buy_exact_quote_in_v2`, `quote_mint`, `*_sol_reserves` renamed to `*_quote_reserves` |
| 2026-07-15 | PumpSwap `virtual_quote_reserves` |
| 2026-09-12 | Holder rewards |

**Raydium:**
- 2026-05-18: CLMM limit orders and dynamic fees.
- 2026-08-17: LaunchLab goes CPMM-only.
- 2026-08-24: Token-2022 quote mints.
- 2026-09-09: LaunchLab on Anchor 1.0; remaining accounts required.

**Meteora:**
- DBC `swap2` / `EvtSwap2`.
- DBC 0.2.0 dropped events and added `*WithTransferHook` variants.
- DAMM v2 0.2.4 changed an event.

---

## 5. Industry practice

**Crypto data companies:**
- **Dune** (Solana): IDL plus a valid slot range per submission. A soft upgrade (a new later range) is auto-approved; a hard upgrade (overlapping ranges) gets manual review, then a backfill ([docs](https://docs.dune.com/web-app/decoding/solana-decoding-submissions)). Spellbook trades take the quote leg from actual SPL transfers, carry fee configs as time ranges, and require CSV seed fixtures in CI ([pumpswap model](https://github.com/duneanalytics/spellbook/blob/main/dbt_subprojects/solana/models/_sector/dex/pumpswap/pumpswap_solana_base_trades_backfill.sql), [seeds](https://github.com/duneanalytics/spellbook/blob/main/docs/seeds/seed_overview.md)).
- **Jupiter:** the `Amm` trait plus `jupiter-amm-test-kit`. It snapshots a live pool, runs the real `.so` in LiteSVM, and asserts the realised token delta equals the quote exactly ([repo](https://github.com/jup-ag/jupiter-amm-interface)).
- **Triton Yellowstone Vixen** (renamed Shipstern): Codama codegen. `DiscriminatorNotFound` is a pipeline error with a Prometheus counter, and it ships a bpf-loader parser ([core](https://github.com/rpcpool/yellowstone-vixen/blob/main/crates/core/src/lib.rs), [metrics](https://github.com/rpcpool/yellowstone-vixen/blob/main/crates/runtime/src/metrics.rs)).
- **Carbon:** IDL codegen and a [versioned-decoders example](https://github.com/sevenlabs-hq/carbon/tree/main/examples/versioned-decoders) with `SlotRangeFilter`. But unknown instructions return `None` silently, and drift has been fixed after user reports ([#541](https://github.com/sevenlabs-hq/carbon/issues/541)).
- **Helius:** hand-written Enhanced Transactions were deprecated in favour of Parsed Events from 3,600+ on-chain IDLs, with a raw fallback ([blog](https://www.helius.dev/blog/parsed-events-and-streams)).
- **TRM Labs:** real-time invariants, transfer/balance reconciliation, and deterministic IDs for safe backfill ([blog](https://www.trmlabs.com/trm-tech-blog/how-we-built-real-time-blockchain-ingestion-at-trm)).
- **EVM:** EIP-1967 `Upgraded(address)`, plus upgrade monitors from OpenZeppelin Defender and Forta. Dune requires ABI resubmission after upgrades ([FAQ](https://docs.dune.com/web-app/decoding/faqs)). The Graph uses grafting for hotfix redeploys ([docs](https://thegraph.com/docs/en/subgraphs/guides/grafting/)).

**Big-tech data engineering:**
- **Uber D3:** a 10% fare-component drop took 45 days to spot by hand; D3 made detection more than 20× faster ([blog](https://www.uber.com/blog/d3-an-automated-system-to-detect-data-drifts/)). UDQ runs ~18k tests, including upstream completeness ([blog](https://www.uber.com/us/en/blog/operational-excellence-data-quality/)).
- **Netflix:** write-audit-publish. **Airbnb:** Wall's stage-check-exchange. **LinkedIn:** Data Sentinel blocks bad data from flowing downstream.
- **Stripe Ledger:** clearing accounts must drain to zero ([blog](https://stripe.dev/blog/ledger-stripe-system-for-tracking-and-validating-money-movement)).
- **Google:** TFX data validation, i.e. schema as a production asset, key-joined skew diffs, and high-precision alerts ([paper](https://mlsys.org/Conferences/2019/doc/2019/167.pdf)). The SRE workbook adds golden data and canaries that skip writes ([workbook](https://sre.google/workbook/data-processing/)).
- **GitHub Scientist:** shadow execution with mismatch logging ([blog](https://github.blog/engineering/engineering-principles/move-fast/)).
- **Public info thin for:** Birdeye, Bitquery, Substreams upgrade handling, Nansen, Chainalysis, Goldsky, and closed trading terminals.

---

## 6. Signal ladder (by lead time)

1. **Devnet ProgramData slot change** for the same IDs: −6h to −2d.
2. **Pending Squads proposal** that references our ProgramData: −53m to −42h, and it names the buffer.
3. **Buffer staged for a watched vault.** Memcmp loader-owned accounts on `01 00 00 00` / `01` / vault at offset 5, sliced to 37 bytes, then diff the ELF names before execution: −2h to −28h.
4. **Announcement feeds:** 0 to −6d for account-list changes, none for event appends.
5. **ProgramData header slot change:** slot-exact, catches 100% of upgrades.
6. **Structural drift:** novelty in the `(program, disc, data_len, n_accounts)` tuple, per-discriminator event-length modes, leftover bytes after decode, new `Instruction: X` log names or new error codes. Fires within seconds of first use.
7. **Coverage metric:** per venue × discriminator, with sample signatures.
8. **Balance reconciliation** per trade. The only catch for semantic drift.
9. **Per-venue statistical baselines** (Uber D3 / Deequ style).
10. **Daily cross-source diff** against Helius Parsed Events or Dune.

Weak or not worth it: legacy on-chain IDL accounts, OtterSec verification, and PMP (only CPMM and Orca use it).

---

## 7. Recommended plan

**This week (small effort, high value)**
1. **Upgrade watcher.** A separate LaserStream subscription on ProgramData headers (sliced 0..45) for every decoded program. When the slot changes: page to `slack-infra` and write a row to `pulse.program_deploys (program, slot, elf_hash, ix_names)`.
2. **Coverage becomes a metric plus alert.** `st_indexer_coverage_unparsed_total{venue,disc,class}`, a ring of sample signatures, and an alert when an unknown discriminator is sustained for 10 minutes. Add PumpSwap, the DEX venues, and partly-decoded txs.
3. **Upstream feed bot.** pump-public-docs, Raydium changelog, Meteora CHANGELOGs and pump Telegram → Slack, with IDL diffs.
4. **Triage the 09-12 upgrade.**
   - Classify `distribute_fee_to_holders` and `add_quote_control_mint`.
   - Refresh the pump IDLs from GitHub.
   - Add 374-byte `TradeEvent` golden fixtures.
   - Investigate the unparsed `buy_v2` txs using sample signatures once item 2 lands.

**Next 2–4 weeks (correctness checks)**
5. **Live balance reconciliation.** Move `probe.rs` logic into ingest and export per-venue mismatch rates with an alert.
6. **Structural fingerprints** (tuple novelty, event-length modes, leftover bytes).
7. **IDL diff in CI** for all venues, using GitHub/SDK IDLs, a full definition diff, and a nightly run.
8. **Per-venue circuit breaker.** Mark the venue degraded and hold its trades out of live signals and bots when checks fail.

**Next quarter (earlier warning, clean recovery)**
9. **Pre-upgrade watcher:** buffer and Squads proposal → ELF name diff → Linear ticket.
10. **Devnet watcher.**
11. **Slot-versioned decoder registry** plus raw replay (start from the unmerged `ed95d34b3`) with idempotent writes.
12. **Daily cross-source sample.**

---

## 8. Caveats

- The coverage numbers come from one prod hour. They show the signal is real, not its long-run rate.
- Lead times are from the last month. Squads without a timelock can propose and execute within minutes, so the slot-exact alarm (item 1) is the guarantee and the pre-upgrade signals are a bonus.
- Some programs were not fully verified: the Boop and Moonit multisig parameters and announcement channels, and whether pump posted the holder-rewards change on Telegram.
- Probe scripts are in the session scratchpad and are not preserved.
