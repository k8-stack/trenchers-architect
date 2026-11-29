"""Shared helpers for the BNB chain census (read-only public RPC, rate limited)."""
import json, time, threading, urllib.request, gzip, os, sys
RPC = "https://bsc-dataseed.bnbchain.org"
OUT = "/tmp/claude-1000/bnb-census"

class Limiter:
    """Token-spacing limiter: at most `rps` JSON-RPC calls per second (a batch of n counts n)."""
    def __init__(self, rps):
        self.gap = 1.0 / rps; self.next = time.monotonic(); self.lock = threading.Lock()
    def wait(self, n=1):
        with self.lock:
            now = time.monotonic(); t = max(now, self.next)
            self.next = t + self.gap * n
        if t > now: time.sleep(t - now)

LIM = Limiter(float(os.environ.get("CENSUS_RPS", "3.5")))
_n = [0]

def rpc(method, params, retries=6):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    for i in range(retries):
        LIM.wait()
        _n[0] += 1
        try:
            req = urllib.request.Request(RPC, body, {"content-type": "application/json", "accept-encoding": "gzip", "user-agent": "bnb-census/1"})
            with urllib.request.urlopen(req, timeout=40) as r:
                raw = r.read()
                if r.headers.get("content-encoding") == "gzip": raw = gzip.decompress(raw)
            j = json.loads(raw)
            if "error" in j:
                if i == retries - 1: raise RuntimeError(j["error"])
                time.sleep(1 + i); continue
            return j["result"]
        except Exception as e:
            if i == retries - 1: raise
            time.sleep(1 + i)

def calls_made(): return _n[0]
def hx(x): return int(x, 16)

# ---- keccak256 (pure python) -------------------------------------------------
_RC = [0x0000000000000001,0x0000000000008082,0x800000000000808A,0x8000000080008000,0x000000000000808B,0x0000000080000001,0x8000000080008081,0x8000000000008009,0x000000000000008A,0x0000000000000088,0x0000000080008009,0x000000008000000A,0x000000008000808B,0x800000000000008B,0x8000000000008089,0x8000000000008003,0x8000000000008002,0x8000000000000080,0x000000000000800A,0x800000008000000A,0x8000000080008081,0x8000000000008080,0x0000000080000001,0x8000000080008008]
_ROT = [[0,36,3,41,18],[1,44,10,45,2],[62,6,43,15,61],[28,55,25,21,56],[27,20,39,8,14]]
M = (1 << 64) - 1
def _rol(x, n): return ((x << n) | (x >> (64 - n))) & M if n else x
def _f(A):
    for rc in _RC:
        C = [A[x][0]^A[x][1]^A[x][2]^A[x][3]^A[x][4] for x in range(5)]
        D = [C[(x-1)%5] ^ _rol(C[(x+1)%5], 1) for x in range(5)]
        A = [[A[x][y]^D[x] for y in range(5)] for x in range(5)]
        B = [[0]*5 for _ in range(5)]
        for x in range(5):
            for y in range(5): B[y][(2*x+3*y)%5] = _rol(A[x][y], _ROT[x][y])
        A = [[B[x][y] ^ ((~B[(x+1)%5][y]) & B[(x+2)%5][y]) for y in range(5)] for x in range(5)]
        A[0][0] ^= rc
    return A
def keccak256(data: bytes) -> bytes:
    rate = 136; p = bytearray(data); p.append(0x01)
    while len(p) % rate: p.append(0)
    p[-1] |= 0x80
    A = [[0]*5 for _ in range(5)]
    for off in range(0, len(p), rate):
        for i in range(rate // 8):
            A[i % 5][i // 5] ^= int.from_bytes(p[off+8*i:off+8*i+8], "little")
        A = _f(A)
    out = b"".join(A[i % 5][i // 5].to_bytes(8, "little") for i in range(4))
    return out
def topic(sig): return "0x" + keccak256(sig.encode()).hex()
def selector(sig): return "0x" + keccak256(sig.encode()).hex()[:8]

if __name__ == "__main__":
    assert topic("Transfer(address,address,uint256)") == "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
    print("keccak ok")
