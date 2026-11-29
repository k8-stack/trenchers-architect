import io, contextlib, json, statistics as st
with contextlib.redirect_stdout(io.StringIO()):
    import analyze as A
    import analyze2 as A2
from analyze import *
R1=json.load(open(D+"/analysis_part1.json")); R2=json.load(open(D+"/analysis_part2.json")); R3=json.load(open(D+"/analysis_part3.json"))
raw=[json.load(open(D+"/rawsample2_%s.json"%n))[0] for n in ("peak_weekday","quiet_weekday")]
nlog=sum(r["nlog"] for r in raw); ntx=sum(r["ntx"] for r in raw); nbk=sum(r["blocks"] for r in raw)
def tot(g,i): return sum(r[g]["total"][i] for r in raw)
b_log_raw=tot("logs",0)/nlog; b_log_z3=tot("logs",3)/nlog; b_log_z19=tot("logs",4)/nlog
b_tx_all_z3=tot("tx",3)/ntx
inp_z3=sum(r["tx"]["per_col"]["input_rest"][3]+r["tx"]["per_col"]["selector"][3]*0 for r in raw)/ntx
b_tx_nocd=b_tx_all_z3-inp_z3
b_rc=tot("receipts",3)/ntx; b_blk=sum(r["blocks_tbl"][3] for r in raw)/nbk
cd_raw=sum(r["tx"]["per_col"]["input_rest"][0] for r in raw)/ntx
print("rawsample (zstd -3 on column-split bytes): %d logs %d tx %d blocks"%(nlog,ntx,nbk))
print(" B/log raw %.1f zstd3 %.1f zstd19 %.1f | B/tx w/o calldata zstd3 %.1f | calldata raw %.0f zstd3 %.1f B/tx | receipts %.1f B/tx | blocks %.1f B/block"%(b_log_raw,b_log_z3,b_log_z19,b_tx_nocd,cd_raw,inp_z3,b_rc,b_blk))
fd=R1["days_fast"]
logs_day=fd["logs_day"]["mean"]; tx_day=fd["tx_day"]["mean"]
bb_day=st.mean(r["b_bytes"] for r in A.fast)*432000
sw_day=R2["swap_total_day"]
print("\nper full 0.2 s day (mean of 19 days; min..max): tx %s (%s..%s) logs %s (%s..%s) logbytes %s GB receiptsJSON %s GB blockJSON %s GB swaps %s"%(fmt(tx_day),fmt(fd["tx_day"]["min"]),fmt(fd["tx_day"]["max"]),fmt(logs_day),fmt(fd["logs_day"]["min"]),fmt(fd["logs_day"]["max"]),"%.1f"%(fd["lb_day"]["mean"]/1e9),"%.1f"%(fd["rb_day"]["mean"]/1e9),"%.1f"%(bb_day/1e9),fmt(sw_day)))
print("trades/day mean %s (min %s max %s over 19 days) ; per year x365 = %s ; per 30 days %s"%(fmt(sw_day),fmt(min(R2["swap_day_perday"])),fmt(max(R2["swap_day_perday"])),fmt(sw_day*365),fmt(sw_day*30)))
print("trades per second %.1f ; peak-day %.1f"%(sw_day/86400,max(R2["swap_day_perday"])/86400))
# archive sizes
print("\n== archive per day (compressed, parquet-zstd-like, ESTIMATE) ==")
A_logs=logs_day*b_log_z3
A_tx=tx_day*b_tx_nocd; A_cd=tx_day*inp_z3; A_rc=tx_day*b_rc; A_blk=432000*b_blk
print("(a) dense all logs: %.2f GB/day (%.0f GB/yr)  [raw uncompressed %.1f GB/day]"%(A_logs/1e9,A_logs*365/1e9,logs_day*b_log_raw/1e9))
print("    + tx table (no calldata) %.2f GB + receipts %.2f GB + blocks %.3f GB => dense with receipts %.2f GB/day (%.2f TB/yr); + calldata %.2f GB => %.2f GB/day (%.2f TB/yr)"%(A_tx/1e9,A_rc/1e9,A_blk/1e9,(A_logs+A_tx+A_rc+A_blk)/1e9,(A_logs+A_tx+A_rc+A_blk)*365/1e12,A_cd/1e9,(A_logs+A_tx+A_rc+A_blk+A_cd)/1e9,(A_logs+A_tx+A_rc+A_blk+A_cd)*365/1e12))
# topic filter F1
ev=R1["events"]
F1=["v2_swap","v2_sync","v3_swap","v3_mint","v3_burn","v4_swap","v4_modifyliq","aero_swap","aero_sync","zora_swapped","rwa_trade"]
cnt=sum(ev[k]["per_day"] for k in F1)
cr=R3["creation_rows"]
newp=sum(sum(v for g,v in row.items() if not g.startswith("_")) for d,row in cr.items() if row["_blocks"]>400000)/max(1,sum(1 for row in cr.values() if row["_blocks"]>400000))
cnt+=newp
raw_model={"v2_swap":224,"v2_sync":96,"v3_swap":256,"v3_mint":256,"v3_burn":224,"v4_swap":288,"v4_modifyliq":224,"aero_swap":224,"aero_sync":96,"zora_swapped":700,"rwa_trade":224}
rawbytes=sum(ev[k]["per_day"]*raw_model[k] for k in F1)+newp*1200
ratio=b_log_z3/b_log_raw
print("(b) topic-filtered DEX+launchpad logs (swap/sync/mint/burn/modifyLiquidity/Trade + pool+launch creations): %s logs/day = %.1f%% of dense logs; raw model %.2f GB/day; compressed at dense ratio %.3f => %.2f GB/day (range x1 to x1.5 => %.2f GB)"%(fmt(cnt),100*cnt/logs_day,rawbytes/1e9,ratio,rawbytes*ratio/1e9,rawbytes*ratio*1.5/1e9))
f1=json.load(open(D+"/rawsample_f1_peak_weekday.json"))[0]
f1_logs_blk=f1["nlog"]/f1["blocks"]; f1_tx_blk=f1["ntx"]/f1["blocks"]; f1_b_log=f1["logs"]["total"][3]/f1["nlog"]
dense_blk=raw[0]["nlog"]/raw[0]["blocks"]; share_logs=f1_logs_blk/dense_blk; share_tx=f1["ntx"]/raw[0]["ntx"]
f1_logs_day=logs_day*share_logs; f1_tx_day=tx_day*share_tx
print("MEASURED filtered sample (300 peak blocks, zstd-3): F1 logs %.1f/block = %.1f%% of dense logs, %.1f B/log compressed (raw %.0f B/log); F1 txs = %.1f%% of txs"%(f1_logs_blk,100*share_logs,f1_b_log,f1["logs"]["total"][0]/f1["nlog"],100*share_tx))
print("(b) measured: %s logs/day => logs %.3f GB/day ; txs %s/day => tx no calldata %.3f GB + calldata %.3f GB + receipts %.3f GB ; blocks %.3f GB ; total no calldata %.2f GB/day (%.0f GB/yr), with calldata %.2f GB/day (%.0f GB/yr)"%(fmt(f1_logs_day),f1_logs_day*f1_b_log/1e9,fmt(f1_tx_day),f1_tx_day*b_tx_nocd/1e9,f1_tx_day*inp_z3/1e9,f1_tx_day*b_rc/1e9,A_blk/1e9,(f1_logs_day*f1_b_log+f1_tx_day*(b_tx_nocd+b_rc)+A_blk)/1e9,(f1_logs_day*f1_b_log+f1_tx_day*(b_tx_nocd+b_rc)+A_blk)*365/1e9,(f1_logs_day*f1_b_log+f1_tx_day*(b_tx_nocd+b_rc+inp_z3)+A_blk)/1e9,(f1_logs_day*f1_b_log+f1_tx_day*(b_tx_nocd+b_rc+inp_z3)+A_blk)*365/1e9))
swap_tx_share=0.148
print("    with the txs and receipts of swap-bearing txs only (~15%% of txs, MEASURED 14.8%%): + %.2f GB/day (no calldata)"%(tx_day*swap_tx_share*(b_tx_nocd+b_rc)/1e9))
print("    pass1-style: logs of the 194 launchpad addresses only: %.0f logs/day (MEASURED sample)"%(202445))
# logs per topic F1+Transfers
tr=ev["erc20_transfer"]["per_day"]
print("(b2) F1 + ERC-20 Transfer: %s logs/day => +%.2f GB/day compressed"%(fmt(cnt+tr),tr*b_log_z3/1e9))
# RPC
bps=5.0
r_ms=st.mean(r["r_ms"] for r in A.fast if r["r_ms"]<5000); b_ms=st.mean(r["b_ms"] for r in A.fast)
rb=st.mean(r["r_bytes"] for r in A.fast); bb=st.mean(r["b_bytes"] for r in A.fast)
print("\n== RPC for live at head ==")
print("blocks/s 5.0 ; receipts call mean %.0f ms %.0f KB ; block+txs call mean %.0f ms %.0f KB"%(r_ms,rb/1e3,b_ms,bb/1e3))
print("1 call/block (eth_getBlockReceipts only): 5.0 req/s, %.0f KB/s = %.1f GB/day ; 2 calls/block (+block with txs): 10.0 req/s, %.0f KB/s = %.1f GB/day"%(5*rb/1e3,5*rb*86400/1e9,5*(rb+bb)/1e3,5*(rb+bb)*86400/1e9))
print("in flight at once to keep up: 5 blocks/s x %.2f s = %.1f (1 call) ; %.1f (2 calls)"%(r_ms/1000,5*r_ms/1000,5*(r_ms+b_ms)/1000))
print("what I achieved on the public RPC: 3.3 req/s = 1.65 blocks/s with 2 calls/block = %.0f%% of chain speed"%(100*1.65/5))
# history download
H=R3["hist_total"]
print("\n== full history 0..head (ESTIMATE, 43 sample points) ==")
HEAD=62120000
print("txs %s logs %s ; receipts JSON %.1f TB ; block JSON %.1f TB ; log bytes topics+data %.1f TB ; calldata raw %.1f TB"%(fmt(H["tx"]),fmt(H["logs"]),H["rb"]/1e12,H["bb"]/1e12,H["lb"]/1e12,H["inp"]/1e12))
arch_logs=H["logs"]*b_log_z3; arch_tx=H["tx"]*b_tx_nocd; arch_rc=H["tx"]*b_rc; arch_cd=H["inp"]/cd_raw*inp_z3 if cd_raw else 0; arch_blk=HEAD*b_blk
print("compressed archive: logs %.2f TB + tx %.2f TB + receipts %.2f TB + blocks %.3f TB = %.2f TB ; + calldata %.2f TB => %.2f TB"%(arch_logs/1e12,arch_tx/1e12,arch_rc/1e12,arch_blk/1e12,(arch_logs+arch_tx+arch_rc+arch_blk)/1e12,arch_cd/1e12,(arch_logs+arch_tx+arch_rc+arch_blk+arch_cd)/1e12))
for rps in (5,50,500):
    print("requests: 2 per block x %s blocks = %s ; at %d req/s = %.0f days"%(fmt(HEAD),fmt(2*HEAD),rps,2*HEAD/rps/86400))
# pass1 comparison
print("\npass1 Blob (MEASURED phase0): logs 7,411,931,861 B / 100.6M logs = %.1f B/log (launchpad addresses, with tx hash); 29.3M blocks range 19M..48.3M"%(7411931861/100.6e6))
