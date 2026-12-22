"""全波段資金模擬：底倉（現金/0050/0050半年線/營收20）＋崩跌反彈單（每筆當時權益 10%，自底倉撥出；最多 10 檔）。"""
import os
import rev2, sys; from rev2 import *
import trades_lib as TL
bb=c[:,bx].astype(np.float64)
for t in range(1,p.T):
    if not np.isfinite(bb[t]): bb[t]=bb[t-1]
b120=np.array([np.nan]*119+[bb[i-119:i+1].mean() for i in range(119,p.T)])
R1,R2,dd,volr,v20=TL.signals(p,liq); sim=TL.make_sim(p)
def crash(rule=TL.CUR,t2=-3,t2d=3,t1=-13,t1n=3,cap=10,setups=('R1','R2c'),t1b=None,flt=None):
    """依現行閘門逐日取用 → 交易清單"""
    act=[];last={};out=[]
    for t in range(300,p.T-1):
        e_=ew[t]*100; m=mk5[t]
        if not np.isfinite(e_) or not np.isfinite(m): continue
        tier='T2' if (m<=t2 and e_>=t2d) else 'T1' if (t1 is not None and m<=t1) else None
        if not tier: continue
        M=((R1[t] if 'R1' in setups else False)|(R2[t] if 'R2c' in setups else False)) if tier=='T2' else R2[t]
        js=np.where(M)[0]; 
        if not len(js): continue
        if flt is not None and not flt(t,tier): continue
        sc=TL.prank(dd[t,js])+1-TL.prank(volr[t,js])+TL.prank(v20[t,js]); js=js[np.argsort(-sc,kind='stable')]
        act=[a for a in act if a['xi']>t]; free=cap-len(act); free=min(free,t1n) if tier=='T1' else free; n=0
        for j in js:
            if n>=free: break
            if any(a['j']==j for a in act) or (j in last and t-last[j]<10): continue
            r=sim(t,j,rule)
            if r is None: continue
            r['tier']=tier; act.append(r); out.append(r); last[j]=t; n+=1
    return out
def combine(base,trs,w=.10,cb=.0024,start=None):
    """base＝底倉日報酬序列（收盤到收盤）。反彈單：進場日開盤成交、逐日以收盤評價、出場日以實現價。"""
    T=p.T; E=np.full(T,np.nan); s=start; B=1.0; P_={}; ent={}; 
    for x in trs: ent.setdefault(x['fi'],[]).append(x)
    for t in range(s,T):
        if t>s: B*=1+base[t]
        for x in ent.get(t,[]):
            eq=B+sum(P_.values()); a=min(eq*w,B/(1+cb)) if B>0 else 0
            if a>0: B-=a*(1+cb if BC else 1); P_[id(x)]=a; x['_a']=a; x['_live']=True; x['_pv']=None
        for x in [y for y in ALLX if y.get('_live')]:
            px=c[t,x['j']]
            if t>=x['xi']: v=x['_a']*(1+x['ret']/100); B+=v*(1-(cb if BC else 0)); P_.pop(id(x)); x['_live']=False
            elif np.isfinite(px): P_[id(x)]=x['_a']*px/x['fill']
        E[t]=B+sum(P_.values())
    return E
from rev6 import met
if __name__=="__main__":
    i0=rev2.sd[[k for k in range(K) if ym[k]==(2013,2)][0]]; nav,_=port(dict(yoy=1,hi=1),N=20); rb=np.zeros(p.T); rb[1:]=np.nan_to_num(nav[1:]/nav[:-1]-1)
    r50=np.zeros(p.T); r50[1:]=bb[1:]/bb[:-1]-1; sig=np.concatenate([[False],(bb>b120)[:-1]]); sig=np.concatenate([[False],sig[:-1]]); h=np.where(sig,r50,0); sw=np.concatenate([[0],(sig[1:]!=sig[:-1])*.0009]); h=h-sw
    tr=crash(); x=np.array([a['ret'] for a in tr]); print(f"反彈單 15 年 {len(tr)} 筆 單筆均{x.mean():+.2f}% 勝{(x>0).mean()*100:.0f}% | T2 {np.mean([a['ret'] for a in tr if a['tier']=='T2']):+.2f}%({sum(a['tier']=='T2' for a in tr)}) T1 {np.mean([a['ret'] for a in tr if a['tier']=='T1']):+.2f}%({sum(a['tier']=='T1' for a in tr)})")
    for nm,b,bc in (('現金（原始）',np.zeros(p.T),0),('0050 半年線（現行）',h,1),('0050 一直抱',r50,1),('營收 20 檔',rb,1),('營收50%＋0050半年線50%',.5*rb+.5*h,1)):
        for lab,T_ in (('無反彈單',[]),('＋反彈單',tr)):
            ALLX=T_; BC=bc
            for a in T_: a['_live']=False
            E=combine(b,T_,start=i0); m=met(E); yy=[]
            for y in range(2013,2027):
                i=np.where(np.char.startswith(D,str(y)))[0]; yy.append((E[i[-1]]/E[max(i[0]-1,i0)]-1)*100)
            print(f"{nm:20s}{lab} 年化{m[0]*100:+.1f}% 回撤{m[1]*100:.0f}% 夏普{m[2]:.2f} | "+" ".join(f"{a:+.0f}" for a in yy))
