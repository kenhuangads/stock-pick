import os
import rev6, rev2, sys; from rev6 import *
rev6.W=dict(yoy=1,hi=1,rr=1); J=int(sys.argv[1]); 
L=[('三因子 N10',{}),('三因子 N10 緩衝10',dict(buf=10)),('三因子 N10 緩衝20',dict(buf=20)),('三因子 N15 緩衝15',dict(N=15,buf=15)),('三因子 N20',dict(N=20)),('三因子 N20 緩衝20',dict(N=20,buf=20)),('三因子 N20 緩衝40',dict(N=20,buf=40)),('三因子 N20 緩衝20 成交≥1億',dict(N=20,buf=20,extra=lambda k,t:val20[t]>=1e8))]
dist(L[J][0],**L[J][1])
