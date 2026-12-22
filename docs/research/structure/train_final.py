"""開盤書權重訓練（定稿）：同分取平均名次、昨漲停/昨跌停用 0/1 虛擬變數；walk-forward 檢驗後輸出 2012~2025 權重。"""
import os
import sys; sys.path.insert(0,os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "scripts"))
import dt5; from dt5 import *; from dt6 import two; import twstock
CONT=['o2c1','gap1','on20','o2c20','volr','clpos','dhi60','on5']; DUM=['lu1','ld1']; ALLF=CONT+DUM; E=p.is_etf; prc=lag(p.rc,1)
def rka(x):
    f=np.isfinite(x); r=np.zeros(len(x),np.float64); n=f.sum()
    if n>1: u,inv,cnt=np.unique(x[f],return_inverse=True,return_counts=True); e=np.cumsum(cnt); r[f]=((e-cnt+e-1)/2/(n-1)*2-1)[inv]
    return r
def mat(t,idx,cont=CONT): return np.stack([rka(F[k][t][idx].astype(np.float64)) for k in cont]+[np.nan_to_num(F[k][t][idx]) for k in DUM],1)
C2={}; XX={}; XY={}
for t in range(st,p.T):
    idx=np.where(ok[t]&~E&np.isfinite(SR[t]))[0]
    if len(idx)<50: continue
    X=mat(t,idx); Xc=X-X.mean(0); y=SR[t][idx]; y=y-y.mean(); w=1/len(y); XX[yr[t]]=XX.get(yr[t],0)+Xc.T@Xc*w; XY[yr[t]]=XY.get(yr[t],0)+Xc.T@y*w; C2[t]=(idx,X)
dd=np.array(sorted(C2)); P2=len(ALLF)
def coef(y,lam=.02,drop=()):
    A=sum(XX[q] for q in XX if q<y); B=sum(XY[q] for q in XY if q<y); keep=[i for i,k in enumerate(ALLF) if k not in drop]; b=np.zeros(P2); b[keep]=np.linalg.solve(A[np.ix_(keep,keep)]+np.eye(len(keep))*(yr[dd]<y).sum()*lam,B[keep]); return b
def ev(label,K=8,N=20,lo=-1e-4,hi=.02,cap=236,stop=.04,drop=(),lam=.02,side='S',a0=2015):
    out={}; R=short_ret(stop) if side=='S' else long_ret(stop); can=canS if side=='S' else canL; bb_={y:coef(y,lam,drop) for y in range(a0,2027)}
    for t in C2:
        if yr[t]<a0 or (side=='S' and not on[t]>-2) or (side=='L' and not on[t]<=-3): continue
        idx,X=C2[t]; s=X@bb_[yr[t]]*(1 if side=='S' else -1); top=[j for j in idx[np.argsort(-s,kind='stable')] if prc[t,j]<=cap][:N]; L=[R[t,j] for j in top if can[t,j] and (side=='L' or lo<=gapd[t,j]<=hi)][:K]
        if L: out[t]=L
    T=np.array(sorted(out)); a=np.array([np.mean(out[t]) for t in T]); two(T,a,np.concatenate([out[t] for t in T]),label); return T,a,out
if __name__=="__main__":
    T,a,out=ev('定稿 10 因子'); print("逐年 每筆%："+" ".join(f"{y}:{np.mean(np.concatenate([out[t] for t in T if yr[t]==y]))*100:+.2f}" for y in range(2015,2027)))
    ev('去 on5',drop=('on5',)); ev('去 dhi60',drop=('dhi60',)); ev('去 clpos',drop=('clpos',)); ev('去 on5,dhi60,clpos',drop=('on5','dhi60','clpos')); ev('λ=.005',lam=.005); ev('λ=.1',lam=.1); ev('多：隔夜≤-3%',side='L'); ev('多：隔夜≤-3% K8 名單20 停損6%',side='L',stop=.06)
    b=coef(2026); print("COEF_2012_2025 =",{k:round(float(x)*1e4,2) for k,x in zip(ALLF,b)}); print("COEF_2012_2026 =",{k:round(float(x)*1e4,2) for k,x in zip(ALLF,coef(2027))}); print("COEF_2012_2019 =",{k:round(float(x)*1e4,2) for k,x in zip(ALLF,coef(2020))})
