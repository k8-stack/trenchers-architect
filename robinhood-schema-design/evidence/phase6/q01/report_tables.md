### Read API (`crates/st-indexerd-evm/src/read_v3.rs`)

| Statement | Line | Result | Warm ms | First run ms | Rows read | Bytes read | Parts | Marks | Rows returned |
|---|---|---|---|---|---|---|---|---|---|
| B1 board_sql | 578 | pass | 100 | 117 | 457,867 | 241.7 MiB | 3 | 53 | 113 |
| B1 board_sql **(clock set to the end of the data)** | 578 | pass | 118 | 127 | 457,867 | 241.7 MiB | 3 | 53 | 213 |
| B1 board_sql (two launchpads) | 578 | pass | 104 | 123 | 457,867 | 241.7 MiB | 3 | 53 | 113 |
| B1 board_sql (two launchpads) **(clock set to the end of the data)** | 578 | pass | 114 | 127 | 457,867 | 241.7 MiB | 3 | 53 | 213 |
| QUOTE_ASSETS_SQL | 694 | pass | 1 | 1 | 58 | 2.0 KiB | 1 | 1 | 58 |
| QR1 RATES_SQL | 685 | pass | 2 | 2 | 0 | 0 B | 0 | 0 | 0 |
| QR1 RATES_SQL **(clock set to the end of the data)** | 685 | pass | 4 | 17 | 53,555 | 1.6 MiB | 3 | 9 | 34 |
| K1 CHECKPOINT_SQL | 3047 | pass | 2 | 2 | 5,988 | 149.5 KiB | 1 | 1 | 1 |
| B2 meta_sql (300 tokens) | 597 | pass | 7 | 8 | 0 | 0 B | 0 | 0 | 0 |
| T1 identity_sql (300 tokens) | 610 | pass | 53 | 53 | 244,310 | 8.7 MiB | 6 | 955 | 300 |
| D2 states_sql (100 tokens) | 887 | pass | 251 | 243 | 57,367 | 18.8 MiB | 6 | 224 | 100 |
| D1 creator_tokens_sql (creator with the most launches, 13791) | 861 | pass | 10 | 10 | 28,928 | 1.6 MiB | 5 | 113 | 100 |
| D1 creator_total_sql (creator with the most launches, 13791) | 875 | pass | 4 | 4 | 28,928 | 1.1 MiB | 5 | 113 | 1 |
| D1 creator_tokens_sql (creator with one launch) | 861 | pass | 3 | 4 | 512 | 19.1 KiB | 2 | 2 | 1 |
| D1 creator_total_sql (creator with one launch) | 875 | pass | 2 | 2 | 512 | 15.1 KiB | 2 | 2 | 1 |
| S1 search_sql (prefix 'pe') | 909 | pass | 6 | 6 | 0 | 0 B | 0 | 0 | 0 |
| S1 search_sql (prefix 'nvda') | 909 | pass | 6 | 6 | 0 | 0 B | 0 | 0 | 0 |
| S3 search_facts_sql (50 tokens) | 943 | pass | 24 | 27 | 81,728 | 1.9 MiB | 11 | 320 | 50 |
| B2 meta_sql (1 token) | 597 | pass | 2 / 2 / 2 / 2 | 2 / 2 / 2 / 2 | 0 / 0 / 0 / 0 | 0 B | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 |
| T1 identity_sql (1 token) | 610 | pass | 4 / 5 / 5 / 4 | 5 / 4 / 5 / 5 | 1,033 / 1,033 / 1,033 / 1,033 | 31.0 KiB | 5 / 5 / 5 / 5 | 5 / 5 / 5 / 5 | 1 / 1 / 1 / 1 |
| T2 state_sql | 625 | pass | 14 / 13 / 13 / 13 | 14 / 14 / 13 / 13 | 1,023 / 1,264 / 1,024 / 1,022 | 286.4 KiB | 4 / 5 / 4 / 4 | 4 / 5 / 4 / 4 | 1 / 1 / 1 / 1 |
| H2 windows_sql | 676 | pass | 9 / 9 / 9 / 9 | 9 / 9 / 10 / 9 | 0 / 0 / 0 / 0 | 0 B | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 | 1 / 1 / 1 / 1 |
| H2 windows_sql **(clock set to the end of the data)** | 676 | pass | 12 / 12 / 13 / 13 | 150 / 57 / 70 / 57 | 1,024 / 1,024 / 1,024 / 8,457 | 1.2 MiB | 1 / 1 / 1 / 5 | 1 / 1 / 1 / 9 | 1 / 1 / 1 / 1 |
| HO1 holders_sql (limit 100) | 742 | pass | 11 / 11 / 13 / 60 | 20 / 14 / 14 / 96 | 5,129 / 6,155 / 14,345 / 582,727 | 39.8 MiB | 18 / 19 / 21 / 27 | 18 / 19 / 27 / 589 | 3 / 4 / 100 / 100 |
| HO2 trader_stats_sql (4 holders) | 774 | pass | 6 | 111 | 4,096 | 243.1 KiB | 4 | 4 | 1 |
| HO2 trader_stats_sql (3 early buyers) | 774 | pass | 7 | 91 | 4,096 | 619.1 KiB | 4 | 4 | 3 |
| TT1 top_traders_sql (limit 200) | 790 | pass | 9 / 8 / 14 / 110 | 10 / 50 / 65 / 164 | 4,096 / 4,096 / 13,312 / 667,661 | 145.2 MiB | 4 / 3 / 7 / 14 | 4 / 4 / 13 / 653 | 4 / 163 / 200 / 200 |
| CM1 cohorts_sql | 809 | pass | 1 / 1 / 1 / 1 | 1 / 1 / 1 / 1 | 0 / 0 / 0 / 0 | 0 B | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 |
| EB2 balances_sql (3 early buyers) | 820 | pass | 4 | 4 | 1,024 | 72.0 KiB | 1 | 1 | 3 |
| EB1 early_buyers_sql | 836 | pass | 6 / 7 / 9 / 17 | 77 / 46 / 59 / 160 | 1,536 / 3,584 / 7,218 / 65,798 | 11.9 MiB | 3 / 2 / 5 / 13 | 3 / 7 / 42 / 13,743 | 3 / 100 / 100 / 100 |
| TP1 tape_sql (newest 100) | 2255 | pass | 7 / 6 / 9 / 16 | 233 / 76 / 98 / 232 | 1,536 / 1,024 / 3,584 / 9,743 | 2.0 MiB | 3 / 2 / 5 / 13 | 3 / 7 / 42 / 13,743 | 6 / 101 / 101 / 101 |
| TP2 tape_sql (page before a cursor) | 2255 | pass | 7 / 7 / 9 / 18 | 7 / 7 / 8 / 17 | 1,536 / 1,024 / 3,584 / 9,743 | 1.9 MiB | 3 / 2 / 5 / 13 | 3 / 7 / 42 / 13,743 | 5 / 101 / 101 / 101 |
| TP3 tape_sql (one trader, the token's most active) | 2255 | pass | 7 / 6 / 6 / 40 | 26 / 13 / 17 / 129 | 1,024 / 512 / 512 / 48,212 | 8.7 MiB | 2 / 1 / 1 / 12 | 2 / 1 / 1 / 5,395 | 2 / 2 / 22 / 101 |
| TP3 tape_sql (one trader that never traded the token) | 2255 | pass | 4 / 4 / 4 / 13 | 4 / 4 / 4 / 14 | 0 / 0 / 1,024 / 69,630 | 1.3 MiB | 0 / 0 / 1 / 8 | 0 / 0 / 2 / 136 | 0 / 0 / 0 / 0 |
| C3 candles_sql (1 s bars, quote, 2,000 bars) | 2609 | pass | 6 / 6 / 6 / 6 | 20 / 28 / 6 / 8 | 512 / 512 / 512 / 2,575 | 344.6 KiB | 1 / 1 / 1 / 3 | 1 / 1 / 1 / 6 | 1 / 1 / 1 / 167 |
| C3 candles_sql (15 s bars, dollars, 2,000 bars) | 2609 | pass | 6 / 6 / 6 / 10 | 6 / 27 / 6 / 17 | 512 / 512 / 512 / 10,767 | 1.2 MiB | 1 / 1 / 1 / 3 | 1 / 1 / 1 / 22 | 1 / 1 / 1 / 1,271 |
| C1 candles_sql (1 min bars, quote, 2,000 bars) | 2609 | pass | 6 / 6 / 6 / 8 | 44 / 20 / 32 / 22 | 1,024 / 1,024 / 1,024 / 8,457 | 1.1 MiB | 1 / 1 / 1 / 5 | 1 / 1 / 1 / 9 | 1 / 1 / 1 / 1,576 |
| C1 candles_sql (5 min bars, quote, 2,000 bars) | 2609 | pass | 6 / 6 / 6 / 9 | 22 / 6 / 6 / 50 | 1,024 / 1,024 / 1,024 / 17,673 | 3.1 MiB | 1 / 1 / 1 / 6 | 1 / 1 / 1 / 18 | 1 / 1 / 2 / 2,000 |
| C2U candles_sql (15 min bars, dollars, 2,000 bars) | 2609 | pass | 6 / 5 / 6 / 18 | 72 / 24 / 25 / 79 | 2,048 / 1,024 / 2,048 / 80,137 | 13.5 MiB | 2 / 1 / 2 / 6 | 2 / 1 / 2 / 79 | 2 / 1 / 2 / 2,001 |
| C2 candles_sql (1 h bars, quote, 2,000 bars) | 2609 | pass | 6 / 6 / 8 / 11 | 86 / 60 / 97 / 102 | 2,048 / 2,048 / 5,120 / 17,910 | 2.1 MiB | 2 / 2 / 5 / 10 | 2 / 2 / 5 / 19 | 5 / 3 / 63 / 2,000 |
| C2 candles_sql (1 day bars, quote, 2,000 bars) | 2609 | pass | 6 / 7 / 8 / 10 | 7 / 6 / 8 / 11 | 2,048 / 2,048 / 5,120 / 17,910 | 2.3 MiB | 2 / 2 / 5 / 10 | 2 / 2 / 5 / 19 | 5 / 3 / 56 / 144 |
| C2U candles_sql (1 day bars, dollars, 2,000 bars) | 2609 | pass | 6 / 6 / 8 / 10 | 43 / 20 / 36 / 40 | 2,048 / 2,048 / 5,120 / 17,910 | 3.0 MiB | 2 / 2 / 5 / 10 | 2 / 2 / 5 / 19 | 5 / 3 / 56 / 144 |
| M1 marks_sql (60 s buckets, 1,000 buckets, 3 wallets) | 2804 | pass | 6 | 6 | 512 | 68.5 KiB | 1 | 1 | 1 |
| M1 marks_sql (1 day buckets, 1,000 buckets, 3 wallets) | 2804 | pass | 7 | 33 | 1,536 | 149.9 KiB | 3 | 3 | 5 |
| HO2 trader_stats_sql (5 holders) | 774 | pass | 7 | 56 | 4,096 | 340.7 KiB | 3 | 4 | 1 |
| HO2 trader_stats_sql (100 early buyers) | 774 | pass | 8 / 11 / 39 | 69 / 24 / 410 | 4,096 / 13,312 / 386,061 | 30.8 MiB | 3 / 7 / 14 | 4 / 13 / 378 | 100 / 100 / 95 |
| EB2 balances_sql (100 early buyers) | 820 | pass | 6 / 6 / 13 | 6 / 7 / 21 | 2,048 / 10,240 / 288,828 | 7.9 MiB | 2 / 4 / 10 | 2 / 10 / 283 | 98 / 93 / 66 |
| M1 marks_sql (60 s buckets, 1,000 buckets, 21 wallets) | 2804 | pass | 6 / 5 / 9 | 7 / 6 / 11 | 512 / 0 / 13,839 | 1.8 MiB | 1 / 0 / 3 | 1 / 0 / 28 | 1 / 0 / 430 |
| M1 marks_sql (1 day buckets, 1,000 buckets, 21 wallets) | 2804 | pass | 8 / 10 / 223 | 20 / 23 / 1,661 | 3,584 / 10,240 / 3,628,293 | 398.0 MiB | 2 / 2 / 13 | 7 / 20 / 7,088 | 21 / 45 / 147 |
| HO2 trader_stats_sql (100 holders) | 774 | pass | 11 / 30 | 76 / 657 | 13,312 / 400,397 | 20.8 MiB | 7 / 14 | 13 / 392 | 17 / 34 |

### Trading path (`crates/st-api/src/hood/robinhood_directory.rs`)

| Statement | Line | Result | Warm ms | First run ms | Rows read | Bytes read | Parts | Marks | Rows returned |
|---|---|---|---|---|---|---|---|---|---|
| T1 TOKEN_SQL | 44 | pass | 3 / 3 / 3 / 4 | 4 / 3 / 3 / 4 | 1,033 / 1,033 / 1,033 / 1,033 | 27.6 KiB | 5 / 5 / 5 / 5 | 5 / 5 / 5 / 5 | 1 / 1 / 1 / 1 |
| P3 STATE_SQL | 49 | pass | 3 / 3 / 3 / 3 | 4 / 3 / 3 / 4 | 1,023 / 1,264 / 1,024 / 1,022 | 28.0 KiB | 4 / 5 / 4 / 4 | 4 / 5 / 4 / 4 | 1 / 1 / 1 / 1 |
| P2 POOLS_OF_TOKEN_SQL | 57 | pass | 4 / 5 / 6 / 6 | 5 / 34 / 28 / 34 | 1,536 / 1,537 / 1,536 / 2,561 | 325.9 KiB | 6 / 6 / 6 / 6 | 6 / 6 / 6 / 10 | 0 / 6 / 3 / 9 |
| P1 POOL_BY_ID_SQL | 66 | pass | 4 / 5 / 5 / 6 | 20 / 49 / 53 / 31 | 1,536 / 1,536 / 1,536 / 1,536 | 59.5 KiB | 6 / 6 / 6 / 6 | 6 / 6 / 6 / 6 | 0 / 1 / 1 / 1 |
| K1 FOLD_POSITION_SQL | 53 | pass | 2 | 2 | 5,988 | 149.5 KiB | 1 | 1 | 1 |

### Enrichment worker (`crates/st-indexerd-evm/src/foldv3/enrich.rs`)

| Statement | Line | Result | Warm ms | First run ms | Rows read | Bytes read | Parts | Marks | Rows returned |
|---|---|---|---|---|---|---|---|---|---|
| check_schema: tables | 1006 | pass | 1 | 2 | 5 | 184 B | 0 | 0 | 1 |
| check_schema: retry columns | 1022 | pass | 2 | 2 | 21 | 1.2 KiB | 0 | 0 | 1 |
| unresolved: board first (limit 64) | 1110 | pass | 13 | 15 | 457,867 | 14.0 MiB | 3 | 53 | 64 |
| unresolved: every other token (limit 64) | 1127 | pass | 173 | 213 | 2,213,837 | 59.1 MiB | 6 | 8,651 | 64 |
| registry (64 tokens) | 1050 | pass | 14 | 15 | 62,741 | 1.5 MiB | 5 | 246 | 64 |
| retries_due (limit 16) | 1073 | pass | 2 | 2 | 0 | 0 B | 0 | 0 | 0 |
| pending_curves (limit 64) | 1073 | pass | 116 | 116 | 2,213,837 | 70.8 MiB | 6 | 8,651 | 0 |
| pending_images (limit 64) | 1073 | pass | 2 | 2 | 0 | 0 B | 0 | 0 | 0 |
| fold_checkpoint | 1195 | pass | 2 | 2 | 5,988 | 149.5 KiB | 1 | 1 | 1 |
| curve_state | 1218 | pass | 4 / 4 / 4 / 4 | 5 / 5 / 4 / 4 | 1,023 / 1,264 / 1,024 / 1,022 | 61.0 KiB | 4 / 5 / 4 / 4 | 4 / 5 / 4 / 4 | 1 / 1 / 1 / 1 |
| backlog | 1251 | pass | 133 | 137 | 2,213,837 | 42.2 MiB | 6 | 8,651 | 1 |

### Fold boot and first-touch reads (`crates/st-indexerd-evm/src/foldv3/`)

| Statement | Line | Result | Warm ms | First run ms | Rows read | Bytes read | Parts | Marks | Rows returned |
|---|---|---|---|---|---|---|---|---|---|
| check_schema: 14 tables | run.rs:352 | pass | 2 | 2 | 14 | 512 B | 0 | 0 | 1 |
| check_schema: receipt_known (0002) | run.rs:375 | pass | 2 | 2 | 15 | 922 B | 0 | 0 | 1 |
| check_schema: version columns (0003) | run.rs:390 | pass | 2 | 2 | 9 | 521 B | 0 | 0 | 1 |
| check_schema: correction_log (0006) | run.rs:405 | pass | 1 | 1 | 1 | 41 B | 0 | 0 | 1 |
| check_schema: launch_time (0007) | run.rs:420 | pass | 2 | 2 | 108 | 6.3 KiB | 0 | 0 | 1 |
| check_schema: pool liquidity columns (0008) | run.rs:436 | pass | 2 | 2 | 108 | 6.3 KiB | 0 | 0 | 1 |
| K1 read_checkpoint | run.rs:296 | pass | 2 | 2 | 5,988 | 162.2 KiB | 1 | 1 | 1 |
| K6 read_ring (no finalized block: newest 16,384) | run.rs:320 | pass | 2 | 8 | 6,404 | 250.2 KiB | 2 | 2 | 6,404 |
| K6 read_ring (from a finalized block 100 below the head) | run.rs:320 | pass | 2 | 2 | 6,404 | 250.2 KiB | 2 | 2 | 101 |
| read_block_time | run.rs:339 | pass | 1 | 1 | 20 | 240 B | 1 | 1 | 1 |
| K10 settle_window_in_doubt | run.rs:517 | pass | 2 | 2 | 4,417 | 73.5 KiB | 1 | 1 | 1 |
| unfinished_repair | run.rs:865 | pass | 2 | 2 | 0 | 0 B | 0 | 0 | 0 |
| close_repair | run.rs:903 | pass | 1 | 1 | 0 | 0 B | 0 | 0 | 0 |
| reorg_already_logged | run.rs:1029 | pass | 1 | 1 | 0 | 0 B | 0 | 0 | 1 |
| K7 load_boot: token registry (whole table) | fold.rs:896 | pass | 173 | 180 | 2,215,903 | 236.9 MiB | 6 | 8,651 | 2,213,837 |
| K8 load_boot: pool registry (whole table, sorted) | fold.rs:910 | pass | 626 | 661 | 1,775,928 | 260.8 MiB | 7 | 6,931 | 1,772,847 |
| K2 load_boot: active set | fold.rs:925 | pass | 120 | 115 | 457,867 | 241.7 MiB | 3 | 53 | 36,461 |
| K2 load_boot: active set **(clock set to the end of the data)** | fold.rs:925 | pass | 104 | 128 | 457,867 | 241.7 MiB | 3 | 53 | 40,305 |
| K9 load_boot: newest on-chain rates | fold.rs:944 | pass | 27 | 207 | 3,119,244 | 90.7 MiB | 5 | 385 | 57 |
| fetch_states (1,000 tokens, one batch) | fold.rs:972 | pass | 951 | 1,005 | 480,479 | 169.8 MiB | 6 | 1,876 | 1,000 |
| fetch_states (the 4 test tokens) | fold.rs:972 | pass | 20 | 21 | 3,566 | 645.6 KiB | 5 | 14 | 4 |
| K3 fetch_ledgers (200 tokens, one batch) | fold.rs:1009 | pass | 2,858 | 2,776 | 9,863,977 | 672.2 MiB | 10 | 9,634 | 3,937,392 |
| K3 fetch_ledgers (1 token) | fold.rs:1009 | pass | 3 / 4 / 4 / 61 | 6 / 4 / 4 / 61 | 1,024 / 2,048 / 10,240 / 576,572 | 39.6 MiB | 1 / 2 / 4 / 10 | 1 / 2 / 10 / 564 | 4 / 5 / 319 / 198,385 |
| fetch_members (200 tokens, one batch) | fold.rs:1055 | pass | 5 | 5 | 0 | 0 B | 0 | 0 | 0 |
| lease read_holders (horizon 180 s) | lease.rs:189 | pass | 2 | 2 | 0 | 0 B | 0 | 0 | 0 |
| lease server clock | lease.rs:199 | pass | 0 | 1 | 1 | 1 B | 0 | 0 | 1 |

### Design catalogue (`evidence/phase4/queries/queries.py`)

| Statement | Line | Result | Warm ms | First run ms | Rows read | Bytes read | Parts | Marks | Rows returned |
|---|---|---|---|---|---|---|---|---|---|
| B1 | 27 | pass | 77 | 95 | 457,867 | 201.0 MiB | 3 | 53 | 113 |
| B1 **(clock set to the end of the data)** | 27 | pass | 82 | 99 | 457,867 | 201.0 MiB | 3 | 53 | 213 |
| B2 | 57 | pass | 5 | 5 | 0 | 0 B | 0 | 0 | 0 |
| T1 | 70 | pass | 5 / 4 / 4 / 5 | 13 / 13 / 11 / 11 | 1,033 / 1,033 / 1,033 / 1,033 | 45.2 KiB | 5 / 5 / 5 / 5 | 5 / 5 / 5 / 5 | 1 / 1 / 1 / 1 |
| T2 | 81 | pass | 12 / 12 / 12 / 12 | 13 / 13 / 12 / 12 | 1,023 / 1,264 / 1,024 / 1,022 | 286.4 KiB | 4 / 5 / 4 / 4 | 4 / 5 / 4 / 4 | 1 / 1 / 1 / 1 |
| H2 | 122 | pass | 8 / 8 / 8 / 8 | 8 / 8 / 8 / 8 | 0 / 0 / 0 / 0 | 0 B | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 | 1 / 1 / 1 / 1 |
| H2 **(clock set to the end of the data)** | 122 | pass | 11 / 11 / 11 / 13 | 11 / 11 / 11 / 12 | 1,024 / 1,024 / 1,024 / 8,457 | 1.2 MiB | 1 / 1 / 1 / 5 | 1 / 1 / 1 / 9 | 1 / 1 / 1 / 1 |
| F1 | 129 | pass | 16 / 11 / 17 / 22 | 13 / 13 / 14 / 21 | 3,072 / 2,048 / 5,120 / 15,390 | 1.1 MiB | 6 / 4 / 10 / 26 | 6 / 14 / 84 / 27,486 | 2 / 2 / 2 / 2 |
| TP1 | 162 | pass | 6 / 6 / 8 / 14 | 8 / 5 / 8 / 16 | 1,536 / 1,024 / 3,584 / 9,743 | 2.0 MiB | 3 / 2 / 5 / 13 | 3 / 7 / 42 / 13,743 | 6 / 101 / 101 / 101 |
| TP2 | 176 | pass | 6 / 5 / 7 / 13 | 7 / 5 / 7 / 15 | 1,536 / 1,024 / 3,584 / 9,743 | 1.6 MiB | 3 / 2 / 5 / 13 | 3 / 7 / 42 / 13,743 | 5 / 101 / 101 / 101 |
| TP3 | 187 | pass | 5 / 4 / 5 / 18 | 5 / 5 / 5 / 42 | 1,024 / 512 / 512 / 74,752 | 9.7 MiB | 2 / 1 / 1 / 12 | 2 / 1 / 1 / 5,395 | 2 / 2 / 22 / 200 |
| C1 | 197 | pass | 6 / 6 / 6 / 10 | 6 / 6 / 6 / 9 | 1,024 / 1,024 / 1,024 / 17,673 | 3.1 MiB | 1 / 1 / 1 / 6 | 1 / 1 / 1 / 18 | 1 / 1 / 2 / 2,014 |
| C2 | 220 | pass | 6 / 6 / 8 / 10 | 6 / 23 / 8 / 12 | 2,048 / 2,048 / 5,120 / 17,910 | 2.1 MiB | 2 / 2 / 5 / 10 | 2 / 2 / 5 / 19 | 4 / 2 / 56 / 144 |
| C2U | 239 | pass | 4 / 5 / 5 / 9 | 5 / 20 / 5 / 10 | 1,024 / 1,024 / 1,024 / 38,153 | 4.7 MiB | 1 / 1 / 1 / 6 | 1 / 1 / 1 / 38 | 1 / 1 / 2 / 673 |
| C3 | 256 | pass | 6 / 6 / 6 / 6 | 13 / 23 / 7 / 10 | 512 / 512 / 512 / 2,063 | 211.6 KiB | 1 / 1 / 1 / 3 | 1 / 1 / 1 / 5 | 1 / 1 / 1 / 110 |
| HO1 | 278 | pass | 11 / 11 / 17 / 68 | 32 / 28 / 21 / 99 | 5,129 / 6,155 / 14,345 / 582,727 | 44.1 MiB | 18 / 19 / 21 / 27 | 18 / 19 / 27 / 589 | 3 / 4 / 100 / 100 |
| HO2 | 302 | pass | 6 / 6 / 11 / 30 | 6 / 19 / 12 / 30 | 4,096 / 4,096 / 13,312 / 400,397 | 20.6 MiB | 4 / 3 / 7 / 14 | 4 / 4 / 13 / 392 | 1 / 1 / 17 / 34 |
| EB1 | 315 | pass | 6 / 6 / 9 / 16 | 6 / 6 / 9 / 17 | 1,536 / 3,584 / 7,697 / 71,397 | 11.5 MiB | 3 / 2 / 5 / 13 | 3 / 7 / 42 / 13,743 | 3 / 100 / 100 / 100 |
| EB2 | 337 | pass | 4 / 4 / 8 / 15 | 3 / 4 / 8 / 16 | 1,024 / 2,048 / 10,240 / 291,900 | 12.9 MiB | 1 / 2 / 4 / 10 | 1 / 2 / 10 / 286 | 4 / 5 / 100 / 100 |
| TT1 | 346 | pass | 7 / 8 / 12 / 108 | 8 / 9 / 13 / 115 | 4,096 / 4,096 / 13,312 / 667,661 | 145.2 MiB | 4 / 3 / 7 / 14 | 4 / 4 / 13 / 653 | 4 / 50 / 50 / 50 |
| D1 | 370 | pass | 9 | 12 | 28,928 | 1.6 MiB | 5 | 113 | 30 |
| D2 | 382 | pass | 55 | 55 | 57,367 | 3.8 MiB | 6 | 224 | 100 |
| S1 | 392 | pass | 6 | 7 | 0 | 0 B | 0 | 0 | 0 |
| S3 | 425 | pass | 45 | 47 | 150,829 | 3.6 MiB | 12 | 591 | 100 |
| S2 | 452 | pass | 1 / 1 / 1 / 1 | 1 / 1 / 1 / 1 | 0 / 0 / 0 / 0 | 0 B | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 |
| CM1 | 462 | pass | 1 / 1 / 1 / 1 | 1 / 1 / 1 / 1 | 0 / 0 / 0 / 0 | 0 B | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 |
| M1 | 472 | pass | 5 / 7 / 6 / 31 | 5 / 18 / 5 / 34 | 512 / 512 / 0 / 413,633 | 46.2 MiB | 1 / 1 / 0 / 8 | 1 / 1 / 0 / 809 | 1 / 1 / 0 / 6,140 |
| P1 | 488 | pass | 4 / 4 / 4 / 4 | 15 / 4 / 5 / 4 | 1,536 / 1,536 / 1,536 / 1,536 | 60.2 KiB | 6 / 6 / 6 / 6 | 6 / 6 / 6 / 6 | 1 / 1 / 1 / 1 |
| P2 | 498 | pass | 4 / 5 / 5 / 6 | 4 / 11 / 10 / 10 | 1,536 / 1,537 / 1,536 / 2,561 | 376.0 KiB | 6 / 6 / 6 / 6 | 6 / 6 / 6 / 10 | 0 / 6 / 3 / 9 |
| P3 | 509 | pass | 3 / 3 / 3 / 3 | 4 / 4 / 3 / 3 | 1,023 / 1,264 / 1,024 / 1,022 | 28.2 KiB | 4 / 5 / 4 / 4 | 4 / 5 / 4 / 4 | 1 / 1 / 1 / 1 |
| QR1 | 519 | pass | 2 | 2 | 0 | 0 B | 0 | 0 | 0 |
| QR1 **(clock set to the end of the data)** | 519 | pass | 4 | 4 | 53,555 | 1.6 MiB | 3 | 9 | 34 |
| K1 | 528 | pass | 2 | 2 | 5,988 | 115.4 KiB | 1 | 1 | 1 |
| K2 | 538 | pass | 92 | 117 | 457,867 | 241.7 MiB | 3 | 53 | 36,401 |
| K2 **(clock set to the end of the data)** | 538 | pass | 97 | 119 | 457,867 | 241.7 MiB | 3 | 53 | 40,305 |
| K3 | 546 | pass | 3 / 3 / 4 / 38 | 4 / 3 / 4 / 40 | 1,024 / 2,048 / 10,240 / 576,572 | 39.6 MiB | 1 / 2 / 4 / 10 | 1 / 2 / 10 / 564 | 4 / 5 / 319 / 198,385 |
| K4 | 556 | pass | 2 | 2 | 4,417 | 73.5 KiB | 1 | 1 | 10 |
| K5 | 565 | pass | 5 / 6 / 7 / 294 | 5 / 20 / 8 / 910 | 1,536 / 3,584 / 21,504 / 7,035,532 | 543.5 MiB | 3 / 2 / 5 / 13 | 3 / 7 / 42 / 13,743 | 1 / 1 / 1 / 1 |
| K6 | 582 | pass | 2 | 2 | 6,404 | 250.2 KiB | 2 | 2 | 64 |
| K7 | 593 | pass | 194 | 181 | 2,215,903 | 236.9 MiB | 6 | 8,651 | 2,213,837 |
| K8 | 606 | pass | 609 | 629 | 1,775,928 | 260.8 MiB | 7 | 6,931 | 1,772,847 |
| K9 | 618 | pass | 27 | 29 | 3,119,244 | 90.7 MiB | 5 | 385 | 57 |
| K10 | 630 | pass | 2 | 2 | 4,417 | 73.5 KiB | 1 | 1 | 1 |
