"""5 分K（近 60 日）：放空前 8 檔，開盤進場 vs 09:05/09:10/09:15/09:30 才進場；停損 4%（自進場價）、收盤補。"""
import os
from dt8 import *
s1,b1=fit(['lu1','ld1','o2c1','gap1','on20','o2c20','volr','clpos','dhi60','on5'])
raw=pickle.load(open(S+"/data/m5_60d.pkl","rb")); base=np.datetime64('1970-01-01','D'); di={int((np.datetime64(d,'D')-base).astype(int)):i for i,d in enumerate(D)}
bars={}
for c,v in raw.items():
    if not v or c not in p.cx: continue
    d=v['ts']//86400; j=p.cx[c]
    for x in np.unique(d):
        t=di.get(int(x)); 
        if t is None: continue
        a=v['arr'][:4,d==x]; a=a[:,np.isfinite(a).all(0)]
        if a.shape[1]>=40: bars[(t,j)]=a
ts=sorted({t for t,_ in bars}); print("5分K 天數",len(ts),D[ts[0]],D[ts[-1]],"股日",len(bars))
def sim(b,k,stop=.04):     # k=0 開盤價；k>=1 第 k 根收盤價進場
    e=b[0,0] if k==0 else b[3,k-1]; hi=b[1,k:] if k else b[1]
    hit=np.where(hi>=e*(1+stop))[0]
    return (-(stop+.002) if len(hit) else 1-b[3,-1]/e)-COST
def go(K,label,lo=-.02,hi=.02,thr=-2,side=1):
    res={k:[] for k in (0,1,2,3,6)}; dd=[]
    for t in ts:
        if t not in s1 or on[t]<=thr: continue
        idx=cache[t][0]; J=[j for j in idx[np.argsort(-s1[t],kind='stable')] if canS[t,j] and lo<gapd[t,j]<=hi and cheap(t,j) and (t,j) in bars][:K]
        for k in res: res[k].append(np.mean([sim(bars[(t,j)],k) for j in J]))
    print(f"{label:24s} 天{len(res[0])} "+" ".join(f"{['開盤','09:05','09:10','09:15','','','09:30'][k]} {np.mean(v)*100:+.3f}%(t{tstat(v):+.1f})" for k,v in res.items()))
for K in (4,8,12,20): go(K,f'空 K={K}')
# 開盤後前幾分鐘的價格走勢
J=[]
for t in ts:
    if t in s1: idx=cache[t][0]; J+=[bars[(t,j)][3,:12]/bars[(t,j)][0,0]-1 for j in idx[np.argsort(-s1[t],kind='stable')] if canS[t,j] and -.02<gapd[t,j]<=.02 and cheap(t,j) and (t,j) in bars][:8]
print("自開盤價累計(%)，每 5 分鐘：",np.round(np.mean(J,0)*100,2))
