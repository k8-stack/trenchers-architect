#!/usr/bin/env python3
"""T12 and T13: checks the fold's pool liquidity rules against the chain (Robinhood Chain, 4663).

Usage:  pool_check.py v2|v3|v4 [pools] [samples_per_pool]

What it does, per market kind. It replays, in Python and from logs only, the SAME rule the
fold applies (crates/st-indexerd-evm/src/foldv3), then asks the contract for its own figure at
the same block and compares. The tolerance is ZERO: every figure must be equal to the last digit.

  v2  rule: the pair's reserves are the two words of its last `Sync` event.
      contract: `getReserves()` of the pair at the sampled block.
  v3  rule: tracking starts at the first `Swap` seen (the event carries the pool's price,
      tick and in-range liquidity after the swap). After that a `Swap` replaces all three, and a
      `Mint` or `Burn` whose range holds the current tick (tickLower <= tick < tickUpper) adds
      or removes its `amount` from the in-range liquidity. Nothing else changes them.
      contract: `liquidity()` and `slot0()` of the pool at the sampled block.
  v4  rule: the same, with the PoolManager's `Swap` and `ModifyLiquidity` (signed delta) of
      one pool id.
      contract: the PoolManager's own storage through `extsload`: the pool's slot0 word
      (price and tick) and its liquidity word.

  For v3 and v4 the two "reserves" the fold stores are derived from the validated figures:
      reserve0 = floor(L * 2^96 / sqrtPriceX96), reserve1 = floor(L * sqrtPriceX96 / 2^96)
  These are the reserves of the constant-product pool that trades like this pool at the current
  price (the pool's VIRTUAL reserves). They are NOT the tokens the pool holds. For v3 the
  script prints both, so the difference is on record.

Sampling. The public node keeps contract state for only a few thousand blocks, so the sampled
blocks are in the last STATE_BACK blocks. Blocks whose last event of the pool is a liquidity
change in range are sampled first (they exercise the Mint/Burn path), then blocks ending on a
swap or a Sync, then the head block.

Read-only JSON-RPC against the public node. No key, no write.
"""
import json
import sys
import time
import urllib.error
import urllib.request

RPC = "https://rpc.mainnet.chain.robinhood.com"
V2_FACTORY = "0x8bceaa40b9acdfaedf85adf4ff01f5ad6517937f"
V3_FACTORY = "0x1f7d7550b1b028f7571e69a784071f0205fd2efa"
POOL_MANAGER = "0x8366a39cc670b4001a1121b8f6a443a643e40951"

T_V2_SYNC = "0x1c411e9a96e071241c2f21f7726b17ae89e3cab4c78be50e062b03a9fffbbad1"
T_V2_MINT = "0x4c209b5fc8ad50758f13e2e1088ba56a560dff690a1c6fef26394f4c03821c4f"
T_V2_BURN = "0xdccd412f0b1252819cb1fd330b93224ca42612892bb3f4f789976e6d81936496"
T_V3_SWAP = "0xc42079f94a6350d7e6235f29174924f928cc2ac818eb64fed8004e115fbcca67"
T_V3_MINT = "0x7a53080ba414158be7ec69b987b5fb7d07dee101fe85488f0853ae16239d0bde"
T_V3_BURN = "0x0c396cd989a39f4459b5fa1aed6a9a8dcdbc45908acfd67e028cd568da98982c"
T_V4_SWAP = "0x40e9cecb9f5f1f1c5b9c97dec2917b7ee92e57ba5563708daca94dd84ad7112f"
T_V4_MODIFY = "0xf208f4912782fd25c7f114ca3723a2d5dd6f3bcc3ac8db5af63baa85f711d5ec"

LOG_BACK = 9000     # blocks of logs replayed per pool
STATE_BACK = 3000   # blocks in which the node still answers eth_call
Q96 = 1 << 96


def rpc(method, params):
    """One JSON-RPC call. Returns the whole answer (result or error)."""
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    for attempt in range(10):
        try:
            req = urllib.request.Request(
                RPC, body, {"content-type": "application/json", "user-agent": "curl/8.5.0"})
            out = json.load(urllib.request.urlopen(req, timeout=60))
            time.sleep(0.12)
            return out
        except urllib.error.HTTPError as e:
            if e.code not in (429, 502, 503):
                raise
            time.sleep(1.5 * (attempt + 1))
        except (urllib.error.URLError, TimeoutError):
            time.sleep(1.5 * (attempt + 1))
    raise SystemExit(f"{method}: the node kept refusing")


def result(method, params):
    r = rpc(method, params)
    if "error" in r:
        raise SystemExit(f"{method}: {r['error']}")
    return r["result"]


def get_logs(flt, lo, hi):
    """Logs of [lo, hi], split when the node says the answer is too large."""
    r = rpc("eth_getLogs", [dict(flt, fromBlock=hex(lo), toBlock=hex(hi))])
    if "error" not in r:
        return r["result"]
    if lo >= hi:
        raise SystemExit(f"eth_getLogs: {r['error']}")
    mid = (lo + hi) // 2
    return get_logs(flt, lo, mid) + get_logs(flt, mid + 1, hi)


def call(to, data, block):
    """eth_call at a block. None when the node no longer has that block's state."""
    r = rpc("eth_call", [{"to": to, "data": data}, hex(block)])
    if "error" in r:
        if "historical state" in r["error"].get("message", ""):
            return None
        raise SystemExit(f"eth_call {to} {data[:10]}: {r['error']}")
    return r["result"]


def words(hexdata):
    h = hexdata[2:]
    return [int(h[i:i + 64], 16) for i in range(0, len(h), 64)]


def signed(v, bits=256):
    return v - (1 << bits) if v >> (bits - 1) else v


def pos(log):
    return (int(log["blockNumber"], 16), int(log["logIndex"], 16))


def count_by(logs, key):
    c = {}
    for l in logs:
        k = key(l)
        c[k] = c.get(k, 0) + 1
    return sorted(c.items(), key=lambda x: -x[1])


def pick_blocks(first, then, head, n):
    """Up to n sample blocks: `first` spread evenly, filled from `then`, and the head."""
    out = []
    for src in (sorted(set(first)), sorted(set(then))):
        room = n - 1 - len(out)
        src = [b for b in src if b not in out]
        if room <= 0 or not src:
            continue
        if len(src) <= room:
            out += src
        else:
            step = len(src) / room
            out += [src[int(i * step)] for i in range(room)]
    return sorted(set(out + [head]))


# ---------------------------------------------------------------- v2

def check_v2(n_pools, n_samples):
    head = int(result("eth_blockNumber", []), 16)
    state_from = head - STATE_BACK
    print(f"kind v2  head {head}  state window {state_from}..{head}  log window {head - LOG_BACK}..{head}")
    recent = get_logs({"topics": [[T_V2_SYNC, T_V2_MINT, T_V2_BURN]]}, state_from, head)
    busy = [a for a, _ in count_by([l for l in recent if l["topics"][0] == T_V2_SYNC], lambda l: l["address"])]
    liq = [a for a, _ in count_by([l for l in recent if l["topics"][0] != T_V2_SYNC], lambda l: l["address"])]
    # Pairs with a mint or a burn in the window first, then the busiest.
    cands = []
    for a in liq[: n_pools // 2] + busy:
        if a not in cands:
            cands.append(a)
    done = fails = total = 0
    for pair in cands:
        if done >= n_pools:
            break
        fac = call(pair, "0xc45a0155", head)
        if fac is None or fac[-40:] != V2_FACTORY[2:]:
            print(f"pair {pair}: not from the canonical v2 factory, skipped (the fold ignores it too)")
            continue
        t0 = "0x" + call(pair, "0x0dfe1681", head)[-40:]
        t1 = "0x" + call(pair, "0xd21220a7", head)[-40:]
        logs = get_logs({"address": pair, "topics": [[T_V2_SYNC, T_V2_MINT, T_V2_BURN]]}, head - LOG_BACK, head)
        logs.sort(key=pos)
        syncs = [l for l in logs if l["topics"][0] == T_V2_SYNC]
        mints = sum(1 for l in logs if l["topics"][0] == T_V2_MINT)
        burns = sum(1 for l in logs if l["topics"][0] == T_V2_BURN)
        if not syncs:
            continue
        liq_blocks = [pos(l)[0] for l in logs if l["topics"][0] != T_V2_SYNC and pos(l)[0] >= state_from]
        sync_blocks = [pos(l)[0] for l in syncs if pos(l)[0] >= state_from]
        blocks = [b for b in pick_blocks(liq_blocks, sync_blocks, head, n_samples) if b >= pos(syncs[0])[0]]
        print(f"pair {pair} token0 {t0} token1 {t1}  syncs {len(syncs)} mints {mints} burns {burns} in the log window")
        ok_pool = 0
        for b in blocks:
            last = [l for l in syncs if pos(l)[0] <= b][-1]
            want = tuple(words(last["data"])[:2])
            res = call(pair, "0x0902f1ac", b)
            if res is None:
                print(f"  block {b}: state pruned by the node, not compared")
                continue
            got = tuple(words(res)[:2])
            same = got == want
            total += 1
            fails += 0 if same else 1
            ok_pool += 1 if same else 0
            print(f"  block {b} sync@{pos(last)} stored ({want[0]}, {want[1]}) contract ({got[0]}, {got[1]}) "
                  f"diff ({got[0] - want[0]}, {got[1] - want[1]}) {'OK' if same else 'MISMATCH'}")
        print(f"  pair result: {ok_pool} of {len(blocks)} sampled blocks equal")
        done += 1
    print(f"SUMMARY v2: pools {done}, comparisons {total}, mismatches {fails}, tolerance 0 "
          f"=> {'PASS' if done >= 5 and total and not fails else 'FAIL'}")


# ---------------------------------------------------------------- v3 and v4

def replay(events, upto):
    """The fold's rule. events: sorted (pos, kind, payload). Returns (L, sqrtP, tick, n_liq)
    after every event at or before block `upto`, or None when no swap has been seen yet.
    n_liq counts the in-range liquidity changes applied since the last swap."""
    st = None
    n_liq = 0
    for p, kind, e in events:
        if p[0] > upto:
            break
        if kind == "swap":
            st = [e["liquidity"], e["sqrt"], e["tick"]]
            n_liq = 0
        elif st is not None and e["lower"] <= st[2] < e["upper"]:
            st[0] += e["delta"]
            n_liq += 1
    return None if st is None else (st[0], st[1], st[2], n_liq)


def sample_blocks(events, state_from, head, n):
    """Blocks whose last event of the pool is an in-range liquidity change, then the rest."""
    last_kind = {}
    st = None
    for p, kind, e in events:
        if kind == "swap":
            st = e["tick"]
            last_kind[p[0]] = "swap"
        elif st is not None:
            last_kind[p[0]] = "liq" if e["lower"] <= st < e["upper"] else "liq_out"
    liq = [b for b, k in last_kind.items() if k == "liq" and b >= state_from]
    rest = [b for b, k in last_kind.items() if k != "liq" and b >= state_from]
    return pick_blocks(liq, rest, head, n)


def virtual_reserves(liq, sqrt):
    return (liq * Q96 // sqrt, liq * sqrt // Q96) if sqrt else (0, 0)


def compare_cl(name, events, blocks, read_contract, counters):
    ok_pool = 0
    for b in blocks:
        want = replay(events, b)
        if want is None:
            continue
        got = read_contract(b)
        if got is None:
            print(f"  block {b}: state pruned by the node, not compared")
            continue
        same = got == want[:3]
        counters["total"] += 1
        counters["fails"] += 0 if same else 1
        counters["after_liq"] += 1 if want[3] else 0
        counters["after_liq_fails"] += 1 if (want[3] and not same) else 0
        ok_pool += 1 if same else 0
        r0, r1 = virtual_reserves(want[0], want[1])
        print(f"  block {b} liq-changes-since-swap {want[3]} stored L {want[0]} sqrtP {want[1]} tick {want[2]} | "
              f"contract L {got[0]} sqrtP {got[1]} tick {got[2]} | diff L {got[0] - want[0]} "
              f"{'OK' if same else 'MISMATCH'} | virtual reserves ({r0}, {r1})")
    print(f"  {name} result: {ok_pool} sampled blocks equal")


def summary(kind, done, c):
    passed = done >= 5 and c["total"] and not c["fails"] and c["after_liq"] > 0
    print(f"SUMMARY {kind}: pools {done}, comparisons {c['total']}, mismatches {c['fails']}, "
          f"comparisons taken after an in-range liquidity change {c['after_liq']} "
          f"(mismatches {c['after_liq_fails']}), tolerance 0 => {'PASS' if passed else 'FAIL'}")


def check_v3(n_pools, n_samples):
    head = int(result("eth_blockNumber", []), 16)
    state_from = head - STATE_BACK
    print(f"kind v3  head {head}  state window {state_from}..{head}  log window {head - LOG_BACK}..{head}")
    recent = get_logs({"topics": [[T_V3_MINT, T_V3_BURN]]}, state_from, head)
    # A burn of amount 0 is only a fee poke: rank pools by burns and mints that move liquidity.
    moving = [l for l in recent if words(l["data"])[1 if l["topics"][0] == T_V3_MINT else 0] > 0]
    cands = [a for a, _ in count_by(moving, lambda l: l["address"])]
    c = {"total": 0, "fails": 0, "after_liq": 0, "after_liq_fails": 0}
    done = 0
    for pool in cands:
        if done >= n_pools:
            break
        fac = call(pool, "0xc45a0155", head)
        if fac is None or fac[-40:] != V3_FACTORY[2:]:
            print(f"pool {pool}: not from the canonical v3 factory, skipped (the fold ignores it too)")
            continue
        logs = get_logs({"address": pool, "topics": [[T_V3_SWAP, T_V3_MINT, T_V3_BURN]]}, head - LOG_BACK, head)
        events = []
        for l in sorted(logs, key=pos):
            w = words(l["data"])
            t = l["topics"]
            if t[0] == T_V3_SWAP:
                events.append((pos(l), "swap", {"sqrt": w[2], "liquidity": w[3], "tick": signed(w[4])}))
            elif t[0] == T_V3_MINT:
                events.append((pos(l), "liq", {"lower": signed(int(t[2], 16)), "upper": signed(int(t[3], 16)), "delta": w[1]}))
            else:
                events.append((pos(l), "liq", {"lower": signed(int(t[2], 16)), "upper": signed(int(t[3], 16)), "delta": -w[0]}))
        n_swap = sum(1 for e in events if e[1] == "swap")
        if not n_swap:
            continue
        t0 = "0x" + call(pool, "0x0dfe1681", head)[-40:]
        t1 = "0x" + call(pool, "0xd21220a7", head)[-40:]
        print(f"pool {pool} token0 {t0} token1 {t1}  swaps {n_swap} mints+burns {len(events) - n_swap} in the log window")

        def read(b, pool=pool):
            liq = call(pool, "0x1a686502", b)
            s0 = call(pool, "0x3850c7bd", b)
            if liq is None or s0 is None:
                return None
            w = words(s0)
            return (int(liq, 16), w[0], signed(w[1]))

        compare_cl("pool", events, sample_blocks(events, state_from, head, n_samples), read, c)
        # For the record: the virtual reserves against the tokens the pool really holds, at the head.
        fin = replay(events, head)
        r0, r1 = virtual_reserves(fin[0], fin[1])
        b0 = int(call(t0, "0x70a08231" + "0" * 24 + pool[2:], head), 16)
        b1 = int(call(t1, "0x70a08231" + "0" * 24 + pool[2:], head), 16)
        print(f"  at head: virtual reserves ({r0}, {r1})  token balances held by the pool ({b0}, {b1})  "
              f"ratio virtual/held ({r0 / b0 if b0 else float('nan'):.4g}, {r1 / b1 if b1 else float('nan'):.4g})")
        done += 1
    summary("v3", done, c)


def check_v4(n_pools, n_samples):
    head = int(result("eth_blockNumber", []), 16)
    state_from = head - STATE_BACK
    print(f"kind v4  head {head}  state window {state_from}..{head}  log window {head - LOG_BACK}..{head}")
    print(f"pool manager {POOL_MANAGER}")
    recent = get_logs({"address": POOL_MANAGER, "topics": [T_V4_MODIFY]}, state_from, head)
    moving = [l for l in recent if words(l["data"])[2] != 0]
    cands = [a for a, _ in count_by(moving, lambda l: l["topics"][1])]
    c = {"total": 0, "fails": 0, "after_liq": 0, "after_liq_fails": 0}
    done = 0
    for pid in cands:
        if done >= n_pools:
            break
        logs = get_logs({"address": POOL_MANAGER, "topics": [[T_V4_SWAP, T_V4_MODIFY], pid]}, head - LOG_BACK, head)
        events = []
        for l in sorted(logs, key=pos):
            w = words(l["data"])
            if l["topics"][0] == T_V4_SWAP:
                events.append((pos(l), "swap", {"sqrt": w[2], "liquidity": w[3], "tick": signed(w[4])}))
            else:
                events.append((pos(l), "liq", {"lower": signed(w[0]), "upper": signed(w[1]), "delta": signed(w[2])}))
        n_swap = sum(1 for e in events if e[1] == "swap")
        if not n_swap:
            continue
        # The pool's state in the PoolManager: mapping `_pools` at slot 6, so the pool's first
        # word (slot0) is at keccak256(poolId . 6) and its liquidity three words on.
        base = int(result("web3_sha3", [pid + "%064x" % 6]), 16)
        print(f"pool id {pid}  swaps {n_swap} liquidity changes {len(events) - n_swap} in the log window")

        def read(b, base=base):
            s0 = call(POOL_MANAGER, "0x1e2eaeaf" + "%064x" % base, b)
            liq = call(POOL_MANAGER, "0x1e2eaeaf" + "%064x" % (base + 3), b)
            if s0 is None or liq is None:
                return None
            w = int(s0, 16)
            return (int(liq, 16) & ((1 << 128) - 1), w & ((1 << 160) - 1), signed((w >> 160) & 0xFFFFFF, 24))

        compare_cl("pool", events, sample_blocks(events, state_from, head, n_samples), read, c)
        done += 1
    summary("v4", done, c)


if __name__ == "__main__":
    kind = sys.argv[1] if len(sys.argv) > 1 else ""
    pools = int(sys.argv[2]) if len(sys.argv) > 2 else 6
    samples = int(sys.argv[3]) if len(sys.argv) > 3 else 6
    print(f"pool_check.py {kind} {pools} {samples}  started {time.strftime('%Y-%m-%d %H:%M:%S UTC', time.gmtime())}  rpc {RPC}")
    {"v2": check_v2, "v3": check_v3, "v4": check_v4}.get(kind, lambda *_: sys.exit(__doc__))(pools, samples)
