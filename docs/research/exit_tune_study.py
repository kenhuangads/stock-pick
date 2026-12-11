# -*- coding: utf-8 -*-
"""停損／時間出場的單能不能再優化（2026-12-11 使用者提問）。
一、診斷（現行規則）：出場結構（停損／時間／地板／鎖利移停）各占幾成、貢獻多少；時間出場的回吐（MFE 分組）；
    停損出場多快發生；進場特徵（跳空、ATR、離 60 日高空間、深度、量比、名次、層級）能否預先分辨會停損的單。
二、候選規則（一次只改一個參數，其餘同現行）：停損寬度、停損隨 ATR、未鎖利時間出場天數、地板隨天數下降、
    時間到仍獲利改鎖利延長、開盤跳空濾網；地板上限 25% 只作參考（12/24 另有最終複算）。
三、驗證：3 年 Yahoo（3 事件）＋官方快照（2026 事件，未出場者不計）＋模組實際取用的單逐筆反事實；
    採納標準沿用：跨事件一致改善，單一樣本的小差異視為噪音。"""
import json, sys
from collections import defaultdict
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
sys.path.insert(0, str(Path(__file__).parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import swing, twstock
from exitsim import make, layer2, summ

OLD = Path(__file__).parent   # 需 yahoo3y/*.json（3 年 Yahoo 日K，不在 repo）
OUT = Path(__file__).parent / "exit_tune_result.json"
cfg = json.load(open(str(Path(__file__).resolve().parents[2] / "config.json"), encoding="utf-8"))
scfg = swing.swing_cfg(cfg)
fees, lots, tax, CAP = cfg["fees"], scfg["lots"], scfg["swing_tax"], scfg["max_positions"]
# 採納前的現行規則（2026-11-05 版，不含地板遞減）
BASE = {"stop_pct": 7, "target_pct": None, "target_mode": "retrace", "r": 0.5, "tmin": 8, "tmax": 30,
        "min_hold_days": 1, "max_hold_days": 10, "lock_trail_pct": 8, "max_hold_locked": 20}
CUR = "現行"
RULES = {
    CUR: BASE,
    "停損 −5%": {**BASE, "stop_pct": 5},
    "停損 −10%": {**BASE, "stop_pct": 10},
    "停損 −12%": {**BASE, "stop_pct": 12},
    "停損 1.5×ATR(6~12%)": {**BASE, "stop_mode": "atr", "stop_k": 1.5, "stop_min": 6, "stop_max": 12},
    "停損 2×ATR(7~15%)": {**BASE, "stop_mode": "atr", "stop_k": 2, "stop_min": 7, "stop_max": 15},
    "時間出場 7 日": {**BASE, "max_hold_days": 7},
    "時間出場 15 日": {**BASE, "max_hold_days": 15},
    "時間出場 20 日": {**BASE, "max_hold_days": 20},
    "地板第5日起每日−2點": {**BASE, "decay_start": 5, "decay_pp": 2},
    "地板第5日起每日−3點": {**BASE, "decay_start": 5, "decay_pp": 3},
    "地板第3日起每日−2點": {**BASE, "decay_start": 3, "decay_pp": 2},
    "第10日賺≥5%轉鎖利(地板成本)": {**BASE, "ext_min_pct": 5, "ext_floor_pct": 0},
    "第10日賺≥3%轉鎖利(地板成本)": {**BASE, "ext_min_pct": 3, "ext_floor_pct": 0},
    "跳空>+5%不買": {**BASE, "max_gap": 5},
    "跳空>+3%不買": {**BASE, "max_gap": 3},
    "跳空<−3%不買": {**BASE, "min_gap": -3},
    "(參考)地板上限25%": {**BASE, "tmax": 25},
}
FEATS = ["gap", "atr", "room", "dd60", "drop5", "volr", "rank"]
RESULT = {}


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


def grp(t):
    r = t["res"]
    if r["reason"] in ("stop", "stop_lock") and not r.get("locked"): return "停損"
    if r["reason"] == "time" and not r.get("locked"): return "時間出場(未鎖利)"
    if r["reason"] == "target": return "摸地板收盤守不住→地板賣"
    return "鎖利後移停/到期"


def spearman(xs, ys):
    def rk(v):
        o = sorted(range(len(v)), key=lambda k: v[k]); r = [0.0] * len(v); k = 0
        while k < len(o):
            m = k
            while m + 1 < len(o) and v[o[m + 1]] == v[o[k]]: m += 1
            for q in range(k, m + 1): r[o[q]] = (k + m) / 2
            k = m + 1
        return r
    if len(xs) < 8: return None
    a, b = rk(xs), rk(ys); n = len(a); ma, mb = sum(a) / n, sum(b) / n
    cov = sum((x - ma) * (y - mb) for x, y in zip(a, b)); va = sum((x - ma) ** 2 for x in a); vb = sum((y - mb) ** 2 for y in b)
    return cov / (va * vb) ** 0.5 if va and vb else None


def diagnose(label, tr, cal, events):
    cl = [t for t in tr if t["res"]["status"] == "closed"]
    n = len(cl); tot = sum(t["res"]["ret_pct"] for t in cl)
    print(f"\n--- 診斷（{label}，現行規則，層一 {n} 筆，合計 {tot:+.0f} 點、單筆均 {tot / n:+.2f}%）---")
    g = defaultdict(list)
    for t in cl: g[grp(t)].append(t)
    D = {"n": n, "avg": tot / n, "groups": {}}
    for k in ("停損", "時間出場(未鎖利)", "摸地板收盤守不住→地板賣", "鎖利後移停/到期"):
        v = g.get(k, [])
        if not v: continue
        s = sum(t["res"]["ret_pct"] for t in v)
        row = {"n": len(v), "share": len(v) / n * 100, "avg": s / len(v), "contrib": s,
               "mfe": sum(t["res"]["mfe"] for t in v) / len(v), "days": sum(t["res"]["days"] for t in v) / len(v)}
        D["groups"][k] = row
        print(f"  {k:16} {len(v):>4} 筆 {row['share']:>4.0f}%  單筆均 {row['avg']:>+6.2f}%  合計 {s:>+7.0f} 點  平均最高漲幅 {row['mfe']:>+5.1f}%  平均持有 {row['days']:.1f} 日")
    te = g.get("時間出場(未鎖利)", [])
    if te:
        print("  時間出場的回吐（依持有期間最高漲幅分組）：")
        D["time_mfe"] = []
        for lo, hi in ((-99, 5), (5, 10), (10, 15), (15, 20), (20, 25), (25, 999)):
            v = [t for t in te if lo <= t["res"]["mfe"] < hi]
            if not v: continue
            gap_to_floor = sum(t["res"]["tgt_pct"] - t["res"]["mfe"] for t in v) / len(v)
            row = {"lo": lo, "hi": hi, "n": len(v), "avg": sum(t["res"]["ret_pct"] for t in v) / len(v), "to_floor": gap_to_floor}
            D["time_mfe"].append(row)
            print(f"    最高 {lo:>3}~{hi:<3}%：{len(v):>3} 筆，最後 {row['avg']:>+6.2f}%，最高點離地板還差 {gap_to_floor:>4.1f} 點")
    st = g.get("停損", [])
    if st:
        D["stop_days"] = {}
        parts = []
        for name, lo, hi in (("進場當天", 0, 0), ("第1日", 1, 1), ("第2~4日", 2, 4), ("第5日後", 5, 99)):
            v = [t for t in st if lo <= t["res"]["days"] <= hi]
            if v:
                D["stop_days"][name] = {"n": len(v), "mfe": sum(t["res"]["mfe"] for t in v) / len(v)}
                parts.append(f"{name} {len(v)}（最高 +{D['stop_days'][name]['mfe']:.1f}%）")
        print("  停損何時發生：" + "、".join(parts))
    # 進場特徵：五分位的停損率與單筆均；各事件內 Spearman ρ（特徵 vs 報酬）
    D["features"] = {}
    for f in FEATS:
        xs = [(t["feat"].get(f), t) for t in cl if t["feat"].get(f) is not None]
        if len(xs) < 25: continue
        xs.sort(key=lambda z: z[0]); q = len(xs) // 5
        cells = []
        for k in range(5):
            v = xs[k * q:(k + 1) * q] if k < 4 else xs[4 * q:]
            stop_rate = sum(1 for _, t in v if grp(t) == "停損") / len(v) * 100
            cells.append({"lo": v[0][0], "hi": v[-1][0], "n": len(v), "stop": stop_rate,
                          "avg": sum(t["res"]["ret_pct"] for _, t in v) / len(v)})
        rhos = []
        for s0, e0 in events:
            ev = [(x, t["res"]["ret_pct"]) for x, t in xs if s0 <= t["i"] <= e0]
            rho = spearman([a for a, _ in ev], [b for _, b in ev]) if ev else None
            if rho is not None: rhos.append(round(rho, 2))
        D["features"][f] = {"q": cells, "rho_ev": rhos}
        print(f"  {f:5} " + " | ".join(f"{c['lo']:.1f}~{c['hi']:.1f}: 停損{c['stop']:.0f}% 均{c['avg']:+.1f}" for c in cells)
              + f"  ‖ 各事件ρ {rhos}")
    tiers = defaultdict(list)
    for t in cl: tiers[t["tier"]].append(t)
    D["tiers"] = {}
    for k, v in sorted(tiers.items()):
        D["tiers"][k] = {"n": len(v), "avg": sum(t["res"]["ret_pct"] for t in v) / len(v),
                         "stop": sum(1 for t in v if grp(t) == "停損") / len(v) * 100}
        print(f"  {k}: {len(v)} 筆 單筆均 {D['tiers'][k]['avg']:+.2f}% 停損率 {D['tiers'][k]['stop']:.0f}%")
    return D


def run_all(label, key, S, snaps, cal, N, ew, mkt5):
    sim, features = make(S, N, fees, lots, tax, mkt5, ew)
    gd = gate_days_of(S, snaps, N, ew, mkt5)
    feats = {}
    for i, _, sigs in gd:
        for k, s in enumerate(sigs):
            f = features(s, i); f["rank"] = k + 1; feats[(i, s["code"])] = f
    events = []
    for i, _, _ in gd:
        if events and i - events[-1][1] <= 10: events[-1][1] = i
        else: events.append([i, i])
    n_sig = sum(len(sigs) for _, _, sigs in gd)
    print(f"\n==================== {label}：閘門日 {len(gd)}、事件 {len(events)}、訊號 {n_sig} ====================")
    L1, L2, NSIG = {}, {}, {}
    for name, rule in RULES.items():
        tr = []; nsig = 0
        for i, tier, sigs in gd:
            for s in sigs:
                res = sim(s["code"], i, rule, feats[(i, s["code"])])
                if not res: continue
                if res["status"] == "unfilled" and not res.get("filtered"): continue   # 開盤漲停買不到：各規則相同，不計
                nsig += 1
                if res["status"] == "closed":
                    tr.append({"i": i, "tier": tier, "sig": s, "res": res, "feat": feats[(i, s["code"])]})
        L1[name], NSIG[name] = tr, nsig
        L2[name] = layer2(gd, lambda c, i, f, rule=rule: sim(c, i, rule, f), feats, CAP, scfg["dedup_days"], scfg["gate"].get("t1_max_new"))
    R = {"events": [[cal[s0], cal[e0]] for s0, e0 in events], "rules": {}}
    R["diag"] = diagnose(label, L1[CUR], cal, events)
    print("--- 層一（閘門日全部訊號；每訊號＝濾掉的單以 0 計）---")
    for name in RULES:
        cl = [t for t in L1[name]]
        per_sig = sum(t["res"]["ret_pct"] for t in cl) / NSIG[name] if NSIG[name] else 0
        print(summ(cl, name, cal) + f" | 每訊號 {per_sig:+.2f}%")
    print("--- 層二（槽位實際取用）---")
    for name in RULES: print(summ(L2[name], name, cal))

    def eq_of(trs):
        cl = sorted([t for t in trs if t["res"]["status"] == "closed"], key=lambda t: t["res"]["exit_idx"])
        eq = 1.0
        for t in cl: eq *= 1 + 0.10 * t["res"]["ret_pct"] / 100
        return (eq - 1) * 100

    for name in RULES:
        l1 = L1[name]; l2 = [t for t in L2[name] if t["res"]["status"] == "closed"]
        R["rules"][name] = {"l1_n": len(l1), "l1_avg": sum(t["res"]["ret_pct"] for t in l1) / len(l1) if l1 else None,
                            "l1_per_sig": sum(t["res"]["ret_pct"] for t in l1) / NSIG[name] if NSIG[name] else None,
                            "l2_n": len(l2), "l2_avg": sum(t["res"]["ret_pct"] for t in l2) / len(l2) if l2 else None,
                            "l2_eq": eq_of(L2[name]), "ev_l1": [], "ev_l2": []}
    for lay, L, key2 in (("層一", L1, "ev_l1"), ("層二", L2, "ev_l2")):
        wins = defaultdict(int); tot = 0
        print(f"--- 逐事件（{lay}）：各規則 − 現行 的單筆均差（百分點）---")
        for s0, e0 in events:
            rb = [t["res"]["ret_pct"] for t in L[CUR] if s0 <= t["i"] <= e0 and t["res"]["status"] == "closed"]
            if not rb: continue
            tot += 1; line = f"  {cal[s0]}~{cal[e0][5:]} 現行 n={len(rb)} 均{sum(rb) / len(rb):+.2f}% |"
            for name in RULES:
                if name == CUR: continue
                rr = [t["res"]["ret_pct"] for t in L[name] if s0 <= t["i"] <= e0 and t["res"]["status"] == "closed"]
                is_filter = RULES[name].get("max_gap") is not None or RULES[name].get("min_gap") is not None
                if lay == "層一" and is_filter:
                    d = (sum(rr) - sum(rb)) / len(rb)   # 濾網在層一用「每訊號」比（濾掉的單以 0 計），不因少做而看起來均值變高
                else:
                    d = (sum(rr) / len(rr) if rr else 0) - sum(rb) / len(rb)
                R["rules"][name][key2].append(round(d, 2)); wins[name] += d > 0.05
                line += f" {name[:6]}{d:+.2f}"
            print(line)
        print("  改善事件數：" + "  ".join(f"{n}={wins[n]}/{tot}" for n in RULES if n != CUR))
    RESULT[key] = R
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
run_all("3 年 Yahoo（2023-10～2026-10-21）", "y3", S, snaps3, cal, N, ew3, mkt53)

snaps = twstock.load_snapshots(); dates = [s["date"] for s in snaps]
So = swing.build_series(snaps)
ewo, mkt5o, _ = swing.compute_gauge(So, snaps, scfg)
sim_o, feat_o = run_all(f"官方快照（{dates[0]}～{dates[-1]}；未出場者不計）", "off", So, snaps, dates, len(dates), ewo, mkt5o)

L = json.load(open(str(Path(__file__).resolve().parents[2] / "data" / "swing" / "ledger.json"), encoding="utf-8"))
dix = {d: i for i, d in enumerate(dates)}
taken = [(dix[d], s) for d, rec in L["days"].items() if d in dix for s in rec.get("signals", []) if s.get("taken")]
print(f"\n==================== 模組實際取用 {len(taken)} 筆：同一批單逐筆比較（濾掉＝0%、兩者皆已平倉才比）====================")
res_all = {name: [sim_o(s["code"], i, rule, feat_o(s, i)) for i, s in taken] for name, rule in RULES.items()}
base = res_all[CUR]
RESULT["ledger"] = {}


def rv(x):
    if x and x["status"] == "closed": return x["ret_pct"]
    if x and x.get("filtered"): return 0.0
    return None


for name in RULES:
    pairs = [(rv(b), rv(r)) for b, r in zip(base, res_all[name]) if rv(b) is not None and rv(r) is not None]
    tb = sum(b for b, _ in pairs); tr_ = sum(r for _, r in pairs)
    better = sum(r > b + 0.05 for b, r in pairs); worse = sum(r < b - 0.05 for b, r in pairs)
    RESULT["ledger"][name] = {"n": len(pairs), "tot": tr_, "base": tb, "better": better, "worse": worse}
    print(f"  {name:22} 同批 {len(pairs):>3} 筆：合計 {tr_:>+7.1f}%（現行 {tb:>+7.1f}%，差 {tr_ - tb:>+6.1f}）變好 {better} 變差 {worse}")
cl_b = [b for b in base if b and b["status"] == "closed"]
g = defaultdict(list)
for b in cl_b: g[grp({"res": b})].append(b)
print("  實際取用（現行）出場結構：" + "、".join(f"{k} {len(v)} 筆 均{sum(x['ret_pct'] for x in v) / len(v):+.2f}% 最高均+{sum(x['mfe'] for x in v) / len(v):.1f}%" for k, v in g.items()))
RESULT["ledger_struct"] = {k: {"n": len(v), "avg": sum(x["ret_pct"] for x in v) / len(v), "mfe": sum(x["mfe"] for x in v) / len(v)} for k, v in g.items()}
OUT.write_text(json.dumps(RESULT, ensure_ascii=False, indent=1), encoding="utf-8")
print("\nsaved", OUT)
