"""Census 4b: logs/tx per block at many heights (random blocks within +-50k), via eth_getBlockReceipts."""
import json, random, sys
from common import *
random.seed(7)
bt = json.load(open(OUT + "/c4_history_blocktime.json")); seg = bt["segments_1M"]
def bts(h):
    i = min(h // 1_000_000, len(seg) - 1); return seg[i]["avg_block_s"]
heights = [1_000_000, 5_000_000] + list(range(10_000_000, 135_000_001, 10_000_000)) + [135_400_000]
N = int(sys.argv[1]) if len(sys.argv) > 1 else 20
out = []
for h in heights:
    tx = lg = lgb = 0; ok = 0; tr = 0; swaps = 0; sizes = 0; gas = 0
    for _ in range(N):
        b = h + random.randrange(-50_000, 50_000) if h > 100_000 else h + random.randrange(0, 100_000)
        try: R = rpc("eth_getBlockReceipts", [hex(b)], retries=2)
        except Exception as e: continue
        if R is None: continue
        ok += 1; tx += len(R)
        for r in R:
            gas += int(r["gasUsed"], 16); lg += len(r["logs"])
            for l in r["logs"]:
                lgb += (len(l["data"]) - 2) // 2
                if l["topics"] and l["topics"][0] == "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef": tr += 1
                if l["topics"] and l["topics"][0] in ("0xd78ad95fa46c994b6551d0da85fc275fe613ce37657fb8d5e3d130840159d822", "0xc42079f94a6350d7e6235f29174924f928cc2ac818eb64fed8004e115fbcca67", "0x19b47279256b2a23a1665c810c8d55a1758940ee09377d4f8d26497a3577dc83"): swaps += 1
    if ok:
        bs = bts(h)
        out.append({"height": h, "blocks_sampled": ok, "block_s": bs, "blocks_per_day": 86400 / bs, "tx_per_block": tx / ok, "logs_per_block": lg / ok, "log_data_bytes_per_block": lgb / ok,
                    "transfer_logs_per_block": tr / ok, "swap_v2v3_logs_per_block": swaps / ok, "gas_per_block": gas / ok})
        print(out[-1], flush=True)
    else:
        out.append({"height": h, "blocks_sampled": 0}); print(h, "no receipts", flush=True)
json.dump(out, open(OUT + "/c4b_volume_by_height.json", "w"), indent=1)
