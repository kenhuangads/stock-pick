"""當沖長樣本：特徵（全部只用 t-1 收盤前資訊；gap 類另列）與開→收結果（含鎖死順延次日開盤）。"""
import os
import sys; sys.path.insert(0,os.environ.get("STOCK_LAB", os.path.expanduser("~/stock-lab")))
from lab import *
import pickle
def overnight(p):
    """美股隔夜加權（費半50/S&P30/那指20）：台北日期 d 清晨可得＝美東 d-1 收盤。回傳 %。"""
    ix=pickle.load(open(S+"/data/index15y.pkl","rb")); out=np.full(p.T,np.nan); days=p.dates.astype('datetime64[D]').astype(int); acc=np.zeros(p.T); 
    for s,w in (('^SOX',.5),('^GSPC',.3),('^IXIC',.2)):
        v=ix[s]; d=(v['ts']-28800+14400)//86400; c=v['arr'][3]; ok=np.isfinite(c); d,c=d[ok],c[ok]; r=np.concatenate([[np.nan],c[1:]/c[:-1]-1])
        k=np.searchsorted(d,days,'left')-1       # 美東日期 < 台北日期 的最後一筆
        fresh=(days-d[k])<=4; rr=np.where(fresh,r[k],np.nan)
        # 若與前一台北交易日指到同一根（美股休市）→ 0
        same=np.concatenate([[False],k[1:]==k[:-1]]); rr=np.where(same,0,rr); acc+=w*np.nan_to_num(rr)
    return acc*100
def build(p):
    c,o,h,l,v,pc=p.c,p.o,p.h,p.l,p.v,p.pc; L1=lambda x:lag(x,1)
    val5=rmean(p.val,5,4); vol5=rmean(v,5,4); amp=rmean((h-l)/np.where(o>0,o,np.nan),30,15)
    uni=(val5>=5e7)&(vol5>=2e6)&(p.rc>=10)&(p.rc<=1000)&(amp>=0.025)
    ma5,ma20,ma60=rmean(c,5,4),rmean(c,20,15),rmean(c,60,45); rng=np.where(h>l,h-l,np.nan)
    with np.errstate(all='ignore'):
        F=dict(chg1=c/pc-1, o2c1=c/o-1, gap1=o/pc-1, ret3=c/lag(c,3)-1, ret5=c/lag(c,5)-1, ret20=c/lag(c,20)-1, ret60=c/lag(c,60)-1,
           clpos=(c-l)/rng, amp1=(h-l)/pc, amp30=amp, volr=v/rmean(lag(v,1),5,4), volr20=v/rmean(lag(v,1),20,15), dma5=c/ma5-1, dma20=c/ma20-1, dma60=c/ma60-1,
           dhi60=c/rmax(h,60,45)-1, dlo60=c/rmin(l,60,45)-1, logval=np.log(val5), price=np.log(p.rc), o2c5=rmean(c/o-1,5,4), on5=rmean(o/pc-1,5,4), o2c20=rmean(c/o-1,20,15), on20=rmean(o/pc-1,20,15),
           lu1=(c>=pc*(1+p.lim[:,None]*0.985)).astype(np.float32), ld1=(c<=pc*(1-p.lim[:,None]*0.985)).astype(np.float32))
    F={k:L1(x.astype(np.float32)) for k,x in F.items()}; U=np.nan_to_num(L1(uni.astype(np.float32)))>0
    F['gap']=o/pc-1
    lim=p.lim[:,None]; no=lag(o,-1)
    lockU=(c>=pc*(1+lim*0.985))&(h<=c*1.0001); lockD=(c<=pc*(1-lim*0.985))&(l>=c*0.9999)
    ok=U&np.isfinite(o)&np.isfinite(c)&np.isfinite(pc)&(np.abs(c/pc-1)<=0.105)&(np.abs(o/pc-1)<=0.105)
    exL=np.where(lockD&np.isfinite(no),no,c); exS=np.where(lockU&np.isfinite(no),no,c)
    canL=ok&(o<pc*(1+lim*0.985)); canS=ok&(o>pc*(1-lim*0.985))
    return F,ok,canL,canS,(exL/o-1).astype(np.float32),(-(exS/o-1)).astype(np.float32),lockU,lockD
