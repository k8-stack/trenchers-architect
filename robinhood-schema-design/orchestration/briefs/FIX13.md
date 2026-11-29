# FIX13: fix review 3 findings R3-1, R3-2, R3-3

Read `/home/anand/TrenchersAI/architect/robinhood-schema-design/review/REVIEW-3-final.md` sections R3-1, R3-2, R3-3 first. Branch from `feat/hood-v3`.

1. R3-1 (high): in `settle_window_in_doubt` (`foldv3/run.rs`), the `NotLogged` branch must detect a half-written window stored under a different end: read the stored blocks in the window start's range (blocks is the first insert of a commit); if any block of the range is stored and the stored max is not this window's end, stop with the same clear error `balances_in_doubt` uses. Also handle the old token format (`<table>:<start>:<epoch>`, before FIX4) for the first window after boot, or refuse with a message that says to stop gracefully first. Add the harness test the review proposes: fail inserts mid-window with window 20, restart with window 40, assert no table holds a second copy.
2. R3-2 (medium): in `correct.rs`, build the in-doubt balance token from `window_end(start, size)` (what the live fold used), keep the clip only for the read. Test.
3. R3-3: a deploy note in `docs/architecture/robinhood-v3/06-evm-fold-milestone-1.md` (until this lands: switch images only after a graceful stop with the checkpoint equal to the last `ingest_log` window) and that rate caps add up per provider key (R3-4).
4. cargo fmt; push; `scripts/ci/task-ci.sh push hood-fix13 origin/robinhood --crates "st-indexerd-evm"` and the ClickHouse job if the harness test needs it; wait green; clean. PR into `feat/hood-v3`.
