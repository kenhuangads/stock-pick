"""事件時間：選股後第 1..21 個交易日的超額報酬（相對流動股等權），N=10/20/40；並測進場日偏移（月內第幾日）。"""
import os
from rev2 import *
W=dict(yoy=1,hi=1); r=c/p.pc-1; r=np.where(np.abs(r)<=.11,r,np.nan); on_=np.where(np.abs(o/p.pc-1)<=.11,o/p.pc-1,np.nan); ks=[k for k in range(K) if ym[k]>=(2013,2) and sd[k] is not None]
def prof(N,off=0,w=W,lagm=0,H=21):
    A=np.full((len(ks),H),np.nan)
    for a,k in enumerate(ks):
        t=sd[k]+off
        if t+H+1>=p.T or t<260: continue
        s=score(k-lagm,t,w); J=np.argsort(-s,kind='stable')[:N]
        for h in range(H):
            u=t+1+h; x=r[u,J] if h else (c[u,J]/o[u,J]-1); m=ew[u] if h else np.nanmean((c[u]/o[u]-1)[liq[u]]); A[a,h]=np.nanmean(x)-m
    return A
yk=np.array([ym[k][0] for k in ks])
for N in (10,20,40):
    A=prof(N)*100; cum=np.nancumsum(np.nanmean(A,0)); print(f"N={N} 累計超額%：第1日{cum[0]:+.2f} 3日{cum[2]:+.2f} 5日{cum[4]:+.2f} 8日{cum[7]:+.2f} 10日{cum[9]:+.2f} 15日{cum[14]:+.2f} 21日{cum[20]:+.2f} | 前5日 t={tstat(np.nansum(A[:,:5],1)):.1f} 6~10日 t={tstat(np.nansum(A[:,5:10],1)):.1f} 11~21日 t={tstat(np.nansum(A[:,10:],1)):.1f} | 前5日 2013-19 {np.nansum(A[yk<2020][:,:5],1).mean():+.2f} 2020-26 {np.nansum(A[yk>=2020][:,:5],1).mean():+.2f}；6~21日 {np.nansum(A[yk<2020][:,5:],1).mean():+.2f}/{np.nansum(A[yk>=2020][:,5:],1).mean():+.2f}")
print("進場偏移（相對 10 日後首個交易日）N=20 之後 10 日累計超額：")
for off in (-8,-6,-4,-2,-1,0,1,2,3,5,8,10): 
    A=prof(20,off,lagm=0 if off>=0 else 0,H=10)*100; x=np.nansum(A,1); lab='（偷看：營收尚未全公布）' if off<0 else ''
    B=prof(20,off,lagm=1,H=10)*100; print(f"   {off:+d} 日：當月營收 {x.mean():+.2f}% t={tstat(x):+.1f} {lab}| 用上月營收 {np.nansum(B,1).mean():+.2f}% t={tstat(np.nansum(B,1)):+.1f}")
