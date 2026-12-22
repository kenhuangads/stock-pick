"""背景抓取：daily15y / hourly2y / m5_60d / revenue / index。各自可續跑。"""
import os
import sys, os, json, time, pickle, urllib.request, urllib.error, urllib.parse, threading, queue
import numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "scripts"))
import twstock
S=os.environ.get("STOCK_LAB", os.path.expanduser("~/stock-lab")); D=S+"/data"
UA={"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"}
def get(url, tries=4):
    for k in range(tries):
        try: return urllib.request.urlopen(urllib.request.Request(url,headers=UA),timeout=40).read()
        except urllib.error.HTTPError as e:
            if e.code in (404,400,422): return None
            time.sleep(5*(k+1) if e.code==429 else 2*(k+1))
        except Exception: time.sleep(2*(k+1))
    return None
def universe():
    mk={}; val={}
    files=sorted(twstock.HISTORY_DIR.glob("????-??-??.json"))
    for p in files:
        d=json.loads(p.read_text(encoding='utf-8'))
        for c,k in d['stocks'].items():
            mk[c]=k['m']; val.setdefault(c,[]).append(k.get('a') or 0)
    return mk,{c:max(np.convolve(v,np.ones(20)/20,'valid')) if len(v)>=20 else np.mean(v) for c,v in val.items()}
def run(kind, jobs, urlf, parse, nthr=3, pause=0.15):
    path=f"{D}/{kind}.pkl"; out=pickle.load(open(path,"rb")) if os.path.exists(path) else {}
    q=queue.Queue(); [q.put(j) for j in jobs if j not in out]; tot=q.qsize(); lock=threading.Lock(); t0=time.time(); done=[0,0]
    print(kind,"待抓",tot,"已有",len(out),flush=True)
    def work():
        while True:
            try: j=q.get_nowait()
            except queue.Empty: return
            b=get(urlf(j)); r=None
            try: r=parse(j,b) if b else None
            except Exception as e: r=None
            with lock:
                out[j]=r; done[0]+=1; done[1]+= r is None
                if done[0]%200==0:
                    pickle.dump(out,open(path+".tmp","wb")); os.replace(path+".tmp",path)
                    print(f"{kind} {done[0]}/{tot} 失敗{done[1]} {time.time()-t0:.0f}s",flush=True)
            time.sleep(pause)
    th=[threading.Thread(target=work) for _ in range(nthr)]; [t.start() for t in th]; [t.join() for t in th]
    pickle.dump(out,open(path+".tmp","wb")); os.replace(path+".tmp",path)
    print(f"{kind} DONE {len(out)} 失敗{done[1]} {time.time()-t0:.0f}s",flush=True)
def parse_chart(j,b,intraday=False):
    r=(json.loads(b).get('chart',{}).get('result') or [None])[0]
    if not r or not r.get('timestamp'): return None
    q=r['indicators']['quote'][0]; ts=np.array(r['timestamp'],dtype=np.int64)+28800
    arr=np.array([[x if x is not None else np.nan for x in q[k]] for k in ('open','high','low','close','volume')],dtype=np.float64)
    o=dict(ts=ts,arr=arr.astype(np.float32) if intraday else arr)
    if not intraday:
        adj=(r['indicators'].get('adjclose') or [{}])[0].get('adjclose')
        o['adj']=np.array([x if x is not None else np.nan for x in adj],dtype=np.float64) if adj else None
        ev=r.get('events',{}); o['div']=[(int(v['date'])+28800,v.get('amount')) for v in ev.get('dividends',{}).values()]
        o['spl']=[(int(v['date'])+28800,v.get('numerator'),v.get('denominator')) for v in ev.get('splits',{}).values()]
    return o
mk,val=universe(); sym=lambda c: f"{c}.{'TWO' if mk[c]=='tpex' else 'TW'}"
which=sys.argv[1]
base="https://query1.finance.yahoo.com/v8/finance/chart/"
if which=="daily":
    p1=int(time.mktime((2011,1,1,0,0,0,0,0,0))); p2=int(time.time())+86400
    run("daily15y",sorted(mk),lambda c:f"{base}{sym(c)}?period1={p1}&period2={p2}&interval=1d&events=div%7Csplit",parse_chart)
elif which=="index":
    p1=int(time.mktime((2011,1,1,0,0,0,0,0,0))); p2=int(time.time())+86400
    run("index15y",["^TWII","^TWOII","^SOX","^GSPC","^IXIC","TSM","^VIX","TWD=X","0050.TW","006201.TWO"],lambda c:f"{base}{urllib.parse.quote(c)}?period1={p1}&period2={p2}&interval=1d&events=div%7Csplit",parse_chart,nthr=1)
elif which=="hourly":
    jobs=[c for c in sorted(mk) if val.get(c,0)>=4e7 and not (c.startswith('00'))]
    run("hourly2y",jobs,lambda c:f"{base}{sym(c)}?range=730d&interval=60m",lambda j,b:parse_chart(j,b,True))
elif which=="m5":
    jobs=[c for c in sorted(mk) if val.get(c,0)>=4e7]
    run("m5_60d",jobs,lambda c:f"{base}{sym(c)}?range=60d&interval=5m",lambda j,b:parse_chart(j,b,True))
elif which=="rev":
    jobs=[(y,m,mkt,k) for y in range(101,116) for m in range(1,13) for mkt in ("sii","otc") for k in (0,1) if (y,m)<=(115,11)]
    import re, io
    def parse(j,b):
        t=b.decode('big5','replace'); rows=[]
        for tr in re.findall(r'<tr[^>]*>(.*?)</tr>',t,flags=re.S|re.I):
            td=[re.sub(r'<[^>]+>|&nbsp;','',x).strip().replace(',','') for x in re.findall(r'<td[^>]*>(.*?)</td>',tr,flags=re.S|re.I)]
            if len(td)>=10 and re.fullmatch(r'\d{4}',td[0]): rows.append(td[:11])
        return rows or None
    run("revenue",jobs,lambda j:f"https://mopsov.twse.com.tw/nas/t21/{j[2]}/t21sc03_{j[0]}_{j[1]}_{j[3]}.html",parse,nthr=2,pause=0.5)
