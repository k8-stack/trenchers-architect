#!/usr/bin/env python3
"""Records one small REAL sequence of pool events per market kind, with the contract's own
figure after every step, as a JSON fixture for the fold's unit tests (task T06d).

Usage:  make_fixture.py v2|v3|v4 <out.json>

A fixture is: the pool's real creation log, then "steps". A step is every event of the pool
in one block (in log order) and what the contract answered at the END of that block:
`getReserves` (v2), `liquidity()` and `slot0()` (v3), the PoolManager's storage words (v4).
The fold's test feeds the logs in and must arrive at exactly those figures.

Only pools the fold would register are used: created by the canonical factory (v2, v3) or
the PoolManager (v4), with exactly one side a verified quote asset (WETH, USDG, or native
ETH on v4), so the other side is the traded token. The sequence starts at a swap and must
hold at least two swaps, one liquidity addition and one removal that change the figure.

Read-only JSON-RPC against the public node.
"""
import json
import sys

import pool_check as pc

WETH = "0x0bd7d308f8e1639fab988df18a8011f41eacad73"
USDG = "0x5fc5360d0400a0fd4f2af552add042d716f1d168"
NATIVE = "0x" + "0" * 40
T_V2_SWAP = "0xd78ad95fa46c994b6551d0da85fc275fe613ce37657fb8d5e3d130840159d822"
T_V2_PAIR_CREATED = "0x0d3648bd0f6ba80134a33ba9275ac585d9d315f0ad8355cddefde31afa28d0e9"
T_V3_POOL_CREATED = "0x783cca1c0412dd0d695e784568c96da2e9c22ff989357a2e8b1d9b2b4e6b7118"
T_V4_INITIALIZE = "0xdd466e674ea557f56295e2d0218a125ea4b4f0f6f3307b95f85e6110838d6438"
MAX_LOGS = 30


def one_quote(c0, c1, native_ok=False):
    quotes = {WETH, USDG} | ({NATIVE} if native_ok else set())
    return (c0 in quotes) != (c1 in quotes)


def factory_of(addr, head):
    """`factory()` of a pair or pool, or None when the contract has no such function."""
    r = pc.rpc("eth_call", [{"to": addr, "data": "0xc45a0155"}, hex(head)])
    return None if "error" in r or len(r["result"]) < 42 else r["result"]


def note(*a):
    print(*a, file=sys.stderr)


def slim(log):
    return {"block": int(log["blockNumber"], 16), "log_index": int(log["logIndex"], 16),
            "tx_hash": log["transactionHash"], "address": log["address"],
            "topics": log["topics"], "data": log["data"]}


def creation_logs(flt):
    """Every log the filter matches, newest span first. The node allows 10,000,000 blocks per
    query when the filter names the emitter, so the chain is walked back in spans of that size."""
    hi = int(pc.result("eth_blockNumber", []), 16)
    out = []
    while hi >= 0:
        lo = max(0, hi - 9_999_999)
        r = pc.rpc("eth_getLogs", [dict(flt, fromBlock=hex(lo), toBlock=hex(hi))])
        if "error" in r:
            raise SystemExit(f"creation log: {r['error']}")
        out += r["result"]
        hi = lo - 1
    return out


def creation_log(flt, keep=lambda l: True):
    """The pool's creation log, searched over the whole chain (the filter names the emitter)."""
    hit = [l for l in creation_logs(flt) if keep(l)]
    return slim(hit[0]) if hit else None


def steps_of(logs, read, start_at):
    """Group the logs from `start_at` by block; read the contract at the end of each block."""
    out = []
    for l in logs:
        if pc.pos(l) < start_at:
            continue
        b = pc.pos(l)[0]
        if not out or out[-1]["block"] != b:
            out.append({"block": b, "logs": []})
        out[-1]["logs"].append(slim(l))
    for s in out:
        s["contract"] = read(s["block"])
        if s["contract"] is None:
            return None
    return out


def cl_fixture(kind):
    head = int(pc.result("eth_blockNumber", []), 16)
    lo = head - 2500
    if kind == "v3":
        recent = pc.get_logs({"topics": [[pc.T_V3_MINT, pc.T_V3_BURN]]}, lo, head)
        moving = [l for l in recent if pc.words(l["data"])[1 if l["topics"][0] == pc.T_V3_MINT else 0] > 0]
        cands = [a for a, _ in pc.count_by(moving, lambda l: l["address"])]
    else:
        recent = pc.get_logs({"address": pc.POOL_MANAGER, "topics": [pc.T_V4_MODIFY]}, lo, head)
        moving = [l for l in recent if pc.words(l["data"])[2] != 0]
        cands = [a for a, _ in pc.count_by(moving, lambda l: l["topics"][1])]
    for pool in cands:
        if kind == "v3":
            fac = factory_of(pool, head)
            if fac is None or fac[-40:] != pc.V3_FACTORY[2:]:
                continue
            c0 = "0x" + pc.call(pool, "0x0dfe1681", head)[-40:]
            c1 = "0x" + pc.call(pool, "0xd21220a7", head)[-40:]
            if not one_quote(c0, c1):
                continue
            logs = pc.get_logs({"address": pool, "topics": [[pc.T_V3_SWAP, pc.T_V3_MINT, pc.T_V3_BURN]]}, lo, head)
        else:
            logs = pc.get_logs({"address": pc.POOL_MANAGER, "topics": [[pc.T_V4_SWAP, pc.T_V4_MODIFY], pool]}, lo, head)
        logs.sort(key=pc.pos)
        events = []
        for l in logs:
            w = pc.words(l["data"])
            t = l["topics"]
            if t[0] in (pc.T_V3_SWAP, pc.T_V4_SWAP):
                events.append((pc.pos(l), "swap", {"sqrt": w[2], "liquidity": w[3], "tick": pc.signed(w[4])}))
            elif t[0] == pc.T_V3_MINT:
                events.append((pc.pos(l), "liq", {"lower": pc.signed(int(t[2], 16)), "upper": pc.signed(int(t[3], 16)), "delta": w[1]}))
            elif t[0] == pc.T_V3_BURN:
                events.append((pc.pos(l), "liq", {"lower": pc.signed(int(t[2], 16)), "upper": pc.signed(int(t[3], 16)), "delta": -w[0]}))
            else:
                events.append((pc.pos(l), "liq", {"lower": pc.signed(w[0]), "upper": pc.signed(w[1]), "delta": pc.signed(w[2])}))
        # The shortest run that starts at a swap and holds what the test needs.
        chosen = None
        for i, (p, k, _) in enumerate(events):
            if k != "swap":
                continue
            tick, swaps, added, removed = None, 0, 0, 0
            for j in range(i, min(len(events), i + MAX_LOGS)):
                _, kj, ej = events[j]
                if kj == "swap":
                    swaps += 1
                    tick = ej["tick"]
                elif ej["lower"] <= tick < ej["upper"]:
                    added += 1 if ej["delta"] > 0 else 0
                    removed += 1 if ej["delta"] < 0 else 0
                last_of_block = j + 1 == len(events) or events[j + 1][0][0] != events[j][0][0]
                if swaps >= 2 and added and removed and last_of_block:
                    chosen = (p, events[j][0])
                    break
            if chosen:
                break
        if not chosen:
            note(pool, "no run with two swaps, an addition and a removal in range")
            continue
        logs = [l for l in logs if chosen[0] <= pc.pos(l) <= chosen[1]]
        if kind == "v3":
            # Several fee tiers share the two tokens: keep the log that names this pool.
            created = creation_log({"address": pc.V3_FACTORY, "topics": [
                T_V3_POOL_CREATED, "0x" + "0" * 24 + c0[2:], "0x" + "0" * 24 + c1[2:]]},
                keep=lambda l: l["data"][-40:] == pool[2:])
            if created is None:
                note(pool, "creation log not found")
                continue

            def read(b, pool=pool):
                liq = pc.call(pool, "0x1a686502", b)
                s0 = pc.call(pool, "0x3850c7bd", b)
                if liq is None or s0 is None:
                    return None
                w = pc.words(s0)
                return {"liquidity": str(int(liq, 16)), "sqrt_price_x96": str(w[0]), "tick": pc.signed(w[1])}
        else:
            created = creation_log({"address": pc.POOL_MANAGER, "topics": [T_V4_INITIALIZE, pool]})
            if created is None:
                note(pool, "creation log not found")
                continue
            c0 = "0x" + created["topics"][2][-40:]
            c1 = "0x" + created["topics"][3][-40:]
            if not one_quote(c0, c1, native_ok=True):
                note(pool, "not exactly one verified quote side", c0, c1)
                continue
            base = int(pc.result("web3_sha3", [pool + "%064x" % 6]), 16)

            def read(b, base=base):
                s0 = pc.call(pc.POOL_MANAGER, "0x1e2eaeaf" + "%064x" % base, b)
                liq = pc.call(pc.POOL_MANAGER, "0x1e2eaeaf" + "%064x" % (base + 3), b)
                if s0 is None or liq is None:
                    return None
                w = int(s0, 16)
                return {"liquidity": str(int(liq, 16) & ((1 << 128) - 1)), "sqrt_price_x96": str(w & ((1 << 160) - 1)),
                        "tick": pc.signed((w >> 160) & 0xFFFFFF, 24)}
        steps = steps_of(logs, read, chosen[0])
        if steps is None:
            continue
        return {"kind": kind, "pool": pool, "currency0": c0, "currency1": c1, "created": created,
                "head_when_recorded": head, "steps": steps}
    raise SystemExit(f"no {kind} pool with a usable sequence in the last 2500 blocks; run again later")


def v2_fixture():
    # A mint, a burn and two swaps if any pair has them; else what the window offers.
    for need in ((1, 1, 2), (1, 0, 1), (0, 1, 1)):
        fx = v2_fixture_with(*need)
        if fx:
            return fx
    raise SystemExit("no v2 pair with a liquidity change and a swap in the last 2500 blocks; run again later")


def v2_fixture_with(n_mint, n_burn, n_swap):
    head = int(pc.result("eth_blockNumber", []), 16)
    lo = head - 2500
    recent = pc.get_logs({"topics": [[pc.T_V2_MINT, pc.T_V2_BURN]]}, lo, head)
    for pair, _ in pc.count_by(recent, lambda l: l["address"]):
        fac = factory_of(pair, head)
        if fac is None or fac[-40:] != pc.V2_FACTORY[2:]:
            continue
        c0 = "0x" + pc.call(pair, "0x0dfe1681", head)[-40:]
        c1 = "0x" + pc.call(pair, "0xd21220a7", head)[-40:]
        if not one_quote(c0, c1):
            continue
        logs = pc.get_logs({"address": pair, "topics": [[pc.T_V2_SYNC, pc.T_V2_MINT, pc.T_V2_BURN, T_V2_SWAP]]}, lo, head)
        logs.sort(key=pc.pos)
        kinds = [l["topics"][0] for l in logs]
        def enough(seen):
            return (seen.count(pc.T_V2_MINT) >= n_mint and seen.count(pc.T_V2_BURN) >= n_burn
                    and seen.count(T_V2_SWAP) >= n_swap)

        if not enough(kinds):
            note(pair, "mints", kinds.count(pc.T_V2_MINT), "burns", kinds.count(pc.T_V2_BURN), "swaps", kinds.count(T_V2_SWAP))
            continue
        # Start a few logs before the first liquidity change (at a block start), then the
        # shortest run that holds what is asked for, to a block end.
        first_liq = next(i for i, k in enumerate(kinds) if k in (pc.T_V2_MINT, pc.T_V2_BURN))
        start = max(0, first_liq - 6)
        while start > 0 and pc.pos(logs[start - 1])[0] == pc.pos(logs[start])[0]:
            start -= 1
        end = None
        for j in range(start, len(logs)):
            seen = kinds[start: j + 1]
            last_of_block = j + 1 == len(logs) or pc.pos(logs[j + 1])[0] != pc.pos(logs[j])[0]
            if enough(seen) and last_of_block:
                end = j
                break
        if end is None or end + 1 - start > MAX_LOGS:
            note(pair, "no short run", start, end)
            continue
        logs = logs[start: end + 1]
        created = creation_log({"address": pc.V2_FACTORY, "topics": [
            T_V2_PAIR_CREATED, "0x" + "0" * 24 + c0[2:], "0x" + "0" * 24 + c1[2:]]})
        if created is None:
            note(pair, "creation log not found")
            continue

        def read(b, pair=pair):
            res = pc.call(pair, "0x0902f1ac", b)
            if res is None:
                return None
            w = pc.words(res)
            return {"reserve0": str(w[0]), "reserve1": str(w[1])}

        steps = steps_of(logs, read, pc.pos(logs[0]))
        if steps is None:
            note(pair, "state pruned for a step")
            continue
        return {"kind": "v2", "pool": pair, "currency0": c0, "currency1": c1, "created": created,
                "head_when_recorded": head, "steps": steps}
    return None


if __name__ == "__main__":
    kind, out = sys.argv[1], sys.argv[2]
    fx = v2_fixture() if kind == "v2" else cl_fixture(kind)
    fx["source"] = "public RPC " + pc.RPC + ", evidence/phase4/liquidity-check/make_fixture.py"
    with open(out, "w") as f:
        json.dump(fx, f, indent=1)
        f.write("\n")
    n = sum(len(s["logs"]) for s in fx["steps"])
    print(f"{kind}: pool {fx['pool']} currencies {fx['currency0']} {fx['currency1']} steps {len(fx['steps'])} logs {n} -> {out}")
