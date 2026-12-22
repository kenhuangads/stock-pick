"""波段：15 年崩跌事件重放（numpy 版，口徑同 swing.py：隔日開盤進場、日K悲觀順序、鎖利移停＋地板遞減）。"""
import os
import numpy as np
from lab import *
CUR=dict(stop=7,mode='retrace',r=.5,tmin=8,tmax=30,min_hold=1,max_hold=10,lock_trail=8,max_locked=20,decay_start=5,decay_pp=2)
FOLD=dict(stop=7,mode=None,target=15,min_hold=5,max_hold=10,lock_trail=0,max_locked=10,decay_start=None,decay_pp=0)
def make_sim(p,cost=0.38):
    o,h,l,c=p.o,p.h,p.l,p.c; T=p.T; hi60=rmax(h,60); lim=p.lim
    def sim(t,j,R):
        fi=t+1
        if fi>=T or not np.isfinite(o[fi,j]) or not np.isfinite(c[fi,j]): return None
        c0=c[t,j]
        if o[fi,j]>=c0*(1+lim[fi]*0.985): return None      # 開盤漲停（含 tick 取整誤差）買不到
        f=float(o[fi,j]); stop=f*(1-R['stop']/100)
        if R['mode']=='retrace': tp=min(R['tmax'],max(R['tmin'],R['r']*(hi60[t,j]/f-1)*100))
        else: tp=R['target']
        tgt0=f*(1+tp/100) if tp else np.inf
        prev=c0; pend=False; lock=False; floor=peak=None; last=None; mfe=0
        for k in range(fi,min(T,fi+90)):
            O,H,L,C=o[k,j],h[k,j],l[k,j],c[k,j]
            if not np.isfinite(C): continue
            d=k-fi; last=(k,C); px=rs=None; mfe=max(mfe,H/f-1)
            tgt=tgt0
            if R['decay_pp'] and R['decay_start'] is not None and d>R['decay_start'] and not lock: tgt=min(tgt0,f*(1+max(R['tmin'],tp-R['decay_pp']*(d-R['decay_start']))/100))
            if pend: px,rs=O,'stop_lock'
            else:
                locked=C<=prev*(1-lim[k]*0.985) and L>=C*0.9999
                cs=max(floor,peak*(1-R['lock_trail']/100)) if lock else stop; sr='trail' if lock else 'stop'
                if d>=1 and O<=cs:
                    if locked and O<=C*1.0001: pend=True
                    else: px,rs=O,sr
                elif L<=cs:
                    if locked: pend=True
                    else: px,rs=cs,sr
                if px is None and not pend and not lock and d>=R['min_hold'] and H>=tgt:
                    if R['lock_trail'] and C>=tgt: lock,floor,peak=True,tgt,C
                    else: px,rs=max(O,tgt),'target'
                if px is None and not pend and d>=(R['max_locked'] if lock else R['max_hold']): px,rs=C,'time'
            if px is not None: return dict(t=t,j=j,fi=fi,xi=k,days=d,ret=(px/f-1)*100-cost,why=rs,mfe=mfe*100,tp=tp,fill=f)
            if lock: peak=max(peak,C)
            prev=C
        if last is None: return None
        return dict(t=t,j=j,fi=fi,xi=last[0],days=last[0]-fi,ret=(last[1]/f-1)*100-cost,why='open',mfe=mfe*100,tp=tp,fill=f)
    return sim
def signals(p,liq,L=None):
    """回傳 (R1 mask, R2c mask, dd60, volr, val20)。漲停門檻依當時漲跌幅限制等比縮放。"""
    c,o=p.c,p.o; chg=c/p.pc-1; hi=rmax(lag(p.h,1),60,40); dd=1-c/hi
    v20=rmean(lag(p.v,1),20,5); volr=p.v/v20; val20=rmean(p.val,20,5)
    d5=c/lag(c,5)-1; k=(p.lim/0.10)[:,None]
    R1=liq&(chg>=0.095*k)&(dd>=0.20); R2=liq&(d5<=-0.15*k)&(c>o)
    return R1,R2,dd,volr,val20
def prank(x):
    x=np.asarray(x,float); r=np.full(len(x),.5); ok=np.isfinite(x)
    if ok.sum()==1: r[ok]=1
    elif ok.sum()>1: r[np.where(ok)[0][np.argsort(x[ok],kind='stable')]]=np.arange(ok.sum())/(ok.sum()-1)
    return r
