import json, subprocess, time, sys

RPC = "https://rpc.mainnet.chain.robinhood.com"

def code(addr):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "eth_getCode", "params": ["0x" + addr, "latest"]})
    for _ in range(4):
        out = subprocess.run(["curl", "-s", "-A", "st-z02b-check/1", "-H", "content-type: application/json",
                              "--data", body, RPC], capture_output=True, text=True).stdout
        time.sleep(0.6)
        try:
            return bytes.fromhex(json.loads(out)["result"][2:])
        except Exception:
            time.sleep(3)
    raise SystemExit("rpc failed for " + addr)

def diff(a, b):
    return {i for i in range(len(a)) if a[i] != b[i]}

V2F = "7ed598bcef8bd9edd8c97a195c6d13f40801ec7e"
V2C = ["a0913a8ddb644026cacfb1aaad0166628767bb2e", "356bd382e0a51e762d41cc7424551aecfcd66ecb"]
CAND = {
    "7e1eabd52ae29598e6483f72dcf1a70b14284db8": ["5e40dd2c72b76b2e51dbb33b1526b3b2e99ff016", "adfa21ff8966de033fab92124da396f8904adcc5"],
    "798daaa0707c1e538bb5acf0867ac0e1a84cccf2": ["20be3bf7abc53dd0212ee655e8acb59cce0b112b", "1cd1e074e6ca08fe5ddba32087018409cf01012b"],
    "b45beb38f21be1d29e6b9c6e9dc4222d1c12f1f1": ["3ecc49ecb796f5932697098a81476492f7856aad", "e7fcd30ffd03c600436ad8c700fbbdcdfd4fca5a"],
    "ed355f423a5158347beb562c250f6095efcdb25b": ["540f4400e1fb0a3e8da3d92ec4ae6a827445c9ab", "d7b54746f379cc87559e28ad3d7cfba0e162caab"],
    "bd07ff9b0dd6f8b4026d2024dec126223fb99cad": ["d046cf50ffcce14a5e6dcf945f9e73475b5b0edb", "1fe10967a40b5a77b84c2fd4d288ee84afc9ebb6"],
    "a4973775b9da95fe8f705d77ac04fb22ee1ddd82": ["56bb66e171964f06be54f42886e6b9ae32206b1b", "1a87905ce0ccde8e25ab4764462dcf16ea994790"],
    "a8788400ece2342f17faf659e2793a06bc4ad140": ["5d517cad846da03994ec5311ce90bc392bf78a82", "2f5fb5dbd74dcf952b22a4e114fd13d5b230efba"],
    "ad45084cf5a542c2ff59b49c85b8a357355bf8cf": ["f207f7e7aabfd10f3ba4612daf63d044814bbb29", "1ebc17c921f1bea4a7d57942feeeab142b130338"],
    "182a7992cb8c18abe1f255388a665de5db39d26d": ["7ef1eed61b7b47342bb60ba5674d23376db32848", "c9cab45c9c9e9040ceb9194fea202605297abc04"],
    "67cdc2e6369e0208fb3841b5bcec5ba93bdd43a2": ["89c189c64e82f0664da42a5082666243c1fdf4b8"],
}

vf = code(V2F)
vc = [code(c) for c in V2C]
base = diff(vc[0], vc[1])  # bytes that differ between two V2 curves = per-curve immutables
print("V2 factory", len(vf), "V2 curves", [len(c) for c in vc], "immutable bytes between V2 curves", len(base))
for f, curves in CAND.items():
    fc = code(f)
    fdiff = len(diff(vf, fc)) if len(fc) == len(vf) else None
    res = []
    for c in curves:
        cc = code(c)
        if len(cc) != len(vc[0]):
            res.append(f"{c[:8]} len {len(cc)} MISMATCH")
            continue
        d = diff(vc[0], cc)
        res.append(f"{c[:8]} len {len(cc)} diffbytes {len(d)} outside_v2_immutables {len(d - base)}")
    print(f, "factory len", len(fc), "factory diffbytes vs V2", fdiff, "|", "; ".join(res))
    sys.stdout.flush()
