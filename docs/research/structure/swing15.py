"""研究一：15 年崩跌事件（2011-）重放現行閘門與出場。"""
import os
import sys, pickle; sys.path.insert(0,os.environ.get("STOCK_LAB", os.path.expanduser("~/stock-lab")))
from trades_lib import *
p=load(); liq,ew,mk5,nl=market(p); D=p.dates
yrs=sorted({d[:4] for d in D}); print("面板",p.T,p.N,D[0],D[-1])
print("等權年報酬/流動檔數："+" ".join(f"{y[2:]}:{(np.nanprod(1+ew[[i for i in range(p.T) if D[i][:4]==y]])-1)*100:+.0f}%/{int(np.nanmedian(nl[[i for i in range(p.T) if D[i][:4]==y]]))}" for y in yrs))
R1,R2,dd,volr,val20=signals(p,liq); sim=make_sim(p); k10=p.lim/0.10
rows=[]
for t in range(70,p.T-1):
    e,m=ew[t]*100/k10[t],mk5[t]/k10[t]                         # 2015-06 前漲跌幅 7% → 等比縮放
    if not np.isfinite(e) or not np.isfinite(m): continue
    tier='T2' if (m<=-3 and e>=3) else 'T1' if m<=-13 else 'T1b' if m<=-8 else None
    if not tier: continue
    js=np.where(R1[t]|R2[t])[0]
    if not len(js): continue
    sc=prank(dd[t,js])+1-prank(volr[t,js])+prank(val20[t,js]); order=np.argsort(-sc,kind='stable')
    for rk,q in enumerate(order,1):
        j=js[q]; r=sim(t,j,CUR); f=sim(t,j,FOLD)
        rows.append(dict(t=t,j=j,d=D[t],tier=tier,setup='R1' if R1[t,j] else 'R2c',rank=rk,mk5=mk5[t],ew=ew[t]*100,dd=dd[t,j],volr=volr[t,j],r=r,f=f))
pickle.dump(rows,open(S+"/data/events15.pkl","wb"))
def s(x):
    x=np.array(x); 
    return f"n={len(x):4d} 均{x.mean():+6.2f}% 勝{(x>0).mean()*100:3.0f}%" if len(x) else "n=0"
print("\n閘門日逐日（現行出場規則 CUR；全部訊號 / 取前 10）")
cur=None; ev=0
for t in sorted({r['t'] for r in rows}):
    q=[r for r in rows if r['t']==t]; 
    if cur is None or t-cur>15: ev+=1; print(f"--- 事件{ev}")
    cur=t; a=[r['r']['ret'] for r in q if r['r']]; b=[r['r']['ret'] for r in q if r['r'] and r['rank']<=10]
    a1=[r['r']['ret'] for r in q if r['r'] and r['setup']=='R1']; a2=[r['r']['ret'] for r in q if r['r'] and r['setup']=='R2c']
    print(f"{D[t]} {q[0]['tier']:3s} 5日{mk5[t]:+6.1f} 當日{ew[t]*100:+5.1f} | 全 {s(a)} | 前10 {s(b)} | R1 {s(a1)} | R2c {s(a2)}")
