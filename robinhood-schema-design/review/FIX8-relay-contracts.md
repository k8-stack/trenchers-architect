# FIX8: relay contracts on curve trades

Date: 2026-11-25. Branch `hood/FIX8`, PR into `feat/hood-v3`.

## Where the data came from

- `kubectl logs deploy/evm-fold` was refused by this session's permissions,
  so the warning lines were not read. The candidates come from the testing
  ClickHouse (`ft-1`, `clickhouse-evm-0`, database `robinhood`), read only.
- `robinhood.trades`, `market_kind IN ('curve','portal')`, `trader != tx_from`,
  November 2026: the top 25 traders by row count.
- `robinhood.raw_transactions` covers only blocks 120,626,216 to 120,696,459
  (434,911 rows). `raw_logs` covers the same range. The history before that
  came from the Blob backfill and has no raw rows. So "trader equals the
  transaction's `to`" was checked only in that window.
- All counts below are MEASURED with `count()` and `uniqExact()` over all
  history of `robinhood.trades` (curve and portal rows) on 2026-11-25. No RPC
  calls were made.

## Rule used

- **Relay**: the contract is the transaction `to` on every joined trade in
  the raw window, it is called by many unrelated wallets, and (for buy and
  sell routers) the wallet that sells a token through it has usually also
  bought it through it. The wallet owns the position, the contract only
  passes the call. Sell-only helpers with thousands of senders are relays
  too: the user hands over the token and the helper sells it.
- **Wallet-like**: one operator (1 to 25 sender keys), the contract buys
  and sells the same token itself, and the selling key is usually NOT the
  buying key. The tokens sit in the contract between buy and sell, so the
  contract is the holder. Mapping it to a rotating key would split one
  position across keys. Left as trader.
- ERC-4337 smart wallets (transaction `to` is the EntryPoint `0x5ff137d4...`
  or `0x00000000_71727de2...`, for example `0x09ad820a...`, `0xe6eeda55...`)
  and other contracts whose trades go through a different `to` are not
  relays under this rule and are not counted by the fold's warning. Not
  touched.

## Table

Columns: trades = all-history curve and portal rows with this trader;
senders = distinct `tx_from`; raw = trades in the raw window / of those where
`to` equals the contract; same = share of (sender, token) pairs with a sell
through the contract that also have a buy through it.

| Address | Trades | Buys | Sells | Tokens | Senders | Raw (to = it) | Same | Sample tx (raw window) | Verdict |
|---|---|---|---|---|---|---|---|---|---|
| 0x65050a9b7e5075a2ba5ced7b1b64ee66262c40dc | 9,802,212 | 4,958,452 | 4,843,760 | 348,894 | 152,572 | 299 / 291 | 0.829 | 0xc734822998f143ef2be464f1b94147c25cb7b806a68c7dd1861370c541ce8f88 | relay (public bot router) |
| 0x9689992f5b5c09447f15906d8d11214944488341 | 925,956 | 324,302 | 601,654 | 72,109 | 37,521 | 24 / 24 | 0.439 | 0xb1b44ffea6242460d218604e2e52ebd154e0750a82830fa71a613a2dbf759422 | relay |
| 0xe492912f37c2a4eca45d42dc67548f4c6cd7ce2b | 615,467 | 304,771 | 310,696 | 81,597 | 26,371 | 26 / 26 | 0.867 | 0x316a14c52e560ecab9f9f2e054a811baccce974578481bef7188d14eb0e64341 | relay (same selector 0x4d819a2a as 0x65050a9b) |
| 0xb1000000096bd2f8ca9b6883182eccaf31e7c3fd | 172,762 | 97,476 | 75,286 | 39,574 | 2,271 | 14 / 14 | 0.907 | 0x32d9020471e8b766a3b9034056d0820e98061a89f26b8206fb3d2ada02795e01 | relay |
| 0xe9f89a769f234f6cc75e1c1c6b1fd9963d72c652 | 155,227 | 932 | 154,295 | 40,509 | 2,624 | 26 / 26 | 0.005 | 0xf273a27974b30899ef14ecfd27c55de36be75f505bcb959f2c5fcd35dcc564f6 | relay (sell helper) |
| 0xb06983db4fad9cd94efbf9088c364ebcacde1214 | 118,832 | 0 | 118,832 | 7,051 | 54,880 | 24 / 24 | 0 | 0x8430a31c728f66941527fa2c0a817cdfa0588efb0c2c86cac25c95189d6a1917 | relay (sell only) |
| 0xd6d35b56237a05afd4cd7e441226fefc3f78c4e6 | 114,779 | 0 | 114,779 | 1,889 | 5,698 | 163 / 163 | 0 | 0x84f69975f73efa59d246a91a1bb7652eda068422effde0741c36123df1ce71f2 | relay (sell only) |
| 0x92475293e578c7d88651d160d2b0e45e04e4528b | 111,608 | 65,526 | 46,082 | 7,847 | 6,851 | 309 / 309 | 0.923 | 0xaaacf4177bf333f10f37e403ccf027c1f2b7bcc68a22f8d5f86a6e538e916b23 | relay |
| 0x81da6bcd98ae46621a1e9743a3f51b10b7e16d97 | 102,009 | 59,399 | 42,610 | 20,530 | 3,599 | 43 / 43 | 0.970 | 0x46bee20b1b4452c733beac765996267e6b44e411cfd318e056752967a99e0928 | relay |
| 0xb300000b72deaeb607a12d5f54773d1c19c7028d | 63,688 | 62,792 | 896 | 24,025 | 7,846 | 30 / 30 | 0.923 | 0x540618b976532e4e439159d03e291dbafb18b63dcb412a4c09e34d76ae684c3c | relay (mostly buys) |
| 0x8a8bac79fcd16fdad053596f10a9f325d42bb510 | 10,460 | 5,388 | 5,072 | 1,795 | 157 | 16 / 16 | 0.999 | 0x018982326759ef2260163ae965f263b234cfdd95eecb9b1ae049ab2f4c936533 | relay (selector 0x4d819a2a) |
| 0x420180056bcb4cd92e8b51ffcda5fe03a881b8b6 | 1,598 | 894 | 704 | 449 | 241 | 6 / 6 | 0.731 | 0x590d318dbab47d702c62587ae1ecc57a97b034f7dad77d0b6119bceaa114c5b8 | relay |
| 0x9a3955a122ab8a649a8511df2dce169471fd0ec1 | 2,328 | 1,167 | 1,161 | 1,167 | 16 | 15 / 15 | 0 | 0xf676a29ce32592d32f9acacb00fb667c25eba8edd9bb607c8d1a7f6979e89404 | wallet-like (one bot, keys rotate, holds tokens) |
| 0xb03871e4b39a7293d02f4edc6702690582be30cc | 685 | 343 | 342 | 343 | 12 | 22 / 22 | 0 | 0x91f583770cab8797d317238480855c98c0928f9a13997836b33a943009a14ad7 | wallet-like |
| 0xf2b42ea9677209112af588d1d045a63def8913a2 | 788 | 394 | 394 | 394 | 25 | 9 / 9 | 0.020 | 0xc6fa95e0fb06505e3276e15d4f12cce68daf5b9fc56104412ef793b92feeefe7 | wallet-like |
| 0xe1cf0a2eeae83c2347ce41b9527a33fee3699ec6 | 1,008 | 405 | 603 | 405 | 4 | 36 / 36 | 0.191 | 0x844cfc3e24f68f3059ede19cab3c3fe3d10ce0ea5f330a9f325d3df44d249e8b | wallet-like |
| 0xbb75f6e4bde3dfa3716239e02274175f37892cc7 | 29,442 | 14,913 | 14,529 | 2,351 | 1 | 9 / 9 | 1 | 0x41ec4b11ba669e246e88a31f78ba806b8046e6e4b7d17defb234879300fb386e | wallet-like (single owner, see note) |
| 0xa639cbc9416992e481ebc6fee3dfbbe2f2d6cfe6 | 16,561 | 6,863 | 9,698 | 5,299 | 1 | 5 / 5 | 1 | 0x59b91b8680fdb0b36048b068fa6452f9b68aa6b347d744257ad45b8d52f84cf1 | wallet-like (single owner) |
| 0xa62eaa9c6ff726e2be9dd1b7f5c275885d30ad2e | 5,242 | 2,186 | 3,056 | 1,799 | 1 | 16 / 16 | 1 | 0xdff46c97274b2f05e44fdeecbdc7bd1e46afe8b85eaf2f8d9c233ab983b6bf33 | wallet-like (single owner) |

Note on the three single-owner contracts: they are like F16's
`0x387a...8755` (one wallet calls them), but F16 was listed only after the
public node showed the tokens forwarded to the owner in the same
transaction. Without an RPC read we cannot show that here, and these
contracts sell as themselves, so the tokens likely stay in them. Left as
traders; a follow-up can check one transaction's transfers each.

## Effect on historic trades

The 12 relays name themselves as trader on **12,194,598** curve and portal
trade rows (sum of the Trades column, measured). Under router list 3 each
of these rows would have `trader = tx_from`. Trader totals for those wallets
and contracts change with them.

Only trades whose beneficiary is a listed router change. Every relay row
above has `trader != tx_from` (`self_sent` = 0 for all 19 addresses).

## How `correct.rs` would rewrite them (not run)

`evm-fold correct --from A --until B [--venue V]` (`run_correct` then
`correct_range`):

1. Reads `versions_before` for the range from `ingest_log` (router list 2)
   and writes a `correction_log` row with before 2 and after 3.
2. Collects the tokens the range touched, deletes the range's `trades` and
   `token_events` with lightweight `DELETE FROM`.
3. Decodes the range again from `raw_logs` and `raw_transactions` with this
   binary. With list 3, `trader_of` returns `tx_from` for the 12 relays.
4. Deletes and refills bars from the first affected minute and hour, refills
   trader totals for the affected tokens whole, rebuilds token state, and
   applies opposite balance deltas then the new ones.

Limit: step 3 needs raw rows, and they exist only from block 120,626,216.
So `correct.rs` can fix the live tail (block 120,626,216 onward) but NOT the
backfilled history, where almost all of the 12.19 million rows are. For the
history there are two options, neither done here:

- Re-run the Blob backfill for the affected range with this binary (the
  backfill path decodes with the same `trader_of`), or
- A stored-column rewrite, as the `ROUTER_LIST_VERSION` comment in
  `meaning.rs` describes: `trader := tx_from` where `trader` is one of the
  added addresses, then refill trader totals for the affected tokens. That
  needs a new command; `correct.rs` does not have it today.
