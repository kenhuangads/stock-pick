import os
import combo; from combo import *
q0,q1=int(sys.argv[1]),int(sys.argv[2]); i0=rev2.sd[[k for k in range(K) if ym[k]==(2013,2)][0]]+11; sd0=list(rev2.sd)
r50=np.zeros(p.T); r50[1:]=bb[1:]/bb[:-1]-1; sig=np.concatenate([[False],(bb>b120)[:-1]]); sig=np.concatenate([[False],sig[:-1]]); h=np.where(sig,r50,0)-np.concatenate([[0],(sig[1:]!=sig[:-1])*.0009]); combo.BC=1
old=crash(); new=crash(t1=None,setups=('R1',))
for q in range(q0,q1):
    rev2.sd=[None if x is None or x+q+1>=p.T else x+q for x in sd0]; nav,_=rev2.port(dict(yoy=1,hi=1,rr=1),N=20); rb=np.zeros(p.T); rb[1:]=np.nan_to_num(nav[1:]/nav[:-1]-1)
    for g,tr in (('old',old),('new',new)):
        for w in ((0.,) if g=='old' else (0.,.3,.5,.7,1.)):
            combo.ALLX=tr
            for a in tr: a['_live']=False
            E=combine(w*rb+(1-w)*h,tr,start=i0); m=met(E); yy=[]
            for y in range(2013,2027): i=np.where(np.char.startswith(D,str(y)))[0]; yy.append(E[i[-1]]/E[max(i[0]-1,i0)]-1)
            print("R",g,w,*[round(float(x),4) for x in (*m,met(E,'2013','2020')[0],met(E,'2020','2027')[0],*yy)],flush=True)
