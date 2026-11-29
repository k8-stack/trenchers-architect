"""Census 6: name unlabeled topic0 values via the public openchain.xyz signature database (topic hashes only are sent; no private data)."""
import json, urllib.request, sys
from common import OUT
a = json.load(open(OUT + "/c7_analysis.json"))
try: cache = json.load(open(OUT + "/sigs.json"))
except Exception: cache = {}
un = [r["topic0"] for r in a["topic0_top"] if r["name"] == "unlabeled" and r["topic0"] not in cache]
for i in range(0, len(un), 25):
    q = ",".join(un[i:i+25])
    r = urllib.request.urlopen(urllib.request.Request("https://api.openchain.xyz/signature-database/v1/lookup?event=" + q + "&filter=true", headers={"user-agent": "curl/8"}), timeout=30).read()
    j = json.loads(r)["result"]["event"]
    for t in un[i:i+25]: cache[t] = [x["name"] for x in (j.get(t) or [])][:2]
json.dump(cache, open(OUT + "/sigs.json", "w"), indent=1); print(len(cache), "names cached")
