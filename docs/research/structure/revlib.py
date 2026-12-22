"""月營收矩陣：rev[k,j]＝第 k 個月（YYYY-MM）當時公告的當月營收；ly＝去年同月、lm＝上月（公告當下數字）。"""
import os
import pickle, numpy as np
from lab import *
def load_rev(p):
    d=pickle.load(open(S+"/data/revenue.pkl","rb")); ym=sorted({(k[0]+1911,k[1]) for k in d}); K=len(ym); yi={x:i for i,x in enumerate(ym)}
    rev=np.full((K,p.N),np.nan); ly=rev.copy(); lm=rev.copy(); miss={}
    def num(s):
        try: return float(s)
        except: return np.nan
    for (y,m,mkt,kd),rows in d.items():
        if not rows: continue
        i=yi[(y+1911,m)]
        for r in rows:
            j=p.cx.get(r[0])
            if j is None: miss.setdefault(i,set()).add(r[0]); continue
            rev[i,j]=num(r[2]); lm[i,j]=num(r[3]); ly[i,j]=num(r[4])
    return ym,rev,lm,ly,miss
def signal_days(p,ym):
    """每月營收的訊號日＝次月 10 日（含）之後第一個交易日（法定公告期限已過），隔日開盤成交。"""
    out=[]
    for (y,m) in ym:
        y2,m2=(y+1,1) if m==12 else (y,m+1); t=int(np.searchsorted(p.dates,f"{y2}-{m2:02d}-10")); out.append(t if t<p.T and p.dates[t][:7]==f"{y2}-{m2:02d}" else None)
    return out
