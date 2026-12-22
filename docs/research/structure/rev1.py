"""研究二：月營收動能（2012-）。先看單因子月度橫斷面，再看投組。"""
import os
import sys; sys.path.insert(0,os.environ.get("STOCK_LAB", os.path.expanduser("~/stock-lab")))
from revlib import *
p=load(); liq,ew,mk5,nl=market(p); D=p.dates; ym,rev,lm,ly,miss=load_rev(p); sd=signal_days(p,ym); K=len(ym)
print("月份",ym[0],ym[-1],"每年 營收公司/缺價格（下市或無資料）："+" ".join(f"{y}:{int(np.isfinite(rev[[i for i,x in enumerate(ym) if x==(y,6)][0]]).sum())}/{len(miss.get([i for i,x in enumerate(ym) if x==(y,6)][0],[]))}" for y in range(2012,2027) if (y,6) in ym))
c,o=p.c,p.o; ma60=rmean(c,60,50); ma20=rmean(c,20,15); hi250=rmax(p.h,250,200); hi60=rmax(p.h,60,50); atr=rmean((p.h-p.l)/c,20,15)
with np.errstate(all='ignore'):
    yoy=rev/ly-1; yoy=np.where(ly>1000,yoy,np.nan)
    r3=np.nanmean(np.stack([rev,lag(rev,1),lag(rev,2)]),0)
    r12=np.nanmean(np.stack([lag(rev,i) for i in range(12)]),0); 
    prev12=np.nanmax(np.stack([lag(rev,i) for i in range(1,13)]),0); nh12=rev>prev12
    r3max=np.nanmax(np.stack([lag(r3,i) for i in range(1,13)]),0); nh3=r3>r3max
    y3=r3/np.nanmean(np.stack([lag(rev,i) for i in range(12,15)]),0)-1; y12=r12/np.nanmean(np.stack([lag(rev,i) for i in range(12,24)]),0)-1; acc=y3-y12
def fwd(k):   # 訊號日 t 隔日開盤 → 下一個訊號日的隔日開盤
    t,u=sd[k],sd[k+1] if k+1<K else None
    if t is None or t+1>=p.T: return None
    e=o[u+1] if (u is not None and u+1<p.T) else c[p.T-1]; b=o[t+1]
    bad=b>=c[t]*(1+p.lim[t+1]*0.985)                    # 開盤漲停買不到
    e2=np.where(np.isfinite(e),e,np.nan); r=e2/b-1; return np.where(bad,np.nan,r)
F={}
def sect(name,fn,q=5):
    res=[]
    for k in range(14,K-1):
        t=sd[k]
        if t is None: continue
        f=fwd(k); 
        if f is None: continue
        x=fn(k,t); ok=liq[t]&np.isfinite(x)&np.isfinite(f)
        if ok.sum()<40: continue
        xs,fs=x[ok],np.clip(f[ok],-.6,1.5); o_=np.argsort(xs,kind='stable'); parts=np.array_split(fs[o_],q); res.append((ym[k],[a.mean() for a in parts],fs.mean()))
    M=np.array([r[1] for r in res]); mk=np.array([r[2] for r in res]); ls=M[:,-1]-mk
    y=np.array([r[0][0]+(r[0][1]//12) for r in res])
    print(f"{name:18s} 月均超額(最高組−市場){ls.mean()*100:+.2f}% t={tstat(ls):+.1f} | 各組−市場 "+" ".join(f"{(M[:,i]-mk).mean()*100:+.2f}" for i in range(q))+" | 前半{:+.2f} 後半{:+.2f}".format(ls[y<2020].mean()*100,ls[y>=2020].mean()*100)+f" | 勝月{(ls>0).mean()*100:.0f}%")
sect("YoY",lambda k,t:yoy[k]); sect("3月均YoY",lambda k,t:y3[k]); sect("YoY加速(3-12)",lambda k,t:acc[k]); sect("MoM",lambda k,t:rev[k]/lm[k]-1)
sect("3月均/12月均",lambda k,t:r3[k]/r12[k]); sect("動能60日",lambda k,t:c[t]/c[t-60]-1); sect("動能120日",lambda k,t:c[t]/c[t-120]-1); sect("動能20日",lambda k,t:c[t]/c[t-20]-1)
sect("距250日高",lambda k,t:c[t]/hi250[t]); sect("低波動",lambda k,t:-atr[t]); sect("距60MA",lambda k,t:c[t]/ma60[t]-1); sect("成交值小",lambda k,t:-rmv[t]) if False else None
