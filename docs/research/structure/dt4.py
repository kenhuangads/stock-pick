"""市場層級：全宇宙開→收 的條件均值（隔夜美股、前日市場、5 日市場、開盤跳空、星期、前日開收）。"""
import os
from dtlib import *
p=load(); F,ok,canL,canS,rL,rS,lockU,lockD=build(p); D=p.dates; yr=np.array([int(d[:4]) for d in D]); on=overnight(p); liq,ew,mk5,_=market(p)
O=np.where(ok,p.c/p.o-1,np.nan); G=np.where(ok,p.o/p.pc-1,np.nan); st=np.searchsorted(D,'2012-03-01')
with np.errstate(all='ignore'): m=np.nanmean(O,1); g=np.nanmean(G,1); up=np.nanmean(np.where(np.isfinite(G),(G>0).astype(float),np.nan),1)
m[:st]=np.nan; pm=np.concatenate([[np.nan],m[:-1]]); pe=np.concatenate([[np.nan],ew[:-1]]); p5=np.concatenate([[np.nan],mk5[:-1]])
br=np.array([np.nan]*p.T); r=p.c/p.pc-1; L=np.where(liq,r,np.nan); 
with np.errstate(all='ignore'): b=np.nanmean(np.where(np.isfinite(L),(L>0).astype(float),np.nan),1)
b5=np.concatenate([[np.nan],np.convolve(np.nan_to_num(b,nan=.5),np.ones(5)/5,'full')[:p.T-1]])
wd=(D.astype('datetime64[D]').astype(int)+3)%7
def tab(nm,x,edges):
    print(nm); 
    for lo,hi in zip(edges[:-1],edges[1:]):
        k=(x>lo)&(x<=hi)&np.isfinite(m)
        if k.sum()<15: continue
        r1=k&(yr>=2022); print(f"   {lo:>6}~{hi:<6} 天{k.sum():4d} 開→收 {m[k].mean()*100:+.2f}% t={tstat(m[k]):+.1f} σ{m[k].std()*100:.1f} | 2022後 {m[r1].mean()*100:+.2f}% ({r1.sum()})")
inf=99
tab("隔夜美股加權%",on,[-inf,-3,-2,-1,-.3,.3,1,2,3,inf]); tab("前日等權%",pe*100,[-inf,-4,-2,-1,0,1,2,4,inf]); tab("前日止5日累計%",p5,[-inf,-13,-8,-5,-2,0,2,5,10,inf])
tab("寬度5MA（主方向判定）",b5,[0,.3,.4,.5,.6,.7,1]); tab("開盤等權跳空%",g*100,[-inf,-3,-2,-1,-.3,.3,1,2,3,inf]); tab("開盤上漲家數占比",up,[-.01,.1,.2,.3,.4,.5,.6,.7,.8,.9,1.01]); tab("前日全宇宙開→收%",pm*100,[-inf,-3,-2,-1,0,1,2,inf]); tab("星期(1=一)",wd+1,[0,1,2,3,4,5])
