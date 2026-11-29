# Bulk token metadata for BNB: decimals(), name(), symbol(), totalSupply() of every registered
# token with no token_meta row, 4 calls per token packed into Multicall3 aggregate3 (allowFailure).
# Writes the row the enrichment worker writes for a non-Pons token whose four calls answered
# (enrich_state settled, complete 1); a token with any call failed or undecodable is NOT written,
# so the worker still owns it. Decoding mirrors http_rpc.rs decode_erc20_string + sanitize_metadata.
# Env: RPC_URLS, CH_URL, CH_USER, CH_PASSWORD, DB, SHARD k/n, THREADS, PER_CALL.
import concurrent.futures as cf
import itertools
import json
import os
import random
import threading
import time
import urllib.parse
import urllib.request

from eth_abi import decode as abi_decode, encode as abi_encode

RPCS = [u for u in os.environ["RPC_URLS"].split(",") if u]
CH, DB = os.environ["CH_URL"].rstrip("/"), os.environ.get("DB", "bnb")
AUTH = (os.environ["CH_USER"], os.environ["CH_PASSWORD"])
K, N = map(int, os.environ.get("SHARD", "0/1").split("/"))
THREADS, PER_CALL = int(os.environ.get("THREADS", "24")), int(os.environ.get("PER_CALL", "100"))
MULTICALL3 = "0xcA11bde05977b3631167028862bE2a173976CA11"
SEL = {"decimals": "313ce567", "name": "06fdde03", "symbol": "95d89b41", "supply": "18160ddd"}
ORDER = ["decimals", "name", "symbol", "supply"]
MAX_CHARS = 64
rr = itertools.count()


def rpc(method, params):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    err = None
    for attempt in range(8):
        url = RPCS[next(rr) % len(RPCS)]
        try:
            x = json.load(urllib.request.urlopen(urllib.request.Request(url, body, {"content-type": "application/json"}), timeout=60))
            if x.get("result") is not None:
                return x["result"]
            err = x.get("error")
        except Exception as e:  # never print the URL: it carries the key
            err = type(e).__name__
        time.sleep(min(30, 0.5 * 2 ** attempt) + random.random())
    raise RuntimeError(f"{method} failed: {err}")


def ch(sql, data=None):
    q = {"user": AUTH[0], "password": AUTH[1]}
    if data is None:
        req = urllib.request.Request(f"{CH}/?{urllib.parse.urlencode(q)}", sql.encode())
    else:
        q["query"] = sql
        req = urllib.request.Request(f"{CH}/?{urllib.parse.urlencode(q)}", data)
    last = None
    for attempt in range(6):
        try:
            return urllib.request.urlopen(req, timeout=900).read().decode()
        except Exception as e:
            last = e
            time.sleep(2 ** attempt)
    raise RuntimeError(f"clickhouse: {last}")


BAD = set(range(0x200B, 0x2010)) | set(range(0x202A, 0x202F)) | set(range(0x2066, 0x206A)) | {0xFEFF}


def is_control(c):  # Rust char::is_control = Unicode general category Cc
    o = ord(c)
    return o < 0x20 or 0x7F <= o <= 0x9F


def sanitize(s):
    stripped = "".join(c for c in s if not is_control(c) and ord(c) not in BAD)
    t = stripped[:MAX_CHARS].strip()
    return t or None


def dec_string(b):
    try:
        if len(b) == 32:
            end = b.find(b"\0")
            s = b[: end if end >= 0 else 32].decode("utf-8")
        else:
            if len(b) < 64:
                return None
            n = int.from_bytes(b[60:64], "big")
            end = min(64 + n, len(b))
            if n == 0 or 64 >= end:
                return None
            s = b[64:end].decode("utf-8")
    except UnicodeDecodeError:
        return None
    return sanitize(s)


def dec_uint(b, bits):
    if len(b) < 32:
        return None
    v = int.from_bytes(b[:32], "big")
    return v if v < (1 << bits) else None


def batch(tokens):
    calls = [(bytes.fromhex(t), True, bytes.fromhex(SEL[k])) for t, _, _ in tokens for k in ORDER]
    data = "0x82ad56cb" + abi_encode(["(address,bool,bytes)[]"], [calls]).hex()
    res = rpc("eth_call", [{"to": MULTICALL3, "data": data}, "latest"])
    (out,) = abi_decode(["(bool,bytes)[]"], bytes.fromhex(res[2:]))
    rows, now = [], int(time.time() * 1000)
    for i, (tok, lb, li) in enumerate(tokens):
        r = out[4 * i: 4 * i + 4]
        if not all(ok for ok, _ in r):
            continue
        d, nm, sy, su = dec_uint(r[0][1], 8), dec_string(r[1][1]), dec_string(r[2][1]), dec_uint(r[3][1], 256)
        if d is None or nm is None or sy is None or su is None:
            continue
        rows.append({"token": tok, "decimals": d, "name": nm, "symbol": sy, "supply": str(su),
                     "ver": now, "lb": lb, "li": li})
    return rows


STRUCT = "token String, decimals UInt8, name String, symbol String, supply String, ver UInt64, lb UInt64, li UInt32"
INSERT = (f"INSERT INTO {DB}.token_meta (token, decimals, decimals_known, name, symbol, total_supply_raw, supply_known, "
          f"image_uri, image_key, description, socials, curve_virtual_quote_raw, curve_initial_token_raw, "
          f"curve_reserves_known, complete, ver, enrich_state, enrich_attempts, enrich_next_try_at, launch_block, launch_log_index) "
          f"SELECT unhex(token), decimals, 1, name, symbol, toUInt256(supply), 1, '', '', '', [], 0, 0, 0, 1, ver, 'settled', 0, 0, lb, li "
          f"FROM input('{STRUCT}') FORMAT JSONEachRow")
lock = threading.Lock()
st = {"done": 0, "written": 0, "t0": time.time()}


def work(chunk):
    rows = batch(chunk)
    if rows:
        ch(INSERT, "\n".join(json.dumps(r) for r in rows).encode())
    with lock:
        st["done"] += len(chunk)
        st["written"] += len(rows)
        if st["done"] % (PER_CALL * 50) < PER_CALL:
            el = time.time() - st["t0"]
            print(f"done={st['done']} written={st['written']} rate={st['done']/el:.0f} tok/s", flush=True)


def main():
    out = ch(f"SELECT hex(token), launch_block, launch_log_index FROM {DB}.tokens FINAL "
             f"WHERE cityHash64(token) % {N} = {K} AND token NOT IN (SELECT token FROM {DB}.token_meta) "
             f"ORDER BY launch_block DESC FORMAT TSV")
    todo = [(a.lower(), int(b), int(c)) for a, b, c in (l.split("\t") for l in out.split("\n") if l)]
    print(f"shard {K}/{N}: {len(todo)} tokens without metadata", flush=True)
    chunks = [todo[i:i + PER_CALL] for i in range(0, len(todo), PER_CALL)]
    with cf.ThreadPoolExecutor(THREADS) as ex:
        for f in cf.as_completed([ex.submit(work, c) for c in chunks]):
            f.result()
    print(f"SHARD DONE done={st['done']} written={st['written']}", flush=True)


if __name__ == "__main__":
    main()
