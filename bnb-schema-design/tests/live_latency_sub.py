import socket, time, json, sys
dur=float(sys.argv[1]); s=socket.create_connection(("127.0.0.1",16379)); s.sendall(b"*2\r\n$9\r\nSUBSCRIBE\r\n$18\r\nbnbv3:pulse:events\r\n")
buf=b""; lat=[]; kinds={}; t_end=time.time()+dur; s.settimeout(1)
while time.time()<t_end:
    try: d=s.recv(65536)
    except socket.timeout: continue
    now=time.time()*1000; buf+=d
    while True:
        i=buf.find(b'{"kind"')
        if i<0: break
        j=buf.find(b"\r\n",i)
        if j<0: break
        try:
            f=json.loads(buf[i:j]); kinds[f["kind"]]=kinds.get(f["kind"],0)+1
            if "block_time_ms" in f: lat.append(now-f["block_time_ms"])
        except Exception: pass
        buf=buf[j:]
lat.sort(); n=len(lat)
q=lambda p: lat[min(n-1,int(p*n))] if n else None
print(json.dumps({"frames":sum(kinds.values()),"kinds":kinds,"with_block_time":n,"p50_ms":q(.5),"p90_ms":q(.9),"p99_ms":q(.99),"max_ms":lat[-1] if n else None,"min_ms":lat[0] if n else None}))
