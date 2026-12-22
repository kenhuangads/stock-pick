"""月營收：簡單兩因子 vs 其他組合 vs walk-forward 岭回歸（樣本外 2016-）。多換股日平均，前 20 檔 21 日超額。"""
import os
from rev2 import *
ks=[k for k in range(26,K) if sd[k] is not None]; H=21; atr=rmean((p.h-p.l)/c,20,15); hi60=rmax(p.h,60,50); ma20=rmean(c,20,15)
with np.errstate(all='ignore'):
    prev=np.nanmax(np.stack([lag(rev,i) for i in range(1,13)]),0); mom=rev/lm-1; dy=yoy-lag(yoy,1); y1=lag(yoy,1); hi36=np.nanmax(np.stack([lag(rev,i) for i in range(1,25)]),0)
def fs(k,t):
    return dict(yoy=yoy[k],y3=y3[k],acc=acc[k],rr=rr[k],mom=mom[k],dy=dy[k],nh=rev[k]/prev[k],nh24=rev[k]/hi36[k],hi=c[t]/hi250[t],hi60=c[t]/hi60[t],m20=c[t]/c[t-20]-1,m60=c[t]/c[t-60]-1,m120=c[t]/c[t-120]-1,vol=-atr[t],val=-val20[t],d20=c[t]/ma20[t]-1,m5=c[t]/c[t-5]-1)
nm=list(fs(30,sd[30])); P_=len(nm); DAT={}
for q in range(0,11,2):
    for k in ks:
        t=sd[k]+q
        if t+H+1>=p.T: continue
        y=c[t+H]/o[t+1]-1; ok=liq[t]&np.isfinite(y)&(o[t+1]<c[t]*(1+p.lim[t+1]*.985)); f=fs(k,t); J=np.where(ok&np.isfinite(f['yoy'])&np.isfinite(f['hi']))[0]
        if len(J)<60: continue
        o1=np.ones(p.N,bool); X=np.stack([np.nan_to_num(pr(np.where(np.isin(np.arange(p.N),J),f[a],np.nan),o1)[J],nan=.5)*2-1 for a in nm],1); DAT[(q,k)]=(X,np.clip(y[J]-y[J].mean(),-.5,1.0),y[J]-np.nanmean(y[ok]),ym[k][0])
def report(label,sc,ymin=2016):
    R={}; 
    for (q,k),(X,yc,yy,Y) in DAT.items():
        if Y<ymin: continue
        s=sc(X,Y); 
        if s is None: continue
        o_=np.argsort(-s,kind='stable')[:20]; R.setdefault(k,[]).append(yy[o_].mean())
    a=np.array([np.mean(v) for v in R.values()])*100; yv=np.array([ym[k][0] for k in R]); print(f"{label:32s} 前20檔 月超額 {a.mean():+.2f}% t={tstat(a):.1f} 勝月{(a>0).mean()*100:.0f}% | 16-20 {a[yv<=2020].mean():+.2f} 21-23 {a[(yv>2020)&(yv<=2023)].mean():+.2f} 24-26 {a[yv>=2024].mean():+.2f} | 最差月{a.min():+.1f}")
ix={a:i for i,a in enumerate(nm)}; comb=lambda **w:(lambda X,Y:sum(v*X[:,ix[k]] for k,v in w.items()))
for lab,w in {'YoY+近高（簡單）':dict(yoy=1,hi=1),'YoY+近高+3/12比':dict(yoy=1,hi=1,rr=1),'YoY+近高+加速':dict(yoy=1,hi=1,acc=1),'YoY+近高+創高':dict(yoy=1,hi=1,nh=1),'YoY+近高+低波動':dict(yoy=1,hi=1,vol=.5),'YoY+近高+高波動':dict(yoy=1,hi=1,vol=-.5),'YoY+近高+小成交值':dict(yoy=1,hi=1,val=.5),'YoY+近高+近60高':dict(yoy=1,hi=1,hi60=1),'YoY+近高+年增加速(月)':dict(yoy=1,hi=1,dy=1)}.items(): report(lab,comb(**w))
beta={}
for Y in range(2016,2027):
    A=np.zeros((P_,P_)); B=np.zeros(P_); n=0
    for (q,k),(X,yc,yy,y0) in DAT.items():
        if y0<Y: A+=X.T@X/len(yc); B+=X.T@yc/len(yc); n+=1
    beta[Y]=np.linalg.solve(A+np.eye(P_)*n*.1,B)
report('岭回歸 17 因子（walk-forward）',lambda X,Y:X@beta[Y]); b=beta[2026]; print('2026 係數(%)',[(nm[i],round(b[i]*100,2)) for i in np.argsort(-np.abs(b))])
