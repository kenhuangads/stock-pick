# -*- coding: utf-8 -*-
"""摸到鎖利地板當天：(1) 收盤跌回地板以下的比率；(2) 現行「收盤守住才鎖利、之後移停」vs「摸到地板就直接在地板賣」的期望值。
A＝現行規則；B＝同一地板，但摸到即賣（不鎖利）。兩者在第一次摸到地板之前路徑完全相同，所以差異只來自「摸到後收盤守住」的那批單：
A 繼續抱、用移停出場；B 當天在地板（或跳空開高時的開盤價）賣。
3 年 Yahoo（現行閘門）＋官方快照＋模組實際取用（已平倉）。"""
import json, sys
from collections import defaultdict
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
sys.path.insert(0, str(Path(__file__).parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import swing, twstock
from exitsim import make, layer2, summ
from indicators import round_tick

OLD = Path(__file__).parent   # 需 yahoo3y/*.json（3 年 Yahoo 日K，不在 repo）
cfg = json.load(open(str(Path(__file__).resolve().parents[2] / "config.json"), encoding="utf-8"))
scfg = swing.swing_cfg(cfg)
fees, lots, tax, CAP = cfg["fees"], scfg["lots"], scfg["swing_tax"], scfg["max_positions"]
A = {"stop_pct": 7, "target_pct": None, "target_mode": "retrace", "r": 0.5, "tmin": 8, "tmax": 30,
     "min_hold_days": 1, "max_hold_days": 10, "lock_trail_pct": 8, "max_hold_locked": 20}
B = {k: v for k, v in A.items() if k not in ("lock_trail_pct", "max_hold_locked")}   # 摸到地板即賣
VARIANTS = {
    "現行・回測模型（用收盤價判斷）": A,
    "現行・收盤前判斷（守不住收盤賣）": {**A, "touch_mode": "close"},
    "現行・掛觸價單（樂觀界）": {**A, "touch_mode": "stop_opt"},
    "現行・掛觸價單（悲觀界）": {**A, "touch_mode": "stop_pess"},
    "摸到地板就賣（限價單）": B,
}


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


def decompose(pairs):
    """pairs: [(resA, resB)]（皆已平倉）。回傳摸地板統計與鎖利那批的 A−B 差。"""
    n = len(pairs)
    touched = [(a, b) for a, b in pairs if b["reason"] == "target"]
    below = [(a, b) for a, b in touched if a["reason"] == "target"]
    locked = [(a, b) for a, b in touched if a["reason"] != "target"]
    gap_up = sum(1 for a, b in touched if b["exit"] > round_tick(b["fill"] * (1 + b["tgt_pct"] / 100), "up") + 1e-9)
    dl = [a["ret_pct"] - b["ret_pct"] for a, b in locked]
    worse = sum(1 for d in dl if d < -0.05)
    return {"n": n, "touched": len(touched), "below": len(below), "locked": len(locked), "gap_up": gap_up,
            "lock_mean_diff": (sum(dl) / len(dl)) if dl else 0.0, "lock_worse": worse,
            "lock_A_mean": (sum(a["ret_pct"] for a, _ in locked) / len(locked)) if locked else 0.0,
            "lock_B_mean": (sum(b["ret_pct"] for _, b in locked) / len(locked)) if locked else 0.0,
            "A_mean": sum(a["ret_pct"] for a, _ in pairs) / n if n else 0.0,
            "B_mean": sum(b["ret_pct"] for _, b in pairs) / n if n else 0.0}


def show(label, d):
    t = d["touched"] or 1
    print(f"  {label}：{d['n']} 筆中摸到地板 {d['touched']} 筆（{d['touched']/max(d['n'],1)*100:.0f}%）→ 當天收盤跌回地板以下 {d['below']} 筆"
          f"（{d['below']/t*100:.0f}%）、收盤守住而鎖利 {d['locked']} 筆（{d['locked']/t*100:.0f}%）；其中跳空開在地板之上 {d['gap_up']} 筆")
    print(f"    鎖利那批：現行平均 {d['lock_A_mean']:+.2f}% vs 摸到即賣 {d['lock_B_mean']:+.2f}%（差 {d['lock_mean_diff']:+.2f} 點；現行反而較差 {d['lock_worse']} 筆）")
    print(f"    全部單筆平均：現行 {d['A_mean']:+.2f}% vs 摸到即賣 {d['B_mean']:+.2f}%（差 {d['A_mean']-d['B_mean']:+.2f} 點）")


def run_all(label, S, snaps, cal, N, ew, mkt5):
    sim, features = make(S, N, fees, lots, tax, mkt5, ew)
    gd = gate_days_of(S, snaps, N, ew, mkt5)
    feats = {(i, s["code"]): features(s, i) for i, _, sigs in gd for s in sigs}
    events = []
    for i, _, _ in gd:
        if events and i - events[-1][1] <= 10: events[-1][1] = i
        else: events.append([i, i])
    print(f"\n==================== {label}：閘門日 {len(gd)}、事件 {len(events)} ====================")
    rows = []
    for i, tier, sigs in gd:
        for s in sigs:
            f = feats[(i, s["code"])]
            ra, rb = sim(s["code"], i, A, f), sim(s["code"], i, B, f)
            if ra and rb and ra["status"] == "closed" and rb["status"] == "closed":
                rows.append((i, ra, rb))
    show("全部訊號", decompose([(a, b) for _, a, b in rows]))
    for s0, e0 in events:
        sub = [(a, b) for i, a, b in rows if s0 <= i <= e0]
        if sub: show(f"事件 {cal[s0]}～{cal[e0][5:]}", decompose(sub))
    print("  --- 五種執行方式：全部訊號單筆均（各事件）＋槽位實際取用 ---")
    for name, rule in VARIANTS.items():
        rr = []
        for i, tier, sigs in gd:
            for s in sigs:
                res = sim(s["code"], i, rule, feats[(i, s["code"])])
                if res and res["status"] == "closed": rr.append((i, res["ret_pct"]))
        ev_txt = " ".join(f"{cal[s0][2:7]}:{sum(x for i, x in rr if s0 <= i <= e0)/max(1, sum(1 for i, _ in rr if s0 <= i <= e0)):+.2f}%" for s0, e0 in events)
        l2 = layer2(gd, lambda c, i, f, rule=rule: sim(c, i, rule, f), feats, CAP, scfg["dedup_days"], scfg["gate"].get("t1_max_new"))
        cl = [t["res"]["ret_pct"] for t in l2 if t["res"]["status"] == "closed"]
        eq = 1.0
        for t2 in sorted([t for t in l2 if t["res"]["status"] == "closed"], key=lambda t: t["res"]["exit_idx"]):
            eq *= 1 + 0.10 * t2["res"]["ret_pct"] / 100
        print(f"    {name:20} 全部訊號 {sum(x for _, x in rr)/len(rr):+.2f}%（{ev_txt}）｜槽位 {len(cl)} 筆 均{sum(cl)/len(cl):+.2f}% 權益{(eq-1)*100:+.1f}%")
    return sim, features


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
run_all("3 年 Yahoo（2023-10～2026-10-21）", S, snaps3, cal, N, ew3, mkt53)

snaps = twstock.load_snapshots(); dates = [s["date"] for s in snaps]
So = swing.build_series(snaps)
ewo, mkt5o, _ = swing.compute_gauge(So, snaps, scfg)
sim_o, feat_o = run_all("官方快照（2026-02～最新；未出場者不計）", So, snaps, dates, len(dates), ewo, mkt5o)

L = json.load(open(str(Path(__file__).resolve().parents[2] / "data" / "swing" / "ledger.json"), encoding="utf-8"))
dix = {d: i for i, d in enumerate(dates)}
taken = [(dix[d], s) for d, rec in L["days"].items() if d in dix for s in rec.get("signals", []) if s.get("taken")]
pairs = []
for i, s in taken:
    f = feat_o(s, i)
    ra, rb = sim_o(s["code"], i, A, f), sim_o(s["code"], i, B, f)
    if ra and rb and ra["status"] == "closed" and rb["status"] == "closed":
        pairs.append((ra, rb))
print(f"\n==================== 模組實際取用（兩種規則下皆已平倉 {len(pairs)} 筆）====================")
show("實際取用", decompose(pairs))
