"""換股日運氣：偏移 0..10 日各跑一次，看分布（年化/回撤/夏普的中位與最差）。"""
import os
import rev2, sys; from rev2 import *
W=dict(yoy=1,hi=1); sd0=list(rev2.sd); bb=c[:,bx].astype(np.float64); 
for t in range(1,p.T): 
    if not np.isfinite(bb[t]): bb[t]=bb[t-1]
b120=np.array([np.nan]*119+[bb[i-119:i+1].mean() for i in range(119,p.T)]); b200=np.array([np.nan]*199+[bb[i-199:i+1].mean() for i in range(199,p.T)])
e=np.cumprod(1+np.nan_to_num(ew)); e200=np.array([np.nan]*199+[e[i-199:i+1].mean() for i in range(199,p.T)])
def met(nav,a=None,b=None):
    n=nav[np.isfinite(nav)]; d=D[np.isfinite(nav)]
    if a: m=(d>=a)&(d<b); n=n[m]
    r=n[1:]/n[:-1]-1; return (n[-1]/n[0])**(245/len(n))-1,(n/np.maximum.accumulate(n)-1).min(),r.mean()/r.std()*np.sqrt(245)
def dist(label,offs=range(0,11),**kw):
    M=[];H=[]
    for q in offs:
        rev2.sd=[None if x is None or x+q+1>=p.T else x+q for x in sd0]; nav,tr=rev2.port(W,**kw); M.append(met(nav)); H.append((met(nav,'2013','2020')[0],met(nav,'2020','2027')[0],np.mean([x[3] for x in tr]),len(tr)))
    rev2.sd=sd0; M=np.array(M)*[100,100,1]; H=np.array(H); print(f"{label:28s} 年化 中位{np.median(M[:,0]):+.1f}% 範圍[{M[:,0].min():+.0f},{M[:,0].max():+.0f}] | 回撤 中位{np.median(M[:,1]):.0f}% 最差{M[:,1].min():.0f}% | 夏普 中位{np.median(M[:,2]):.2f} 最差{M[:,2].min():.2f} | 13-19 {np.median(H[:,0])*100:+.0f}% 20-26 {np.median(H[:,1])*100:+.0f}% | 單筆{np.median(H[:,2])*100:+.1f}% 筆數{int(np.median(H[:,3]))}",flush=True)
J=sys.argv[1] if len(sys.argv)>1 and __name__=="__main__" else ""
if J=='1':
    i0=sd0[[k for k in range(K) if ym[k]==(2013,2)][0]]
    def etf(f):
        nav=np.full(p.T,np.nan); v=1.; pos=False
        for t in range(i0,p.T):
            if pos: v*=bb[t]/bb[t-1]
            nav[t]=v; w=bool(f(t)); 
            if w!=pos: v*=1-.0009; pos=w
        return nav
    for nm,f in {'0050 一直抱':lambda t:True,'0050 半年線（現行閒置）':lambda t:bb[t]>b120[t],'0050 200日線':lambda t:bb[t]>b200[t]}.items():
        nav=etf(f); a=met(nav); print(f"{nm:28s} 年化{a[0]*100:+.1f}% 回撤{a[1]*100:.0f}% 夏普{a[2]:.2f} | 13-19 {met(nav,'2013','2020')[0]*100:+.0f}% 20-26 {met(nav,'2020','2027')[0]*100:+.0f}%")
    x=np.where(np.arange(p.T)>=i0,e,np.nan); a=met(x); print(f"流動股等權（無成本）          年化{a[0]*100:+.1f}% 回撤{a[1]*100:.0f}% 夏普{a[2]:.2f}"); dist('N10'); dist('N10 緩衝10',buf=10)
if J=='2': dist('N15',N=15); dist('N20',N=20); 
if J=='3': dist('N20 緩衝20',N=20,buf=20); dist('N30',N=30)
if J=='4': dist('N10 0050>200日線',filt=lambda t:bb[t]>b200[t]); dist('N20 0050>200日線',N=20,filt=lambda t:bb[t]>b200[t])
if J=='5': dist('N20 等權>200MA',N=20,filt=lambda t:e[t]>e200[t]); dist('N20 0050>半年線',N=20,filt=lambda t:bb[t]>b120[t])
if J=='6': dist('N20 個股停損自高點-20%',N=20,stop=.2); dist('N10 個股自高點-20%',stop=.2)
