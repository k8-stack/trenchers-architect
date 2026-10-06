import json,sys,urllib.request,time
URL="https://api.mainnet-beta.solana.com"
def rpc(method,params):
    for a in range(6):
        try:
            req=urllib.request.Request(URL,data=json.dumps({"jsonrpc":"2.0","id":1,"method":method,"params":params}).encode(),headers={"Content-Type":"application/json"})
            r=json.load(urllib.request.urlopen(req,timeout=120))
            if 'error' in r: raise Exception(r['error'])
            return r['result']
        except Exception as e:
            print("retry",method,e,file=sys.stderr); time.sleep(2+3*a)
    raise SystemExit("rpc failed")
