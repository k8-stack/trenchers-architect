# FIX14: the backfill reads more than one archive prefix, with folders on any boundary

Blob container `hood-backfill` now has two archives:
- `v1/` blocks 0 to 120,626,216 (exclusive), folders `raw/<dataset>/<start10>-<end10>/` on 1,000,000-block boundaries; the last is `0120000000-0120626216`.
- `v1-tail/` blocks 120,626,216 to 122,923,203 (exclusive), folders NOT on million boundaries: `0120626216-0121626216`, `0121626216-0122626216`, `0122626216-0122923203`. Its own `v1-tail/manifest.json`, same schema (meta.from_block, meta.end_block, parts[] with dataset, path, from, to, rows, bytes, sha256). Same columns as v1.

Scripts in `scripts/hood/` (`_common.sh` az() and fetch_manifest, `backfill_parallel.sh`, `backfill_balances.sh`, `backfill_state_inputs.sh`, `backfill_finish.sh`, `gapfill_prepare.sh`, `compare_backfill.sh`) and the Rust backfill job (`ST_EVM_FOLD_FROM/UNTIL`, how it lists Blob parts: grep for `v1/` and `manifest.json` in `crates/st-indexerd-evm/src/foldv3/`) assume one prefix and million-aligned folders.

## Do (branch from `feat/hood-v3`)
1. `HOOD_ARCHIVES` env (default `v1`) = ordered list of prefixes, e.g. `v1 v1-tail`. Build ONE merged folder list from all manifests: each folder = (prefix, folder path, from, to). Refuse on any gap or overlap between archives, and end = last archive's `meta.end_block`.
2. Every script loops over that folder list instead of `seq 0 1000000 ...`. Markers in `checkpoints` (lanes `bf_balances`, `bf_state_inputs`, `bf_registry`, ...) must key on the folder's `from` block (unique), not assume a multiple of 1,000,000. Dedup tokens likewise use `from`.
3. The Rust side: wherever it reads Blob parts or the manifest, accept the same list (env `HOOD_ARCHIVES`) and the parts' `from`/`to`; a job given FROM/UNTIL reads parts overlapping that range from any prefix.
4. `backfill_finish.sh`: the last block is `end_block - 1` of the last archive; read its hash from the folder that holds it.
5. Keep the SAS rules of `_common.sh` exactly (stdin, redacted).
6. Tests: shell unit check of the folder-list builder on the two real manifests (download them read-only with the SAS file `~/.hood-read-sas`, never print it); Rust unit tests for any changed code.
7. cargo fmt; push; task CI `hood-fix14` with crates `st-indexerd-evm` and the ClickHouse job if touched; wait green; clean. PR into `feat/hood-v3`. Doc: update `08-parallel-backfill.md` and `13-gap-fill-plan.md`.

Do not write to the real container, do not touch ClickHouse.
