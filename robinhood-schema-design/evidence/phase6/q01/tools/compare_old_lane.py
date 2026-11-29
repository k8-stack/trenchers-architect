#!/usr/bin/env python3
"""Q01 step 5: robinhood.trades against the old lane pulse_evm.trades. READ ONLY.

The old lane holds trades on 11 days (oldlane/old_days.tsv). For each day, the trades that
are in both lanes under the same key (token, block, log index) are joined and their fields
compared. One statement per day, each under the 60 s and 3 GB limits.
Writes oldlane/matched_fields_by_day.tsv and oldlane/matched_fields_total.tsv.
"""
import json, os, sys
sys.path.insert(0, os.path.dirname(__file__))
import ch

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(HERE, "oldlane")

days = [l.split("\t") for l in open(os.path.join(OUT, "old_days.tsv")).read().splitlines()[1:]]

SQL = """
SELECT
    o.venue AS old_venue, n.venue AS new_venue, toString(n.market_kind) AS new_market_kind, o.side AS old_side,
    count() AS matched,
    countIf(o.side != toString(n.side)) AS side_differs,
    countIf(o.tx != n.tx) AS tx_hash_differs,
    countIf(o.t != n.t) AS block_time_differs,
    countIf(o.token_amount != n.token_amount) AS token_amount_differs,
    countIf(o.quote_amount = n.quote_amount) AS quote_amount_equal,
    countIf(o.quote_amount != n.quote_amount AND toInt256(o.quote_amount) = toInt256(n.quote_amount) - toInt256(n.fee) - toInt256(n.tax)) AS quote_old_is_new_minus_fee_and_tax,
    countIf(o.quote_amount != n.quote_amount AND n.tax != 0 AND toInt256(o.quote_amount) = toInt256(n.quote_amount) - toInt256(n.fee)) AS quote_old_is_new_minus_fee_only,
    countIf(o.quote_amount != n.quote_amount AND toInt256(o.quote_amount) != toInt256(n.quote_amount) - toInt256(n.fee) - toInt256(n.tax)
            AND NOT (n.tax != 0 AND toInt256(o.quote_amount) = toInt256(n.quote_amount) - toInt256(n.fee))) AS quote_differs_other,
    countIf(o.trader = n.trader) AS trader_equal,
    countIf(o.trader != n.trader AND n.trader = n.tx_from) AS trader_new_is_tx_sender,
    countIf(o.trader != n.trader AND o.trader = n.tx_from) AS trader_old_is_tx_sender,
    countIf(o.trader != n.trader AND n.trader != n.tx_from AND o.trader != n.tx_from) AS trader_differs_other,
    countIf(o.quote_token = n.quote_token) AS quote_token_equal,
    countIf(o.quote_token != n.quote_token) AS quote_token_differs,
    countIf(o.fee_known = 1 AND n.fee_known = 1 AND o.fee = n.fee) AS fee_both_known_equal,
    countIf(o.fee_known = 1 AND n.fee_known = 1 AND o.fee != n.fee) AS fee_both_known_differs,
    countIf(o.fee_known = 1 AND n.fee_known = 0) AS fee_known_only_old,
    countIf(o.fee_known = 0 AND n.fee_known = 1) AS fee_known_only_new,
    countIf(o.fee_known = 0 AND n.fee_known = 0) AS fee_known_in_neither,
    countIf(n.tax != 0) AS new_has_tax,
    countIf(n.usd_rate = 0) AS new_without_dollar_rate,
    countIf(o.value_usd_e6 = 0) AS old_without_dollar_value
FROM
(
    SELECT toFixedString(unhex(substring(token, 3)), 20) AS token, block_number, log_index,
           argMax(lower(substring(tx_hash, 3)), ver) AS tx, argMax(toUnixTimestamp(block_time), ver) AS t,
           argMax(side, ver) AS side, argMax(toUInt256(token_amount_raw), ver) AS token_amount,
           argMax(toUInt256(quote_amount_raw), ver) AS quote_amount, argMax(lower(substring(trader, 3)), ver) AS trader,
           argMax(lower(substring(quote_token, 3)), ver) AS quote_token, argMax(toUInt256(fee_raw), ver) AS fee,
           argMax(fee_known, ver) AS fee_known, argMax(venue, ver) AS venue, argMax(value_usd_e6, ver) AS value_usd_e6
    FROM pulse_evm.trades
    WHERE block_number BETWEEN {a} AND {b}
    GROUP BY token, block_number, log_index
) AS o
INNER JOIN
(
    SELECT token, block_number, log_index, lower(hex(tx_hash)) AS tx, toUnixTimestamp(block_time) AS t, side,
           token_amount_raw AS token_amount, quote_amount_raw AS quote_amount, lower(hex(trader)) AS trader,
           lower(hex(tx_from)) AS tx_from, lower(hex(quote_token)) AS quote_token, fee_raw AS fee, tax_raw AS tax,
           fee_known, venue, market_kind, usd_per_quote_raw AS usd_rate
    FROM robinhood.trades
    WHERE block_number BETWEEN {a} AND {b}
      AND (token, block_number, log_index) IN
      (
          SELECT toFixedString(unhex(substring(token, 3)), 20), block_number, log_index
          FROM pulse_evm.trades WHERE block_number BETWEEN {a} AND {b}
      )
) AS n ON n.token = o.token AND n.block_number = o.block_number AND n.log_index = o.log_index
GROUP BY old_venue, new_venue, new_market_kind, old_side
ORDER BY matched DESC
"""

allrows = []
for d in days:
    day, a, b = d[0], d[3], d[4]
    rc, out, err, qid = ch.run(SQL.format(a=a, b=b) + "\nFORMAT JSONEachRow",
                               extra={"output_format_json_quote_64bit_integers": 0}, qid=f"q01-oldcmp-{day}")
    if rc != 0:
        print(day, "FAILED", err[:600]); allrows.append({"day": day, "error": err.strip()[:600]}); continue
    rs = [json.loads(l) for l in out.splitlines() if l.strip()]
    for r in rs:
        r["day"] = day
    allrows += rs
    print(day, "matched", sum(r["matched"] for r in rs), "groups", len(rs), flush=True)

good = [r for r in allrows if "error" not in r]
num = [k for k in good[0] if isinstance(good[0][k], int)]
dims = ["old_venue", "new_venue", "new_market_kind", "old_side"]
with open(os.path.join(OUT, "matched_fields_by_day.tsv"), "w") as f:
    f.write("\t".join(["day"] + dims + num) + "\n")
    for r in allrows:
        f.write("\t".join(str(r.get(k, r.get("error", ""))) for k in ["day"] + dims + num) + "\n")
tot = {}
for r in good:
    k = tuple(r[x] for x in dims)
    t = tot.setdefault(k, dict.fromkeys(num, 0))
    for n in num:
        t[n] += r[n]
with open(os.path.join(OUT, "matched_fields_total.tsv"), "w") as f:
    f.write("\t".join(dims + num) + "\n")
    for k, t in sorted(tot.items(), key=lambda x: -x[1]["matched"]):
        f.write("\t".join(list(k) + [str(t[n]) for n in num]) + "\n")
grand = dict.fromkeys(num, 0)
for t in tot.values():
    for n in num:
        grand[n] += t[n]
json.dump(grand, open(os.path.join(OUT, "matched_fields_grand_total.json"), "w"), indent=1)
print(json.dumps(grand, indent=1))
