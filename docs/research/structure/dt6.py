"""當沖組合規則：跳空濾網 × 隔夜 × 停損 × 檔數；並列 2015-20 / 2021-26、近兩年。"""
import os
from dt5 import *
def two(T,a,x,label):
    y=yr[T]; f=lambda m:f"{a[m].mean()*100:+.3f}(t{tstat(a[m]):+.1f})"; eq=np.cumsum(a); dd=(eq-np.maximum.accumulate(eq)).min()
    print(f"{label:46s} 天{len(T):5d} 筆{len(x):6d} 每筆{x.mean()*100:+.3f}% 勝{(x>0).mean()*100:.0f}% | 15-20 {f(y<=2020)} 21-26 {f(y>=2021)} 25-26 {f(y>=2025)} | 日均{a.mean()*100:+.3f}% 日σ{a.std()*100:.2f} 夏普{a.mean()/a.std()*np.sqrt(245):.2f} 最大回撤(日均加總){dd*100:.0f}% 正年{sum(a[y==q].mean()>0 for q in np.unique(y))}/{len(np.unique(y))}")
def go(K,lo,hi,thr,stop=.04,label=None,side='S'):
    R=short_ret(stop) if side=='S' else long_ret(stop); T,a,out=book(K,side,dayf=lambda t:on[t]>thr if side=='S' else on[t]<=thr,pick=lambda t,j:lo<gapd[t,j]<=hi,R=R,show=False); x=np.concatenate([out[t] for t in T]); two(T,a,x,label or f"{side} K{K} 跳空{lo*100:.0f}~{hi*100:.0f}% 隔夜{'>' if side=='S' else '≤'}{thr}% 停損{stop*100:.0f}%"); return T,a,out
if __name__=="__main__":
    go(8,-.2,.2,-99,label="基準：不設跳空/隔夜")
    for lo,hi in ((-.02,.02),(-.01,.02),(0,.02),(-.02,.03),(-.03,.02),(-.02,.015)): go(8,lo,hi,-2)
    for thr in (-99,-3,-1.5,-1): go(8,-.02,.02,thr)
    for K in (3,5,12,20): go(K,-.02,.02,-2)
    for s in (.03,.05,.06): go(8,-.02,.02,-2,stop=s)
    print('恐慌日做多'); 
    for lo,hi in ((-.2,.2),(-.2,0),(-.05,.01),(-.2,-.02)): go(8,lo,hi,-3,side='L')
    for s in (.03,.06,.08): go(8,-.2,.2,-3,stop=s,side='L')
    go(8,-.2,.2,-2.5,side='L'); go(8,-.2,.2,-2,side='L')
