"""Census 12: top-50 swap-emitting contracts (swap-only counts) joined with c8 factory/token info; venue labels by factory; top-token symbols."""
import json, collections
from common import *
c9 = json.load(open(OUT + "/c9_trades.json")); an = json.load(open(OUT + "/c7_analysis.json")); K = c9["scale_K"]
res8 = {r["address"]: r for r in json.load(open(OUT + "/c8_resolved.json"))}
SW = {"Pancake Infinity CL Swap", "PancakeSwap v3 Swap (protocol-fee variant, 9-arg)", "v3 Swap (Uniswap v3 and forks, 7-arg)", "v2 Swap (Uniswap/Pancake/Biswap/Ape v2 and forks)", "Uniswap v4 Swap",
      "Pancake Infinity Bin Swap", "Flap TokenBought", "Flap TokenSold", "four.meme TokenPurchase (V2 mgr when from TM2)", "four.meme TokenSale"}
cnt = collections.Counter(); fam = collections.defaultdict(collections.Counter)
for r in an["contracts_top"]:
    if r["name"] in SW: cnt[r["address"]] += r["sampled"]; fam[r["address"]][r["name"]] += r["sampled"]
FACT = {"0xca143ce32fe78f1f7019d7d551a6402fc5350c73": "PancakeSwap v2 factory (in repo code)", "0x0bfbcf9fa4f9c56b0f40a671ad40e0805a091865": "PancakeSwap v3 factory (label from memory, matches pool behaviour)",
        "0xdb1d10011ad0ff90774d0c6bb92e5c5c8b4461f7": "Uniswap v3 factory BSC (label from memory)", "0x8909dc15e40173ff4699343b6eb8132c65e18ec6": "Uniswap v2 factory BSC (label from memory)",
        "0x858e3312ed3a876947ea49d572a7c42de08af7ee": "Biswap factory (label from memory)", "0x0841bd0b734e4f5853f0dd8d7ea041c241fb0da6": "ApeSwap factory (label from memory)"}
SPEC = {"0x5c952063c7fc8610ffdb798152d69f0b9550762b": "four.meme TokenManager2 (curve)", "0xe2ce6ab80874fa9fa2aae65d277dd6b8e65c9de0": "Flap Portal (curve)",
        "0x28e2ea090877bf75740558f6bfb36a5ffee9e9df": "Uniswap v4 PoolManager (singleton)", "0xa0ffb9c1ce1fe56963b0321b32e7a0302114058b": "Pancake Infinity CLPoolManager (singleton, label from memory)",
        "0xc697d2898e0d09264376196696c51d7abbbaa4a9": "Pancake Infinity BinPoolManager (singleton, label from memory)"}
tot = sum(cnt.values()); rows = []; cum = 0
for a, c in cnt.most_common(50):
    r = res8.get(a, {}); f = r.get("factory")
    venue = SPEC.get(a) or (FACT.get(f) if f in FACT else (f"unlabeled factory {f}" if f else ("unresolved (not in c8 top-70)" if a not in res8 else "no factory()")))
    cum += c
    rows.append({"rank": len(rows) + 1, "address": a, "sampled": c, "day_est": c * K, "share": c / tot, "cum_share": cum / tot, "families": dict(fam[a]), "venue": venue, "pair": f'{r.get("sym0")}/{r.get("sym1")}' if r.get("token0") else None})
sw_contracts = len(cnt)
out = {"top50": rows, "swap_emitting_contracts_in_sample": sw_contracts, "singleton_managers_count_as_one": True}
# symbols of top tokens
def sym(t):
    try: r = rpc("eth_call", [{"to": t, "data": "0x95d89b41"}, "latest"], retries=2)
    except Exception: return None
    try: return bytes.fromhex(r[194:194 + 2 * int(r[130:194], 16)]).decode(errors="replace")
    except Exception: return None
out["top_token_symbols"] = [{"token": t["token"], "sym": sym(t["token"]), "day_est": t["day_est"]} for t in c9["top_tokens"][:10]]
json.dump(out, open(OUT + "/c12_top50.json", "w"), indent=1)
for r in rows: print(r["rank"], r["address"], r["sampled"], f'{r["share"]*100:.1f}%', r["venue"][:55], r["pair"])
print(out["top_token_symbols"], sw_contracts)
