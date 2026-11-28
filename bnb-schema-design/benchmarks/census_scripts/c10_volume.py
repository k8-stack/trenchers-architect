"""Census 10: raw data bytes/day (dense and swap-filtered) and full-history totals (integration over sampled heights)."""
import json, glob, collections
from common import *
c1 = json.load(open(OUT + "/c1_blockrate.json")); DB = c1["day"]["blocks"]
W = [json.load(open(f)) for f in sorted(glob.glob(OUT + "/win/w*.json"))]; nw = len(W); WB = W[0]["blocks"]; K = DB / (nw * WB)
c9 = json.load(open(OUT + "/c9_trades.json"))
logs = sum(w["logs"] for w in W); tx = sum(w["tx"] for w in W)
col = collections.defaultdict(lambda: [0, 0])
for w in W:
    for k, (r, z) in w["cols"].items(): col[k][0] += r; col[k][1] += z
lg_raw = sum(v[0] for k, v in col.items() if k.startswith("lg_")); lg_z = sum(v[1] for k, v in col.items() if k.startswith("lg_"))
tx_raw = sum(v[0] for k, v in col.items() if k.startswith("tx_")); tx_z = sum(v[1] for k, v in col.items() if k.startswith("tx_"))
ft = [t for w in W for t in w["full_tx"]]
avg_in = sum(t["input_len"] for t in ft) / len(ft)
TX_EXTRA = 8      # value, nonce, sighash, contract_address (not in receipts); Blob v1 tx table = 47 B/tx incl these (MEASURED INFRA audit)
res = {"sample": {"windows": nw, "blocks": nw * WB, "tx": tx, "logs": logs, "full_tx_rows": len(ft)},
       "per_log": {"raw_B": lg_raw / logs, "zstd3_col_B": lg_z / logs}, "per_tx": {"raw_B_receipt_fields": tx_raw / tx, "zstd3_col_B": tx_z / tx + TX_EXTRA},
       "avg_calldata_bytes_per_tx": avg_in, "frac_tx_with_calldata": sum(1 for t in ft if t["input_len"] > 0) / len(ft),
       "frac_tx_value_nonzero": sum(1 for t in ft if t["value_nonzero"]) / len(ft), "per_block_block_row_B": 72.5}
res["col_breakdown_zstd3_B_per_row"] = {k: v[1] / (logs if k.startswith("lg_") else tx) for k, v in col.items()}
logs_day = logs * K; tx_day = tx * K; blk_day = DB
dense = {"logs_GB": logs_day * res["per_log"]["zstd3_col_B"] / 1e9, "tx_GB": tx_day * res["per_tx"]["zstd3_col_B"] / 1e9, "blocks_GB": blk_day * 72.5 / 1e9}
dense["total_GB"] = sum(dense.values()); dense["raw_uncompressed_GB_logs_tx"] = (logs_day * res["per_log"]["raw_B"] + tx_day * res["per_tx"]["raw_B_receipt_fields"]) / 1e9
dense["calldata_GB_if_stored_zstd_ratio_0.5"] = tx_day * avg_in * 0.5 / 1e9
res["dense_day"] = dense
# swap-filtered
sw_rows = c9["trade_events_day"]; sw_B = c9["swap_log_bytes_per_row_compressed_first64B_data"] + 106 * 0.5
sw_tx = c9["tx_with_trade_per_day"]; xfers = sum(len(w["swap_tx_transfers"]) for w in W) * K
res["swap_filter_day"] = {"swap_logs": sw_rows, "swap_log_B_each": sw_B, "swap_logs_GB": sw_rows * sw_B / 1e9, "swap_txs": sw_tx, "swap_tx_GB": sw_tx * res["per_tx"]["zstd3_col_B"] / 1e9,
                          "transfers_in_swap_txs": xfers, "transfers_GB": xfers * (lg_z / logs) / 1e9, "blocks_with_trade_frac": c9["blocks_with_trade_frac"],
                          "blocks_GB": blk_day * c9["blocks_with_trade_frac"] * 72.5 / 1e9}
s = res["swap_filter_day"]; s["total_swaps_only_GB"] = s["swap_logs_GB"] + s["swap_tx_GB"] + s["blocks_GB"]; s["total_swaps_plus_transfers_GB"] = s["total_swaps_only_GB"] + s["transfers_GB"]
# history
H = json.load(open(OUT + "/c4b_volume_by_height.json")); BT = json.load(open(OUT + "/c4_history_blocktime.json"))
pts = [h for h in H if h.get("blocks_sampled")]
pts.append({"height": c1["head"], "logs_per_block": logs / (nw * WB), "tx_per_block": tx / (nw * WB), "swap_v2v3_logs_per_block": None})
def at(h, key):
    # piecewise-linear interpolation between sampled heights
    for a, b in zip(pts, pts[1:]):
        if a["height"] <= h <= b["height"]:
            if a.get(key) is None or b.get(key) is None: return a.get(key) or b.get(key)
            f = (h - a["height"]) / (b["height"] - a["height"]); return a[key] + f * (b[key] - a[key])
    return pts[0][key] if h < pts[0]["height"] else pts[-1][key]
step = 500_000; tot_logs = tot_tx = 0.0; rows = []
for h in range(0, c1["head"], step):
    mid = h + step / 2; n = min(step, c1["head"] - h)
    tot_logs += at(mid, "logs_per_block") * n; tot_tx += at(mid, "tx_per_block") * n
res["history"] = {"head": c1["head"], "est_total_logs": tot_logs, "est_total_tx": tot_tx, "est_total_blocks": c1["head"],
                  "est_dense_compressed_TB_at_today_row_sizes": (tot_logs * res["per_log"]["zstd3_col_B"] + tot_tx * res["per_tx"]["zstd3_col_B"] + c1["head"] * 72.5) / 1e12,
                  "est_dense_compressed_TB_at_Blob_measured_row_sizes(82.7B/log,47B/tx)": (tot_logs * 82.7 + tot_tx * 47 + c1["head"] * 72.5) / 1e12,
                  "sampled_heights": [{k: (round(v, 2) if isinstance(v, float) else v) for k, v in p.items()} for p in pts]}
json.dump(res, open(OUT + "/c10_volume.json", "w"), indent=1); print(json.dumps(res, indent=1))
