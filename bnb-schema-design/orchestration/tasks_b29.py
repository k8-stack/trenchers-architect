import os
p=os.path.join(os.path.dirname(os.path.abspath(__file__)),"build_briefs.py");t=open(p).read()
if 'id="B29"' not in t:
    new='''
task(
    id="B29", phase=6, repo="st", title="Decode the BNB history from bnb_raw into bnb, fast: port Base R12/R14/R15 and make the parallel backfill read bnb_raw",
    deps=[], gates=[],
    crates="st-indexerd-evm",
    goal="feat/bnb-v3 can rebuild the bnb database from bnb_raw (the 2.57B-log sparse multi-pass history now in clickhouse-bnb) "
         "with many workers in parallel, and a small trial range proves it decodes the same rows as the live fold would.",
    why="DECISIONS D14/D15 and tests/FIRST_RUN_FT1.md 'BNB raw history load': bnb_raw holds logs 2,566,718,542, transactions "
        "700,380,150, blocks 91,680,468 (deduplicated, pass column kept), in the Base handoff format (binary topics, sparse blocks, "
        "lean vs rich transactions). Base already built the sequential replay from this format on feat/base-v3: R12 1f8ffb2040 "
        "(replay from base_raw, fetch.rs +336), R14 acdad906ea (no per-key ClickHouse reads on an empty database; whole registry at boot), "
        "R15 1be6130548 (empty-database check ignores the replay's own lease). Base measured its pre-R14 replay at about 40 s per "
        "10,000-block window (about 70 h), bound by per-key lookups. Robinhood decoded its history in about 2 h with the parallel "
        "backfill by folder (registry, prices, trades by workers, balances by SQL, state last; docs/architecture/robinhood-v3/08-parallel-backfill.md, "
        "FIX15: backfill reads raw from ClickHouse).",
    read=["DECISIONS.md D14 D15", "tests/FIRST_RUN_FT1.md 'BNB raw history load'", "evidence/raw-load/bnb_raw_ddl.sql (the raw schema)",
          "git show 1f8ffb2040 acdad906ea 1be6130548 (on origin/feat/base-v3)", "docs/architecture/robinhood-v3/08-parallel-backfill.md",
          "scripts/hood/ (parallel backfill, balances by SQL, finish/hand-over)", F + "backfill.rs", F + "replay.rs", F + "fetch.rs",
          "the handoff doc rules restated in tests/FIRST_RUN_FT1.md: pass1 ends 135,473,316; pools 135,688,773; swapids 135,698,869; poolswaps* and transfers* 135,728,196"],
    files=[F + "fetch.rs", F + "replay.rs", F + "backfill.rs", F + "fold.rs (only what R14 needs)", F + "config.rs", F + "profile.rs (raw db defaults)",
           "scripts/bnb/ (new: decode runner)", "k8s/testing/bnb/bnb-decode-job.yaml (new, not applied)",
           "crates/st-indexerd-evm/tests/fold_clickhouse_bnb.rs (append; floors)", ".github/workflows/bnb-fold-clickhouse.yml (floors only)",
           "docs/architecture/bnb-v3/05-backfill-handover.md"],
    do=["Cherry-pick or port R12, R14 and R15 so they work for any chain profile: the raw database comes from the profile/HOOD_RAW_DB "
        "(bnb: bnb_raw), and nothing Base-specific (L1 fee, base_raw name) leaks into BNB.",
        "Make the parallel backfill read the bnb_raw format (sparse blocks; logs keyed by (block_number, log_index); transactions with "
        "rich 0/1, take the rich row: argMax(..., rich) or FINAL), so trades and prices can be folded by many workers over disjoint block "
        "ranges, with registry first, balances by SQL and state last, exactly as Robinhood's design. Every write keeps its insert dedup "
        "token so a worker can be retried safely.",
        "Write scripts/bnb/history_decode.sh and a Job manifest that run N workers over block ranges against clickhouse-bnb "
        "(clickhouse-bnb.bnb.svc), database bnb, raw bnb_raw. The worker count is a parameter.",
        "Respect the seams: the token list comes from pass1, which ends at 135,473,316; document the hand-over block to the live lane.",
        "Add a ClickHouse test: a small sparse multi-pass fixture in the bnb_raw format decodes to the same trades as the live path."],
    tests=["ClickHouse: fixture in bnb_raw format -> exact trades, tokens, pools; a retried worker range adds no duplicate.",
           "Unit: raw db from the bnb profile; Base and Robinhood unchanged."],
    done=["PR into feat/bnb-v3 with every check green (bnb-fold-clickhouse, hood-fold-clickhouse, Check CI)",
          "Status file gives the exact commands to run a trial range and the full decode"],
    out=["Running the decode on the cluster (the main agent does that)"],
)
'''
    t=t.replace(chr(10)*2+'def bullets(', new+chr(10)*2+'def bullets(',1); open(p,'w').write(t); print("added B29")
