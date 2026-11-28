# BNB gap fill: fetch blocks [FROM, UNTIL) over RPC into <db>.blocks / raw_transactions / raw_logs,
# the input tables of evm-fold replay mode (ReplaySource::Own), in the shapes fetch.rs writes them.
# Every transaction and every log of each block is stored (the live fold folds the full receipt
# set and then keeps only the selected rows; replay re-selects, so a superset is the right input).
# A range is recorded in <db>.gap_fetch_done once all three inserts are in; a rerun skips it.
# Env: RPC_URLS (comma list, secret), CH_URL, CH_USER, CH_PASSWORD, DB, FROM, UNTIL,
#      SHARD k/n (this pod takes every n-th range), THREADS, RANGE (blocks per insert batch).
import concurrent.futures as cf
import itertools
import json
import os
import random
import sys
import threading
import time
import urllib.parse
import urllib.request

RPCS = [u for u in os.environ["RPC_URLS"].split(",") if u]
CH, DB = os.environ["CH_URL"].rstrip("/"), os.environ.get("DB", "bnb")
AUTH = (os.environ["CH_USER"], os.environ["CH_PASSWORD"])
FROM, UNTIL = int(os.environ["FROM"]), int(os.environ["UNTIL"])
K, N = map(int, os.environ.get("SHARD", "0/1").split("/"))
THREADS, RANGE = int(os.environ.get("THREADS", "48")), int(os.environ.get("RANGE", "200"))
ZERO20, ZERO32 = "0" * 40, "0" * 64
rr = itertools.count()


def rpc(method, params):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    for attempt in range(8):
        url = RPCS[next(rr) % len(RPCS)]
        try:
            r = urllib.request.Request(url, body, {"content-type": "application/json"})
            x = json.load(urllib.request.urlopen(r, timeout=60))
            if x.get("result") is not None:
                return x["result"]
            err = x.get("error")
        except Exception as e:  # never print the URL: it carries the key
            err = type(e).__name__
        time.sleep(min(30, 0.5 * 2 ** attempt) + random.random())
    raise RuntimeError(f"{method} {params[0]} failed: {err}")


def ch(sql, data=None):
    # Always POST (a GET is read-only on ClickHouse). No data: the statement is the body.
    if data is None:
        q = urllib.parse.urlencode({"user": AUTH[0], "password": AUTH[1]})
        r = urllib.request.Request(f"{CH}/?{q}", sql.encode())
    else:
        q = urllib.parse.urlencode({"query": sql, "user": AUTH[0], "password": AUTH[1]})
        r = urllib.request.Request(f"{CH}/?{q}", data)
    for attempt in range(6):
        try:
            return urllib.request.urlopen(r, timeout=600).read().decode()
        except Exception as e:
            last = e
            time.sleep(2 ** attempt)
    raise RuntimeError(f"clickhouse: {last}")


h = lambda x: int(x, 16) if x else 0
hx = lambda x, n: (x or "")[2:].rjust(n, "0") if x else "0" * n


def block_rows(n):
    b = rpc("eth_getBlockByNumber", [hex(n), True])
    rc = rpc("eth_getBlockReceipts", [hex(n)])
    t = h(b["timestamp"])
    ms = h(b.get("milliTimestamp")) if b.get("milliTimestamp") else None
    bms, bmsk = ((ms % 1000), 1) if ms is not None and ms // 1000 == t else (0, 0)
    by_hash = {r["transactionHash"]: r for r in rc}
    txs, logs = [], []
    for i, x in enumerate(b["transactions"]):
        r = by_hash.get(x["hash"])
        if r is None:
            raise RuntimeError(f"block {n}: no receipt for tx {i}")
        inp = x.get("input") or "0x"
        txs.append({
            "block_number": n, "tx_index": h(x.get("transactionIndex")) if x.get("transactionIndex") else i,
            "tx_hash": hx(x["hash"], 64), "from_addr": hx(x["from"], 40), "to_addr": hx(x.get("to"), 40),
            "value_wei": str(h(x.get("value"))), "nonce": h(x.get("nonce")), "gas_limit": h(x.get("gas")),
            "gas_used": h(r.get("gasUsed")), "effective_gas_price": h(r.get("effectiveGasPrice") or x.get("gasPrice")),
            "status": h(r.get("status")), "tx_type": h(x.get("type")), "sighash": inp[2:10].ljust(8, "0"),
            "contract_address": hx(r.get("contractAddress"), 40), "input": inp[2:],
        })
        for lg in r["logs"]:
            tp = lg["topics"]
            logs.append({
                "block_number": n, "log_index": h(lg["logIndex"]), "tx_index": h(lg["transactionIndex"]),
                "tx_hash": hx(lg["transactionHash"], 64), "address": hx(lg["address"], 40), "n_topics": len(tp),
                "topic0": hx(tp[0] if len(tp) > 0 else None, 64), "topic1": hx(tp[1] if len(tp) > 1 else None, 64),
                "topic2": hx(tp[2] if len(tp) > 2 else None, 64), "topic3": hx(tp[3] if len(tp) > 3 else None, 64),
                "data": (lg.get("data") or "0x")[2:],
            })
    blk = {
        "number": n, "t": t, "hash": hx(b["hash"], 64), "tx_count": min(len(txs), 65535),
        "log_count": len(logs), "gas_used": h(b.get("gasUsed")), "base_fee_wei": h(b.get("baseFeePerGas")),
        "gas_limit": h(b.get("gasLimit")), "total_log_count": len(logs), "block_ms": bms, "block_ms_known": bmsk,
    }
    return blk, txs, logs


INS = {
    "blocks": ("number UInt64, t UInt32, hash String, tx_count UInt16, log_count UInt32, gas_used UInt64, "
               "base_fee_wei UInt64, gas_limit UInt64, total_log_count UInt32, block_ms UInt16, block_ms_known UInt8",
               "number, toDateTime(t), unhex(hash), tx_count, log_count, gas_used, base_fee_wei, 0, gas_limit, "
               "total_log_count, 1, block_ms, block_ms_known",
               "number, block_time, hash, tx_count, log_count, gas_used, base_fee_wei, l1_block_number, gas_limit, "
               "total_log_count, total_log_count_known, block_ms, block_ms_known"),
    "raw_transactions": ("block_number UInt64, tx_index UInt32, tx_hash String, from_addr String, to_addr String, "
                         "value_wei String, nonce UInt64, gas_limit UInt64, gas_used UInt64, effective_gas_price UInt64, "
                         "status UInt8, tx_type UInt8, sighash String, contract_address String, input String",
                         "block_number, tx_index, unhex(tx_hash), unhex(from_addr), unhex(to_addr), toUInt256(value_wei), "
                         "nonce, gas_limit, gas_used, effective_gas_price, status, tx_type, unhex(sighash), "
                         "unhex(contract_address), 1, unhex(input), 1",
                         "block_number, tx_index, tx_hash, from_addr, to_addr, value_wei, nonce, gas_limit, gas_used, "
                         "effective_gas_price, status, tx_type, sighash, contract_address, receipt_known, input, input_known"),
    "raw_logs": ("block_number UInt64, log_index UInt32, tx_index UInt32, tx_hash String, address String, n_topics UInt8, "
                 "topic0 String, topic1 String, topic2 String, topic3 String, data String",
                 "block_number, log_index, tx_index, unhex(tx_hash), unhex(address), n_topics, unhex(topic0), "
                 "unhex(topic1), unhex(topic2), unhex(topic3), unhex(data)",
                 "block_number, log_index, tx_index, tx_hash, address, n_topics, topic0, topic1, topic2, topic3, data"),
}


def insert(table, rows, a, b):
    if not rows:
        return
    struct, sel, cols = INS[table]
    sql = (f"INSERT INTO {DB}.{table} ({cols}) SETTINGS insert_deduplication_token='gap:{table}:{a}-{b}' "
           f"SELECT {sel} FROM input('{struct}') FORMAT JSONEachRow")
    ch(sql, "\n".join(json.dumps(r) for r in rows).encode())


def done_ranges():
    out = ch(f"SELECT a FROM {DB}.gap_fetch_done WHERE a >= {FROM} AND a < {UNTIL} FORMAT TSV")
    return {int(x) for x in out.split()}


lock = threading.Lock()
stats = {"blocks": 0, "t0": time.time()}


def do_range(a):
    b = min(a + RANGE, UNTIL)
    with cf.ThreadPoolExecutor(16) as ex:
        res = list(ex.map(block_rows, range(a, b)))
    blks = [r[0] for r in res]
    txs = [t for r in res for t in r[1]]
    logs = [l for r in res for l in r[2]]
    insert("raw_logs", logs, a, b)
    insert("raw_transactions", txs, a, b)
    insert("blocks", blks, a, b)
    ch(f"INSERT INTO {DB}.gap_fetch_done (a, b, blocks, txs, logs) VALUES ({a}, {b}, {len(blks)}, {len(txs)}, {len(logs)})")
    with lock:
        stats["blocks"] += b - a
        el = time.time() - stats["t0"]
        print(f"range {a}-{b} txs={len(txs)} logs={len(logs)} total={stats['blocks']} rate={stats['blocks']/el:.1f} b/s", flush=True)


def main():
    ch(f"CREATE TABLE IF NOT EXISTS {DB}.gap_fetch_done (a UInt64, b UInt64, blocks UInt32, txs UInt32, logs UInt32, "
       f"at DateTime DEFAULT now()) ENGINE = ReplacingMergeTree ORDER BY a")
    have = done_ranges()
    todo = [a for i, a in enumerate(range(FROM, UNTIL, RANGE)) if i % N == K and a not in have]
    print(f"shard {K}/{N}: {len(todo)} ranges of {RANGE} to fetch, {len(have)} already done (all shards)", flush=True)
    with cf.ThreadPoolExecutor(max(1, THREADS // 16)) as ex:
        for f in cf.as_completed([ex.submit(do_range, a) for a in todo]):
            f.result()
    print("SHARD DONE", flush=True)


if __name__ == "__main__":
    main()
