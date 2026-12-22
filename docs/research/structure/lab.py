"""共用：載入面板、滾動指標（numpy）、市場壓力計、日期工具。"""
import os
import numpy as np, pickle, os
S=os.environ.get("STOCK_LAB", os.path.expanduser("~/stock-lab"))
def rmean(x,n,minp=None):
    minp=minp or n; ok=np.isfinite(x); z=np.where(ok,x,0).astype(np.float64)
    cs=np.vstack([np.zeros((1,x.shape[1])),np.cumsum(z,0)]); cn=np.vstack([np.zeros((1,x.shape[1])),np.cumsum(ok,0)])
    T=x.shape[0]; lo=np.maximum(0,np.arange(1,T+1)-n); s=cs[1:]-cs[lo]; k=cn[1:]-cn[lo]
    with np.errstate(all='ignore'): return np.where(k>=minp,s/k,np.nan).astype(np.float32)
def rmax(x,n,minp=None,fn=np.fmax):
    """含當日的 n 日極值（倍增法，O(log n)）。"""
    out=x.copy(); w=1
    while w*2<=n:
        s=np.full_like(out,np.nan); s[w:]=out[:-w]; out=fn(out,s); w*=2
    if w<n: s=np.full_like(out,np.nan); s[n-w:]=out[:-(n-w)]; out=fn(out,s)
    if minp:
        k=rmean(np.isfinite(x).astype(np.float32),n,1)*np.minimum(np.arange(1,len(x)+1),n)[:,None]; out=np.where(k>=minp,out,np.nan)
    return out
def rmin(x,n,minp=None): return rmax(x,n,minp,np.fmin)
def lag(x,k):
    s=np.full_like(x,np.nan)
    if k>0: s[k:]=x[:-k]
    elif k<0: s[:k]=x[-k:]
    else: s=x.copy()
    return s
class Panel: pass
def load(start=None):
    z=np.load(S+"/data/panel.npz",allow_pickle=False); p=Panel(); p.dates=z['dates']; p.codes=z['codes']
    for k in ('o','h','l','c','v','rc'): setattr(p,k,z[k])
    p.is_etf=np.array([c.startswith('00') for c in p.codes]); p.T,p.N=p.c.shape; p.ix={d:i for i,d in enumerate(p.dates)}
    p.cx={c:i for i,c in enumerate(p.codes)}
    p.val=p.rc*p.v; p.pc=lag(p.c,1)
    # 停牌後補前值的前收（最多 5 日）
    p.lim=np.where(p.dates<'2015-06-01',0.07,0.10).astype(np.float32)   # 漲跌幅限制
    return p
def market(p,minval=5e7,win=20,minp=5):
    """與 swing.compute_gauge 同口徑：20 日均成交值 ≥5,000 萬、股價 10~1,000 的等權日報酬、5 日累計。"""
    v20=rmean(p.val,win,minp); liq=(v20>=minval)&(p.rc>=10)&(p.rc<=1000)&~p.is_etf[None,:]
    r=p.c/p.pc-1; r=np.where(np.abs(r)<=0.35,r,np.nan)
    m=np.where(liq&np.isfinite(r),r,np.nan); n=np.isfinite(m).sum(1)
    with np.errstate(all='ignore'): ew=np.where(n>=60,np.nanmean(m,1),np.nan)
    e=np.nan_to_num(ew); cs=np.concatenate([[0],np.cumsum(e)]); mk5=np.full(p.T,np.nan); mk5[5:]=(cs[6:]-cs[1:-5])*100
    return liq,ew,mk5,n
def tstat(x):
    x=np.asarray(x,float); x=x[np.isfinite(x)]
    return x.mean()/(x.std(ddof=1)/np.sqrt(len(x))) if len(x)>2 and x.std()>0 else np.nan
