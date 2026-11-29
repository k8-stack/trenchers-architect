"""R05 measurement: name v4 pools under several evidence rules. Read-only public RPC.

usage: sample.py targeted | random <lo_folder> <hi_folder>
"""
import json, random, sys

sys.path.insert(0, "/tmp/r05")
from rpc import rpc, CALLS

META = "/home/anand/TrenchersAI/architect/robinhood-schema-design/evidence/phase4/archive/meta.json"
SEL = json.load(open(META))["selection"]
ARCHIVE_END = 120_626_216
PM = "0x8366a39cc670b4001a1121b8f6a443a643e40951"
INIT = "0xdd466e674ea557f56295e2d0218a125ea4b4f0f6f3307b95f85e6110838d6438"

ARCH_ADDR = set(a.lower() for a in SEL["launchpad_addresses"]) | {SEL["pool_manager"].lower()}
ARCH_TOPIC = set(
    t.lower()
    for t in SEL["launchpad_topics"] + SEL["v3_topics"] + SEL["v2_topics"] + [SEL["transfer"]]
)

# registry_filter() of foldv3/backfill.rs (the parallel backfill's registry pass)
REG_TOPIC = {
    "0x8d4aad4953d0ca700d468f3753aa14432d1b35b43ec6409f051fb6aa43a89607",
    "0x0a44ef75df69c534f43cd6c1aa3ef8983065fe5fe79ef9e79f6494e6f258c259",
    "0xcdb72f157fd3666758a6ce201387ffb52038c7562e4fff352828da1096c4b6b4",
    "0x504e7f360b2e5fe33cbaaae4c593bc55305328341bf79009e43e0e3b7f699603",
    "0x3ceb902d3c555c21c3415b6aa839104b18e4825b2f8324011ff979089a507a8c",
    "0x6e4f47630b8745b8cacbd44f42a8a33e7eea7cc08ef22fc7630f4f385784ff7d",
    INIT,
    "0x783cca1c0412dd0d695e784568c96da2e9c22ff989357a2e8b1d9b2b4e6b7118",
    "0x0d3648bd0f6ba80134a33ba9275ac585d9d315f0ad8355cddefde31afa28d0e9",
}

# launchpads.rs, copied by hand from IDENTIFIERS (Hook rows) and V4_LAUNCHERS
HOOKS = {
    "0xe5e702641ea86f4ae6cc3cdaed2b886f976be044": "pons-v2",
    "0x9ef43bc1806458e9b9da3e89a5684d9dd8329acc": "stonklauncher",
    "0x0310cfebe1d7a69f2414f6595bbe9d17c5342acc": "o1-stock",
    "0x5daa88b65bd47199ec92d3cde01b56348e1270cc": "sentry",
    "0x16d1560630ce74af4478d9b8ad46548a092a2000": "pair",
    "0x75a54357d9c78a2db19004a5fdc76c50f9242aec": "letscash",
    "0x4eb1976978756bd56802d8162f2271844924e0cc": "lunch",
    "0x2380abf72c17aabab76480244759ac7e2932eecc": "bags",
    "0x6f02324d20cc679d0e585290caa6b16bacbc0f77": "bankr",
    "0x4e3468951d49f2eea976ed0d6e75ffcb44a9a544": "doppler",
    "0x745d717620052a97a22deee2e5eba59583f3e0cc": "klik",
    "0x037bf303462bb3cde80038a1945cd10af1ebdacc": "based-bid",
    "0xf667c59cd75ab1d7943fc8284edab51f3a76bfff": "coinbarrel",
    "0x4baf33510fcea58e827586b120f9085d326de044": "standard-reserve",
    "0x15e5e7206c661a1e881f5cd33a94eaf2328fa8cc": "pangea",
}
DOPPLER_HOOK = "0x4e3468951d49f2eea976ed0d6e75ffcb44a9a544"
LONG = "0x1eef016f22a943abc7dd11422edee9d235942104"
AIRLOCK = "0xeb7c034704ef8dcd2d32324c1545f62fb4ad0862"
CCA = "0xbf1ab81f7d534b2cc0da76fcf4d541322bb0e000"
POOLS_LAUNCHER = "0x0000ffffbe8efe702c8703ae3477ff5de3d319c0"
POOLS_FACTORY = "0x000000e200088d55c39a11f609e5f667729ad49b"
V4_LAUNCHERS = [
    (LONG, "long-xyz"),
    (AIRLOCK, "doppler"),
    ("0xd3f2cc1731b7fd17f28798835c2e02f0a1839a94", "clanker"),
    ("0x16cf6788b762ee8969744586ed16fc5705140dd7", "klik"),
    ("0x5bd1fbe78a78fe8236fa00cf48fbeba74ae34661", "letscash"),
    (CCA, "pools-cca"),
]
ZERO = "0x" + "00" * 20


def classify(hooks, fee, ts, emitters, to):
    """Port of launchpads::classify_v4_launch."""
    def in_tx(a):
        return to == a or a in emitters
    def long_ok():
        return in_tx(LONG) and sum(1 for e in emitters if e == AIRLOCK) == 1
    if hooks in HOOKS:
        if hooks == DOPPLER_HOOK and in_tx(LONG) and long_ok():
            return "long-xyz"
        return HOOKS[hooks]
    for addr, slug in V4_LAUNCHERS:
        if addr == LONG and not long_ok():
            continue
        if in_tx(addr):
            return slug
    hookless = hooks == ZERO
    if hookless and fee == 2500 and ts == 25 and in_tx(POOLS_LAUNCHER) and in_tx(POOLS_FACTORY):
        return "pools-instant"
    return "uniswap" if hookless else "unknown"


def word(data, i):
    return data[2 + 64 * i: 2 + 64 * (i + 1)]


def int24(w):
    v = int(w, 16) & 0xFFFFFF
    return v - (1 << 24) if v & 0x800000 else v


def get_logs(flt, a, b, out):
    """eth_getLogs over [a, b], halving the range on an error (10,000 log limit)."""
    f = dict(flt)
    f["fromBlock"], f["toBlock"] = hex(a), hex(b)
    r, e = rpc("eth_getLogs", [f])
    if r is not None:
        out.extend(r)
        return
    if a >= b:
        print("getLogs failed at", a, e, file=sys.stderr)
        return
    m = (a + b) // 2
    get_logs(flt, a, m, out)
    get_logs(flt, m + 1, b, out)


def study_tx(txh):
    rc, e = rpc("eth_getTransactionReceipt", [txh])
    if rc is None:
        return []
    to = (rc.get("to") or "").lower() or None
    logs = rc["logs"]
    all_em = [l["address"].lower() for l in logs]
    arch_em = [
        l["address"].lower()
        for l in logs
        if l["address"].lower() in ARCH_ADDR or (l["topics"] and l["topics"][0].lower() in ARCH_TOPIC)
    ]
    reg_em = [l["address"].lower() for l in logs if l["topics"] and l["topics"][0].lower() in REG_TOPIC]
    rows = []
    inits = [l for l in logs if l["address"].lower() == PM and l["topics"] and l["topics"][0].lower() == INIT]
    for l in inits:
        d = l["data"]
        fee = int(word(d, 0), 16) & 0xFFFFFF
        ts = int24(word(d, 1))
        hooks = "0x" + word(d, 2)[24:]
        rows.append({
            "tx": txh,
            "block": int(rc["blockNumber"], 16),
            "status": rc.get("status"),
            "to": to,
            "pool": l["topics"][1],
            "hooks": hooks, "fee": fee, "ts": ts,
            "n_init_in_tx": len(inits),
            "n_logs": len(logs), "n_arch_logs": len(arch_em),
            "airlock_logs": sum(1 for x in all_em if x == AIRLOCK),
            "ev_emit": sorted(set(all_em) & ({a for a, _ in V4_LAUNCHERS} | {POOLS_LAUNCHER, POOLS_FACTORY})),
            "full": classify(hooks, fee, ts, all_em, to),
            "hook_only": classify(hooks, fee, ts, [], None),
            "archive": classify(hooks, fee, ts, arch_em, to),
            "archive_no_to": classify(hooks, fee, ts, arch_em, None),
            "registry_pass": classify(hooks, fee, ts, reg_em, None),
        })
    return rows


def targeted():
    rnd = random.Random(505)
    folders = sorted(set(list(range(0, 121, 4)) + list(range(115, 121))))
    res = {}
    for addr in [LONG, AIRLOCK, POOLS_LAUNCHER, POOLS_FACTORY, CCA] + [a for a, _ in V4_LAUNCHERS[2:5]]:
        txs = {}
        per_folder = {}
        for f in folders:
            a, b = f * 1_000_000, min((f + 1) * 1_000_000, ARCHIVE_END) - 1
            logs = []
            get_logs({"address": addr}, a, b, logs)
            per_folder[f] = len(logs)
            for l in logs:
                txs[l["transactionHash"]] = int(l["blockNumber"], 16)
        pick = rnd.sample(sorted(txs), min(45, len(txs)))
        rows = []
        no_init = 0
        for t in pick:
            r = study_tx(t)
            if not r:
                no_init += 1
            rows.extend(r)
        res[addr] = {
            "logs_per_scanned_folder": per_folder,
            "txs_found": len(txs),
            "txs_sampled": len(pick),
            "sampled_txs_without_initialize": no_init,
            "rows": rows,
        }
        print(addr, "txs", len(txs), "sampled", len(pick), "no_init", no_init, "calls", CALLS[0], flush=True)
        json.dump(res, open("/tmp/r05/targeted.json", "w"))


def rand(lo, hi):
    out = {}
    for f in range(lo, hi):
        rnd = random.Random(9000 + f)
        top = min((f + 1) * 1_000_000, ARCHIVE_END)
        span = 3000
        a = rnd.randrange(f * 1_000_000, top - span)
        logs = []
        get_logs({"address": PM, "topics": [INIT]}, a, a + span - 1, logs)
        txs = sorted(set(l["transactionHash"] for l in logs))
        pick = rnd.sample(txs, min(12, len(txs)))
        rows = []
        for t in pick:
            rows.extend(study_tx(t))
        out[f] = {"from": a, "span": span, "init_logs": len(logs), "init_txs": len(txs), "sampled": len(pick), "rows": rows}
        print(f, a, len(logs), len(txs), len(pick), "calls", CALLS[0], flush=True)
        json.dump(out, open("/tmp/r05/random_%d_%d.json" % (lo, hi), "w"))


if __name__ == "__main__" and sys.argv[1] == "targeted":
    targeted()
elif __name__ == "__main__":
    rand(int(sys.argv[2]), int(sys.argv[3]))
