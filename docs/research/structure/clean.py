"""面板清理：(1) 無漲跌幅期間（興櫃／上市首 5 日／境外 ETF）整段剔除；(2) 孤立超界日＝公司行動未還原 → 回溯調整。"""
import os
import numpy as np
S=os.environ.get("STOCK_LAB", os.path.expanduser("~/stock-lab"))
z=dict(np.load(S+"/data/panel.npz")); c=z['c'].astype(np.float64); T,N=c.shape; D=z['dates']; lim=np.where(D<'2015-06-01',.0705,.1008); nfix=ncut=0
for j in range(N):
    ix=np.where(np.isfinite(c[:,j]))[0]
    if len(ix)<2: continue
    r=c[ix[1:],j]/c[ix[:-1],j]-1; bad=np.where(np.abs(r)>lim[ix[1:]]+.004)[0]
    if not len(bad): continue
    near=np.array([((np.abs(bad-b)<=120).sum()>=2) for b in bad])          # ±120 根內另有超界＝無漲跌幅期間
    cut=bad[near].max()+6 if near.any() else (bad[0]+6 if bad[0]<6 else 0)
    if cut: 
        for k in ('o','h','l','c','v','rc'): z[k][ix[:min(cut,len(ix))],j]=np.nan
        ncut+=1
    iso=[b for b in bad if b>=cut]
    if iso:
        f=np.ones(T)
        for b in iso: f[:ix[b+1]]*=1+r[b]; nfix+=1
        for k in ('o','h','l','c'): z[k][:,j]=(z[k][:,j]*f).astype(np.float32)
print("剔除無漲跌幅期間的股票",ncut,"；孤立公司行動修正",nfix); np.savez(S+"/data/panel.npz",**z)
