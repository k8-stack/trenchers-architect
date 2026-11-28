"""Capture terminal_trade frames for N seconds (port-forward 16379) and print late (>2 s) vs on-time samples as TSV: late token market venue latency_ms."""
import json, socket, sys, time
dur = float(sys.argv[1]); s = socket.create_connection(("127.0.0.1", 16379))
s.sendall(b"*2\r\n$9\r\nSUBSCRIBE\r\n$18\r\nbnbv3:pulse:events\r\n"); s.settimeout(1)
buf = b""; t_end = time.time() + dur
while time.time() < t_end:
    try: d = s.recv(65536)
    except socket.timeout: continue
    now = time.time() * 1000; buf += d
    while True:
        i = buf.find(b'{"kind"')
        if i < 0: break
        j = buf.find(b"\r\n", i)
        if j < 0: break
        try:
            f = json.loads(buf[i:j])
            if f.get("kind") == "terminal_trade":
                lat = now - f["block_time_ms"]
                print("%d\t%s\t%s\t%s\t%d" % (1 if lat > 2000 else 0, f.get("mint", ""), f.get("market", f.get("pool", "")), f.get("venue", ""), lat))
        except (ValueError, KeyError):
            pass
        buf = buf[j:]
