# -*- coding: utf-8 -*-
"""用小時K／5分K還原「摸到鎖利地板後，盤中有沒有再跌回地板」，重算現行規則的可執行期望值，與「摸到就賣」比較。

可執行的現行規則＝摸到地板後立刻掛地板觸價賣單：
  - 跳空開在地板之上：盤中跌到地板就賣，沒跌到才鎖利（日K即可確定）
  - 從下方摸到、收盤跌回地板以下：一定在地板賣（日K即可確定）
  - 從下方摸到、收盤守在地板之上：摸到之後有沒有再跌回地板，日K看不出 → 用盤中K還原：
      摸到那根K收在地板以下，或之後任一根K的低點 ≤ 地板 → 再跌回（賣在地板）；否則鎖利。
      摸到那根K若開在地板以下、收在地板以上，K棒內部先後仍看不出 → 樂觀（沒跌回）／悲觀（跌回）兩界。
資料：5分K（約 60 天內，2026-11 事件）、小時K（約 2 年內，2025-04、2026-07 事件）；2024-08 太舊，只能用日K兩界。"""
import json, sys, time, urllib.request, datetime as dt
from collections import defaultdict
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
sys.path.insert(0, str(Path(__file__).parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import swing, twstock
from exitsim import make, layer2

HERE = Path(__file__).parent
OLD = Path(__file__).parent   # 需 yahoo3y/*.json（3 年 Yahoo 日K，不在 repo）
cfg = json.load(open(str(Path(__file__).resolve().parents[2] / "config.json"), encoding="utf-8"))
scfg = swing.swing_cfg(cfg)
fees, lots, tax, CAP = cfg["fees"], scfg["lots"], scfg["swing_tax"], scfg["max_positions"]
A = {"stop_pct": 7, "target_pct": None, "target_mode": "retrace", "r": 0.5, "tmin": 8, "tmax": 30,
     "min_hold_days": 1, "max_hold_days": 10, "lock_trail_pct": 8, "max_hold_locked": 20}
B = {k: v for k, v in A.items() if k not in ("lock_trail_pct", "max_hold_locked")}
TP = dt.timezone(dt.timedelta(hours=8))
TODAY = dt.datetime.now(TP).date()
CACHE_P = HERE / "intraday_touch_cache.json"
CACHE = json.loads(CACHE_P.read_text(encoding="utf-8")) if CACHE_P.exists() else {}


def interval_for(iso):
    age = (TODAY - dt.date.fromisoformat(iso)).days
    return "5m" if age <= 55 else ("60m" if age <= 720 else None)


def fetch_bars(code, market, iso, interval):
    key = f"{code}|{iso}|{interval}"
    if key in CACHE:
        return CACHE[key]
    sym = f"{code}.{'TWO' if market == 'tpex' else 'TW'}"
    p1 = int(dt.datetime.fromisoformat(iso).replace(tzinfo=TP).timestamp())
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?interval={interval}&period1={p1}&period2={p1 + 86400}"
    bars = None
    for attempt in range(3):
        try:
            r = json.loads(urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=20).read())
            res = (r.get("chart", {}).get("result") or [None])[0]
            bars = []
            if res and res.get("timestamp"):
                q = res["indicators"]["quote"][0]
                for i, t in enumerate(res["timestamp"]):
                    if dt.datetime.fromtimestamp(t, TP).date().isoformat() != iso:
                        continue
                    o, h, l, c = q["open"][i], q["high"][i], q["low"][i], q["close"][i]
                    if None in (o, h, l, c):
                        continue
                    bars.append([round(o, 2), round(h, 2), round(l, 2), round(c, 2)])
            break
        except Exception:
            time.sleep(1.5)
    time.sleep(0.3)
    CACHE[key] = bars
    return bars


def bars_ok(bars, h, l):
    if not bars:
        return False
    bh, bl = max(b[1] for b in bars), min(b[2] for b in bars)
    return abs(bh - h) / h <= 0.01 and abs(bl - l) / l <= 0.01


STATS = defaultdict(int)
SEEN = defaultdict(set)


def make_decider(S, dates, mode):
    """mode: model｜daily_opt｜daily_pess｜intra_opt｜intra_pess"""
    def dec(code, j, o, h, l, c, target):
        if mode == "model":
            return "lock" if c >= target else ("sell", o if o >= target else target)
        if o >= target:                                  # 跳空開在地板之上：觸價單從開盤就生效
            return ("sell", target) if l <= target else "lock"
        if c < target:                                   # 從下方摸到、收盤跌回 → 必在地板賣
            return ("sell", target)
        # 從下方摸到、收盤守住：需要盤中K
        if mode in ("daily_opt", "daily_pess"):
            return "lock" if mode == "daily_opt" else ("sell", target)
        iso = dates[j]; itv = interval_for(iso)
        bars = fetch_bars(code, S[code].get("m"), iso, itv) if itv else None
        pess = mode == "intra_pess"
        if not bars_ok(bars, h, l):
            STATS[(mode, "無盤中資料（日K兩界）", itv or "太舊")] += 1; SEEN[(mode, "無盤中資料（日K兩界）", itv or "太舊")].add((code, iso))
            return ("sell", target) if pess else "lock"
        k = next((i for i, b in enumerate(bars) if b[1] >= target), None)
        if k is None:
            STATS[(mode, "盤中K未見觸價（資料誤差）", itv)] += 1; SEEN[(mode, "盤中K未見觸價（資料誤差）", itv)].add((code, iso))
            return ("sell", target) if pess else "lock"
        bk = bars[k]
        if bk[3] < target or any(b[2] <= target for b in bars[k + 1:]) or (bk[0] >= target and bk[2] <= target):
            STATS[(mode, "確定再跌回→地板賣", itv)] += 1; SEEN[(mode, "確定再跌回→地板賣", itv)].add((code, iso))
            return ("sell", target)
        if bk[0] < target:
            STATS[(mode, "同一根K內先後不明", itv)] += 1; SEEN[(mode, "同一根K內先後不明", itv)].add((code, iso))
            return ("sell", target) if pess else "lock"
        STATS[(mode, "確定沒跌回→鎖利", itv)] += 1; SEEN[(mode, "確定沒跌回→鎖利", itv)].add((code, iso))
        return "lock"
    return dec


def gate_days_of(S, snaps, N, ew, mkt5):
    out = []
    for i in range(60, N - 1):
        st, tier = swing.gate_state(mkt5[i], ew[i], scfg["gate"])
        if st != "open": continue
        sigs = swing.detect_signals(S, snaps, i, scfg)
        if tier == "T1" and scfg["gate"].get("t1_setups"):
            sigs = [s for s in sigs if s["setup"] in scfg["gate"]["t1_setups"]]
        out.append((i, tier, sigs))
    return out


VARIANTS = [("現行・回測模型（用收盤判斷）", "model"), ("觸價單・日K樂觀界", "daily_opt"), ("觸價單・日K悲觀界", "daily_pess"),
            ("觸價單・盤中K樂觀界", "intra_opt"), ("觸價單・盤中K悲觀界", "intra_pess"), ("摸到地板就賣", "B")]


def run_dataset(label, S, snaps, dates, N, ew, mkt5, extra_taken=None):
    sim, features = make(S, N, fees, lots, tax, mkt5, ew)
    gd = gate_days_of(S, snaps, N, ew, mkt5)
    feats = {(i, s["code"]): features(s, i) for i, _, sigs in gd for s in sigs}
    events = []
    for i, _, _ in gd:
        if events and i - events[-1][1] <= 10: events[-1][1] = i
        else: events.append([i, i])
    print(f"\n==================== {label}：閘門日 {len(gd)}、事件 {len(events)} ====================")
    rules = {name: (B if m == "B" else {**A, "on_touch": make_decider(S, dates, m)}) for name, m in VARIANTS}
    out = {}
    for name, rule in rules.items():
        rr = []
        for i, tier, sigs in gd:
            for s in sigs:
                res = sim(s["code"], i, rule, feats[(i, s["code"])])
                if res and res["status"] == "closed": rr.append((i, res["ret_pct"]))
        l2 = layer2(gd, lambda c, i, f, rule=rule: sim(c, i, rule, f), feats, CAP, scfg["dedup_days"], scfg["gate"].get("t1_max_new"))
        cl = sorted([t for t in l2 if t["res"]["status"] == "closed"], key=lambda t: t["res"]["exit_idx"])
        eq = 1.0
        for t in cl: eq *= 1 + 0.10 * t["res"]["ret_pct"] / 100
        ev = {f"{dates[s0][:7]}": sum(x for i, x in rr if s0 <= i <= e0) / max(1, sum(1 for i, _ in rr if s0 <= i <= e0)) for s0, e0 in events}
        out[name] = (sum(x for _, x in rr) / len(rr), ev, (eq - 1) * 100, sum(t["res"]["ret_pct"] for t in cl) / max(1, len(cl)))
        ev_txt = " ".join(f"{k[2:]}:{v:+.2f}%" for k, v in ev.items())
        print(f"  {name:18} 全部訊號 {out[name][0]:+.2f}%（{ev_txt}）｜槽位 均{out[name][3]:+.2f}% 權益{out[name][2]:+.1f}%")
    if extra_taken:
        print("  --- 模組實際取用（各規則皆已平倉的同一批）---")
        res = {name: [sim(s["code"], i, rule, features(s, i)) for i, s in extra_taken] for name, rule in rules.items()}
        idx = [k for k in range(len(extra_taken)) if all(res[n][k] and res[n][k]["status"] == "closed" for n in rules)]
        for name in rules:
            tot = sum(res[name][k]["ret_pct"] for k in idx)
            print(f"  {name:18} 同批 {len(idx)} 筆 合計 {tot:+.1f}% 單筆均 {tot / len(idx):+.2f}%")
    return out


# ---------- 3 年 Yahoo ----------
raw = {f.stem: json.loads(f.read_text(encoding="utf-8")) for f in sorted((OLD / "yahoo3y").glob("*.json"))}
cal = sorted({d for r in raw.values() for d in r["d"] if d >= "2023-10-01"}); di = {d: i for i, d in enumerate(cal)}; N = len(cal)
S, V = {}, {}
for code, r in raw.items():
    o = [None] * N; h = [None] * N; l = [None] * N; c = [None] * N; a = [None] * N; v = [None] * N
    for k, d in enumerate(r["d"]):
        i = di.get(d)
        if i is None: continue
        o[i], h[i], l[i], c[i], v[i] = r["o"][k], r["h"][k], r["l"][k], r["c"][k], r["v"][k]; a[i] = r["c"][k] * r["v"][k]
    cs, cn, acc, cnt = [0.0] * (N + 1), [0] * (N + 1), 0.0, 0
    for i in range(N):
        if a[i] is not None: acc += a[i]; cnt += 1
        cs[i + 1], cn[i + 1] = acc, cnt
    S[code] = {"n": r.get("n", code), "m": r.get("m"), "o": o, "h": h, "l": l, "c": c, "a": a, "cs": cs, "cn": cn}; V[code] = v


class DayStocks:
    def __init__(self, i): self.i = i
    def get(self, code, default=None):
        s = S.get(code)
        if not s or s["c"][self.i] is None: return default
        return {"c": s["c"][self.i], "v": V[code][self.i]}
    def items(self):
        for code, s in S.items():
            if s["c"][self.i] is not None: yield code, {"c": s["c"][self.i], "v": V[code][self.i]}
    def __contains__(self, code): return code in S


snaps3 = [{"date": d, "stocks": DayStocks(i), "punish": []} for i, d in enumerate(cal)]
ew3, mkt53, _ = swing.compute_gauge(S, snaps3, scfg)
run_dataset("3 年 Yahoo（2023-10～2026-10-21）", S, snaps3, cal, N, ew3, mkt53)
CACHE_P.write_text(json.dumps(CACHE), encoding="utf-8")

# ---------- 官方快照 ----------
snaps = twstock.load_snapshots(); dates = [s["date"] for s in snaps]
So = swing.build_series(snaps)
ewo, mkt5o, _ = swing.compute_gauge(So, snaps, scfg)
L = json.load(open(str(Path(__file__).resolve().parents[2] / "data" / "swing" / "ledger.json"), encoding="utf-8"))
dix = {d: i for i, d in enumerate(dates)}
taken = [(dix[d], s) for d, rec in L["days"].items() if d in dix for s in rec.get("signals", []) if s.get("taken")]
run_dataset("官方快照（2026-02～最新；未出場者不計）", So, snaps, dates, len(dates), ewo, mkt5o, extra_taken=taken)
CACHE_P.write_text(json.dumps(CACHE), encoding="utf-8")

print("\n=== 「從下方摸到、收盤守住」的盤中還原結果（盤中K悲觀界那次的分類）===")
agg = defaultdict(int)
for (mode, cat, itv), n in STATS.items():
    if mode == "intra_pess":
        agg[(cat, itv)] += n
for (cat, itv), n in sorted(agg.items(), key=lambda x: (str(x[0][1]), x[0][0])):
    print(f"  {itv}: {cat} {n}")

print("=== 去重後（同一檔同一天只算一次）===")
for (mode, cat, itv), st in sorted(SEEN.items(), key=lambda x: (str(x[0][2]), x[0][1])):
    if mode == "intra_pess":
        print(f"  {itv}: {cat} {len(st)}")
