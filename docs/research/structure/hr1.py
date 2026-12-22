"""小時K（約 3 年）：流動高波動股盤中各時段報酬，全體與放空前 8 檔。"""
import os
from dt5 import *
raw=pickle.load(open(S+"/data/hourly2y.pkl","rb")); print("小時K 檔數",sum(1 for v in raw.values() if v))
H=np.full((p.T,p.N,6),np.nan,np.float32)   # 09,10,11,12,13 點開盤價 + 收盤（以原始價比值）
HX=np.full((p.T,p.N,5),np.nan,np.float32); base=np.datetime64('1970-01-01','D'); di={int((np.datetime64(d,'D')-base).astype(int)):i for i,d in enumerate(D)}
for c,v in raw.items():
    if not v or c not in p.cx: continue
    j=p.cx[c]; d=v['ts']//86400; h=(v['ts']%86400)//3600; o_=v['arr'][0]; hi=v['arr'][1]; cl=v['arr'][3]
    for a in range(len(d)):
        t=di.get(int(d[a])); k=int(h[a])-9
        if t is None or not 0<=k<=4 or not np.isfinite(o_[a]): continue
        H[t,j,k]=o_[a]; HX[t,j,k]=hi[a]; H[t,j,5]=cl[a]
np.savez(S+"/data/hourly_panel.npz",H=H,HX=HX)
seg=['09→10','10→11','11→12','12→13','13→收']; ts=[t for t in SC if np.isfinite(H[t]).any()]; print("天數",len(ts))
def show(nm,sel):
    A=[]
    for t in ts:
        J=sel(t); q=H[t,J]; 
        if len(J)==0: continue
        r=q[:,1:]/q[:,:-1]-1; A.append(np.nanmean(r,0))
    A=np.array(A)*100; print(f"{nm:20s} "+" ".join(f"{s} {np.nanmean(A[:,i]):+.3f}(t{tstat(A[:,i]):+.1f})" for i,s in enumerate(seg)), f"合 {np.nansum(np.nanmean(A,0)):+.2f}%")
show("全宇宙",lambda t:cache[t][0])
top=lambda t,K,f=lambda t,j:True:[j for j in cache[t][0][np.argsort(-SC[t],kind='stable')] if canS[t,j] and f(t,j)][:K]
show("放空前8",lambda t:top(t,8)); show("放空前8 跳空-2~2%",lambda t:top(t,8,lambda t,j:-.02<gapd[t,j]<=.02)); show("放空前20",lambda t:top(t,20))
for y in (2024,2025,2026): ts0=ts; ts=[t for t in ts0 if yr[t]==y]; show(f"放空前8 跳空±2% {y}",lambda t:top(t,8,lambda t,j:-.02<gapd[t,j]<=.02)); ts=ts0
