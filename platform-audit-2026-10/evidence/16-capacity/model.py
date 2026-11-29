#!/usr/bin/env python3
"""Doc 16 capacity model. Pure arithmetic; no network. Run: python3 model.py  -> writes CSVs next to it.
Every constant is in inputs.csv / assumptions.csv; this file only combines them."""
import csv, math, os
os.chdir(os.path.dirname(os.path.abspath(__file__)))
# ---------------- MEASURED inputs (doc/ID) ----------------
I = dict(
 F_mean=437.4, F_peak_hr=2482596/3600, F_trough=273.0, F_max5m=871.9,           # 05 S1.1
 T_mean=61495603/259200, T_peak_hr=1036000/3600,                                # 05 baseline table
 parsed_per_s=82084810/259200, rt_produced=1832.0, rt_published=1507.0,         # 14 F28
 nonT_rows_per_s=(79.16+12.81+4.12+2.09+1.21+1.17+0.68+0.22+0.20+0.17+0.12+0.09)*1e6/259200, # 05 S1.4
 cpu_ms_low=4.00, cpu_ms_high=5.75, cores_limit=7.0,                            # 05 S2.1
 lane0_frames=1556.0, cpu_env_low=1217.0, cpu_env_high=1750.0,                  # 14 S2.1-2.2
 cards=600158, kb_per_card=15.2, rss_ratio=1.77, idx_limit_gb=21.4748,          # 03 S7
 rss_now_gb=16.09, flood_single_pod_gb=20.39,
 ch_cpu_p50=0.939, ch_cpu_p99=3.098, ch_cpu_max=3.767, ch_cpu_limit=4.0,        # N1-N3
 ch_new_gb_day_organic=145/3, ch_bg_write_x=8.3, ch_mv_fanout=5.9,              # 05 S3.2, 07 PA-07-13
 ch_perm_gb_day=4.3+1.4+1.5, ch_disk_total_gb=1081.9, ch_used_gb=597.157,       # 07 A3 / N6
 ch_local_organic_growth=13.0, wt_burst_gb_day=150.0,                           # 05 S3.4, README
 redis_ops=8887.0, redis_in_mbs=27.76, redis_out_mbs=14.22, redis_cpu=0.165,    # 05 S4.1, 06
 redis_used_gb=3.3928, redis_max_gb=3.9846, redis_growth_gb_day=0.34,            # N7, 06
 redis_mirror_gb=1.68+1.09, ws_pods=2, ws_cpu_per_pod=0.17, ws_msg_per_pod=1200.0,
 ws_egress_mbs=1.64, ws_sessions_p50=21, ws_egress_exp=0.35,                    # 05 S4.3 ; elasticity from W2
 botd_cpu_p50=2.92, botd_cores_limit=7.82, signals_per_s=239.0,                 # 05 S4.7, 04
 helius_plan=200e6, helius_used=130.046102e6, helius_day=8.82e6, helius_ls_day=1.32e6,
 helius_rpc_day=7.34e6, helius_remaining=69.953898e6, helius_days_left=15.2255,
 azure_infra_month=2628.2/28*31, azure_bw_month=238.38/28*31,
 pg_server_conns=20,
)
A = dict(  # ASSUMPTIONS (named)
 A_redis_scale_share=0.7, A_card_exp=0.5, A_ch_write_cpu_share=0.35, A_util=0.70,
 A_rh_T=15.0, A_rh_frame_eq_per_T=437.4/(61495603/259200), A_rh_cpu=0.123, A_rh_mem_gb=2.0,
 A_rh_cards=75000, A_mirror_kb_per_card=(1.68+1.09)*1e6/600158,
 A_other_chain_session_share=0.30, A_helius_rpc_scale_share=0.30,
 A_botd_prop_share=0.5, A_redis_op_us=0.165/8887*1e6,
 P_D4=135.0, P_D8=270.0, P_E4=190.0, P_F8=260.0, P_P30=135.0, P_blob_gb=0.0184,
 P_egress_gb=I['azure_bw_month']/(I['ws_egress_mbs']*2.592e6/1e3),
 P_helius_per_M=5.0,
 slots_per_s=2.5, rpc_credit_per_slot_lo=1.0, rpc_credit_per_slot_hi=10.0,
)
def w(name, rows, hdr):
    with open(name,'w',newline='') as f:
        c=csv.writer(f); c.writerow(hdr); c.writerows(rows)
w('inputs.csv',[(k,v) for k,v in I.items()],['name','value'])
w('assumptions.csv',[(k,v) for k,v in A.items()],['name','value'])

Tr = I['T_mean']/I['F_mean']  # trade rows per frame
cap_lo, cap_hi = I['cpu_env_low'], I['lane0_frames']   # effective capacity range, frames/s
# stream: (name, kind, F_frame_eq, T_rows)
def sol(name, m=1.0, F=None, T=None):
    F = I['F_mean']*m if F is None else F
    T = F*Tr if T is None else T
    return (name,'sol',F,T)
def rh(name, m=1.0):
    T=A['A_rh_T']*m; return (name,'rh',T*A['A_rh_frame_eq_per_T'],T)
S = {
 'S0 Solana mean':               [sol('SOL')],
 'S1 Solana peak hour':          [sol('SOL',F=I['F_peak_hr'],T=I['T_peak_hr'])],
 'S2 Solana+Robinhood':          [sol('SOL'),rh('RH')],
 'S3 Four chains (SOL,RH,#3 Sol-like,#4 RH-like)': [sol('SOL'),rh('RH'),sol('C3'),rh('C4')],
 'S3b Four chains, #3 = class-B EVM at 0.25x Solana':   [sol('SOL'),rh('RH'),sol('C3',0.25),rh('C4')],
 'S4a Solana x3 mean':           [sol('SOL',3)],
 'S4b Solana x10 mean':          [sol('SOL',10)],
 'S4c Solana x3 peak hour':      [sol('SOL',F=3*I['F_peak_hr'],T=3*I['T_peak_hr'])],
 'S5a Solana spike x3 peak (30 min) with RH': [sol('SOL',F=3*I['F_peak_hr'],T=3*I['T_peak_hr']),rh('RH')],
 'S5b Robinhood spike x10 with Solana':       [sol('SOL'),rh('RH',10)],
}
out=[]
TRANSIENT={'S1 Solana peak hour','S4c Solana x3 peak hour','S5a Solana spike x3 peak (30 min) with RH'}
for sname, streams in S.items():
  for design in (['shared','isolated'] if len(streams)>1 else ['single']):
    Ft=sum(s[2] for s in streams); Tt=sum(s[3] for s in streams)
    solF=[s for s in streams if s[1]=='sol']; rhs=[s for s in streams if s[1]=='rh']
    # CPU cores (indexer processes)
    cores=sum(s[2]*I['cpu_ms_high']/1e3 for s in solF)+sum(s[3]/A['A_rh_T']*A['A_rh_cpu'] for s in rhs)
    cores_lo=sum(s[2]*I['cpu_ms_low']/1e3 for s in solF)+sum(s[3]/A['A_rh_T']*A['A_rh_cpu'] for s in rhs)
    # per-process ceilings: shared => one process sees Ft (sol-equivalent frames); isolated => each stream alone
    if design=='isolated' or design=='single':
        per=[s[2] if s[1]=='sol' else 0 for s in streams]; worstF=max(per)
        proc_F=worstF
    else: proc_F=Ft
    lane0=proc_F/I['lane0_frames']; cpu_u=proc_F/I['cpu_env_low']
    # memory (RSS GB) per Solana-like process at card exponent
    m_sol=[(1.0 if sname in TRANSIENT else s[2]/I['F_mean']) for s in solF]
    rss_sol=[min(I['rss_now_gb']*(m**A['A_card_exp']),1e9) for m in m_sol]
    rss_sol_alpha1=[I['rss_now_gb']*m for m in m_sol]
    if design=='shared': mem_proc=sum(rss_sol)+len(rhs)*A['A_rh_mem_gb']; mem_proc1=sum(rss_sol_alpha1)+len(rhs)*A['A_rh_mem_gb']
    else: mem_proc=max(rss_sol) ; mem_proc1=max(rss_sol_alpha1)
    mem_util=mem_proc/I['idx_limit_gb']; mem_util1=mem_proc1/I['idx_limit_gb']
    # CH
    ch_rows=Tt*I['ch_mv_fanout']+Ft*(I['nonT_rows_per_s']/I['F_mean'])
    mT=Tt/I['T_mean']; mF=Ft/I['F_mean']
    ch_cpu99=I['ch_cpu_p99']*(A['A_ch_write_cpu_share']*mT+(1-A['A_ch_write_cpu_share'])*(1+0.5*(mF-1)))  # reads: half scale with traffic
    ch_cpu99_prop=I['ch_cpu_p99']*mT
    new_gb=I['ch_new_gb_day_organic']*mT
    ch_disk_wr=(1+I['ch_bg_write_x'])*new_gb*1e3/86400   # MB/s
    perm=I['ch_perm_gb_day']*mT
    local_growth=I['ch_local_organic_growth']*mT
    # Redis
    s_=A['A_redis_scale_share']
    rm=s_*mF+(1-s_)
    ops=I['redis_ops']*rm; rin=I['redis_in_mbs']*rm; rout=I['redis_out_mbs']*rm
    add_mirror=sum(A['A_mirror_kb_per_card']*600158*(s[2]/I['F_mean'])**A['A_card_exp']/1e6 for s in solF[1:])+len(rhs)*A['A_rh_cards']*A['A_mirror_kb_per_card']/1e6
    if design=='shared' or design=='single':
        rmem=(I['redis_used_gb']+add_mirror)/I['redis_max_gb']
    else: rmem=I['redis_used_gb']/I['redis_max_gb']
    ropu=ops*A['A_redis_op_us']/1e6
    # WS
    sess_f=1+sum(A['A_other_chain_session_share']*min(s[3]/I['T_mean'],1.0) for s in streams[1:])
    eg=I['ws_egress_mbs']*(mF**I['ws_egress_exp'])*sess_f
    ws_cpu=I['ws_cpu_per_pod']*( (I['rt_published']/I['rt_published'])*( (Ft/I['F_mean']) ) )
    ws_msgs=I['ws_msg_per_pod']*(Ft/I['F_mean'])
    ws_cpu_pod=I['ws_cpu_per_pod']*(Ft/I['F_mean'])
    # botd
    sig=I['signals_per_s']*mT
    botd=I['botd_cpu_p50']*(1-A['A_botd_prop_share']+A['A_botd_prop_share']*mT)
    # Helius
    cred=I['helius_ls_day']*sum(s[2] for s in solF)/I['F_mean']+I['helius_rpc_day']*(1-A['A_helius_rpc_scale_share']+A['A_helius_rpc_scale_share']*mF)
    # rt events
    prod=I['rt_produced']*(Tt/I['T_mean'])
    out.append(dict(scenario=sname,design=design,frames_eq_s=round(Ft,1),trade_rows_s=round(Tt,1),
      parsed_ev_s=round(Ft*I['parsed_per_s']/I['F_mean'],1),handler_updates_s=round(Ft*1.129,1),
      idx_cores_5p75=round(cores,2),idx_cores_4p00=round(cores_lo,2),
      lane0_util=round(lane0,2),cpu_env_util_low=round(cpu_u,2),idx_rss_gb_cardexp0p5=round(mem_proc,1),idx_mem_util_cardexp0p5=round(mem_util,2),idx_mem_util_cardexp1=round(mem_util1,2),
      ch_rows_s=round(ch_rows,0),ch_cpu_p99_cores=round(ch_cpu99,2),ch_cpu_p99_util_split=round(ch_cpu99/I['ch_cpu_limit'],2),ch_cpu_p99_util_prop=round(ch_cpu99_prop/I['ch_cpu_limit'],2),
      ch_new_gb_day=round(new_gb,1),ch_disk_write_mbs=round(ch_disk_wr,1),ch_perm_gb_day=round(perm,1),ch_local_growth_gb_day=round(local_growth,1),
      redis_ops_s=round(ops),redis_in_mbs=round(rin,1),redis_out_mbs=round(rout,1),redis_main_thread_util=round(ropu,2),redis_mem_util=round(rmem,2),
      ws_egress_mbs=round(eg,2),ws_egress_gb_month=round(eg*2.592e6/1e3),ws_msgs_pod_s=round(ws_msgs),ws_cpu_pod=round(ws_cpu_pod,2),
      botd_cores=round(botd,2),botd_util=round(botd/(I['botd_cores_limit']),2),signals_s=round(sig),
      rt_events_produced_s=round(prod),helius_credits_day_M=round(cred/1e6,2),helius_util_vs_6p67M=round(cred/(I['helius_plan']/30),2),
      _F=Ft,_T=Tt,_solF=[x[2] for x in solF],_nrh=len(rhs),_addmirror=add_mirror,_cred=cred,_eg=eg,_chcpu=ch_cpu99,_botd=botd,_perm=perm,_cards_m=m_sol,
      indexer_procs_needed_at_70pct=max(1,math.ceil(proc_F/(A['A_util']*I['cpu_env_low']))) if design!='shared' or True else 0))
cols=[c for c in out[0].keys() if not c.startswith('_')]
w('scenarios.csv',[[o[c] for c in cols] for o in out],cols)
for o in out: print(o['scenario'],o['design'],{k:o[k] for k in ['frames_eq_s','trade_rows_s','lane0_util','cpu_env_util_low','idx_mem_util_cardexp0p5','idx_mem_util_cardexp1','ch_cpu_p99_util_split','ch_cpu_p99_util_prop','redis_ops_s','redis_mem_util','ws_egress_mbs','botd_util','helius_util_vs_6p67M','ch_disk_write_mbs']})
# ---------- recovery ----------
rec=[]
for label,T_s in [('provider down 1 h',3600),('outage 30 min',1800),('outage 6 h',21600)]:
  for arr_name,arr in [('mean',I['F_mean']),('peak-hour',I['F_peak_hr'])]:
    B=arr*T_s
    for cname,cap in [('CPU-low 1217',cap_lo),('mid 1483',1483.0),('lane0 1556',cap_hi)]:
      drain=cap-arr
      rec.append([label,arr_name,round(arr,1),round(B/1e6,3),cname,round(drain,1),round(B/drain/60,1) if drain>0 else 'never',round(B/drain/3600,2) if drain>0 else 'never',round(cap*Tr,0)])
w('recovery.csv',rec,['event','arrival_basis','arrival_frames_s','backlog_Mframes','capacity_basis','drain_frames_s','catchup_minutes','catchup_hours','trade_rows_s_at_capacity'])
# spike lag
sp=[]
for dur in (900,1800,3600):
  off=3*I['F_peak_hr']+A['A_rh_T']*A['A_rh_frame_eq_per_T']
  for cname,cap in [('1217',cap_lo),('1556',cap_hi)]:
    back=(off-cap)*dur; lag=back/cap
    base=I['F_mean']+A['A_rh_T']*A['A_rh_frame_eq_per_T']
    sp.append([dur,round(off,0),cname,round(back/1e6,3),round(lag,0),round(back/(cap-base)/60,1)])
w('spike_shared.csv',sp,['spike_seconds','offered_frames_s','capacity_basis','backlog_Mframes','head_of_line_lag_s_at_end','drain_minutes_after_spike_at_mean_arrival'])
# cliffs
cl=[]
free=I['ch_disk_total_gb']-I['ch_used_gb']
for nm,rate in [('wallet_tracker burst + organic (150+13)',163.0),('organic only (13)',13.0),('burst x2 (300+13)',313.0)]:
  cl.append(['CH local disk',nm,round(free,1),rate,round(free/rate,2),round((free-0.1*I['ch_disk_total_gb'])/rate,2)])
for nm,rate in [('0.34 GB/day (06 7-day slope)',0.34),('0.31 GB/day (72 h)',0.92/3),('0.21 GB/day (24 h)',0.21)]:
  h=I['redis_max_gb']-I['redis_used_gb']; cl.append(['Redis memory',nm,round(h,3),rate,round(h/rate,2),''])
rem=I['helius_remaining']; days=I['helius_days_left']
cl.append(['Helius credits','8.82 M/day cycle avg',round(rem/1e6,2),8.82,round(rem/I['helius_day'],2),''])
cl.append(['Helius required RPC cut','to finish cycle at 200 M',round(rem/1e6,2),round(rem/days/1e6,2),round(1-(rem/days-I['helius_ls_day'])/I['helius_rpc_day'],3),'fraction of RPC credits to remove'])
cl.append(['Indexer memory','single pod 20.39 of 21.47 GB',round(I['idx_limit_gb']-I['flood_single_pod_gb'],2),'',round(I['flood_single_pod_gb']/I['idx_limit_gb'],3),''])
w('cliffs.csv',cl,['resource','case','headroom_units','burn_units_per_day','days_to_full_or_ratio','days_to_90pct_disk_or_note'])
for r in cl: print(r)
for r in sp: print(r)

# ---------- costs ----------
base=I['azure_infra_month']; crow=[]
for o in out:
    design=o['design']; solF=o['_solF']; nrh=o['_nrh']
    if design=='shared':
        procs=max(1,math.ceil(o['_F']/(A['A_util']*I['cpu_env_low']))); idx=(procs-1)*A['P_D8']; idx_note='procs=%d (current code: singleton leader, >1 needs keyed partitions)'%procs
    else:
        idx=sum((max(1,math.ceil(f/(A['A_util']*I['cpu_env_low'])))-(1 if i==0 else 0))*(A['P_D8'] if f>0.5*I['F_mean'] else A['P_D4']) for i,f in enumerate(solF))+nrh*A['P_D4']; idx_note='one node per Solana-like stream beyond the first; RH-like = D4ps_v6 (ft-1 precedent)'
    ch_nodes=max(1,math.ceil(o['_chcpu']/I['ch_cpu_limit'])); ch=(ch_nodes-1)*(A['P_E4']+A['P_P30'])
    rm=(I['redis_used_gb']+o['_addmirror'])/I['redis_max_gb']
    if design=='isolated': red=(1 if o['_nrh']+len(solF)>1 else 0)*0.0; red_n=0
    red_n=max(0,math.ceil(rm)-1) if design!='isolated' else sum(1 for f in solF[1:])+nrh  # isolated: own Redis per extra chain
    red=red_n*A['P_D4']
    bn=max(1,math.ceil(o['_botd']/(0.8*I['botd_cores_limit']))); bot=(bn-1)*A['P_F8']
    stor=o['_perm']*365*A['P_blob_gb']/12*0  # placeholder replaced below
    perm_year_tb=o['_perm']*365/1e3; stor_month_end=(o['_perm']-I['ch_perm_gb_day'])*365*A['P_blob_gb']
    eg=(o['_eg']-I['ws_egress_mbs'])*2.592e6/1e3*A['P_egress_gb']
    hel=max(0,o['_cred']*30-I['helius_plan'])/1e6*A['P_helius_per_M']
    tot=base+idx+ch+red+bot+stor_month_end+eg+hel
    crow.append([o['scenario'],design,round(base),round(idx),round(ch),round(red),round(bot),round(stor_month_end),round(eg),round(hel),round(tot),round(perm_year_tb,2),idx_note])
w('costs.csv',crow,['scenario','design','baseline_azure_infra_month_billed','idx_nodes_delta','ch_nodes_delta','redis_nodes_delta','botd_nodes_delta','storage_year1_end_month_delta','ws_egress_delta','helius_overage_placeholder','total_month','perm_ch_growth_tb_year','idx_note'])
for r in crow: print(r[:11])
