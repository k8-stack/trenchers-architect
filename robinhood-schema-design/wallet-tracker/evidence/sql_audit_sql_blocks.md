<<SQL:raw_tx_wallet>>
```sql
SELECT chain, wallet, height, signature, tx_index, block_time, source, norm_version, body FROM wallet_tracker.raw_tx FINAL WHERE (chain = 'solana') AND (wallet = '<wallet>') AND (height >= _CAST(319943096, 'UInt64')) AND (height <= _CAST(18446744073709551615, 'UInt64')) ORDER BY height ASC, signature ASC LIMIT _CAST(1000, 'UInt32') SETTINGS do_not_merge_across_partitions_select_final = 1, max_threads = 2, max_block_size = 128, max_execution_time = 60, log_comment = 'wt:raw_tx_wallet' FORMAT RowBinary
```

<<SQL:card_heads>>
```sql
SELECT chain, wallet, method, fold_version, height, tx_index, signature, ledger_txs, writer, stale, floor_known, floor_height, floor_tx_index, floor_signature, floor_txs, usd_final, complete, native_balance_known, native_balance_raw, last_tx_known, last_tx_ms, undated_txs, ledger_known, ledger_rows, ledger_max_recorded_at_ms, ledger_legs, rate_known, rate_boot, rate_generation, rated, slot, base, base_ver_hi, base_ver_lo, write_id, ver_hi, ver_lo, recorded_at, has_buckets, aggregates_known, aggregates, ckpt_known, ckpt FROM wallet_tracker.wallet_card FINAL WHERE (chain = 'solana') AND (wallet IN _CAST(['<wallet>'], 'Array(String)')) AND (('wac' = '') OR (method = 'wac')) SETTINGS max_threads = 2, max_execution_time = 8 FORMAT RowBinary
```

<<SQL:fold_wallet_tx_page>>
```sql
SELECT height, tx_index, signature, block_time, block_time_src, failed, err, is_fee_payer, is_signer, native_pre, native_post, native_delta, wrap_delta, fee_total, tip, pf_ours_wallet, pf_other_wallet, venue_fee_wallet, pf_ours_route, pf_other_route, pf_ours_quote, pf_other_quote, quote_fee_asset, rent_paid_own, rent_refund_own, rent_paid_other, rent_refund_other, rent_gifted, rent_closed_away, swap_native, transfer_native, unexplained, unattributed_value, leg_count, class, venue, arrayFilter(p -> has(_CAST(['<wallet>'], 'Array(String)'), p), programs) AS intent_programs, flags, source, parser_version, cfg_rev, writer_epoch, ver, transfer_counterparty FROM wallet_tracker.wallet_tx FINAL WHERE (chain = 'solana') AND (wallet = '<wallet>') AND (height >= _CAST(0, 'UInt64')) AND (height < _CAST(18446744073709551615, 'UInt64')) SETTINGS do_not_merge_across_partitions_select_final = 1, max_threads = 2, max_execution_time = 8, max_result_rows = 2000000, result_overflow_mode = 'throw', log_comment = 'wt:fold_wallet_tx_page' FORMAT RowBinary
```

<<SQL:fold_legs_page>>
```sql
SELECT height, tx_index, signature, asset, asset_kind, role, kind, leg_index, delta_raw, decimals, decimals_src, pre_observed_raw, post_observed_raw, value_asset, value_raw, value_src, route_fee_raw, counterparty, flags, source, parser_version, ver, block_time, fills, lp_share_bps FROM wallet_tracker.legs FINAL WHERE (chain = 'solana') AND (wallet = '<wallet>') AND (height >= _CAST(391584284, 'UInt64')) AND (height < _CAST(392440363, 'UInt64')) SETTINGS do_not_merge_across_partitions_select_final = 1, max_threads = 2, max_execution_time = 8, max_result_rows = 2000000, result_overflow_mode = 'throw', log_comment = 'wt:fold_legs_page' FORMAT RowBinary
```

<<SQL:version_probe>>
```sql
SELECT count() AS n_rows, toUnixTimestamp64Milli(max(recorded_at)) AS max_recorded_at_ms, sum(leg_count) AS n_legs FROM wallet_tracker.wallet_tx WHERE (chain = 'solana') AND (wallet = '<wallet>') SETTINGS max_threads = 1, max_execution_time = 2, log_comment = 'wt:version_probe' FORMAT RowBinary
```

<<SQL:fold_page_tx_rows>>
```sql
SELECT count() AS n_rows FROM wallet_tracker.wallet_tx WHERE (chain = 'solana') AND (wallet = '<wallet>') AND (height >= _CAST(0, 'UInt64')) AND (height < _CAST(18446744073709551615, 'UInt64')) LIMIT 1 SETTINGS max_threads = 1, max_execution_time = 5, log_comment = 'wt:fold_page_tx_rows' FORMAT RowBinary
```

<<SQL:fold_page_leg_rows>>
```sql
SELECT count() AS n_rows FROM wallet_tracker.legs WHERE (chain = 'solana') AND (wallet = '<wallet>') AND (height >= _CAST(0, 'UInt64')) AND (height < _CAST(18446744073709551615, 'UInt64')) LIMIT 1 SETTINGS max_threads = 1, max_execution_time = 5, log_comment = 'wt:fold_page_leg_rows' FORMAT RowBinary
```

<<SQL:fold_wallet_tx_capped>>
```sql
SELECT height, tx_index, signature, block_time, block_time_src, failed, err, is_fee_payer, is_signer, native_pre, native_post, native_delta, wrap_delta, fee_total, tip, pf_ours_wallet, pf_other_wallet, venue_fee_wallet, pf_ours_route, pf_other_route, pf_ours_quote, pf_other_quote, quote_fee_asset, rent_paid_own, rent_refund_own, rent_paid_other, rent_refund_other, rent_gifted, rent_closed_away, swap_native, transfer_native, unexplained, unattributed_value, leg_count, class, venue, arrayFilter(p -> has(_CAST(['<wallet>'], 'Array(String)'), p), programs) AS intent_programs, flags, source, parser_version, cfg_rev, writer_epoch, ver, transfer_counterparty FROM wallet_tracker.wallet_tx FINAL WHERE (chain = 'solana') AND (wallet = '<wallet>') LIMIT _CAST(196608, 'UInt64') SETTINGS do_not_merge_across_partitions_select_final = 1, max_threads = 2, max_execution_time = 8, max_result_rows = 2000000, result_overflow_mode = 'throw', log_comment = 'wt:fold_wallet_tx_capped' FORMAT RowBinary
```

<<SQL:fold_legs_capped>>
```sql
SELECT height, tx_index, signature, asset, asset_kind, role, kind, leg_index, delta_raw, decimals, decimals_src, pre_observed_raw, post_observed_raw, value_asset, value_raw, value_src, route_fee_raw, counterparty, flags, source, parser_version, ver, block_time, fills, lp_share_bps FROM wallet_tracker.legs FINAL WHERE (chain = 'solana') AND (wallet = '<wallet>') LIMIT _CAST(156964, 'UInt64') SETTINGS do_not_merge_across_partitions_select_final = 1, max_threads = 2, max_execution_time = 8, max_result_rows = 2000000, result_overflow_mode = 'throw', log_comment = 'wt:fold_legs_capped' FORMAT RowBinary
```

<<SQL:card_head_exists>>
```sql
SELECT count() AS n FROM wallet_tracker.wallet_card WHERE (chain = 'solana') AND (wallet = '<wallet>') AND (method = 'wac') SETTINGS max_threads = 1, max_execution_time = 8 FORMAT RowBinary
```

<<SQL:fold_page_bounds>>
```sql
SELECT arrayJoin(arrayDistinct(arrayMap(i -> (heights[i]), range(toUInt64(_CAST(20000, 'UInt32')) + 1, length(heights) + 1, toUInt64(_CAST(20000, 'UInt32')))))) AS bound FROM (SELECT arraySort(groupArray(height)) AS heights FROM wallet_tracker.wallet_tx WHERE (chain = 'solana') AND (wallet = '<wallet>')) SETTINGS max_threads = 2, max_execution_time = 8, log_comment = 'wt:fold_page_bounds' FORMAT RowBinary
```

<<SQL:fold_wallet_tx>>
```sql
SELECT height, tx_index, signature, block_time, block_time_src, failed, err, is_fee_payer, is_signer, native_pre, native_post, native_delta, wrap_delta, fee_total, tip, pf_ours_wallet, pf_other_wallet, venue_fee_wallet, pf_ours_route, pf_other_route, pf_ours_quote, pf_other_quote, quote_fee_asset, rent_paid_own, rent_refund_own, rent_paid_other, rent_refund_other, rent_gifted, rent_closed_away, swap_native, transfer_native, unexplained, unattributed_value, leg_count, class, venue, arrayFilter(p -> has(_CAST(['<wallet>'], 'Array(String)'), p), programs) AS intent_programs, flags, source, parser_version, cfg_rev, writer_epoch, ver, transfer_counterparty FROM wallet_tracker.wallet_tx FINAL WHERE (chain = 'solana') AND (wallet = '<wallet>') SETTINGS do_not_merge_across_partitions_select_final = 1, max_threads = 2, max_execution_time = 8, max_result_rows = 2000000, result_overflow_mode = 'throw', log_comment = 'wt:fold_wallet_tx' FORMAT RowBinary
```

<<SQL:card_positions>>
```sql
SELECT chain, wallet, method, slot, asset, state, last_ms, report, base, write_id, ver_hi, ver_lo FROM wallet_tracker.pos_state FINAL WHERE (chain = 'solana') AND (wallet IN _CAST(['<wallet>'], 'Array(String)')) AND (method = 'wac') AND (concat(wallet, '/', toString(slot), '/', toString(base)) IN _CAST(['<wallet>/<slot>/<base>'], 'Array(String)')) AND (NOT startsWith(asset, '~fence')) AND ((state = 'open') OR (last_ms >= _CAST(0, 'Int64'))) ORDER BY wallet ASC, state = 'open' DESC, last_ms DESC, asset ASC LIMIT _CAST(0, 'UInt32') BY wallet, state = 'open' SETTINGS max_threads = 2, max_execution_time = 8 FORMAT RowBinary
```

<<SQL:fold_legs>>
```sql
SELECT height, tx_index, signature, asset, asset_kind, role, kind, leg_index, delta_raw, decimals, decimals_src, pre_observed_raw, post_observed_raw, value_asset, value_raw, value_src, route_fee_raw, counterparty, flags, source, parser_version, ver, block_time, fills, lp_share_bps FROM wallet_tracker.legs FINAL WHERE (chain = 'solana') AND (wallet = '<wallet>') SETTINGS do_not_merge_across_partitions_select_final = 1, max_threads = 2, max_execution_time = 8, max_result_rows = 2000000, result_overflow_mode = 'throw', log_comment = 'wt:fold_legs' FORMAT RowBinary
```

<<SQL:card_position_vers>>
```sql
SELECT wallet, slot, base, argMax(ver_hi, ver) AS top_hi, argMax(ver_lo, ver) AS top_lo, argMaxIf(ver_hi, ver, NOT startsWith(asset, '~fence')) AS live_hi, argMaxIf(ver_lo, ver, NOT startsWith(asset, '~fence')) AS live_lo, countIf(NOT startsWith(asset, '~fence')) AS live_rows FROM wallet_tracker.pos_state WHERE (chain = 'solana') AND (wallet IN _CAST(['<wallet>'], 'Array(String)')) AND (method = 'wac') GROUP BY wallet, slot, base SETTINGS max_threads = 2, max_execution_time = 8 FORMAT RowBinary
```

<<SQL:quoted_trades>>
```sql
SELECT signature, m AS mint, qm AS quote_mint, toUInt64(sum(sol)) AS sol_lamports, toUInt64(sum(if(qm = '', tok, q))) AS quote_raw FROM (SELECT signature, argMax(mint, ingest_time) AS m, argMax(quote_mint, ingest_time) AS qm, argMax(sol_amount_lamports, ingest_time) AS sol, argMax(quote_amount_raw, ingest_time) AS q, argMax(token_amount_raw, ingest_time) AS tok, argMax(quote_trust, ingest_time) AS trust, argMax(block_time, ingest_time) AS bt, max(ingest_time) AS newest FROM pulse.trades WHERE (slot IN _CAST([<list of N slots>], 'Array(UInt64)')) AND (signature IN _CAST([<list of N>, ], 'Array(String)')) AND (block_time >= fromUnixTimestamp64Milli(_CAST(1794436942000, 'Int64'), 'UTC')) AND (block_time <= fromUnixTimestamp64Milli(_CAST(1794688436000, 'Int64'), 'UTC')) GROUP BY slot, signature, event_index) WHERE (((qm = '') AND (trust = '')) OR ((qm != '') AND (trust IN ('canonical', 'deep_pool', 'corroborated')))) AND (m IN _CAST([<list of N>, ], 'Array(String)')) AND (sol > 0) AND (if(qm = '', tok, q) > 0) AND (newest <= (bt + toIntervalMinute(15))) GROUP BY signature, m, qm SETTINGS max_threads = 2, max_execution_time = 2, max_rows_to_read = 1600000, max_bytes_to_read = 300000000, read_overflow_mode = 'throw', max_memory_usage = 250000000, max_result_rows = 1000, result_overflow_mode = 'throw', log_comment = 'wt:quoted_trades' FORMAT RowBinary
```

<<SQL:span_audit_rows>>
```sql
SELECT uniqExact(signature) AS n_rows FROM wallet_tracker.wallet_tx WHERE (chain = 'solana') AND (wallet = '<wallet>') AND (height >= _CAST(0, 'UInt64')) AND (height <= _CAST(472731159, 'UInt64')) AND (is_deleted = 0) LIMIT 1 SETTINGS max_threads = 1, max_execution_time = 5, log_comment = 'wt:span_audit_rows' FORMAT RowBinary
```
