"""月營收動能投組：每月 10 日後第一個交易日收盤選股、隔日開盤換股。成本每邊 0.19%（來回 0.38%）＋滑價 0.1%/邊。"""
import os
from revlib import *
import itertools, time; t0=time.time()
p=load(); liq,ew,mk5,nl=market(p); D=p.dates; ym,rev,lm,ly,miss=load_rev(p); sd=signal_days(p,ym); K=len(ym); c,o=p.c,p.o
with np.errstate(all='ignore'):
    yoy=np.where(ly>1000,rev/ly-1,np.nan); r3=np.nanmean(np.stack([rev,lag(rev,1),lag(rev,2)]),0); r12=np.nanmean(np.stack([lag(rev,i) for i in range(12)]),0)
    y3=r3/np.nanmean(np.stack([lag(rev,i) for i in range(12,15)]),0)-1; y12=r12/np.nanmean(np.stack([lag(rev,i) for i in range(12,24)]),0)-1; acc=y3-y12; rr=r3/r12; nh=rev>np.nanmax(np.stack([lag(rev,i) for i in range(1,13)]),0)
hi250=rmax(p.h,250,200); ma60=rmean(c,60,50); ma120=rmean(c,120,100); val20=rmean(p.val,20,15)
bx=p.cx['0050']; ma120b=rmean(c[:,[bx]],120,100)[:,0]
def pr(x,ok):
    r=np.full(len(x),np.nan); i=np.where(ok&np.isfinite(x))[0]; r[i[np.argsort(x[i],kind='stable')]]=np.linspace(0,1,len(i)) if len(i)>1 else .5; return r
def score(k,t,w):
    ok=liq[t]; S_=0; W=0
    for nm,q in w.items():
        x={'yoy':yoy[k],'y3':y3[k],'acc':acc[k],'rr':rr[k],'hi':c[t]/hi250[t],'m60':c[t]/c[t-60]-1,'m120':c[t]/c[t-120]-1,'d60':c[t]/ma60[t]-1}[nm]; S_=S_+q*np.nan_to_num(pr(x,ok),nan=.0); W+=q
    return np.where(ok,S_/W,-1)
def port(w,N=10,buf=0,filt=None,stop=None,start=(2013,2),cost=.0029,ret=False,extra=None):
    """等權 N 檔；buf＝續抱緩衝名次；stop＝收盤自進場後高點回落出場(現金到下次換股)。回傳日淨值（還原價）。"""
    nav=np.full(p.T,np.nan); v=1.0; hold={}; tr=[]; cash=1.0
    ks=[k for k in range(K) if ym[k]>=start and sd[k] is not None and sd[k]+1<p.T]; sig={sd[k]:k for k in ks}; s0=sd[ks[0]]; 
    pos={}  # j->(shares, entry, peak, ti)
    pending=None; exits=set()
    for t in range(s0,p.T):
        if pending is not None or exits:
            px=np.where(np.isfinite(o[t]),o[t],np.nan)
            def val(): return cash+sum(q[0]*(px[j] if np.isfinite(px[j]) else q[4]) for j,q in pos.items())
            for j in list(exits):
                if j in pos and np.isfinite(px[j]): q=pos.pop(j); cash+=q[0]*px[j]*(1-cost); tr.append((q[3],t,j,px[j]*(1-cost)/(q[1]*(1+0))-1-cost))
            exits=set(j for j in exits if j in pos)
            if pending is not None:
                tgt=pending; pending=None; V=val()
                for j in list(pos):
                    if j not in tgt and np.isfinite(px[j]): q=pos.pop(j); cash+=q[0]*px[j]*(1-cost); tr.append((q[3],t,j,px[j]*(1-cost)/q[1]-1-cost))
                new=[j for j in tgt if j not in pos and np.isfinite(px[j]) and px[j]<c[t-1,j]*(1+p.lim[t]*.985)]
                for j in new:
                    a=min(V/N,cash/(1+cost)); 
                    if a>V/N*.3: pos[j]=(a/px[j],px[j],px[j],t,px[j]); cash-=a*(1+cost)
        for j,q in list(pos.items()):
            if np.isfinite(c[t,j]): pos[j]=(q[0],q[1],max(q[2],c[t,j]),q[3],c[t,j])
        nav[t]=cash+sum(q[0]*q[4] for q in pos.values())
        if stop:
            for j,q in pos.items():
                if q[4]<=q[2]*(1-stop): exits.add(j)
        if filt is not None and not filt(t): 
            if pos: exits|=set(pos)
        if t in sig:
            k=sig[t]; s_=score(k,t,w); 
            if extra is not None: s_=np.where(extra(k,t),s_,-1)
            order=np.argsort(-s_,kind='stable'); order=[j for j in order[:N*6] if s_[j]>0]; keep=[j for j in order[:N+buf] if j in pos]; tgt=(keep+[j for j in order if j not in keep])[:N]
            if filt is not None and not filt(t): tgt=[]
            pending=set(tgt)
    return (nav,tr)
def stats(nav,tr,label):
    n=nav[np.isfinite(nav)]; d=D[np.isfinite(nav)]; r=n[1:]/n[:-1]-1; Y=len(n)/245; cagr=(n[-1]/n[0])**(1/Y)-1; mdd=(n/np.maximum.accumulate(n)-1).min(); sh=r.mean()/r.std()*np.sqrt(245)
    ys=[]; 
    for y in range(2013,2027):
        i=np.where(np.char.startswith(d,str(y)))[0]
        if len(i)>1: ys.append((n[i[-1]]/n[max(i[0]-1,0)]-1)*100)
    x=np.array([a[3] for a in tr]) if tr else np.array([0.]); dd=np.array([a[1]-a[0] for a in tr]) if tr else np.array([0])
    print(f"{label:34s} 年化{cagr*100:+5.1f}% 回撤{mdd*100:5.0f}% 夏普{sh:.2f} | 單筆{x.mean()*100:+.1f}% 勝{(x>0).mean()*100:.0f}% ≥15%:{(x>=.15).mean()*100:.0f}% 持{np.median(dd):.0f}日 n={len(x)} | "+" ".join(f"{a:+.0f}" for a in ys))
if __name__=="__main__":
    b=c[:,bx]; i0=[k for k in range(K) if ym[k]==(2013,2)][0]; nv=np.where(np.arange(p.T)>=sd[i0],b,np.nan); stats(nv,[], '對照 0050 含息')
    e=np.cumprod(1+np.nan_to_num(ew)); stats(np.where(np.arange(p.T)>=sd[i0],e,np.nan),[], '對照 流動股等權(無成本)')
    bull=lambda t:c[t,bx]>ma120b[t]
    W={'YoY':dict(yoy=1),'YoY+近高':dict(yoy=1,hi=1),'加速+近高':dict(acc=1,hi=1),'3/12比+近高':dict(rr=1,hi=1),'YoY+加速+近高':dict(yoy=1,acc=1,hi=1),'YoY+3/12比+近高+動能120':dict(yoy=1,rr=1,hi=1,m120=1)}
    for nm,w in W.items(): stats(*port(w),nm+' N10')
    w=W['YoY+加速+近高']; stats(*port(w,buf=10),'同上 續抱緩衝10'); stats(*port(w,N=20,buf=20),'同上 N20 緩衝20'); stats(*port(w,filt=bull),'同上 0050>半年線才持有'); stats(*port(w,buf=10,filt=bull),'緩衝10＋半年線')
    print(f"{time.time()-t0:.0f}s")
