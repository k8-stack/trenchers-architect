"""Subscribe to bnbv3:pulse:events (via a local port-forward on 16379) and report
terminal_trade duplicates and first-seen latency. Usage: python3 -I live_dup_sub.py <seconds>"""
import json
import socket
import sys
import time

dur = float(sys.argv[1])
s = socket.create_connection(("127.0.0.1", 16379))
s.sendall(b"*2\r\n$9\r\nSUBSCRIBE\r\n$18\r\nbnbv3:pulse:events\r\n")
s.settimeout(1)
buf = b""
first = {}
dups = 0
gaps = []
lat = []
n = 0
t_end = time.time() + dur
while time.time() < t_end:
    try:
        d = s.recv(65536)
    except socket.timeout:
        continue
    now = time.time() * 1000
    buf += d
    while True:
        i = buf.find(b'{"kind"')
        if i < 0:
            break
        j = buf.find(b"\r\n", i)
        if j < 0:
            break
        try:
            f = json.loads(buf[i:j])
            if f.get("kind") == "terminal_trade":
                n += 1
                k = (f["block_number"], f["log_index"])
                if k in first:
                    dups += 1
                    gaps.append(now - first[k])
                else:
                    first[k] = now
                    lat.append(now - f["block_time_ms"])
        except (ValueError, KeyError):
            pass
        buf = buf[j:]
lat.sort()
gaps.sort()


def q(a, p):
    return round(a[min(len(a) - 1, int(p * len(a)))]) if a else None


print(json.dumps({
    "terminal_trade_frames": n, "unique_trades": len(first), "duplicate_frames": dups,
    "dup_gap_ms_p50": q(gaps, .5), "dup_gap_ms_p90": q(gaps, .9),
    "first_seen_latency_ms_p50": q(lat, .5), "p90": q(lat, .9), "p99": q(lat, .99),
}))
