"""Census 7: aggregate window files -> OUT/c7_analysis.json (per-day estimates with method)."""
import json, glob, collections, math, random
from common import *
c1 = json.load(open(OUT + "/c1_blockrate.json")); D = c1["day"]; DB = D["blocks"]
W = [json.load(open(f)) for f in sorted(glob.glob(OUT + "/win/w*.json"))]
nw = len(W); wb = sum(w["blocks"] for w in W); K = DB / wb   # scale factor sample -> day
def est(vals):  # per-window totals -> day estimate, +-95% (stratified, 1 sample per hour)
    m = sum(vals) / len(vals); sd = (sum((v - m) ** 2 for v in vals) / max(1, len(vals) - 1)) ** .5
    return {"day": m * DB / W[0]["blocks"], "ci95": 1.96 * sd / math.sqrt(len(vals)) * DB / W[0]["blocks"]}
NAMES = {}
for s in ["Transfer(address,address,uint256)", "Approval(address,address,uint256)", "Deposit(address,uint256)", "Withdrawal(address,uint256)", "Sync(uint112,uint112)",
          "Mint(address,uint256,uint256)", "Burn(address,uint256,uint256,address)", "Mint(address,address,int24,int24,uint128,uint256,uint256)", "Burn(address,int24,int24,uint128,uint256,uint256)",
          "Collect(address,address,int24,int24,uint128,uint128)", "Initialize(uint160,int24)", "PairCreated(address,address,address,uint256)", "PoolCreated(address,address,uint24,int24,address)",
          "ModifyLiquidity(bytes32,address,int24,int24,int256,bytes32)", "OwnershipTransferred(address,address)", "Flash(address,address,uint256,uint256,uint256,uint256)",
          "ApprovalForAll(address,address,bool)", "TransferSingle(address,address,address,uint256,uint256)", "TransferBatch(address,address,address,uint256[],uint256[])",
          "Swap(address,uint256,uint256,uint256,uint256,address)", "Swap(address,address,int256,int256,uint160,uint128,int24)",
          "Swap(address,address,int256,int256,uint160,uint128,int24,uint128,uint128)", "Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)",
          "Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24,uint16)", "Upgraded(address)", "Log(string,uint256)", "AnswerUpdated(int256,uint256,uint256)", "NewTransmission(uint32,int192,address,int192[],bytes,bytes32,bytes32,int192,bytes32[],bytes32[],bytes)",
          "Claim(address,uint256)", "Staked(address,uint256)", "Withdrawn(address,uint256)", "RoleGranted(bytes32,address,address)"]:
    NAMES[topic(s)] = s.split("(")[0] + "(" + s.split("(")[1][:60]
NAMES[topic("Swap(address,address,int256,int256,uint160,uint128,int24)")] = "v3 Swap (Uniswap v3 and forks, 7-arg)"
NAMES[topic("Swap(address,address,int256,int256,uint160,uint128,int24,uint128,uint128)")] = "PancakeSwap v3 Swap (protocol-fee variant, 9-arg)"
NAMES[topic("Swap(address,uint256,uint256,uint256,uint256,address)")] = "v2 Swap (Uniswap/Pancake/Biswap/Ape v2 and forks)"
NAMES[topic("Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)")] = "Uniswap v4 Swap"
NAMES[topic("Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24,uint16)")] = "Pancake Infinity CL Swap"
NAMES["0x7db52723a3b2cdd6164364b3b766e65e540d7be48ffa89582956d8eaebe62942"] = "four.meme TokenPurchase (V2 mgr when from TM2)"
NAMES["0x0a5575b3648bae2210cee56bf33254cc1ddfbc7bf637c0af2ac18b14fb1bae19"] = "four.meme TokenSale"
NAMES["0x396d5e902b675b032348d3d2e9517ee8f0c4a926603fbc075d3d282ff00cad20"] = "four.meme TokenCreate"
NAMES["0x8f9ab4bd7eff0d085f91575d50cd83f97aa5258e24ded7630d4fd6739e857132"] = "four.meme TradeStop"
NAMES["0x504e7f360b2e5fe33cbaaae4c593bc55305328341bf79009e43e0e3b7f699603"] = "Flap TokenCreated"
NAMES["0xa800a2038683844fac66747f771bfdfae862eb28b16bcfa387afa9fbacce8ff7"] = "Flap TokenBought"
NAMES["0x03a4693e592f5e75dc7c136acb39b146d2b4966c0e509c34f362dee02b3b861a"] = "Flap TokenSold"
NAMES["0x3e8aae37f890" ] = None
del NAMES["0x3e8aae37f890"]
NAMES[topic("Swap(bytes32,address,int128,int128,uint24,uint24,uint16)")] = "Pancake Infinity Bin Swap"
try:
    for k, v in json.load(open(OUT + "/sigs.json")).items():
        if k not in NAMES and v: NAMES[k] = v[0]
except Exception: pass
SWAPT = {k for k, v in NAMES.items() if "Swap" in v and "TransferWith" not in v or "TokenPurchase" in v or "TokenSale" in v or "TokenBought" in v or "TokenSold" in v}
out = {"windows": nw, "blocks_sampled": wb, "day_blocks": DB, "scale": K, "date": D["date"]}
out["tx"] = est([w["tx"] for w in W]); out["failed_tx"] = est([w["failed"] for w in W]); out["logs"] = est([w["logs"] for w in W])
out["log_topic_counts_avg_per_log"] = sum(w["log_topics"] for w in W) / sum(w["logs"] for w in W)
out["log_data_bytes_per_log"] = sum(w["log_data_bytes"] for w in W) / sum(w["logs"] for w in W)
out["tx_per_block"] = sum(w["tx"] for w in W) / wb; out["logs_per_block"] = sum(w["logs"] for w in W) / wb
out["logs_per_tx"] = sum(w["logs"] for w in W) / sum(w["tx"] for w in W)
# topic0
tc = collections.Counter(); per = collections.defaultdict(list)
for w in W:
    for k, v in w["topic0"].items(): tc[k] += v
allk = list(tc)
for k in allk: per[k] = [w["topic0"].get(k, 0) for w in W]
out["topic0_top"] = [{"topic0": k, "name": NAMES.get(k, "unlabeled"), "day_est": est(per[k])["day"], "ci95": est(per[k])["ci95"], "share": v / sum(tc.values())} for k, v in tc.most_common(60)]
out["transfer_erc20_3topics_day"] = est([w["topic_cnt_transfer3"] for w in W]); out["transfer_4topics_day"] = est([w["transfer4"] for w in W])
# swaps
fam = collections.defaultdict(lambda: [0] * nw); contracts = collections.defaultdict(lambda: [0] * nw)
swrows = []
for i, w in enumerate(W):
    for r in w["swaps"]:
        b, ti, li, addr, t0, frm, to, t1, t2, t3, data = r
        name = NAMES.get(t0, "mgr-emitted:" + t0[:10])
        fam[(name, t0)][i] += 1
        if t0 in SWAPT or addr.lower() in ("0xc697d2898e0d09264376196696c51d7abbbaa4a9", "0xa0ffb9c1ce1fe56963b0321b32e7a0302114058b", "0x28e2ea090877bf75740558f6bfb36a5ffee9e9df"):
            contracts[(addr.lower(), t0)][i] += 1
        swrows.append((i,) + tuple(r))
out["swap_family_day"] = sorted([{"name": n, "topic0": t, "day_est": sum(v) * K, "ci95": est(v)["ci95"], "sampled": sum(v)} for (n, t), v in fam.items()], key=lambda x: -x["day_est"])
out["contracts_top"] = sorted([{"address": a, "topic0": t, "name": NAMES.get(t, "?"), "day_est": sum(v) * K, "sampled": sum(v), "windows_seen": sum(1 for x in v if x)} for (a, t), v in contracts.items()], key=lambda x: -x["sampled"])[:120]
out["n_swap_emitting_contracts_sampled"] = len({a for (a, t) in contracts})
json.dump(out, open(OUT + "/c7_analysis.json", "w"), indent=1)
import pickle; pickle.dump(swrows, open(OUT + "/swrows.pkl", "wb"))
print(json.dumps({k: out[k] for k in ["windows", "tx", "failed_tx", "logs", "logs_per_tx", "tx_per_block", "logs_per_block", "log_data_bytes_per_log"]}, indent=1))
for r in out["topic0_top"][:25]: print(f'{r["day_est"]:>14,.0f} ±{r["ci95"]:>11,.0f} {r["share"]*100:5.1f}% {r["name"][:60]} {r["topic0"][:12]}')
print(); 
for r in out["swap_family_day"]: print(f'{r["day_est"]:>12,.0f} {r["name"][:60]} sampled {r["sampled"]}')
