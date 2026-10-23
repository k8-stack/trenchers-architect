Deep Review — Bot Event Pipeline Stack (#1786–#1790)
Executive verdict
APPROVE WITH CHANGES for #1786, #1787, #1788, #1789.
BLOCK on #1790.

The architecture is sound and the core premise is real — I verified it independently rather than taking the commit messages' word for it. But there are four things the implementation team missed, one of which is a repo-policy blocker on the whole stack.

The premise checks out
I queried production directly:

Measurement	Value	What it proves
bot_events_publish_total{ns=trenchers,service=botd,channel=aggregate}	5,267/s	The firehose is real
st-api pod CPU (3 replicas)	0.546 / 0.509 / 0.506 cores	Flat across replicas = work is replicated, not shared. This is the load-bearing claim of #1788 and it is correct.
st-ws-server pod CPU (3 replicas)	0.264 / 0.242 / 0.241	Same signature, smaller
ws_active_connections by job	only st-ws-server-metrics	No st-api /ws clients in prod or staging — the escape-hatch reasoning holds
prod channel="per_user"	absent	Per-user is off in Frankfurt (matches #1795 being unmerged)
staging aggregate vs per_user	106.2/s vs 106.2/s	Per-user resolves 100%, zero skipped_no_user — the machinery works
Two corrections to the commit messages: the "~18 MB/s ingress per pod" figure is not reachable from the metrics I can query (container_network_* isn't scraped) — unverified, though the order of magnitude is plausible at 5.3k events/s. And the "~99% BotWatchUpdate" figure is still unproven; #1786 is what will prove it, which is exactly why #1786 must land and soak before anything else is judged.

Blocking findings
BLOCKER-1 — Every PR violates the repo's own mandatory documentation rule
Files: none — that is the finding. git diff --stat <merge-base>..71d5d3ef -- docs/ k8s/ returns empty across all five commits.

CLAUDE.md § Documentation Discipline (MANDATORY):

Every change to a crate MUST update its architecture doc in docs/architecture/<service-or-crate>.md IN THE SAME PR. Behavior, env var, schema (Postgres/ClickHouse/Redis), cadence/budget, and wire-contract changes must all be reflected. A PR that changes code without the matching doc update is INCOMPLETE — do not merge it.

The stack introduces a new Redis channel, a new env var, three new metrics, and two wire-contract changes. All five categories are named in the rule.

Why it matters: this is not pedantry — it's the rollout. ST_API_BOT_EVENTS_CHANNEL appears in zero files outside one Rust doc-comment. WS_BOT_PER_USER by contrast is documented at st-ws-server.md:678 with its ordering constraint. The operator who flips the critical-channel switch in production has nothing to read, and the "flip only after bot_events_publish_total{channel="critical"} is nonzero" gate exists only in a git commit message nobody will find.

Failure scenario: three weeks from now an on-call engineer sees st-api CPU high, greps the docs for a lever, finds nothing, and either doesn't flip it or flips it without knowing the producer-first ordering.

Fix: docs/architecture/st-common.md (the channel constant + the classify→channel coupling), st-api.md (the env var, the default, the gate, the local-dev caveat), st-botd.md (dual publish + the ordering note correction from MEDIUM-1), st-ws-server.md (the new received-counter), st-bench.md (#1790's config table — the module doc already points at a doc that won't describe it). Blocks merge on all five.

BLOCKER-2 — #1790's staging guard is not enforced, and the test that claims it is, is a tautology
File: crates/st-bench/src/bot_events/mod.rs, the refuses_to_run_outside_staging test.


for bad in ["", "production", "prod", "Staging ", "staging\n", "frankfurt"] {
    let ok = bad.trim() == "staging";
    assert!(!ok || bad.trim() == "staging", "only an exact \"staging\" may pass, {bad:?} must not");
}
ok is bad.trim() == "staging". The assertion is !ok || ok — a tautology. It passes for every possible input, including inputs that should fail. It also never calls Config::from_env or any production function; it re-implements the check inline. It tests nothing.

The commit message states: "STAGING ONLY, enforced rather than documented… BENCH_TARGET_ENV=staging is required and fails CLOSED" and lists this test by name as the evidence. The evidence does not exist.

And the guard itself is weaker than advertised. It checks a self-declared env var, not the target:


let target = std::env::var("BENCH_TARGET_ENV").unwrap_or_default();
if target.trim() != "staging" { bail!("...must be exactly \"staging\"..."); }
BENCH_TARGET_ENV=staging + REDIS_URL=<production redis> publishes synthetic user-scoped TradingEvents onto the production bus. Nothing cross-checks them. (Also: .trim() accepts "staging\n" while the error message promises "exactly".)

Failure scenario: given the local-staging-mirror setup on this laptop — ops-box relays, an ssh tunnel, a redis replica, shells that already carry a REDIS_URL — an operator exports BENCH_TARGET_ENV=staging in a shell whose REDIS_URL still points at prod. At defaults (CRITICAL_PCT=0, EVENTS_PER_SEC=1000) that puts 1,000 synthetic bot_watch_update frames/s into real users' Watching tables. At CRITICAL_PCT>0 it writes real notification rows, real PostHog events, and real gamification awards — the exact list the commit message says the guard prevents.

Fix: (a) rewrite the test to call Config::from_env-equivalent parse logic and assert on its return, not on a re-implementation; (b) add a positive target check on REDIS_URL itself — refuse unless the host matches a staging pattern, or require a second I_UNDERSTAND_TARGET=<redis host> that must equal the parsed host. Blocks #1790 only — it is a leaf commit, so the other four can merge without it.

BLOCKER-3 — #1790 cannot exercise the architecture it exists to measure
File: the run loop in bot_events/mod.rs:


pipe.publish(st_common::bot_channels::BOTS_EVENTS_CHANNEL, &json).ignore();
It publishes to bots:events and only bots:events. It never publishes to bots:events:critical (#1788) and never to bots:events:{user} (the per-user twin).

Two consequences:

CRITICAL_PCT is inert as a routing test. It changes the class mix of the generated events, but every one of them lands on the aggregate channel. A run "configured to exercise the critical lane" exercises nothing on the critical lane. The test critical_pct_controls_the_class_mix asserts the mix, not the routing — so it passes while the property fails. This is precisely the failure the commit message says that test exists to prevent.

On staging today, the generator's traffic is invisible to the consumer that matters. Staging already has WS_BOT_PER_USER=1 and BOTS_PER_USER_CHANNELS=1 in k8s/staging/secrets/secrets.enc.yaml:77-78 — confirmed live by the 106.2/s == 106.2/s aggregate/per-user parity I measured. In that mode st-ws-server does not subscribe to bots:events at all. A bench run would show ws-server ingest of ~0 and be read as "the optimization works", when in fact the generator simply missed the wire.

Failure scenario: someone runs BENCH_SUITE=bot_events against staging, sees bot_events_received_total{service="ws-server"} flat at zero, and reports a 100% reduction. It is a measurement artifact.

Fix: route through the real producer path. The cleanest version reuses build_publish_pipeline from st_botd::events (now pub after #1788) so the generator publishes through the same code the service does — that also makes the bench a regression test on the routing itself. Blocks #1790.

Secondary note: one transient Redis error ?s out of run() and aborts the whole run mid-flight — the reported achieved_events_per_sec then reflects a partial run. Low, but easy.

High findings
HIGH-1 — classify() is now dual-purpose with no guard, and its contract note says otherwise
File: crates/st-botd/src/events.rs:164-180

Before this stack, classify() answered one question: which bounded queue does this go in? Getting it wrong cost latency under overload. After #1788 it answers a second, much heavier question: does this event reach bots:events:critical, the only channel a critical-mode st-api can see? Getting that wrong is a silent outage of notifications, PostHog, and gamification for that variant.

The doc comment was not updated:


/// Classify one event for queue routing. Deliberately a closed list of
/// shed-first variants: any NEW event variant defaults to Critical (never
/// silently sheddable) until someone decides otherwise here.
The default direction is fail-safe (new variants → Critical → on both channels). The dangerous direction is unguarded: adding a variant to the shed-first list is now an event-delivery change, not a QoS change.

Concrete failure scenario, and it is not hypothetical. UserPositionTick is emitted every 2s per portfolio-active user by portfolio_pnl.rs (TICK_INTERVAL = 2s). It is semantically identical to BotPositionTick — a periodic, diffed, superseded display refresher. It currently classifies Critical only because the shed-first list happens to name two Bot* variants by hand. The obvious next optimization — "UserPositionTick is a refresher too, add it to the shed list" — would be correct for queue routing and would silently remove it from bots:events:critical. Any consumer that had migrated stops receiving portfolio ticks with no error, no metric, no test failure.

Fix: split the concern. Either (a) a separate fn channel_class() that a classify() change cannot alter by accident, or (b) at minimum rewrite the doc comment to state the coupling in capitals and add a test asserting the shed-first set is exactly {BotWatchUpdate, BotPositionTick{tier_changed:false}} so widening it is a deliberate, visible edit. Does not block merge; strongly recommended before the flag flip.

HIGH-2 — Retry duplicates the whole batch; the gamification consumer has no dedup
File: crates/st-botd/src/events.rs:754 — publish(payloads.clone()) inside for attempt in 1..=PUBLISH_ATTEMPTS.

A pipelined batch that partially lands (connection breaks after some PUBLISH frames were written) is retried in full. Redis pub/sub has no idempotency, so subscribers see duplicates. Downstream, main.rs:2279's gamification consumer awards on BotTradeOpened/BotTradeClosed and its own comment says it is "a non-atomic read-modify-write of a running points total with no per-trade dedup". A duplicated BotTradeClosed = double gold, double streak, double leaderboard. The notification writer likewise has "no dedup key".

This is pre-existing, not introduced here — I want to be precise about that. But #1788 makes each critical event two pipeline commands instead of one, marginally widening the window, and the review question was explicitly "duplicate delivery possibilities". Worth a Linear issue, not a merge block.

Medium findings
MEDIUM-1 — #1789 breaks per-position tick ordering for the first time, and the module's ordering note is now wrong
Files: st-botd/src/events.rs:67-73 (the stale note), spawn_with_publish (the biased select).

The worker drains critical first, both in the tokio::select! { biased; ... } and in the batch top-up. That was safe when a class was a stream: all of a position's ticks lived in one FIFO. #1789 splits a single position's tick stream across both queues — routine ticks to bulk, the tier-fill tick to critical.

Under backlog:


t=0.0  routine tick, next_tier=0   → bulk queue, behind ~2000 watch updates
t=0.1  tier fill,    next_tier=1   → critical queue, empty
worker → publishes next_tier=1, THEN publishes the stale next_tier=0
The FE has no version or sequence guard. position-rows-reducer.ts:399-400 is last-writes-wins:


nextTier: typeof action.nextTier === "number" ? action.nextTier : prev.nextTier,
So the card regresses to "Next take-profit · tier 1" after briefly showing tier 2, and the next routine tick (0→1 again) fires a second scheduleRefetch().

Self-heals in ~2s, so: MEDIUM, not a blocker. But the module doc still says consumers tolerate this because "the FE… anchors position cards on terminal events" — which is exactly the assumption #1789 exists to refute (a partial sell emits no terminal event). Fix: update the ordering note, and consider having the FE ignore a tick whose updated_at is older than the row's last.

MEDIUM-2 — #1789's tier_changed fires on every partial exit, not only ladder fills
File: crates/st-sniper/src/bot_engine.rs:9751-9770

emit_position_tick(..., true) is unconditional in the pct_of_position_remaining != 0 branch, but the tier itself only advances conditionally:


next_tier: tier_index.map(|t| t + 1).unwrap_or(position.next_tier),
tier_index is None for SellDecision::SellAll (bot_engine.rs:9204). A SellAll that leaves a remainder (dust, partial fill) lands in this branch and emits tier_changed: true with an unchanged next_tier. The field's doc says "TRUE only on the tick that ACCOMPANIES a ladder tier filling" — that is false.

Over-promotion is the safe direction and the volume is per-sell, so no queue_full_critical risk. But the doc is wrong and a future reader will trust it. Fix: tier_index.is_some() instead of the literal true, or correct the doc to "every partial exit".

MEDIUM-3 — #1789's stated failure mode does not actually exist; the FE already self-heals
The commit message and the field doc both claim a dropped tier-fill tick leaves the client "frozen with no staleness indicator and nothing to repair it short of a refetch, a reconnect, or the next tier."

That is not what the code does. bot-position-cards.tsx:789-800 detects the transition by diffing against its own last-known value, and next_tier is level-triggered — it rides every tick as current state, not as a delta:


if (typeof ev.next_tier === "number" && known.nextTier != null && ev.next_tier !== known.nextTier) {
  scheduleRefetch();
}
So if the tier-fill tick is shed, the next routine 2s tick still carries next_tier: 1, the diff still fires, and the refetch still happens. The window is ~2 seconds, not indefinite. The only way it doesn't repair is if the position closes immediately after — which emits BotTradeClosed, already Critical.

I'm not saying revert it: promoting the one durable emission is defensible defence-in-depth and costs almost nothing. I am saying the justification in the commit message is materially wrong, and it is the justification a future engineer will read when deciding whether the added wire field and the ordering hazard (MEDIUM-1) are worth keeping. Correct the record.

MEDIUM-4 — #1786 does not measure two of the three producers
BOT_EVENTS_BY_TYPE_TOTAL and BOT_EVENTS_BYTES_TOTAL are incremented at exactly one site — st-botd/src/events.rs:733-737. Neither st-api producer path records them:

BotdControlPublisher (route-origin order facts, holding updates, terminal trades, config changes)
portfolio_pnl::publish_bots_event — which records no bot_events_publish_total either, so the entire portfolio ticker is invisible on this bus
Yet the metric help string says "by service (botd|api)" and the module doc says service ∈ botd|api. The api label value is never emitted for these two counters. A dashboard filtering service="api" reads zero and an operator concludes st-api produces nothing.

Against #1786's own stated goals: "How many events/sec are produced? How many bytes/sec are produced?" — answerable for st-botd only. In prod that's ~99.99% of volume (5,267/s vs 0.011/s), so the practical impact today is small — but the portfolio ticker scales with portfolio-active users, not bots, and is exactly the thing that will grow silently.

Fix: either instrument both st-api paths, or narrow the help strings to service="botd" and say so.

MEDIUM-5 — ST_API_BOT_EVENTS_CHANNEL has no config-drift protection
WS_BOT_PER_USER has a genuinely good safety design: the consumer refuses per-user mode unless the producers' flag is on the same pod, raises ws_bot_per_user_refused, and stays on the aggregate bus (redis_bridge.rs:1143-1190).

ST_API_BOT_EVENTS_CHANNEL=critical has no equivalent. It is fail-safe against typos (the channel_for_env test is good and genuinely non-vacuous) but not against ordering. If it is set on an st-api pod whose st-botd peer has not yet rolled, that pod subscribes to a channel with no publisher and silently receives nothing — the exact scenario the commit message correctly identifies and then guards against only by "the operator will check a metric first."

Fix: raise a gauge (st_api_bot_events_critical_mode) and add an alert on st_api_bot_events_critical_mode == 1 and absent(rate(bot_events_publish_total{channel="critical"}[5m])). That converts the human gate into an enforced one.

Low findings
LOW-1 — #1789 adds a dead wire field to a high-volume event, two commits after #1787 removed three
tier_changed: bool has #[serde(default)] but no skip_serializing_if, so ,"tier_changed":false (~21 bytes) rides every routine BotPositionTick. No consumer reads it — I grepped trenchers_fe and it appears nowhere; the FE still diffs next_tier. It is purely a producer-internal routing hint that happens to travel on the wire.

#1787 removed ~45 bytes from ~99% of 5,267/s (~235 KB/s saved) for exactly this reason. #1789 adds ~21 bytes back to the second-most-common variant in the same stack. Net still strongly positive, so this is LOW — but it's free to fix:


#[serde(default, skip_serializing_if = "std::ops::Not::not")]
tier_changed: bool,
Absent decodes as false via the existing default, and the wire gets strictly smaller than today.

LOW-2 — BOT_EVENTS_BYTES_TOTAL counts serialization, not wire bytes
Recorded once per event at serde_json::to_string, but a critical event is now PUBLISHed twice (aggregate + critical), and three times with per-user on. So the counter is "bytes this service serialized", not "bytes this service put on Redis" — which is what someone asking about bandwidth will read it as. The doc comment says "the true wire cost", which is now inaccurate. Rename in the help string or multiply by the fan-out.

LOW-3 — bots:events:critical lives inside the per-user namespace
BOTS_EVENTS_USER_PREFIX is "bots:events:" and the new channel is "bots:events:critical". This is safe today — I checked, and start_bot_user_channels uses exact-name sink.subscribe(bots_events_user_channel(u)); the const CHANNEL: &str = "bots:events:*" at redis_bridge.rs:1189 is only a metrics/log label, not a PSUBSCRIBE. And a UUID can never render as "critical".

But it is a loaded gun. Switching to PSUBSCRIBE bots:events:* is the obvious optimization when 8,192 individual SUBSCRIBEs become a problem — and that change would silently pull the global critical stream onto every WS pod, duplicating every critical event to browsers (double toasts, double scheduleRefetch) and destroying the per-user isolation for that class. bots:critical would have cost nothing.

LOW-4 — service="botd" is hardcoded in a module that also runs inside st-api
st-botd/src/events.rs's own module doc says it is "extracted so BOTH the in-process st-api engine (BOTS_IN_API=true) and the out-of-process st-botd engine can run the SAME publish loop", and main.rs:1864 confirms st-api calls spawn_bot_events_publisher when engine_in_process. In that mode every new counter labels itself service="botd" from an st-api pod. Both deployed environments pin BOTS_IN_API=false, so this is latent — but it's a two-line fix to pass the service name in.

LOW-5 — payloads.clone() on the happy path
The retry loop clones the entire Vec<PreparedEvent> on attempt 1 even when no retry is needed: 128 payloads × ~1–3 KB × ~41 batches/s ≈ 10–15 MB/s of pure clone allocation on st-botd (currently the highest-CPU service in the cluster at 1.80 cores). Pre-existing, unchanged by this stack, but the user asked about deep clones. if attempt < PUBLISH_ATTEMPTS { payloads.clone() } else { std::mem::take(&mut payloads) } recovers it.

LOW-6 — FE now stores three permanently-undefined fields
bot-watch-store.ts:411,427,428 still copies event.price_usd, event.buys, event.sells into its entry, and ws.ts still declares them optional. Nothing breaks (they were already in the store's explicitly EXCLUDED-volatile list and nothing reads them — I verified by grep, no renderer touches BotWatchEntry.price_usd/buys/sells). But bot-watch-store.test.ts fixtures still set price_usd, so the tests now describe a wire that no longer exists. Follow-up FE cleanup PR.

Observations
#1787 is the strongest commit in the stack. I independently verified all four field claims against the frontend: price_usd/buys/sells are written to the store at lines 411/427/428 and never read anywhere, they sit in the structurallyEqual EXCLUDED list at bot-watch-store.ts:193, and they appear only in test fixtures. The WatchEntryView split is real (REST snapshot + botd:watching_doc + st-ai candidates) and now compiler-enforced plus test-asserted. The two-step handling of ladder_progress_pct — adding #[serde(default)] first because a bare u8 is a required serde field and deleting it in one step would have failed every bot_position_tick decode on old pods mid-rollout — is exactly right, and the reasoning is the kind that usually gets missed. No changes required beyond BLOCKER-1.

channel_for_env's fail-safe direction is correct and its test is genuinely non-vacuous — it exercises "true", "1", "aggregate", and the full channel name, all falling back to the aggregate bus. Contrast with #1790's test (BLOCKER-2). Worth noting the difference in the same review.

The critical channel carries more than "money truth". Because classify() only names two Bot* variants, everything from the portfolio ticker (UserPositionTick @2s/user, UserBalanceUpdate @15s/wallet, UserHoldingUpdate @30s) rides bots:events:critical. At current prod volume that's 0.011/s — negligible. It scales with portfolio-active users, not bots. See HIGH-1.

Answers to A–J
Question	Answer
A	Does st-api still process unnecessary high-volume bot UI events?	Yes, until the flag is flipped. #1788 builds the off-ramp; it does not take it. The default is deliberately aggregate. Correct call, but nothing improves at merge.
B	Does every WS replica still receive the entire aggregate firehose?	Yes — and that is intentional and permanent: browsers render the refreshers. Only #1795 (WS_BOT_PER_USER) changes it, and it is out of scope.
C	Does adding a replica multiply expensive work?	Yes, still. Verified: st-api 0.546/0.509/0.506 cores across 3 replicas. #1788 fixes this for st-api once flipped. Unfixed for ws-server without #1795.
D	Are critical and disposable events correctly separated?	On the producer, yes. build_publish_pipeline routes on the pre-computed class, both directions are tested. The classification function is fragile (HIGH-1).
E	Can a critical business event be silently lost?	Yes — pre-existing. Redis pub/sub has no replay; PUBLISH_ATTEMPTS=2 then drops (counted in botd_events_dropped_total{reason="publish_failed"}); a subscriber gap during reconnect loses everything in the window. The stack neither worsens nor fixes this.
F	Can BotWatchUpdate be dropped/coalesced?	Yes. Superseded ~1/s per mint, FE ages out rows. Correct as shed-first.
G	Can BotPositionTick be dropped except at transitions?	Yes, and more safely than the stack claims — next_tier is level-triggered on every tick, so the FE's diff repairs a dropped transition within ~2s (MEDIUM-3).
H	Does the FE still receive exactly what it needs?	Yes. ws-server is untouched and stays on the aggregate bus. Verified no FE reader for any removed field.
I	Correct during rolling deployment?	Yes, in both directions. New producer → old consumer: additive publish, old consumer ignores the new channel; removed fields were #[serde(default)]; unknown fields are ignored. Old producer → new consumer: tier_changed and ladder_progress_pct both default. The consumer switch defaulting to aggregate is the load-bearing decision and it is right.
J	Correct when Redis disconnects?	Yes, unchanged. Capped-exponential reconnect, bot_events_subscribe_channel() reads a stable OnceLock. Events in the gap are lost — same as today.
Performance assessment
Producer added cost (st-botd, currently 1.80 cores): one extra PUBLISH frame per critical event, inside the existing pipeline — no extra round-trip. Critical is the minority class. Against 5,267 events/s this is a rounding error. #1788 also removes a cost: the sink now carries PreparedEvent { json, class } so the pipeline builder routes on the class the drain loop already computed instead of re-parsing. That's a genuine win, though the per-user path still does its own serde_json::Value parse in user_channel_for.

Consumer saved cost (st-api, 3 × ~0.52 cores): the flip removes essentially the entire deserialization load — ~99% of 5,267/s by count, and by bytes more than that, since BotWatchUpdate carries a full token card plus scorecard while critical events are small. Realistically most of ~1.5 cores across the fleet.

Does it just move cost? No. This is the good kind of trade: ~1 extra pipeline command on one producer for the minority class, against N replicas × 100% of the firehose eliminated on the consumer. The asymmetry grows with replica count — which is exactly what "the work is replicated, not shared" means, and the flat per-pod CPU I measured is that signature.

What is not measured: there is no CPU-attribution metric. The proof will be st-api CPU before/after the flip, observable only after taking the risky step. #1786's bot_events_received_total gives you the volume half of the argument, which is the half that was missing — that's real progress — but not the cost half.

Deep clones: unchanged by the stack; see LOW-5.

Reliability assessment
The must-never-lose / safe-to-lose split is real and the code enforces it in both directions with tests. bots:events:critical being purely additive is the single best decision in the stack: no existing subscriber can be broken, each migrates independently, and rollback is deleting an env var.

Three things the split does not enforce, in descending order:

classify() can be widened by a future PR with no signal (HIGH-1).
Batch retry can duplicate money-truth events into a consumer with no dedup (HIGH-2).
Nothing prevents the consumer flag from being set before producers are live (MEDIUM-5).
Net: the stack does not make reliability worse, and #1789 makes it marginally better than it appears (though for a narrower reason than claimed).

Production rollout assessment
Merge order is clean: the stack is linear (d3d402b4 → 264be317 → 3ad3f7c9 → 7027dbd4 → 71d5d3ef), each commit stands alone, and #1788 does not depend on #1789 or #1790 — I verified this. git merge-base is 34 commits behind origin/dev, but no touched file has drifted, so it rebases cleanly. Reverting any single commit is safe: tier_changed and ladder_progress_pct removal both hit #[serde(default)]; an unknown ST_API_BOT_EVENTS_CHANNEL in the env is ignored by older code.

Deploying the stack changes production behavior almost not at all. With the flag unset, the only delta is an extra PUBLISH to a channel with zero subscribers, which Redis no-ops. That's a good property.

Before the flag flip, verify — in this order:

sum by (pod) (rate(bot_events_publish_total{channel="critical"}[5m])) > 0 on every st-botd pod, not just one. Use by (pod) — a single-region check would miss a partially-rolled fleet.
Read bot_events_by_type_total after a real soak and settle the "~99% BotWatchUpdate" question with evidence. This is the whole point of #1786 and it should gate the decision, not follow it.
Confirm bot_events_received_total{service="api",channel="aggregate"} is nonzero for bot_watch_update — proves the counter is wired before you use its disappearance as success.
Confirm ws_active_connections still reports from no st-api pod (my check found none, but re-check at flip time).
st-api and st-botd on the same image SHA.
Flip one st-api replica first. The three consumers you would break are all leader-gated — so a non-leader replica on the wrong channel is invisible. Flip a replica, confirm bot_events_received_total{service="api",channel="critical"} is nonzero on it, then roll the rest.
Do not enable production merely because staging passes. Staging runs WS_BOT_PER_USER=1; production does not. The consumer topologies genuinely differ, and per BLOCKER-3 the bench cannot currently produce a comparable measurement on either.

Test assessment
Good: only_the_exact_opt_in_selects_the_critical_channel (real, covers the plausible-typo space). dropping_a_defaulted_field_is_wire_safe_dropping_a_required_one_is_not (both rollout directions). variant_name_matches_the_serde_tag_it_labels (catches silent label drift; the author says they verified it non-vacuously by breaking an arm — that's the right instinct). The build_publish_pipeline tally test asserting a ShedFirst event never reaches critical is exactly the property the cutover depends on.

Missing, in priority order:

Mixed-version rollout. No test decodes a new-producer payload with the old struct. The commit messages reason about it carefully; nothing pins it. A serde_json::Value-level test that strips new fields and asserts the old shape still decodes would close it.
Wrong-classification regression. Nothing asserts the shed-first set is exactly two variants. Adding a third is currently a silent delivery change (HIGH-1).
#1790's staging guard — see BLOCKER-2. The single most safety-critical test in the stack is a tautology.
#1790's critical routing — critical_pct_controls_the_class_mix asserts the generated mix, not that anything reaches bots:events:critical (BLOCKER-3).
Tick ordering across classes (MEDIUM-1). No test covers a tier-fill tick overtaking an earlier routine tick.
Zero-client WS replica / multi-replica fan-out. Nothing exercises "N replicas each ingest 100%" — which is the thesis.
Required before merge
Architecture docs on all five PRs (BLOCKER-1) — repo policy, not preference.
Fix refuses_to_run_outside_staging and harden the guard against REDIS_URL (BLOCKER-2).
Make the generator publish through the real routing (BLOCKER-3).
Correct the tier_changed doc, or gate it on tier_index.is_some() (MEDIUM-2).
Correct #1789's stated failure mode — the FE self-heals in ~2s (MEDIUM-3).
Update the classify() doc comment to state the channel coupling (HIGH-1, doc half).
Fix the service="botd|api" help strings, or instrument the two st-api producers (MEDIUM-4).
Per CLAUDE.md, none of these are done until Greptile re-reviews at 5/5.

Recommended follow-ups
Split classify() from channel_class() (HIGH-1, code half) — before the flag flip, not after.
st_api_bot_events_critical_mode gauge + the producer-absent alert (MEDIUM-5).
Linear issue for batch-retry duplication vs. dedup-free gamification (HIGH-2).
skip_serializing_if on tier_changed (LOW-1).
Rename to bots:critical, or add a comment at BOTS_EVENTS_USER_PREFIX warning against PSUBSCRIBE bots:events:* (LOW-3).
Pass the service name into spawn_bot_events_publisher (LOW-4).
FE cleanup: drop the three dead store writes and the stale fixtures (LOW-6).
Bottom line: the architecture is right, the additive-channel design is the correct shape, and the premise is independently confirmed in production. #1786–#1789 should merge once documented. #1790 should not merge in its current form — its two central safety claims are asserted rather than enforced, and it cannot reproduce the bottleneck it was written to measure.