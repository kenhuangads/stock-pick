import os
from train_final import *
dr=('on5','dhi60','clpos')
for y,n in ((2026,'2012-2025'),(2027,'2012-2026')): print(n,{k:round(float(x)*1e4,2) for k,x in zip(ALLF,coef(y,drop=dr)) if k not in dr})
T,a,out=ev('定稿 7 因子',drop=dr); print("逐年 每筆%："+" ".join(f"{y}:{np.mean(np.concatenate([out[t] for t in T if yr[t]==y]))*100:+.2f}" for y in range(2015,2027))); ev('多 7 因子',side='L',drop=dr)
