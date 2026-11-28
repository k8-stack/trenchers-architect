"""Census 9: trades, tokens, traders, peaks, coverage, archive sizes, from the sampled swap rows (c3 windows)."""
import json, glob, pickle, collections, math, random, subprocess, struct
from common import *
c1 = json.load(open(OUT + "/c1_blockrate.json")); DB = c1["day"]["blocks"]
W = [json.load(open(f)) for f in sorted(glob.glob(OUT + "/win/w*.json"))]; nw = len(W); WB = W[0]["blocks"]; K = DB / (nw * WB)
T = {  # trade event topic0 -> (family, token_word, beneficiary_word)
 topic("Swap(address,uint256,uint256,uint256,uint256,address)"): "v2",
 topic("Swap(address,address,int256,int256,uint160,uint128,int24)"): "v3",
 topic("Swap(address,address,int256,int256,uint160,uint128,int24,uint128,uint128)"): "pcs_v3",
 topic("Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)"): "uni_v4",
 topic("Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24,uint16)"): "pcs_infinity_cl",
 topic("Swap(bytes32,address,int128,int128,uint24,uint24,uint16)"): "pcs_infinity_bin",
 "0x7db52723a3b2cdd6164364b3b766e65e540d7be48ffa89582956d8eaebe62942": "fourmeme_buy",
 "0x0a5575b3648bae2210cee56bf33254cc1ddfbc7bf637c0af2ac18b14fb1bae19": "fourmeme_sell",
 "0xa800a2038683844fac66747f771bfdfae862eb28b16bcfa387afa9fbacce8ff7": "flap_buy",
 "0x03a4693e592f5e75dc7c136acb39b146d2b4966c0e509c34f362dee02b3b861a": "flap_sell",
}
MGR = {"0x28e2ea090877bf75740558f6bfb36a5ffee9e9df": "uni_v4", "0xa0ffb9c1ce1fe56963b0321b32e7a0302114058b": "pcs_infinity_cl", "0xc697d2898e0d09264376196696c51d7abbbaa4a9": "pcs_infinity_bin"}
TM2 = "0x5c952063c7fc8610ffdb798152d69f0b9550762b"; FLAP = "0xe2ce6ab80874fa9fa2aae65d277dd6b8e65c9de0"
QUOTE = {a.lower() for a in ["0xbb4cdb9cbd36b01bd1cbaebf2de08d9173bc095c", "0x55d398326f99059ff775485246999027b3197955", "0x8ac76a51cc950d9822d68b83fe1ad97b32cd580d",
         "0xe9e7cea3dedca5984780bafc599bd69add087d56", "0xc5f0f7b66764f6ec8c8dff7ba683102295e16409", "0x8d0d000ee44948fc98c9b98a4fa4921476f08b0d"]}
VAN = ("4444", "ffff", "7777", "8888")
ev = []   # one dict per trade event
xf = collections.defaultdict(list)   # (win, block, txidx) -> [(token, from, to)]
for wi, w in enumerate(W):
    for b, ti, tok, fr, to in w["swap_tx_transfers"]: xf[(wi, b, ti)].append((tok.lower(), "0x" + fr, "0x" + to))
nontrade = collections.Counter()
for wi, w in enumerate(W):
    for b, ti, li, addr, t0, frm, to, t1, t2, t3, data in w["swaps"]:
        addr = addr.lower(); fam = T.get(t0)
        if fam is None: nontrade[(addr in MGR, t0)] += 1; continue
        if fam.startswith("fourmeme") and addr != TM2: continue
        if fam.startswith("flap") and addr != FLAP: continue
        d = data[2:]; word = lambda i: "0x" + d[64 * i + 24: 64 * i + 64] if len(d) >= 64 * (i + 1) else None
        if fam.startswith("fourmeme"): pool = addr; tokens = {word(0)}; benef = word(1)
        elif fam.startswith("flap"): pool = addr; tokens = {word(1)}; benef = word(2)
        elif addr in MGR: pool = addr + ":" + (t1 or ""); benef = "0x" + t2[-40:] if t2 else None; tokens = {t for t, f, t_ in xf.get((wi, b, ti), []) if (f == addr or t_ == addr)} - QUOTE
        else:
            pool = addr; benef = "0x" + t2[-40:] if t2 else None
            tokens = {t for t, f, t_ in xf.get((wi, b, ti), []) if (f == addr or t_ == addr)} - QUOTE
        ev.append({"w": wi, "b": b, "ti": ti, "fam": fam, "venue_addr": addr, "pool": pool, "tokens": tokens, "sender": frm.lower(), "benef": benef})
N = len(ev)
res = {"windows": nw, "scale_K": K, "trade_events_sampled": N, "trade_events_day": N * K}
res["by_family"] = {f: {"sampled": c, "day": c * K} for f, c in collections.Counter(e["fam"] for e in ev).most_common()}
res["trades_per_s_avg"] = N * K / 86400
# peaks
per_win = [sum(1 for e in ev if e["w"] == i) for i in range(nw)]
dur = [w["ts_last"] - w["ts_first"] + 1 for w in W]
res["per_window_trades_per_s"] = [round(c / d, 1) for c, d in zip(per_win, dur)]
res["peak_sampled_minute_trades"] = max(per_win); res["median_sampled_minute_trades"] = sorted(per_win)[nw // 2]; res["min_sampled_minute_trades"] = min(per_win)
bl = collections.Counter((e["w"], e["b"]) for e in ev)
res["max_trades_in_one_block"] = max(bl.values()); res["blocks_with_trade_frac"] = len(bl) / (nw * WB)
two = collections.Counter()
for (w, b), c in bl.items(): two[(w, b // 2)] += c
res["max_trades_in_2_blocks_(~0.9s)"] = max(two.values())
res["tx_with_trade_per_day"] = len({(e["w"], e["b"], e["ti"]) for e in ev}) * K
# distinct counts and growth curves
def growth(key):
    sets = [set() for _ in range(nw)]
    for e in ev:
        for v in key(e): sets[e["w"]].add(v)
    obs = set().union(*sets)
    pts = collections.defaultdict(list)
    random.seed(1)
    for _ in range(30):
        order = list(range(nw)); random.shuffle(order); s = set()
        for k, i in enumerate(order, 1): s |= sets[i]; pts[k].append(len(s))
    xs = list(range(1, nw + 1)); ys = [sum(pts[k]) / len(pts[k]) for k in xs]
    # power law fit on k>=4
    lx = [math.log(x) for x in xs[3:]]; ly = [math.log(y) for y in ys[3:]]
    mx, my = sum(lx) / len(lx), sum(ly) / len(ly); b = sum((x - mx) * (y - my) for x, y in zip(lx, ly)) / sum((x - mx) ** 2 for x in lx); a = my - b * mx
    fit = math.exp(a) * (1440 ** b)
    mean_win = sum(len(s) for s in sets) / nw
    return {"observed_in_sample": len(obs), "mean_per_minute_window": mean_win, "power_law_exponent": b, "fit_day_estimate": fit, "linear_upper_bound": mean_win * 1440, "growth_curve": [round(y) for y in ys]}
res["distinct_tokens"] = growth(lambda e: e["tokens"]); res["distinct_pools"] = growth(lambda e: [e["pool"]])
res["distinct_senders_tx_from"] = growth(lambda e: [e["sender"]]); res["distinct_beneficiaries"] = growth(lambda e: [e["benef"]] if e["benef"] else [])
res["events_without_token_resolved"] = sum(1 for e in ev if not e["tokens"]) / N
# busiest tokens / pools
tk = collections.Counter(); pl = collections.Counter(); sd = collections.Counter()
for e in ev:
    for t in e["tokens"]: tk[t] += 1
    pl[e["pool"]] += 1; sd[e["sender"]] += 1
res["top_tokens"] = [{"token": t, "sampled": c, "day_est": c * K} for t, c in tk.most_common(15)]
res["top_pools"] = [{"pool": p, "sampled": c, "day_est": c * K} for p, c in pl.most_common(15)]
res["top_senders"] = [{"sender": p, "sampled": c, "day_est": c * K} for p, c in sd.most_common(10)]
res["top10_pool_share"] = sum(c for _, c in pl.most_common(10)) / N; res["top50_pool_share"] = sum(c for _, c in pl.most_common(50)) / N
res["top1_sender_share"] = sd.most_common(1)[0][1] / N; res["top10_sender_share"] = sum(c for _, c in sd.most_common(10)) / N
# tokens with N trades distribution (sampled)
cnt = list(tk.values()); cnt.sort()
res["token_trades_sampled_quantiles"] = {"p50": cnt[len(cnt) // 2], "p90": cnt[int(len(cnt) * .9)], "p99": cnt[int(len(cnt) * .99)], "max": cnt[-1], "tokens_with_1_trade": sum(1 for c in cnt if c == 1) / len(cnt)}
# coverage by the decoded venues (audit): four.meme TM2 + Flap + (OpenFour not in trade list) = curve; v4 lane; v2 pairs of launch tokens
def vanity(e): return any(t and t.endswith(VAN) for t in e["tokens"])
cur = sum(1 for e in ev if e["fam"].startswith(("fourmeme", "flap")))
v4 = sum(1 for e in ev if e["fam"] == "uni_v4")
v2van = sum(1 for e in ev if e["fam"] == "v2" and vanity(e))
v2all = sum(1 for e in ev if e["fam"] == "v2")
other_van = sum(1 for e in ev if e["fam"] not in ("v2", "uni_v4") and not e["fam"].startswith(("fourmeme", "flap")) and vanity(e))
res["coverage"] = {"curve_fourmeme_flap_events": cur, "uni_v4_events": v4, "v2_events_total": v2all, "v2_events_vanity_suffix_token": v2van, "v3/pcs_v3/infinity events with vanity-suffix token": other_van,
                   "decoded_min_share(curves + v2 vanity pairs)": (cur + v2van) / N, "decoded_max_share(+ all uni v4 lane)": (cur + v2van + v4) / N, "not_decoded_share_range": [1 - (cur + v2van + v4) / N, 1 - (cur + v2van) / N]}
# blocks with a trade, tx with trade
# archive sizes: columnar zstd of swap rows (data truncated to 64 B in sample; remainder assumed to compress alike)
cols = collections.defaultdict(bytearray); n_sw = 0; trunc_extra = 0
def h(x): return bytes.fromhex(x[2:]) if x else b"\0" * 32
allswap_rows = [r for w in W for r in w["swaps"] if r[4] in T and not (r[4] in ("0x7db52723a3b2cdd6164364b3b766e65e540d7be48ffa89582956d8eaebe62942",) and False)]
for r in allswap_rows:
    b, ti, li, addr, t0, frm, to, t1, t2, t3, data = r
    cols["blk"] += struct.pack("<I", b); cols["txi"] += struct.pack("<H", ti); cols["li"] += struct.pack("<H", li & 0xffff); cols["addr"] += h(addr)[:20]
    cols["t0"] += h(t0); cols["t1"] += h(t1) if t1 else b"\0" * 32; cols["t2"] += h(t2) if t2 else b"\0" * 32; cols["t3"] += h(t3) if t3 else b"\0" * 32; cols["data"] += h(data) if len(data) > 2 else b""
zsum = 0; rsum = 0; zd = {}
for k, v in cols.items():
    z = len(subprocess.run(["zstd", "-3", "-q", "-c"], input=bytes(v), capture_output=True).stdout); zd[k] = [len(v), z]; zsum += z; rsum += len(v)
res["swap_log_columns_zstd3"] = zd; res["swap_logs_sampled"] = len(allswap_rows)
res["swap_log_bytes_per_row_compressed_first64B_data"] = zsum / max(1, len(allswap_rows))
# bigger data: avg real data length of swap logs unknown from sample: use known ABI sizes
json.dump(res, open(OUT + "/c9_trades.json", "w"), indent=1, default=lambda x: sorted(x))
print(json.dumps({k: v for k, v in res.items() if k not in ("per_window_trades_per_s", "swap_log_columns_zstd3")}, indent=1, default=lambda x: sorted(x)))
