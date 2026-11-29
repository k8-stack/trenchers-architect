"""Count every log of three Pools contracts over the archive range, by topic0. Read-only."""
import collections, json, sys

sys.path.insert(0, "/tmp/r05")
from rpc import rpc, CALLS
from sample import get_logs  # noqa: E402  (sample.py runs nothing when argv[1] is 'none')

ARCHIVE_END = 120_626_216
out = {}
for addr in [
    "0x000000e200088d55c39a11f609e5f667729ad49b",
    "0x0000ffffbe8efe702c8703ae3477ff5de3d319c0",
    "0xbf1ab81f7d534b2cc0da76fcf4d541322bb0e000",
]:
    c = collections.Counter()
    txs = set()
    first = last = None
    for f in range(0, 121):
        a, b = f * 1_000_000, min((f + 1) * 1_000_000, ARCHIVE_END) - 1
        logs = []
        get_logs({"address": addr}, a, b, logs)
        for l in logs:
            c[l["topics"][0] if l["topics"] else "none"] += 1
            txs.add(l["transactionHash"])
            bn = int(l["blockNumber"], 16)
            first = bn if first is None else min(first, bn)
            last = bn if last is None else max(last, bn)
    out[addr] = {"by_topic": dict(c), "txs": len(txs), "first_block": first, "last_block": last}
    print(addr, out[addr], "calls", CALLS[0], flush=True)
json.dump(out, open("/tmp/r05/census.json", "w"))
