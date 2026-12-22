"""隔夜單：收盤買、隔日開盤賣（成本 0.38%）。A＝用當日收盤資訊（13:25 近似）；B＝只用前一日資訊（前晚名單）。"""
import os
from dt5 import *
ro=no/p.c-1; ro=np.where(np.abs(ro)<=.105,ro,np.nan); L=p.pc*(1+lim); buy=np.isfinite(p.c)&~(p.c>=L*.985/1.0*1.0) ; buy=np.isfinite(p.c)&(p.c<p.pc*(1+lim*.985))
F0={k:lag(v,-1) for k,v in F.items() if k!='gap'}      # t 日收盤後的特徵
def runo(FF,sh,label):
    XX={};XY={};C={}
    for t in range(st,p.T-1):
        m=ok[t]&np.isfinite(ro[t])&buy[t]
        if m.sum()<60: continue
        X=np.stack([rk(FF[k][t][m]) for k in names],1); y=ro[t][m]; y=y-y.mean(); w=1/len(y); XX[yr[t]]=XX.get(yr[t],0)+X.T@X*w; XY[yr[t]]=XY.get(yr[t],0)+X.T@y*w; C[t]=(np.where(m)[0],X)
    d=np.array(sorted(C)); T=[];a=[];g=[]; 
    for y in range(2015,2027):
        A=sum(XX[q] for q in XX if q<y); B=sum(XY[q] for q in XY if q<y); b=np.linalg.solve(A+np.eye(P)*(yr[d]<y).sum()*.03,B)
        for t in d[yr[d]==y]: i,X=C[t]; o_=np.argsort(-(X@b),kind='stable')[:8]; T.append(t); a.append(np.mean(ro[t,i[o_]])); g.append(np.nanmean(ro[t,i]))
    T=np.array(T);a=np.array(a);g=np.array(g); y=yr[T]; print(f"{label:26s} 全宇宙隔夜毛{g.mean()*100:+.3f}% 前8毛{a.mean()*100:+.3f}% 淨{(a.mean()-.0038)*100:+.3f}% t={tstat(a-.0038):+.1f} | 淨逐年 "+" ".join(f"{q-2000}:{(a[y==q].mean()-.0038)*100:+.2f}" for q in range(2015,2027)))
runo(F0,0,'A 當日收盤資訊'); runo(F,1,'B 前一日資訊')
