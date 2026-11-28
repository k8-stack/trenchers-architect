"""Census 3: stratified sample of one UTC day via eth_getBlockReceipts.
24 windows (one per hour, random offset inside the hour), each ~60 s of consecutive blocks.
Collects: txs, logs, per-topic0 counts, swap-ish events (compact jsonl), per-block stats, columnar dump for compression test.
Usage: c3_sample.py [shard nshards] (reads OUT/c1_blockrate.json). Resumable: skips windows already done."""
import json, os, random, struct, sys, time, collections
from common import *
c1 = json.load(open(OUT + "/c1_blockrate.json")); day = c1["day"]
S, E = day["start_block"], day["end_block_excl"]; BPS = (E - S) / 86400.0
WIN = int(60 * BPS)           # blocks per 1-minute window
random.seed(56)
wins = []
for h in range(24):
    lo = S + int(h * 3600 * BPS); hi = S + int((h + 1) * 3600 * BPS) - WIN
    wins.append(lo + random.randrange(0, hi - lo))
os.makedirs(OUT + "/win", exist_ok=True)
FULLTX_PER_WIN = 8
SW = {"0xd78ad95fa46c994b6551d0da85fc275fe613ce37657fb8d5e3d130840159d822", "0xc42079f94a6350d7e6235f29174924f928cc2ac818eb64fed8004e115fbcca67",
      "0x19b47279256b2a23a1665c810c8d55a1758940ee09377d4f8d26497a3577dc83", "0x40e9cecb9f5f1f1c5b9c97dec2917b7ee92e57ba5563708daca94dd84ad7112f"}
sw = {topic("Swap(address,address,int256,int256,uint160,uint128,int24)"), topic("Swap(address,uint256,uint256,uint256,uint256,address)"),
      topic("Swap(address,address,int256,int256,uint160,uint128,int24,uint128,uint128)"), topic("Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)"),
      topic("Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24,uint16)"),
      "0x7db52723a3b2cdd6164364b3b766e65e540d7be48ffa89582956d8eaebe62942", "0x0a5575b3648bae2210cee56bf33254cc1ddfbc7bf637c0af2ac18b14fb1bae19",
      "0xa800a2038683844fac66747f771bfdfae862eb28b16bcfa387afa9fbacce8ff7", "0x03a4693e592f5e75dc7c136acb39b146d2b4966c0e509c34f362dee02b3b861a",
      "0x396d5e902b675b032348d3d2e9517ee8f0c4a926603fbc075d3d282ff00cad20", "0x504e7f360b2e5fe33cbaaae4c593bc55305328341bf79009e43e0e3b7f699603"}
sw |= SW

MGR = {"0x28e2ea090877bf75740558f6bfb36a5ffee9e9df", "0xa0ffb9c1ce1fe56963b0321b32e7a0302114058b", "0xc697d2898e0d09264376196696c51d7abbbaa4a9"}  # v4 PM, Infinity CL, Infinity Bin (last two from memory, verified in analysis)
XFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
SHARD, NSH = (int(sys.argv[1]), int(sys.argv[2])) if len(sys.argv) > 2 else (0, 1)
for wi, w0 in enumerate(wins):
    if wi % NSH != SHARD: continue
    fn = f"{OUT}/win/w{wi:02d}.json"
    if os.path.exists(fn): continue
    st = {"w": wi, "start": w0, "blocks": WIN, "tx": 0, "failed": 0, "logs": 0, "topic0": collections.Counter(), "topic_cnt_transfer3": 0, "transfer4": 0,
          "log_data_bytes": 0, "log_topics": 0, "per_block": [], "swaps": [], "rcpt_json_bytes": 0, "full_tx": [], "swap_tx_transfers": []}
    cols = {k: bytearray() for k in ["lg_block", "lg_txi", "lg_li", "lg_addr", "lg_t0", "lg_t1", "lg_t2", "lg_t3", "lg_data", "lg_dlen",
                                     "tx_block", "tx_idx", "tx_hash", "tx_from", "tx_to", "tx_gas", "tx_price", "tx_status", "tx_type"]}
    first_ts = last_ts = None
    for b in range(w0, w0 + WIN):
        R = rpc("eth_getBlockReceipts", [hex(b)])
        nl = 0
        for r in R:
            ti = hx(r["transactionIndex"]); st["tx"] += 1; ok = r["status"] == "0x1"; st["failed"] += (not ok)
            cols["tx_block"] += struct.pack("<I", b); cols["tx_idx"] += struct.pack("<H", ti)
            cols["tx_hash"] += bytes.fromhex(r["transactionHash"][2:]); cols["tx_from"] += bytes.fromhex(r["from"][2:])
            cols["tx_to"] += bytes.fromhex(r["to"][2:]) if r.get("to") else b"\0" * 20
            cols["tx_gas"] += struct.pack("<I", hx(r["gasUsed"])); cols["tx_price"] += struct.pack("<Q", hx(r.get("effectiveGasPrice", "0x0")))
            cols["tx_status"] += bytes([ok]); cols["tx_type"] += bytes([hx(r["type"])])
            has_sw = any(l["topics"] and l["topics"][0] in sw for l in r["logs"])
            for lg in r["logs"]:
                if has_sw and lg["topics"] and lg["topics"][0] == XFER and len(lg["topics"]) == 3:
                    st["swap_tx_transfers"].append((b, ti, lg["address"], lg["topics"][1][-40:], lg["topics"][2][-40:]))
                nl += 1; tps = lg["topics"]; t0 = tps[0] if tps else "none"
                st["topic0"][t0] += 1; st["log_topics"] += len(tps)
                d = bytes.fromhex(lg["data"][2:]); st["log_data_bytes"] += len(d)
                if t0 == "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef":
                    if len(tps) == 3: st["topic_cnt_transfer3"] += 1
                    elif len(tps) == 4: st["transfer4"] += 1
                cols["lg_block"] += struct.pack("<I", b); cols["lg_txi"] += struct.pack("<H", ti); cols["lg_li"] += struct.pack("<H", hx(lg["logIndex"]) & 0xffff)
                cols["lg_addr"] += bytes.fromhex(lg["address"][2:])
                for k in range(4):
                    cols[f"lg_t{k}"] += bytes.fromhex(tps[k][2:]) if k < len(tps) else b"\0" * 32
                cols["lg_data"] += d; cols["lg_dlen"] += struct.pack("<H", min(len(d), 65535))
                st["swaps"].append((b, ti, hx(lg["logIndex"]), lg["address"], t0, r["from"], r.get("to"), tps[1] if len(tps) > 1 else None, tps[2] if len(tps) > 2 else None, tps[3] if len(tps) > 3 else None, lg["data"][:2 + 64 * 2]))
        st["logs"] += nl; st["per_block"].append((b, len(R), nl))
    # timestamps of window ends, and 8 full-tx blocks
    st["ts_first"] = hx(rpc("eth_getBlockByNumber", [hex(w0), False])["timestamp"]); st["ts_last"] = hx(rpc("eth_getBlockByNumber", [hex(w0 + WIN - 1), False])["timestamp"])
    for b in range(w0, w0 + FULLTX_PER_WIN):
        B = rpc("eth_getBlockByNumber", [hex(b), True])
        for t in B["transactions"]:
            st["full_tx"].append({"block": b, "idx": hx(t["transactionIndex"]), "value_nonzero": t["value"] != "0x0", "nonce": hx(t["nonce"]), "input_len": (len(t["input"]) - 2) // 2, "sighash": t["input"][:10] if len(t["input"]) >= 10 else None, "gas": hx(t["gas"]), "to_null": t.get("to") is None})
        st["block_hdr"] = {"gasUsed": hx(B["gasUsed"]), "gasLimit": hx(B["gasLimit"]), "size": hx(B["size"]), "miner": B["miner"], "difficulty": hx(B["difficulty"])}
    # keep only swap-ish rows later: store everything compactly but drop non-swap rows with None filter at analysis; here keep all topic counts + candidate rows
    st["swaps"] = [x for x in st["swaps"] if x[4] in sw or x[3].lower() in MGR]
    # compression test of columns (zstd -3 per column, raw size alongside)
    import subprocess
    comp = {}
    for k, v in cols.items():
        raw = bytes(v); z = subprocess.run(["zstd", "-3", "-q", "-c"], input=raw, capture_output=True).stdout
        comp[k] = [len(raw), len(z)]
    st["cols"] = comp; st["topic0"] = dict(st["topic0"])
    json.dump(st, open(fn + ".tmp", "w")); os.rename(fn + ".tmp", fn)
    print("window", wi, "start", w0, "tx", st["tx"], "logs", st["logs"], "calls", calls_made(), flush=True)
