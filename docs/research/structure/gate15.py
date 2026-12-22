"""15 年：閘門門檻／T1 去留／型態／出場參數。報告單筆均、逐事件加總（每筆 10%）、為正事件數。"""
import os
from combo import *
def rep(tr,label):
    if not tr: print(label,'無'); return
    x=np.array([a['ret'] for a in tr]); ev={}; last=-99; k=0
    for a in sorted(tr,key=lambda a:a['t']):
        if a['t']-last>15: k+=1
        last=a['t']; ev.setdefault(k,[]).append(a['ret'])
    s=[sum(v)*.1 for v in ev.values()]; w=x[x>0].sum(); l=-x[x<=0].sum()
    print(f"{label:40s} 筆{len(x):4d} 均{x.mean():+6.2f}% 勝{(x>0).mean()*100:3.0f}% PF{w/l:5.2f} | 事件{len(s)} 正{sum(v>0 for v in s)} 合計{sum(s):+6.1f}點 最差事件{min(s):+.1f} | "+" ".join(f"{v:+.0f}" for v in s))
C=TL.CUR; part=sys.argv[1]
if part=='g':
    rep(crash(),'現行 T1≤-13(R2c,3) T2≤-3&≥3'); rep(crash(t1=None),'關 T1'); rep(crash(t1=-15),'T1≤-15'); rep(crash(t1=-18),'T1≤-18'); rep(crash(t1=-10),'T1≤-10')
    for a in (-2,-4,-5,-6): rep(crash(t1=None,t2=a),f'關T1 T2 5日≤{a}')
    for a in (2,2.5,3.5,4,5): rep(crash(t1=None,t2d=a),f'關T1 T2 當日≥{a}')
    rep(crash(t1=None,setups=('R1',)),'關T1 只做 R1'); rep(crash(t1=None,setups=('R2c',)),'關T1 只做 R2c')
else:
    for nm,u in {'停損5':dict(stop=5),'停損10':dict(stop=10),'停損12':dict(stop=12),'持有15日':dict(max_hold=15),'持有7日':dict(max_hold=7),'持有20日':dict(max_hold=20),'地板上限20':dict(tmax=20),'地板上限25':dict(tmax=25),'地板上限40':dict(tmax=40),'移停5':dict(lock_trail=5),'移停12':dict(lock_trail=12),'無地板遞減':dict(decay_pp=0),'遞減3':dict(decay_pp=3)}.items(): rep(crash({**C,**u},t1=None),f'關T1 {nm}')
    rep(crash(TL.FOLD,t1=None),'關T1 舊出場 F'); 
    for cap in (5,15,20): rep(crash(t1=None,cap=cap),f'關T1 上限{cap}檔')
