# MetaDAO launchpad: recon + design (2026-11-20)

Status: **DESIGN, waiting for Anand's go.** No code written yet.
All chain reads used `api.mainnet-beta.solana.com`.

## 1. Facts re-verified on chain

| Program | Executable | ProgramData | Activity (last 1000 sigs) | Verdict |
|---|---|---|---|---|
| v0.7 `moontUzsdepotRGe5xsfip7vLPTJnVuafqdUWexVnPM` | yes | `HRdp1gw5F4sEgoCJ39TGMw8yo2y9EmFASyC3HZYmX7jL` | 993/1000 ok, 2026-11-08 → 11-19 | **ACTIVE, the only one to build** |
| v0.8 `moonDJUoHteKkGATejA5bdJVwJ6V6Dg74gyqyJTx73n` | yes | `5mrnRHMSUACwywUGLzfmJF7VSNXT35eFtBo1WApY9o1o` | 38 sigs total, last ok 2026-06-19, last tx 07-28 | dormant → watch only |
| v0.6 `MooNyh4CBUYEKyXVnjGYQ8mEiJDpGvJMdvrZx1iGeHV` | yes (was UNVERIFIED) | `6r8qjPnAwoWaSdChdx9M5HQKU9775k8Dwbc7wqGSZiA9` | last ok 2026-03-22 | dormant → scope out, watch only |
| v0.5 `mooNhciQJi1LqHDmse2JPic2NqG2PXCanbE3ZYzP3qA` | yes (was UNVERIFIED) | `J3wDLn14XKhxJuvWcAPjZkEYVAFfnBrfkmCJF16Z4iF7` | last ok 2025-07-28 | dead → scope out |

**v0.7 Launch accounts (getProgramAccounts, `account:Launch` disc): 174.**
- State: Refunding 107, Complete 52, Initialized 9, Live 6.
- Quote: USDC on all 174.
- Of the 52 Complete, about 30 are real raises ($10k to $86M committed). The rest are 0.5 to 20 USDC test launches.
- **Cadence: about 1 real graduate a week.** This is a low-volume, high-value venue. The 50-tx/24h flatline floor fits the program (fund/refund/claim churn), not the token births.

**Source (`develop`, `programs/v07_launchpad`).** Events are `emit_cpi` with these names:
- `LaunchInitializedEvent` (carries `base_mint`, `quote_mint`, `launch`, `minimum_raise_amount`, `seconds_for_launch`)
- `LaunchStartedEvent`
- `LaunchFundedEvent` (funder, amount, total_committed)
- `FundingRecordApprovalSetEvent`
- `LaunchCompletedEvent` (final_state, total_committed, dao, total_approved_amount)
- `LaunchRefundedEvent`, `LaunchClaimEvent`, `LaunchCloseEvent`, `LaunchExtendedEvent`, plus 2 others

The real name is `LaunchCompletedEvent`. The research note's "Settled" is the v0.8 name. Discriminators are `sha256("event:<Name>")[..8]`. They get pinned against fixture bytes in the parser PR.

**Settle (`complete_launch`) creates two markets:**
- the futarchy AMM, with `TOKENS_TO_FUTARCHY_LIQUIDITY` = 2,000,000 tokens and part of the USDC;
- a Meteora DAMM v2 pool, created by `initialize_pool_with_dynamic_config` with 900,000 tokens and 20% of the raise in USDC, signed by the launchpad PDA `[b"damm_pool_creator_authority"]`.

**Attribution key, verified on 3 graduates.** Every launchpad-made DAMM v2 pool has `Pool.creator` (byte 648) = **`w35v9RasQtfzrFgpHj46M9H3xBahvkFYBZREJ6WWwys`**:

| Mint | Launchpad pool (creator w35v…) | Other pools on the mint |
|---|---|---|
| `MoR1wh…meta` (11-09) | `JDdpao6HtfhMTFKTGXTsLkkP9FBLqxqBvNcHEopd5dF4` USDC | 1 USDC pool by the mint authority |
| `BSwp4G…meta` (11-05) | `3NukDcGg2zv6unZDvjyvB4V3SGLEA4YWQxXSdRmsng16` USDC | 1 USDC pool by the mint authority, **1 WSOL side pool by a third party** |
| `JCvQTE…meta` (11-02) | `6sJKhb4vgqJsLzfDk7BbeDytjtExAoxhwjAs1UJFcGzG` USDC | **1 WSOL side pool**, 1 USDC pool by the mint authority |

The PDA derivation is not yet re-derived in code. It is pinned by observation, and the parser PR asserts it in a unit test with `find_program_address`.

**Token.** SPL Token (Tokenkeg), 6 decimals. Mints mostly carry a vanity `…meta` suffix, which is a prefilter only, never proof.
- Supply is NOT fixed: 25.8M on MoR1 and JCvQ, 100M on BSwp.
- After settle, the mint authority is a DAO-controlled account, so supply can grow later.
- Supply must come from the mint account, never from a constant.

## 2. What happens to these tokens today (from reading code on `origin/dev`)

- The DAMM v2 unknown-mint adoption in `st-indexerd.rs` (~L19800) is **WSOL-quoted only**: `adoption_candidate = !known && t.quote == "sol" && …`.
  - So the real USDC launchpad pool never creates a card.
  - The only way a MetaDAO token gets carded today is a **third-party WSOL side pool**. That card would carry the wrong label (`meteora_damm_v2_native`), the wrong age (the side pool's first swap) and the wrong price (a thin pool).
  - This is the hijack class from checklist §3.
- The futarchy AMM (`FUTARELBfJfQ8RDGhg1wdhddq1odMAJUePHFuBYfUxKq`) is **not parsed anywhere**, yet it holds most of the liquidity (2M tokens vs 900k).
- **UNVERIFIED:** how these 3 mints actually look in `pulse.trades` and the registry. The ops `ch_query` tool could not reach ClickHouse this session ("endpoint not found through apiserver-proxy"). Re-check before coding.

## 3. Scope options

### (a) Attribution only. **Recommended as PR 1.**
1. **Create lane.** Decode `LaunchInitializedEvent`, and `complete_launch` + `LaunchCompletedEvent` with `final_state == Complete`, from v0.7. Live lane plus every repair lane, skipping `meta.err`.
   - Initialized: record `base_mint → launch` in memory or the registry. No card yet, because the token is not tradable.
   - Completed: create the card with `source = metadao`.
     - `created_at` = the complete tx block time (`block_time_onchain = true`).
     - Name, symbol and uri from Metaplex.
     - Supply and decimals from the mint.
     - Quote is USDC.
     - Track the launchpad pool, taken from the `complete_launch` accounts. Treat it as the token's main pool.
   - Age choice: is "born" the raise start or the settle? I propose **settle**, because that is when trading starts and it matches how DBC graduates are dated. See open question 1.
2. **Raise events never touch `pulse.trades`.** Fund, refund and claim are counted in metrics only.
3. **The DAMM v2 attribution rule.** This is the shared one; see §4.
4. **No band.** We write no trade rows of our own. Trades are DAMM v2 rows, which keep DAMM v2's band. So 36_000 stays reserved and unused. I would still add the `Venue::MetaDao` wire label `metadao`.
5. Monitoring: `program_watch` for v0.5 to v0.8 (programdata above). Add unknown-discriminator and decode-failure metrics plus alerts (`pager: call`), and a flatline alert at 50 tx per 24h on v0.7.
6. Optional backfill of the ~30 real graduates: a one-shot over the 52 Complete Launch accounts. They are listed by gPA, so no sig crawl is needed.

### (b) Also show live raises in Pulse (later PR, needs a product decision)
- A raise card showing committed USDC vs `minimum_raise_amount` and time left (`seconds_for_launch`), in a "Raising" state.
- It needs a new table (`pulse.launch_raises`) or registry fields, plus a new FE phase. Pulse has no column today for a token that cannot be traded.
- This is where band 36_000 would matter, if raise rows are keyed like trades. I'd rather use a separate table and no band.

### (c) Futarchy AMM trades (flag only, not proposed now)
- Most liquidity sits there. Without it, volume is understated, and the price comes only from the 20%-of-raise DAMM pool.
- Our DAMM pool price should track it closely through arbitrage, but that is not verified.
- This is a separate parser for a separate program. Worth a follow-up issue.

## 4. Shared DAMM v2 attribution rule (for Pangea too)

Pangea has no `recon.md` yet, so this is my proposal for both sessions. **It is a shared-code change (the adoption rules), so per the "Stop and ask" rule I'm proposing it, not landing it alone.**

**Rule: the pool's creator decides the label, through a launchpad-authority table.** This extends `damm_pool_origin`, which already reads `Pool.creator` at byte 648 and HOLDs DBC-authority pools.
1. Add `PoolOrigin::Launchpad(Venue)` and a static table `DAMM_CREATOR_AUTHORITIES: &[(&str, Venue)]`.
   - It holds `w35v9Ras…` → `Venue::MetaDao`.
   - Pangea adds its launcher's pool creator → `Venue::Pangea`.
   - Candle could add its migration service wallet later.
2. Swap arm: if the pool's origin is `Launchpad(v)`, the fill is admitted **regardless of quote** (USDC included). The card is created or kept with `source = v.as_str()`, never `meteora_damm_v2_native`.
   - If the venue's create lane already carded the mint, keep its age.
   - If not (a gap or a missed create), seed the card with `block_time_onchain = false` and let the create backfill or anchor fix the age. Never use the first swap as the birth.
3. Precedence for a mint that has a launchpad-origin pool: **only that pool prices the card.** A side pool of any quote is `secondary_pool` (refused, counted, `mark_also_on`), the same as today's anti-hijack path.
   - It also stops a WSOL side pool from adopting the mint as a native. The registry must remember "mint has launchpad pool X". The create lane sets it, and the swap arm sets it the first time it sees an origin answer.
4. Unknown or unanswered origin: HOLD, the current behaviour, so no guessed births.

Pangea session: please confirm this or counter it in `pangea/recon.md`. Whichever session lands first owns the `damm_pool_origin` change, and the other adds one table row.

## 5. Risks and checklist notes
- Raise rows are not trades: enforced by construction. The parser emits no `TradeEvent`.
- Supply varies per launch and is DAO-mintable → read it from the mint, and refresh on supply changes.
- Quote is USDC → priced directly. Repair lanes must use the SOL/USD price at trade time (DAMM lanes already do).
- Side WSOL pools exist on real graduates → §4.3 is what prevents a dust pool capturing the card (a money path).
- v0.8 may go live with renamed events (`LaunchSettledEvent`, `LaunchFinalizedEvent`, plus a bid wall). Watch it with `program_watch`, and page on the first successful tx.

## 6. Open questions for Anand
1. Scope: **(a) first?** (b) and (c) can be follow-ups.
2. Token age: born at **settle** (my proposal) or at raise start?
3. OK to change the shared `damm_pool_origin` / adoption rule as in §4, jointly with Pangea?
4. Backfill the ~30 existing graduates in the same PR, or in a follow-up?

## 7. Build notes and a CORRECTION (2026-11-20, after Anand's go)

**Correction to §1 and §4: `w35v9RasQtfzrFgpHj46M9H3xBahvkFYBZREJ6WWwys` is NOT the attribution key.**
- It is a signing wallet, a MetaDAO operator hot key. In tx `5LAttnSD…` it signs a batch of Claim + Refund + a TOP-LEVEL DAMM v2 `InitializeCustomizablePool` (not a CPI from the launchpad).
- The pool the settle itself opens is created inside `complete_launch` by `initialize_pool_with_dynamic_config`, with `creator = squads_multisig_vault`. That is the new DAO's vault (= `LaunchCompletedEvent.dao_treasury`), so it is **different for every launch**:
  - MoR1: settle `57L5MLAv…`, pool `35RUB2…`, creator `4CKgX…`.
  - JCvQ: settle `45Nf6Dqw…`, pool `CZr7s7…`, creator `64Biz…`.
- The `w35v9` pools (`JDdpao…`, `6sJKhb…`) are extra USDC side pools.
- Constant across settles: the DAMM v2 config `E7pMCLM3e7A81eAP8MbetiUU5E1t3qCFaoD2eZ4rC8MC`.

**So a pool-creator table cannot attribute MetaDAO.** The reliable key is the birth tx: the launchpad program's `complete_launch` + `LaunchCompletedEvent`, which is Pangea's "invoking program" check. MetaDAO therefore adds NO `DAMM_CREATOR_AUTHORITIES` row. For Pangea: verify on chain that your launcher's pool creator really is a constant before relying on the table for it.

**What was built:**
- A settle = create (`source=metadao`, settle block time) + migration to `meteora_damm_v2` with the settle pool.
- The existing `is_confirmed_here` path then admits that token's DAMM v2 fills in any quote, under its own label. The heal lanes mirror it.
- The main-pool book prices from the deepest pool, which is the settle pool.
- The hard rule "only the settle pool prices" is still the shared `damm_pool_origin` work.
