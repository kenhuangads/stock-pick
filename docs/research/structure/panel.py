"""長期面板：把 daily15y.pkl 轉成 (T×N) float32 矩陣，存 npz（還原價＋原始量值）。"""
import os
import pickle, numpy as np, time, sys
S=os.environ.get("STOCK_LAB", os.path.expanduser("~/stock-lab"))
def build():
    raw=pickle.load(open(S+"/data/daily15y.pkl","rb")); raw={c:v for c,v in raw.items() if v and len(v['ts'])>=60}
    day=lambda ts: (ts//86400).astype(np.int64)
    alld=np.unique(np.concatenate([day(v['ts']) for v in raw.values()])); 
    cnt=np.zeros(len(alld)); 
    for v in raw.values(): cnt[np.searchsorted(alld,np.unique(day(v['ts'])))]+=1
    live=np.array([np.median(cnt[max(0,i-30):i+31]) for i in range(len(alld))])
    keep=cnt>=0.5*live; alld=alld[keep]; T=len(alld); codes=sorted(raw); N=len(codes)
    P={k:np.full((T,N),np.nan,np.float32) for k in ('o','h','l','c','v','rc')}
    for j,c in enumerate(codes):
        v=raw[c]; d=day(v['ts']); ix=np.searchsorted(alld,d); ok=(ix<T); ix2=np.minimum(ix,T-1); ok&=alld[ix2]==d
        o,h,l,cl,vol=v['arr']; adj=v['adj'] if v['adj'] is not None else cl
        good=ok&(cl>0)&(o>0)&(h>=l)&(vol>0)&np.isfinite(cl)&np.isfinite(o)&np.isfinite(adj)
        f=np.where(cl>0,adj/cl,np.nan); k=ix2[good]
        P['o'][k,j]=(o*f)[good]; P['h'][k,j]=(np.maximum(h,np.maximum(o,cl))*f)[good]; P['l'][k,j]=(np.minimum(l,np.minimum(o,cl))*f)[good]; P['c'][k,j]=(cl*f)[good]
        P['v'][k,j]=vol[good]; P['rc'][k,j]=cl[good]
    dates=np.array([str(np.datetime64('1970-01-01')+np.timedelta64(int(d),'D')) for d in alld])
    np.savez(S+"/data/panel.npz",dates=dates,codes=np.array(codes),**P); print("panel",T,N,dates[0],dates[-1])
if __name__=="__main__": t=time.time(); build(); print(f"{time.time()-t:.0f}s")
