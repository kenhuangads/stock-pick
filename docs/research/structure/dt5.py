"""當沖：橫斷面分數（walk-forward 岭回歸，目標＝放空報酬含鎖死罰則）× 市場狀態 × 停損；空單與恐慌日多單。"""
import os
from dtlib import *
import time; t0=time.time(); p=load(); F,ok,canL,canS,rL,rS,lockU,lockD=build(p); D=p.dates; yr=np.array([int(d[:4]) for d in D]); O2C=p.c/p.o-1
on=overnight(p); liq,ew,mk5,_=market(p); no=lag(p.o,-1); PEN=.07; COST=.0023; SLP=.002
names=[k for k in F if k!='gap']; P=len(names); st=np.searchsorted(D,'2012-03-01')
def rk(x):
    f=np.isfinite(x); r=np.zeros(len(x),np.float32)
    if f.sum()>1: r[np.where(f)[0][np.argsort(x[f],kind='stable')]]=np.linspace(-1,1,f.sum())
    return r
STOP=.04; lim=p.lim[:,None]
def short_ret(stop,maxgap=None):
    e=p.o; L=p.pc*(1+lim); hit=p.h>=e*(1+stop); inside=e*(1+stop)<L*.997
    r=np.where(hit&inside,-(stop+SLP),np.where(lockU,-(np.where(np.isfinite(no),no,p.c)/e-1+PEN),-(p.c/e-1))); return r-COST
def long_ret(stop):
    e=p.o; L=p.pc*(1-lim); hit=p.l<=e*(1-stop); inside=e*(1-stop)>L*1.003
    r=np.where(hit&inside,-(stop+SLP),np.where(lockD,np.where(np.isfinite(no),no,p.c)/e-1,p.c/e-1)); return r-COST
SR=short_ret(STOP); LR=long_ret(STOP)
XtX={};Xty={};cache={}
for t in range(st,p.T):
    m=ok[t]&np.isfinite(SR[t])
    if m.sum()<60: continue
    X=np.stack([rk(F[k][t][m]) for k in names],1); y=SR[t][m]; y=y-y.mean(); w=1/len(y); XtX[yr[t]]=XtX.get(yr[t],0)+X.T@X*w; Xty[yr[t]]=Xty.get(yr[t],0)+X.T@y*w; cache[t]=(np.where(m)[0],X)
days=np.array(sorted(cache)); SC={}; BETA={}
for y in range(2015,2027):
    A=sum(XtX[q] for q in XtX if q<y); B=sum(Xty[q] for q in Xty if q<y); b=np.linalg.solve(A+np.eye(P)*(yr[days]<y).sum()*.03,B); BETA[y]=b
    for t in days[yr[days]==y]: SC[t]=cache[t][1]@b
np.savez(S+"/data/dt5_beta.npz",names=np.array(names),beta=np.array([BETA[y] for y in sorted(BETA)]))
gapd=p.o/p.pc-1
def book(K,side='S',dayf=lambda t:True,pick=lambda t,j:True,R=None,label='',show=True):
    out={}
    for t in SC:
        if not dayf(t): continue
        idx=cache[t][0]; o_=idx[np.argsort(-SC[t] if side=='S' else SC[t],kind='stable')]; can=canS if side=='S' else canL; RR=R if R is not None else (SR if side=='S' else LR)
        L=[RR[t,j] for j in o_ if can[t,j] and pick(t,j)][:K]; 
        if L: out[t]=L
    T=np.array(sorted(out)); a=np.array([np.mean(out[t]) for t in T]); x=np.concatenate([out[t] for t in T]); y=yr[T]
    if show: print(f"{label:34s} 天{len(T):5d} n={len(x):6d} 淨均{x.mean()*100:+.3f}% 勝{(x>0).mean()*100:.0f}% t={tstat(a):+.1f} | "+" ".join(f"{q-2000}:{(a[y==q].mean()*100 if (y==q).any() else np.nan):+.2f}" for q in range(2015,2027)))
    return T,a,out
if __name__=="__main__":
    print(f"準備 {time.time()-t0:.0f}s"); 
    for K in (3,5,8,12,20): book(K,label=f"空 K={K} 停損4%")
    for thr in (-1,-1.5,-2,-3): book(8,dayf=lambda t:on[t]>thr,label=f"空 K=8 隔夜>{thr}%")
    book(8,dayf=lambda t:on[t]<=-2,label="（對照）空 K=8 隔夜≤-2%"); book(8,dayf=lambda t:-2<on[t]<=-1,label="（對照）空 K=8 隔夜-2~-1%")
    book(8,dayf=lambda t:on[t]>0,label="空 K=8 隔夜>0"); book(8,dayf=lambda t:on[t]>1,label="空 K=8 隔夜>1%")
    p5=np.concatenate([[np.nan],mk5[:-1]]); book(8,dayf=lambda t:p5[t]<=-8,label="（對照）空 K=8 前5日≤-8%"); book(8,dayf=lambda t:-8<p5[t]<=-4,label="（對照）空 K=8 前5日-8~-4%")
    print("--- 開盤跳空條件（開盤後才知道，個股）"); 
    for a,b in ((-.11,-.02),(-.02,0),(0,.01),(.01,.02),(.02,.03),(.03,.05),(.05,.11)): book(8,pick=lambda t,j:a<gapd[t,j]<=b,label=f"空 K=8 個股跳空 {a*100:.0f}~{b*100:.0f}%")
    print("--- 恐慌日做多"); 
    for thr in (-2,-3): 
        for K in (3,8,20): book(K,'L',dayf=lambda t:on[t]<=thr,label=f"多 K={K} 隔夜≤{thr}% 停損4%")
    print(f"{time.time()-t0:.0f}s")
