# Execution plans of representative wallet tracker statements

Production, 2026-11-23, `EXPLAIN indexes = 1` (reads no table data). Statements are real production texts from `system.query_log`.

## wt:fold_page_tx_rows

Statement (settings clause removed, wallet masked):

```sql
SELECT count() AS n_rows FROM wallet_tracker.wallet_tx WHERE (chain = 'solana') AND (wallet = '<wallet>') AND (height >= _CAST(0, 'UInt64')) AND (height < _CAST(18446744073709551615, 'UInt64')) LIMIT 1
```

Plan (`EXPLAIN indexes = 1`):

```
Expression ((Project names + Projection))
  Limit (preliminary LIMIT (without OFFSET))
    AggregatingProjection
      Expression (Before GROUP BY)
        Expression
          ReadFromMergeTree (wallet_tracker.wallet_tx)
          Indexes:
            MinMax
              Keys: 
                chain
              Condition: (chain in [\'solana\', \'solana\'])
              Parts: 28/28
              Granules: 785946/785946
            Partition
              Keys: 
                chain
              Condition: (chain in [\'solana\', \'solana\'])
              Parts: 28/28
              Granules: 785946/785946
            PrimaryKey
              Keys: 
                chain
                wallet
                height
              Condition: and((height in (-Inf, 18446744073709551614]), and((height in [0, +Inf)), and((wallet in [\'<wallet>\', \'<wallet>\']), (chain in [\'solana\', \'solana\']))))
              Parts: 28/28
              Granules: 78574/785946
      ReadFromPreparedSource (Optimized trivial count)
```

## wt:card_head_exists

Statement (settings clause removed, wallet masked):

```sql
SELECT count() AS n FROM wallet_tracker.wallet_card WHERE (chain = 'solana') AND (wallet = '<wallet>') AND (method = 'wac')
```

Plan (`EXPLAIN indexes = 1`):

```
Expression ((Project names + Projection))
  Aggregating
    Expression (Before GROUP BY)
      Expression
        ReadFromMergeTree (wallet_tracker.wallet_card)
        Indexes:
          PrimaryKey
            Keys: 
              chain
              wallet
              method
            Condition: and((method in [\'wac\', \'wac\']), and((wallet in [\'<wallet>\', \'<wallet>\']), (chain in [\'solana\', \'solana\'])))
            Parts: 3/7
            Granules: 3/10
```

## wt:fold_wallet_tx_page

Statement (settings clause removed, wallet masked):

```sql
SELECT height, tx_index, signature, block_time, block_time_src, failed, err, is_fee_payer, is_signer, native_pre, native_post, native_delta, wrap_delta, fee_total, tip, pf_ours_wallet, pf_other_wallet, venue_fee_wallet, pf_ours_route, pf_other_route, pf_ours_quote, pf_other_quote, quote_fee_asset, rent_paid_own, rent_refund_own, rent_paid_other, rent_refund_other, rent_gifted, rent_closed_away, swap_native, transfer_native, unexplained, unattributed_value, leg_count, class, venue, arrayFilter(p -> has(_CAST(['<wallet>'], 'Array(String)'), p), programs) AS intent_programs, flags, source, parser_version, cfg_rev, writer_epoch, ver, transfer_counterparty FROM wallet_tracker.wallet_tx FINAL WHERE (chain = 'solana') AND (wallet = '<wallet>') AND (height >= _CAST(0, 'UInt64')) AND (height < _CAST(18446744073709551615, 'UInt64'))
```

Plan (`EXPLAIN indexes = 1`):

```
Expression ((Project names + Projection))
  Filter ((WHERE + Change column names to column identifiers))
    ReadFromMergeTree (wallet_tracker.wallet_tx)
    Indexes:
      MinMax
        Keys: 
          chain
        Condition: (chain in [\'solana\', \'solana\'])
        Parts: 28/28
        Granules: 785946/785946
      Partition
        Keys: 
          chain
        Condition: (chain in [\'solana\', \'solana\'])
        Parts: 28/28
        Granules: 785946/785946
      PrimaryKey
        Keys: 
          chain
          wallet
          height
        Condition: and((height in (-Inf, 18446744073709551614]), and((height in [0, +Inf)), and((wallet in [\'<wallet>\', \'<wallet>\']), (chain in [\'solana\', \'solana\']))))
        Parts: 28/28
        Granules: 96/785946
```

## wt:raw_tx_wallet

Statement (settings clause removed, wallet masked):

```sql
SELECT chain, wallet, height, signature, tx_index, block_time, source, norm_version, body FROM wallet_tracker.raw_tx FINAL WHERE (chain = 'solana') AND (wallet = '<wallet>') AND (height >= _CAST(319943096, 'UInt64')) AND (height <= _CAST(18446744073709551615, 'UInt64')) ORDER BY height ASC, signature ASC LIMIT _CAST(1000, 'UInt32')
```

Plan (`EXPLAIN indexes = 1`):

```
Expression (Project names)
  Limit (preliminary LIMIT (without OFFSET))
    Sorting (Sorting for ORDER BY)
      Expression ((Before ORDER BY + Projection))
        Filter ((WHERE + Change column names to column identifiers))
          ReadFromMergeTree (wallet_tracker.raw_tx)
          Indexes:
            MinMax
              Keys: 
                chain
              Condition: (chain in [\'solana\', \'solana\'])
              Parts: 60/60
              Granules: 913488/913488
            Partition
              Keys: 
                chain
              Condition: (chain in [\'solana\', \'solana\'])
              Parts: 60/60
              Granules: 913488/913488
            PrimaryKey
              Keys: 
                chain
                wallet
                height
              Condition: and((height in (-Inf, 18446744073709551615]), and((height in [319943096, +Inf)), and((wallet in [\'<wallet>\', \'<wallet>\']), (chain in [\'solana\', \'solana\']))))
              Parts: 60/60
              Granules: 8751/913488
```

## wt:card_heads

Statement (settings clause removed, wallet masked):

```sql
SELECT chain, wallet, method, fold_version, height, tx_index, signature, ledger_txs, writer, stale, floor_known, floor_height, floor_tx_index, floor_signature, floor_txs, usd_final, complete, native_balance_known, native_balance_raw, last_tx_known, last_tx_ms, undated_txs, ledger_known, ledger_rows, ledger_max_recorded_at_ms, ledger_legs, rate_known, rate_boot, rate_generation, rated, slot, base, base_ver_hi, base_ver_lo, write_id, ver_hi, ver_lo, recorded_at, has_buckets, aggregates_known, aggregates, ckpt_known, ckpt FROM wallet_tracker.wallet_card FINAL WHERE (chain = 'solana') AND (wallet IN _CAST(['<wallet>'], 'Array(String)')) AND (('wac' = '') OR (method = 'wac'))
```

Plan (`EXPLAIN indexes = 1`):

```
Expression ((Project names + Projection))
  Filter ((WHERE + Change column names to column identifiers))
    ReadFromMergeTree (wallet_tracker.wallet_card)
    Indexes:
      PrimaryKey
        Keys: 
          chain
          wallet
          method
        Condition: and((method in [\'wac\', \'wac\']), and((wallet in 1-element set), (chain in [\'solana\', \'solana\'])))
        Parts: 3/7
        Granules: 3/10
```

## wt:version_probe

Statement (settings clause removed, wallet masked):

```sql
SELECT count() AS n_rows, toUnixTimestamp64Milli(max(recorded_at)) AS max_recorded_at_ms, sum(leg_count) AS n_legs FROM wallet_tracker.wallet_tx WHERE (chain = 'solana') AND (wallet = '<wallet>')
```

Plan (`EXPLAIN indexes = 1`):

```
Expression ((Project names + Projection))
  Aggregating
    Expression (Before GROUP BY)
      Expression
        ReadFromMergeTree (wallet_tracker.wallet_tx)
        Indexes:
          MinMax
            Keys: 
              chain
            Condition: (chain in [\'solana\', \'solana\'])
            Parts: 28/28
            Granules: 785946/785946
          Partition
            Keys: 
              chain
            Condition: (chain in [\'solana\', \'solana\'])
            Parts: 28/28
            Granules: 785946/785946
          PrimaryKey
            Keys: 
              chain
              wallet
            Condition: and((wallet in [\'<wallet>\', \'<wallet>\']), (chain in [\'solana\', \'solana\']))
            Parts: 28/28
            Granules: 15909/785946
```

## wt:card_positions

Statement (settings clause removed, wallet masked):

```sql
SELECT chain, wallet, method, slot, asset, state, last_ms, report, base, write_id, ver_hi, ver_lo FROM wallet_tracker.pos_state FINAL WHERE (chain = 'solana') AND (wallet IN _CAST(['<wallet>'], 'Array(String)')) AND (method = 'wac') AND (concat(wallet, '/', toString(slot), '/', toString(base)) IN _CAST(['AQdBYZNy3BZ1vouGUjA1w9Ay7aq7kH5UQSuh4LQWKotY/1/17432589079346036591'], 'Array(String)')) AND (NOT startsWith(asset, '~fence')) AND ((state = 'open') OR (last_ms >= _CAST(0, 'Int64'))) ORDER BY wallet ASC, state = 'open' DESC, last_ms DESC, asset ASC LIMIT _CAST(0, 'UInt32') BY wallet, state = 'open'
```

Plan (`EXPLAIN indexes = 1`):

```
Expression (Project names)
  LimitBy
    Expression (Before LIMIT BY)
      Sorting (Sorting for ORDER BY)
        Expression ((Before ORDER BY + Projection))
          Filter ((WHERE + Change column names to column identifiers))
            ReadFromMergeTree (wallet_tracker.pos_state)
            Indexes:
              PrimaryKey
                Keys: 
                  chain
                  wallet
                  method
                  asset
                Condition: and(not((asset in [\'~fence\', \'~fencf\'))), and((method in [\'wac\', \'wac\']), and((wallet in 1-element set), (chain in [\'solana\', \'solana\']))))
                Parts: 12/15
                Granules: 26/13006
```

## wt:fold_page_bounds

Statement (settings clause removed, wallet masked):

```sql
SELECT arrayJoin(arrayDistinct(arrayMap(i -> (heights[i]), range(toUInt64(_CAST(20000, 'UInt32')) + 1, length(heights) + 1, toUInt64(_CAST(20000, 'UInt32')))))) AS bound FROM (SELECT arraySort(groupArray(height)) AS heights FROM wallet_tracker.wallet_tx WHERE (chain = 'solana') AND (wallet = '<wallet>'))
```

Plan (`EXPLAIN indexes = 1`):

```
Expression ((Project names + (Projection + (Change column names to column identifiers + (Project names + Projection)))))
  Aggregating
    Expression (Before GROUP BY)
      Expression
        ReadFromMergeTree (wallet_tracker.wallet_tx)
        Indexes:
          MinMax
            Keys: 
              chain
            Condition: (chain in [\'solana\', \'solana\'])
            Parts: 28/28
            Granules: 785946/785946
          Partition
            Keys: 
              chain
            Condition: (chain in [\'solana\', \'solana\'])
            Parts: 28/28
            Granules: 785946/785946
          PrimaryKey
            Keys: 
              chain
              wallet
            Condition: and((wallet in [\'<wallet>\', \'<wallet>\']), (chain in [\'solana\', \'solana\']))
            Parts: 26/28
            Granules: 949/785946
```

## wt:fold_legs_page

Statement (settings clause removed, wallet masked):

```sql
SELECT height, tx_index, signature, asset, asset_kind, role, kind, leg_index, delta_raw, decimals, decimals_src, pre_observed_raw, post_observed_raw, value_asset, value_raw, value_src, route_fee_raw, counterparty, flags, source, parser_version, ver, block_time, fills, lp_share_bps FROM wallet_tracker.legs FINAL WHERE (chain = 'solana') AND (wallet = '<wallet>') AND (height >= _CAST(391584284, 'UInt64')) AND (height < _CAST(392440363, 'UInt64'))
```

Plan (`EXPLAIN indexes = 1`):

```
Expression ((Project names + Projection))
  Filter ((WHERE + Change column names to column identifiers))
    ReadFromMergeTree (wallet_tracker.legs)
    Indexes:
      MinMax
        Keys: 
          chain
        Condition: (chain in [\'solana\', \'solana\'])
        Parts: 23/23
        Granules: 412478/412478
      Partition
        Keys: 
          chain
        Condition: (chain in [\'solana\', \'solana\'])
        Parts: 23/23
        Granules: 412478/412478
      PrimaryKey
        Keys: 
          chain
          wallet
          height
        Condition: and((height in (-Inf, 392440362]), and((height in [391584284, +Inf)), and((wallet in [\'<wallet>\', \'<wallet>\']), (chain in [\'solana\', \'solana\']))))
        Parts: 23/23
        Granules: 132/412478
```
