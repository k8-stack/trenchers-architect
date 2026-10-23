# Paper Bot Points: architecture (Practice Points + Live Unlock Vault)

- **Status:** Proposal rev 1. Design only; nothing is implemented.
- **Date:** 2026-09-14
- **Code base:** solana-terminal `origin/dev` @ `a4e7b8de6`, with production `origin/main` @ `3f057dbae` having the same reward code for this path.
- **Evidence:** production Supabase, read-only SQL on 2026-09-14. The queries are inline in §2.

---

## 0. TL;DR

Paper bots earn points through exactly the same path as live bots. That path was designed on one premise, written in `st-gamification/src/bot_points.rs:1-9`: *points are safe to hand out because every leg pays a real 0.95% fee*. Paper legs pay no fee, so the premise does not hold, and paper now accounts for **96% of all bot points** ever issued.

The design keeps every paper point earned so far and leaves the live and manual reward machinery unchanged. It changes only what a paper leg earns from now on. A paper leg goes through a new, separate **Practice Points** policy:

1. **Paper still earns, but less and bounded.**
   - Earnings are 10% of the live volume rate.
   - Each leg's notional is capped.
   - Each user has a daily soft cap that saturates, so spawning 17 paper bots earns no more than 1.
2. **Most of a paper point is locked, not paid.** Each award is split:
   - 30% is vested and credited to gold immediately.
   - 70% goes into the user's **Live Unlock Vault**.
3. **Live trading unlocks the vault.**
   - Every point earned live (or manually) releases 1 vault point.
   - The first live trade also releases a one-time go-live bonus.
   - This is the conversion engine: "you have 4,200 points waiting, go live to claim them".
4. **Point value is protected by construction.** Vested paper points are the only points not backed by a fee, and a global governor keeps them at no more than κ = 30% of fee-backed issuance over a trailing 7 days. Unlocked vault points are always matched 1:1 by a live point, and that live point paid a fee.
5. **Paper never touches money-adjacent state.** No tier volume, rakeback, referral or `fee_ledger`. Tier matters most: today paper volume promotes users into tiers that pay higher real-SOL rakeback rates.

Rollout is `legacy → shadow → on`, controlled from `runtime_config` with no deploy needed. Every parameter can be tuned live.

---

## 1. Problem

### 1.1 The mechanism today

- st-botd emits the same `TradingEvent::BotTradeOpened` and `BotTradeClosed` for paper and live bots (`st-sniper/src/bot_engine.rs:8911`, `:10489`).
- st-api's leader-gated consumer (`st-api/src/main.rs:2377-2432`) sends both to `trade_hooks::credit_bot_leg` (`st-api/src/trade_hooks.rs:477`).
- **There is no paper check anywhere on that path.**

For every paper leg, `credit_bot_leg` does all of the following:

| Write | Effect |
|---|---|
| `bot_points.add_points` | Per-bot Rewards tab |
| `points_engine.award_bot_points`, which calls `add_bot_trading_gold` | `user_points.gold` and `trading_gold`, plus the Redis `Bots` and `Overall` leaderboards |
| `PgVolumeRepo::add_volume` | **`user_volume_daily`, the 30-day tier window.** Tier sets the real-SOL rakeback rate (10–50%), the Falcon referral boost and referral signup perks. |

Paper fees are already excluded in other places: `platform_fee_lamports = None` on paper events, `fee_ledger`, and the PostHog revenue metrics. Only the points path was missed.

### 1.2 Why a flat multiplier is not enough

Paper volume is free, and it is effectively unbounded because turnover recycles the 10 SOL paper seed. Measured over the last 7 full days (§2.3), even a **flat 10% rate** would issue about 19k–38k points a day from paper. That is still **2–4× all fee-backed issuance**. Any fixed multiplier either dilutes points or rounds paper down to nothing. The award has to be **bounded by budget, not by volume**.

---

## 2. Evidence (production, 2026-09-14)

### 2.1 Lifetime points

| Mode | Bots | Users | Bot points | Closed trades |
|---|---|---|---|---|
| Paper | 541 | 243 | **14,410,040 (96%)** | 318,662 |
| Live | 159 | 63 | 566,767 | 11,657 |

### 2.2 Activity shape (7 days)

| Metric | Value |
|---|---|
| Paper legs per day | 12k–57k, typically about 45k |
| Paper SOL traded per day | 1.1k–4.8k SOL (live bots: 8–119 SOL; manual: 1–20 SOL) |
| Paper users per day | 46–73 (live bots: 3–12) |
| Paper SOL per user per day | p50 21 · p90 134 · p99 376 · max 652 |
| Paper legs per user per day | p50 359 · p99 4,511 · max 7,453 |
| Max paper bots per user per day | 17 |
| Top 10 users' share of paper volume | 45% |
| Median buy size | paper 0.05 SOL · live 0.18 SOL |
| Users with a paper bot / with both paper and live | 583 / 143 |

### 2.3 Tier contamination (30-day window)

| Tier | Users | Paper bot SOL | Live bot SOL | Promoted with no live bot trades (no Plus floor) |
|---|---|---|---|---|
| Silver | 53 | ~21,363 | ~28 | 46 |
| Gold | 15 | ~12,143 | ~170 | 11 |
| Titan | 110 | ~29,850 | ~1,131 | 71, but mostly via the Falcon tier claim (83 claimed) |

Real-SOL rakeback accrued to paper-promoted Silver and Gold users is still small, under 0.4 SOL, because rakeback is only paid on real fees. **The rate uplift is real, though, and it grows as those users start trading live.**

### 2.4 Simulated issuance, last 7 full days

SOL averaged $101.95. The "today" column is volume points **before** the rank, win and moonshot multipliers, so real issuance was higher. The proposed column uses the parameters in §5.2 with `C = 200` and no governor.

| Day | Paper users | Paper today | Flat 10% | **Proposed V** | **Vested (30%)** | Live bot points (pre-multiplier) |
|---|---|---|---|---|---|---|
| 09-07 | 53 | 392,213 | 36,274 | 7,385 | 2,216 | 10,262 |
| 09-08 | 55 | 456,468 | 37,554 | 7,438 | 2,231 | 6,301 |
| 09-09 | 56 | 388,109 | 34,059 | 7,270 | 2,181 | 10,327 |
| 09-10 | 55 | 216,127 | 18,370 | 6,311 | 1,893 | 3,819 |
| 09-11 | 64 | 302,835 | 25,537 | 8,172 | 2,452 | 7,620 |
| 09-12 | 63 | 248,163 | 19,102 | 6,671 | 2,001 | 12,093 |
| 09-13 | 64 | 233,594 | 19,824 | 6,787 | 2,036 | 8,226 |

What the table shows:
- Unbacked paper issuance falls from about 30× fee-backed issuance to about 0.2–0.3×, which is inside the κ = 0.30 budget without the governor even engaging.
- Paper users still earn every day.
- The remaining ~5k points a day sit in vaults, and each one can only turn into a real point alongside a live point.

---

## 3. Goals, non-goals, invariants

### Goals
- **G1:** A paper leg earns strictly less than the same live leg.
- **G2:** Paper still earns. Onboarding and practice stay rewarding, with a daily floor.
- **G3:** Create a pull from paper to live that users can see and feel.
- **G4:** Keep points valuable. Issuance not backed by a fee is budget-bounded globally.
- **G5:** Farming resistance. Adding bots, size or churn cannot increase paper issuance beyond the caps.
- **G6:** Every knob can be hot-tuned, with shadow mode and a kill switch.

### Non-goals
- Removing or recomputing any already-issued points, including the 14.4M paper points and the `bot_points` rows.
- Changing any live or manual formula: `points.rs`, `bot_points.rs`, `tier.rs`, rakeback, referral, quests, shares, claims.
- Fixing the existing live-path gaps: the points lost-update race, bot-fee referral, and payout send-error handling. These are tracked separately.
- Recomputing past tier volume. Existing paper-derived rows age out of the 30-day window; see §13 decision D4.

### Invariants (each needs a test)
- **I1:** A paper leg never writes `user_volume_daily`, `rakeback_accruals`, `referral_earnings` or `fee_ledger`.
- **I2:** Each `(trade_id, leg)` is awarded at most once, including under replays, lag or leader change.
- **I3:** Per user per UTC day, `Σ practice V ≤ C_eff(day)`.
- **I4:** Per user, `vault.locked ≤ VAULT_CAP`.
- **I5:** Per user, `Σ unlocked ≤ UNLOCK_RATIO × Σ live-sourced points credited after enable` + the go-live bonus. The bonus is itself capped and granted once per user.
- **I6:** Over a trailing 7 days, `Σ vested practice ≤ κ × fee-backed volume points`, enforced by the governor (§5.4).
- **I7:** A live or manual leg earns **exactly** what it earns today. Golden tests pin `credit_trade` and `credit_bot_leg` outputs.
- **I8:** If the paper flag is unknown, the leg earns nothing (fail closed).

---

## 4. Design overview

```
             st-botd (BotEngine)
   BotTradeOpened / BotTradeClosed  + paper_mode: Option<bool>   ◄── only emit-site change
                          │
                          ▼  (event_tx / bots:events re-emit; leader-gated consumer, main.rs:2377)
               ┌──────────────────────────┐
               │   classify(paper_mode)    │  None → SELECT bots.paper_mode (fail closed)
               └───────┬───────────┬──────┘
                 live  │           │ paper
                       ▼           ▼
     credit_bot_leg (UNCHANGED)   credit_practice_leg (NEW)
     points · volume · bot_points   │
            │                        │ 1. practice::leg_value()        pure: cap notional, ×rate, ×skill bonus
            │                        │ 2. saturate against today's      tx: paper_points_daily FOR UPDATE
            │                        │    C_eff = max(FLOOR, C·scale)
            │                        │ 3. split  vested 30% / locked 70%
            │                        │ 4. ONE tx: ledger INSERT (UNIQUE trade,leg) ON CONFLICT DO NOTHING
            │                        │           + daily row + vault += locked (≤ cap)
            │                        │           + user_points.gold/trading_gold += vested (atomic increment)
            │                        │ 5. after commit: leaderboard Practice + Overall (best-effort)
            │                        │ 6. bot_points.record_trade (win/total counters only, close legs)
            ▼
   live points credited ──► practice::release_on_live(user, live_points, source_ref)   ◄── ONE additive call
                             tx: vault_unlocks INSERT (UNIQUE source_ref) ON CONFLICT DO NOTHING
                                 unlock = min(locked, live_points × UNLOCK_RATIO) [+ go-live bonus once]
                                 vault.locked -= unlock; gold/trading_gold += unlock

   practice_governor (st-api, leader-gated, hourly)
     budget_7d = κ × Σ user_volume_daily(7d)            (real-only once I1 ships)
     demand_7d = Σ paper_points_ledger.vested(7d) / scale_at_award
     scale = clamp(budget_7d / demand_7d, MIN_SCALE, 1.0)  → runtime_config points.paper_policy.scale
```

**Why this shape:**
- **The classification seam sits where live and paper already diverge.** The engine knows `ctx.paper_mode` at both emit sites. One branch in the consumer keeps the live path byte-identical (I7).
- **The policy is a pure function.** `st-gamification/src/practice.rs` has no I/O, like `bot_points.rs`, so the maths is unit- and property-tested in isolation.
- **Money-style correctness for a non-money currency.** An append-only ledger with a natural idempotency key, the daily bucket row-locked, and atomic increments. Nothing read-modify-writes the running total, so the existing lost-update race is not repeated.
- **The governor is out of band.** It adjusts a single scalar hourly and adds no extra reads to the per-leg path beyond the `LiveRuntimeConfig` snapshot already in memory.

---

## 5. Components

### 5.1 Source classification

- Add `#[serde(default)] paper_mode: Option<bool>` to `TradingEvent::BotTradeOpened` and `BotTradeClosed` (`st-common/src/types.rs:2761`, `:3124`), set from `ctx.paper_mode` at the two emit sites.
- `Option` with a default keeps pre-upgrade events decodable during a rolling deploy, when st-botd and st-api run different versions.
- When the field is `None`, the consumer runs `SELECT paper_mode FROM bots WHERE id = $1`. If that errors, it logs WARN and skips (I8).
- The consumer skips all practice awards when `PAPER_MODE_FAKE_EVENTS=1`, because synthetic events must never mint points.

### 5.2 Practice leg value (pure)

```text
notional_usd = min(leg_sol, LEG_NOTIONAL_CAP_SOL) × sol_usd
skill        = win_bonus(win_rate) × moonshot_mult(mult_realized)   // reuse bot_points.rs fns, ≤ 2.25×
             · close legs with hold_secs < MIN_HOLD_SECS get skill = 1.0
raw_leg      = notional_usd × PAPER_RATE × skill                    // NO rank multiplier, NO streak
```

| Param | Default | Rationale |
|---|---|---|
| `PAPER_RATE` | 0.10 | A paper $1 is worth a tenth of a live $1 before any cap |
| `LEG_NOTIONAL_CAP_SOL` | 0.5 | About 10× the median paper buy (0.05); stops fictional whale sizing |
| `MIN_HOLD_SECS` | 30 | Seconds-long churn earns base value only, no skill bonus |
| Rank multiplier | none | Tier is a live status; paying it on paper would give claimed-Titan accounts 4× free issuance. Live points already carry rank, so rank still speeds up vault unlocks naturally. |

The skill bonuses are kept deliberately. Practice is meant to reward learning a good strategy, and the daily cap still bounds the total.

### 5.3 Daily soft cap (saturation curve)

Per user per UTC day, where `raw_day` is the running sum of `raw_leg`:

```text
C_eff     = max(DAILY_FLOOR, DAILY_CAP × scale)
target    = C_eff × (1 − e^(−raw_day / C_eff))        // smooth, concave, → C_eff
increment = max(0, target − awarded_day)              // monotone; never negative if scale drops mid-day
awarded_day += increment
```

| Param | Default |
|---|---|
| `DAILY_CAP` (C) | 200 practice points/day |
| `DAILY_FLOOR` | 25 (not scaled by the governor, so paper never goes to zero; G2) |

**Why a saturation curve and not a hard cap:** a hard cap has a cliff. Users would hit it by 10am and switch paper off, which is bad for engagement. The curve keeps every leg worth *something*, with fast diminishing returns: 63% of the cap comes at `raw = C`, 86% at `2C`, 95% at `3C`. Bot count, size and churn all feed `raw_day`, so none of them can push issuance past `C_eff` (G5).

**Per-user outcomes** (from §2.2 percentiles, `scale = 1`):

| User | Paper SOL/day | raw | V/day | Vested / locked | Today (pre-rank) |
|---|---|---|---|---|---|
| p50 | 21 | 216 | 132 | 40 / 92 | ~2,160 |
| p90 | 134 | ≤1,366 | ~200 | 60 / 140 | ~13,660 |
| p99 | 376 | ≤3,834 | 200 | 60 / 140 | ~38,340 |

**Reference point:** one live 0.5 SOL round trip earns about 102 points × rank × win bonus. That is already more than a whole day of vested paper points, **and** it unlocks another ~102 from the vault. This is the message the UI should show (§9).

### 5.4 Emission governor (protects point value)

- A leader-gated hourly task, `st-api/src/practice_governor.rs`, spawned next to `tier_pass`.
- `budget_7d = κ × Σ user_volume_daily.volume_usd over the trailing 7 days`. Once I1 ships this table holds fee-backed volume only, and at rank 1× volume USD roughly equals points. Using volume instead of a new live-issuance counter avoids any write on the live path.
- `demand_7d = Σ(vested / scale_at_award)` from the ledger, i.e. what vested *would* have been at scale 1.
- `scale = clamp(budget_7d / demand_7d, MIN_SCALE, 1.0)`, written to `runtime_config` (`points.paper_policy.scale`) together with `scale_computed_at`.
- The award path reads `scale` from the `LiveRuntimeConfig` snapshot. If `scale_computed_at` is more than 6 hours old, it uses `MIN_SCALE` (fail conservative).

| Param | Default |
|---|---|
| κ | 0.30 |
| `MIN_SCALE` | 0.25 |

**Why govern vested only:** locked vault points are not points until a live point releases them, and that release is fee-backed by construction (I5). Vested points are the only issuance with no backing, so they are the only thing that can dilute value (I6).

### 5.5 Live Unlock Vault

**Earning side:**
- `vested = increment × VESTED_SHARE`; `locked = increment − vested`.
- If `vault.locked + locked > VAULT_CAP`, the overflow is **not** stored. The response and UI say "Vault full, go live to unlock". This keeps the liability bounded.

**Unlock side:** one additive call, `practice::release_on_live(state, user_id, live_points, source_ref)`, placed right after an existing live award returns a positive value:
- `credit_trade` (manual stack): `source_ref = "manual:{signature}"`
- `credit_bot_leg`, live branch: `source_ref = "bot:{trade_id}:{open|close}"`

The formula and its parameters:

```text
unlock = min(vault.locked, live_points × UNLOCK_RATIO)
if first release for this user (vault.go_live_bonus_at IS NULL):
    unlock += min(vault.locked − unlock, GO_LIVE_BONUS_MAX, vault.locked × GO_LIVE_BONUS_SHARE)
```

| Param | Default |
|---|---|
| `VESTED_SHARE` | 0.30 |
| `VAULT_CAP` | 6,000 (30 days × C) |
| `UNLOCK_RATIO` | 1.0 |
| `GO_LIVE_BONUS_SHARE` | 0.20 |
| `GO_LIVE_BONUS_MAX` | 1,000 |

**Properties:**
- **Farming the unlock costs real money.** Each live leg pays the 0.95% bot fee or the 0.75% manual fee. Unlocking 1,000 points means earning 1,000 live points, i.e. about $1,000 of volume at rank 1× and about $9.50 in fees to the treasury.
- **Higher-tier users unlock faster**, because live points include the rank multiplier. Tier status is rewarded without paying a multiplier on paper.
- **No expiry in v1.** A cap is gentler than decay and still bounded; decision D6.
- **Releases are idempotent** through `UNIQUE(source_ref)`, which protects against double release across replicas, since `credit_trade` also runs off the leader.

### 5.6 Isolation rules for paper legs

| System | Paper leg | Mechanism |
|---|---|---|
| `user_volume_daily` (tier) | **skip** | Branch before `add_volume` (I1) |
| Rakeback accruals | already none | `fee_ledger` excludes paper; the sweep reads `fee_ledger` only |
| Referral commission | already none | Referral is only computed on the manual path |
| `bot_points.points` | **no new points** | Legacy rows kept; paper practice lives in the ledger |
| `bot_points.trades_total/won` | **kept** (close legs) | The win-rate bonus needs it and the Rewards tab shows it |
| Redis `Bots` board | **skip** | This board means live agents |
| Redis `Practice` board (new) | vested | New `Board::Practice` variant, key prefix `practice:` |
| Redis `Overall` board | vested + unlocked | The same gold that is in `user_points` |
| Quests | unchanged | `quest_stats` reads `trades` (manual only) |

---

## 6. Data model

One migration, `YYYYMMDDHHMMSS_practice_points.sql`. The version must be unique against both dev and main; see the migration-collision guard.

```sql
-- Append-only award ledger: provenance, idempotency, per-bot/per-day views, governor input.
CREATE TABLE practice_point_awards (
    id              BIGSERIAL PRIMARY KEY,
    user_id         UUID        NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    bot_id          UUID        NOT NULL REFERENCES bots(id)  ON DELETE CASCADE,
    trade_id        UUID        NOT NULL,
    leg             TEXT        NOT NULL CHECK (leg IN ('open','close')),
    award_day       DATE        NOT NULL,
    notional_usd    NUMERIC(40,12) NOT NULL,
    raw             NUMERIC(40,12) NOT NULL,
    vested          NUMERIC(40,12) NOT NULL CHECK (vested >= 0),
    locked          NUMERIC(40,12) NOT NULL CHECK (locked >= 0),
    locked_dropped  NUMERIC(40,12) NOT NULL DEFAULT 0,   -- overflow past VAULT_CAP
    scale           NUMERIC(10,6)  NOT NULL,
    policy_version  INT         NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (trade_id, leg)                               -- I2
);
CREATE INDEX idx_practice_awards_user_day ON practice_point_awards (user_id, award_day);
CREATE INDEX idx_practice_awards_bot      ON practice_point_awards (bot_id);
CREATE INDEX idx_practice_awards_created  ON practice_point_awards (created_at);  -- governor 7d scan

-- Per-user per-day saturation state (row-locked on award).
CREATE TABLE practice_points_daily (
    user_id      UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    award_day    DATE NOT NULL,
    raw_total    NUMERIC(40,12) NOT NULL DEFAULT 0,
    awarded      NUMERIC(40,12) NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, award_day)
);

-- Vault balance (one row per user).
CREATE TABLE practice_vault (
    user_id            UUID PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    locked             NUMERIC(40,12) NOT NULL DEFAULT 0 CHECK (locked >= 0),
    lifetime_locked    NUMERIC(40,12) NOT NULL DEFAULT 0,
    lifetime_unlocked  NUMERIC(40,12) NOT NULL DEFAULT 0,
    go_live_bonus_at   TIMESTAMPTZ,
    updated_at         TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Unlock ledger (idempotent per live award).
CREATE TABLE practice_vault_unlocks (
    id           BIGSERIAL PRIMARY KEY,
    user_id      UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    source_ref   TEXT NOT NULL UNIQUE,                   -- manual:{sig} | bot:{trade_id}:{leg}
    live_points  NUMERIC(40,12) NOT NULL,
    unlocked     NUMERIC(40,12) NOT NULL CHECK (unlocked >= 0),
    bonus        NUMERIC(40,12) NOT NULL DEFAULT 0,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_practice_unlocks_user ON practice_vault_unlocks (user_id, created_at);
```

Notes:
- **No change to `user_points`.** Vested and unlocked points go into `gold` and `trading_gold` with the same atomic-increment shape as `add_bot_trading_gold`, so `gold = trading_gold + referral_gold` still holds. Provenance comes from the ledgers.
- Retention: prune `practice_points_daily` after 60 days, together with the tier job's volume prune. The ledgers are kept; at about 45k rows a day, add monthly partitioning or a 180-day rollup once past ~10M rows.
- **Account deletion (TRE-3588, on dev):** every write uses the same `REWARDS_EXCLUDED_PREDICATE` / `FOR KEY SHARE` guard as the other reward writes, so deleting or deleted accounts and arena house users earn and unlock nothing.

---

## 7. Write path: paper leg

`credit_practice_leg(state, ev)` in `st-api/src/trade_hooks.rs` (new function, same file as its live sibling):

1. If policy `mode` is `legacy`, call the existing `credit_bot_leg` (today's behaviour) and return. If `off`, return.
2. Read `sol_usd` from Redis. If missing, skip and log WARN (same as live).
3. For close legs, `bot_points.record_trade(won)`; for open legs, read the counters. That gives the win rate.
4. `raw_leg = practice::leg_value(...)` (pure).
5. **One Postgres transaction:**
   1. `INSERT practice_points_daily … ON CONFLICT DO NOTHING`, then `SELECT raw_total, awarded … FOR UPDATE`. This serialises all legs for the user and day.
   2. `increment = practice::saturate(raw_total, awarded, raw_leg, C_eff)`; split into vested and locked. Read the vault headroom with `SELECT locked FROM practice_vault … FOR UPDATE` to get `locked_dropped`.
   3. `INSERT … practice_point_awards (final values) … ON CONFLICT (trade_id, leg) DO NOTHING RETURNING id`. If no row came back, it is a replay: **ROLLBACK** and return (I2). Nothing has been mutated yet, because only locks were taken.
   4. `UPDATE practice_points_daily SET raw_total = raw_total + $raw, awarded = awarded + $inc`.
   5. `practice_vault` upsert: `locked = locked + $locked_kept`, `lifetime_locked += $locked_kept`.
   6. `UPDATE user_points SET gold = gold + $v, trading_gold = trading_gold + $v WHERE user_id = $1 AND <not excluded>`. If zero rows are updated (the user is excluded), **ROLLBACK**.
6. After commit, best-effort: leaderboard `record_gold_on(user, vested, Board::Practice)`, which also writes `Overall`.
7. `shadow` mode: run steps 3–5 with the side-effect writes to `user_points`, the vault and the leaderboard disabled (ledger and daily rows only). Then run the legacy `credit_bot_leg`, so users see no change while the ledger shows exactly what `on` would have done.

## 8. Unlock path: live leg

`practice::release_on_live` is called from the two live award sites **after** the existing award returns points > 0, in `on` mode only.

1. Fast skip: an in-process LRU (or a single indexed `SELECT locked FROM practice_vault`) avoids a transaction for users with an empty vault, which is most live traders today.
2. Transaction: `INSERT practice_vault_unlocks (source_ref …) ON CONFLICT DO NOTHING` → `SELECT … FROM practice_vault FOR UPDATE` → compute unlock plus a one-time bonus → `locked -= unlock` → `user_points += unlock` → stamp `go_live_bonus_at`.
3. After commit: `Overall` leaderboard, best-effort.
4. A failure logs WARN and never affects the live award, which has already happened (I7).

---

## 9. API and UX

### API (st-api, `protected` group)

`GET /gamification/practice` returns:
```json
{
  "mode": "on", "policy_version": 1,
  "today":  { "vested": 40.1, "locked": 92.3, "daily_cap": 200, "progress": 0.66 },
  "vault":  { "locked": 4210.0, "cap": 6000, "full": false,
              "unlocked_lifetime": 380.0, "unlock_ratio": 1.0,
              "go_live_bonus_available": true, "go_live_bonus_preview": 842.0 },
  "legacy_paper_points": 51230.0
}
```

- `GET /gamification/bots/{id}/rewards` gains `practice: { vested, locked }` for paper bots. The existing fields are unchanged, and legacy `bot_points.points` still shows.
- `GET /leaderboard/{period}?board=practice` needs `Board::parse` to accept `practice`.
- **No new WS event in v1.** The FE refetches `/gamification/practice` on the `BotTradeOpened` and `BotTradeClosed` it already receives, throttled. This avoids adding to `bots:events`; see the 2026-09-10 st-api OOM.

### UX copy (the conversion loop)
- **Paper bot card:** "Practice points today: 40 · 92 locked in your Vault"
- **Vault widget:** "4,210 points waiting. Every live point unlocks 1 vault point, and your first live trade unlocks 842 instantly." CTA: **Go live**, which opens the existing go-live wallet flow.
- **Vault full:** "Your Vault is full (6,000). Paper trades now earn vested points only. Go live to unlock."
- **Daily meter:** a filling bar that shows diminishing returns clearly, so users aren't confused when paper points slow down.
- **After a live trade:** toast "+102 points · +102 unlocked from Vault".

### PostHog (conversion measurement)
- New events: `practice_vault_viewed`, `practice_go_live_cta_clicked`, `practice_vault_unlocked` (with `bonus: bool`), `practice_vault_full`.
- Funnel: paper bot created → vault ≥ 500 → CTA → live bot funded → first unlock.

---

## 10. Configuration, rollout, kill switch

- `runtime_config` namespace `points`, key `paper_policy` (JSON), hot-reloaded through `LiveRuntimeConfig` and `config:invalidate:points`.
- Every value has a compiled default, so a missing row means `legacy` mode.

```json
{ "mode": "legacy|shadow|on|off", "policy_version": 1,
  "paper_rate": 0.10, "leg_notional_cap_sol": 0.5, "min_hold_secs": 30,
  "daily_cap": 200, "daily_floor": 25, "vested_share": 0.30,
  "vault_cap": 6000, "unlock_ratio": 1.0,
  "go_live_bonus_share": 0.20, "go_live_bonus_max": 1000,
  "kappa": 0.30, "min_scale": 0.25,
  "scale": 1.0, "scale_computed_at": "…" }
```

### Modes

| Mode | Paper leg | Live unlock hook | Use |
|---|---|---|---|
| `legacy` | today's `credit_bot_leg` | off | Default and rollback |
| `shadow` | legacy + ledger/daily rows at would-be values | off | Calibration, 7 days |
| `on` | practice policy | on | Target |
| `off` | nothing | off | Emergency, e.g. an exploit |

### Phases

| Phase | Contents | Exit gate |
|---|---|---|
| **P1** | Event `paper_mode` field + consumer branch; **paper legs stop writing `user_volume_daily`** (I1), unconditional on mode because it is a money-adjacent fix; migration; `practice.rs` + repo; governor; mode `shadow` | 7 days of shadow: ledger V/day matches §2.4 within ±30%, no replay duplicates, governor scale stable |
| **P2** | `on` in staging, then prod; unlock hook; `GET /gamification/practice`; `Board::Practice` | 3 days: I3–I6 dashboards green, no ERROR logs from practice writes |
| **P3** | FE: meter, vault widget, go-live CTA, toasts; PostHog events | Funnel is instrumented |
| **P4** | Tuning from the funnel and issuance dashboards: κ, C, `vested_share`, bonus | Continuous |

**Rollback:** set `mode = legacy` to restore today's paper earning immediately. Vault balances and ledgers stay put and resume when the mode is flipped back. Unlocked points already credited are not taken back.

---

## 11. Anti-abuse matrix

| Vector | Today | With this design |
|---|---|---|
| Spawn many paper bots | Linear: 17 bots = 17× | Per-user daily saturation; bot count irrelevant |
| Oversize paper legs | Linear in size | `LEG_NOTIONAL_CAP_SOL` |
| Churn open/close in seconds | Both legs pay | Saturation bounds the total; `MIN_HOLD_SECS` drops the skill bonus |
| Sybil paper accounts | Unbounded | Login allow-list + small floor + global governor (I6); vaults are useless without real fees |
| Wash live volume to unlock | n/a | Costs 0.75–0.95% per leg; unlock ≤ 1:1 with points that are already fee-backed |
| Replayed or duplicated events | Double award | `UNIQUE(trade_id, leg)`, `UNIQUE(source_ref)` |
| `PAPER_MODE_FAKE_EVENTS` | Would award | Practice awards disabled when set |
| Manual paper SOL credit rows | No event, no points | Unchanged |
| Claimed-Titan rank on paper | 4× paper points | No rank multiplier on paper |
| Paper-driven tier to higher rakeback rate | **Yes** | Paper never writes tier volume (I1) |

**Side benefit:** because extra paper bots earn nothing more, users have less reason to keep many idle paper bots. That lowers st-botd CPU; see `botd-funding-gated-tasks.md` (436 paper tasks at ~5.5 millicores each).

---

## 12. Observability

### Metrics (`st-common/src/metrics.rs`)
- `practice_points_awarded_total{kind="vested|locked|dropped"}` (counter)
- `practice_points_unlocked_total{kind="ratio|bonus"}` (counter)
- `practice_governor_scale` (gauge); `practice_governor_age_seconds` (gauge)
- `practice_vault_liability_points` (gauge, hourly `SUM(locked)`)
- `practice_award_skipped_total{reason="replay|excluded|no_price|flag_unknown|fake_events|mode_off"}`
- `points_fee_backed_volume_usd_7d` (gauge, from the governor)

### Alerts (Loki/Prometheus, `tier != app` routing per current policy)
- `practice_governor_age_seconds > 21600` for 30 minutes: the governor is stale and the award path is on `MIN_SCALE`.
- Vested practice over 7 days > 1.2 × κ × fee-backed volume (I6 breach).
- `rate(practice_award_skipped_total{reason="flag_unknown"}[1h]) > 0` after P1 has been fully deployed for 24h: the emitter is missing the field.

### Ops dashboard
A card on the trenchers-ops gamification page showing daily vested/locked/unlocked, vault liability, scale, and the conversion funnel.

---

## 13. Open decisions (for Anand)

| # | Decision | Default in this doc |
|---|---|---|
| D1 | κ: the most unbacked paper points can be, as a share of fee-backed issuance | 0.30 |
| D2 | `VESTED_SHARE` / `UNLOCK_RATIO` | 30% / 1:1 |
| D3 | Do vested practice points count on the `Overall` leaderboard? | Yes, plus a separate `Practice` board |
| D4 | Existing paper-inflated tier volume: let it age out, or recompute from `bot_trades`? | Age out. Demotion is one tier per 30 days, so the uplift fades over about 30–90 days. |
| D5 | Rank multiplier on paper | None |
| D6 | Vault expiry | None in v1 (cap only) |
| D7 | Should P1's tier-volume isolation ship ahead as a standalone fix? | Yes, one issue and one PR to dev |

---

## 14. Change list

### New
- `crates/st-gamification/src/practice.rs`: `leg_value`, `saturate`, `split`, `unlock_amount`, `go_live_bonus`. Pure, with unit and property tests.
- `crates/st-db/src/repo_practice_points.rs`: award transaction, unlock transaction, the read model for `/gamification/practice`, and the governor aggregates.
- `crates/st-api/src/practice_governor.rs`: hourly, leader-gated.
- `crates/st-api/src/routes/practice.rs`, plus a router entry and an OpenAPI schema.
- `migrations/<unique>_practice_points.sql`.
- Tests: `crates/st-db/tests/practice_points.rs` (idempotency, cap, vault cap, unlock ratio, excluded users, concurrency) and golden tests pinning the live `credit_bot_leg` and `credit_trade` outputs (I7).

### Additive edits only
- `crates/st-common/src/types.rs`: the `paper_mode: Option<bool>` field on two variants.
- `crates/st-sniper/src/bot_engine.rs`: set the field at the two emit sites (and in test constructors).
- `crates/st-api/src/main.rs` (~2399): route paper events to `credit_practice_leg`.
- `crates/st-api/src/trade_hooks.rs`: the new `credit_practice_leg`; a `release_on_live` call after a positive live award in `credit_trade` and the live `credit_bot_leg`.
- `crates/st-gamification/src/leaderboard.rs`: the `Board::Practice` variant.
- `crates/st-db/src/live_config.rs`: parse the `points` namespace.

### Unchanged
`points.rs` formulas, `bot_points.rs` formula, `tier.rs`, rakeback, referral, quests, shares, claims and payout, and all existing tables' columns.
