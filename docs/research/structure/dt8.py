"""精簡因子組 × 價格上限（1 張停損 ≤1 萬）× 排除昨漲停；walk-forward。"""
import os
import dt5
from dt5 import *
from dt6 import two
R4=short_ret(.04); full=names
def fit(keep,lam=.03,yhist=99):
    ii=[full.index(k) for k in keep]; out={}
    for y in range(2015,2027):
        A=sum(XtX[q] for q in XtX if y-yhist<=q<y)[np.ix_(ii,ii)]; B_=sum(Xty[q] for q in Xty if y-yhist<=q<y)[ii]; b=np.linalg.solve(A+np.eye(len(ii))*((yr[days]<y)&(yr[days]>=y-yhist)).sum()*lam,B_)
        for t in days[yr[days]==y]: out[t]=cache[t][1][:,ii]@b
    return out,b
def ev(sc,label,K=8,lo=-.02,hi=.02,thr=-2,pick=None,R=None):
    out={}; RR=R4 if R is None else R
    for t in sc:
        if on[t]<=thr: continue
        idx=cache[t][0]; L=[RR[t,j] for j in idx[np.argsort(-sc[t],kind='stable')] if canS[t,j] and lo<gapd[t,j]<=hi and (pick is None or pick(t,j))][:K]
        if L: out[t]=L
    T=np.array(sorted(out)); a=np.array([np.mean(out[t]) for t in T]); two(T,a,np.concatenate([out[t] for t in T]),label); return T,a,out
prc=lag(p.rc,1); cheap=lambda t,j:prc[t,j]<=240; nolu=lambda t,j:not F['lu1'][t,j]>0
if __name__=="__main__":
    C1=['lu1','ld1','o2c1','gap1','on20','o2c20','volr','clpos','dhi60','on5']; C2=['lu1','ld1','o2c1','gap1','on20','o2c20','volr','clpos']; C3=['lu1','o2c1','gap1','on20','o2c20','volr']; C4=['lu1','o2c1','on20','volr']
    s1,b1=fit(C1); ev(SC,'全 24 因子'); ev(s1,'C1 10 因子'); 
    for nm,c_ in (('C2 8 因子',C2),('C3 6 因子',C3),('C4 4 因子',C4)): ev(fit(c_)[0],nm)
    ev(s1,'C1 價≤240',pick=cheap); ev(s1,'C1 價≤240 排除昨漲停',pick=lambda t,j:cheap(t,j) and nolu(t,j)); ev(s1,'C1 價≤120',pick=lambda t,j:prc[t,j]<=120); ev(s1,'C1 價 120~240',pick=lambda t,j:120<prc[t,j]<=240); ev(s1,'C1 價 >240',pick=lambda t,j:prc[t,j]>240)
    ev(fit(C1,yhist=5)[0],'C1 只用近5年訓練',pick=cheap); ev(fit(C1,yhist=3)[0],'C1 只用近3年訓練',pick=cheap)
    print('C1 係數 bps',[(k,round(x*1e4,1)) for k,x in zip(C1,b1)])
