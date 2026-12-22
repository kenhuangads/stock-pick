"""官方快照核對：Yahoo 開盤價是否＝官方開盤價、同口徑開→收。"""
import os
import sys; sys.path.insert(0,os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "scripts")); sys.path.insert(0,os.environ.get("STOCK_LAB", os.path.expanduser("~/stock-lab")))
import twstock, numpy as np, pickle
from lab import tstat
sn=twstock.load_snapshots(); raw=pickle.load(open(os.environ.get("STOCK_LAB", os.path.expanduser("~/stock-lab"))+"/data/daily15y.pkl","rb"))
do=[];dc=[]
for s in sn[-60::6]:
    t=int(np.datetime64(s['date'],'D').astype(int))
    for c,k in list(s['stocks'].items())[::5]:
        v=raw.get(c)
        if not v or not k.get('o'): continue
        i=np.where(v['ts']//86400==t)[0]
        if len(i) and v['arr'][3,i[0]]>0 and abs(v['arr'][3,i[0]]/k['c']-1)<0.004: do.append(v['arr'][0,i[0]]/k['o']-1); dc.append(v['arr'][3,i[0]]/k['c']-1)
do=np.array(do); print(f"收盤一致的樣本 {len(do)}：開盤價完全一致(±0.05%) {np.mean(np.abs(do)<5e-4)*100:.1f}%、平均差 {do.mean()*1e4:+.2f}bp")
S={}; n=len(sn)
for i,s in enumerate(sn):
    for c,k in s['stocks'].items():
        if c.startswith('00'): continue
        S.setdefault(c,{})[i]=k
rows=[]
for c,d in S.items():
    ix=sorted(d)
    for a in range(6,len(ix)):
        i=ix[a]; p5=[d[ix[b]] for b in range(a-5,a)]; pr=p5[-1]; k=d[i]; pp=d[ix[a-6]]
        if ix[a-1]!=i-1 or not k.get('o') or not k.get('c') or not pr.get('c'): continue
        if not (10<=pr['c']<=1000) or np.mean([x['a'] for x in p5])<5e7 or np.mean([x['v'] for x in p5])<2e6: continue
        if abs(k['c']/pr['c']-1)>0.105 or abs(k['o']/pr['c']-1)>0.105: continue
        chg=pr['c']/p5[-2]['c']-1; rng=pr['h']-pr['l']; amp=np.mean([(x['h']-x['l'])/x['o'] for x in p5])
        if amp<0.025: continue
        prev=sn[i-1]; fl=(c in set()) 
        rows.append((i,c,chg,(pr['c']-pr['l'])/rng if rng else np.nan,k['o']/pr['c']-1,k['c']/k['o']-1,k['c']>=pr['c']*1.0985 and k['h']==k['c'], d[i+1]['o']/k['o']-1 if i+1 in d and d[i+1].get('o') else np.nan))
R=np.array([(r[0],r[2],r[3],r[4],r[5],r[6],r[7]) for r in rows],float); print("官方股日",len(R))
def daily(m,col=4):
    x=[R[m&(R[:,0]==i),col].mean() for i in np.unique(R[m,0])]; return np.array(x)
al=np.ones(len(R),bool); x=daily(al); print(f"官方 開→收 日均 {x.mean()*100:+.3f}% t={tstat(x):.1f}")
mon=[s['date'][:7] for s in sn]; 
for nm,m in (("前日漲≥5%",R[:,1]>=.05),("前日漲≥9.5%",R[:,1]>=.095),("前日漲3~9.5%",(R[:,1]>=.03)&(R[:,1]<.095)),("收在高檔20%且漲≥2%",(R[:,2]>=.8)&(R[:,1]>=.02)),("前日跌≥5%",R[:,1]<=-.05)):
    x=daily(m); q=R[m]; sh=np.where(q[:,5]>0,-q[:,6],-q[:,4]); sh=sh[np.isfinite(sh)]
    mm={}; 
    for r in q: mm.setdefault(mon[int(r[0])],[]).append(-r[4]*100)
    print(f"{nm:14s} n={m.sum():5d} 開→收 {q[:,4].mean()*100:+.2f}% 日均{x.mean()*100:+.2f} t={tstat(x):+.1f} 漲停鎖死{q[:,5].mean()*100:.1f}% 放空(鎖死隔日開盤補)淨 {(sh.mean()-.0023)*100:+.2f}% | 放空毛利逐月 "+" ".join(f"{k[5:]}:{np.mean(v):+.1f}" for k,v in sorted(mm.items())))
