# -*- coding: utf-8 -*-
"""未鎖利前「每天更新停損」值不值得：現行（固定 −7% 停損、固定地板）vs 未鎖利前停損上移的變體——
保本（收盤曾達 +X% → 停損移到成交價）與移動停損（進場後最高收盤回落 k%）。鎖利與地板規則不變。
3 年 Yahoo（現行閘門）＋官方快照＋模組實際取用（已平倉者）逐筆反事實；逐事件看改善是否一致。"""
import json, sys
from collections import defaultdict
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
sys.path.insert(0, str(Path(__file__).parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import swing, twstock
from exitsim import make, layer2, summ

OLD = Path(__file__).parent   # 需 yahoo3y/*.json（3 年 Yahoo 日K，不在 repo）
cfg = json.load(open(str(Path(__file__).resolve().parents[2] / "config.json"), encoding="utf-8"))
scfg = swing.swing_cfg(cfg)
fees, lots, tax, CAP = cfg["fees"], scfg["lots"], scfg["swing_tax"], scfg["max_positions"]
BASE = {"stop_pct": 7, "target_pct": None, "target_mode": "retrace", "r": 0.5, "tmin": 8, "tmax": 30,
        "min_hold_days": 1, "max_hold_days": 10, "lock_trail_pct": 8, "max_hold_locked": 20}
RULES = {
    "現行（固定停損）": BASE,
    "保本 +5%→成交價": {**BASE, "be_trigger_pct": 5, "be_level_pct": 0},
    "保本 +8%→成交價": {**BASE, "be_trigger_pct": 8, "be_level_pct": 0},
    "保本 +10%→成交價": {**BASE, "be_trigger_pct": 10, "be_level_pct": 0},
    "保本 +10%→+3%": {**BASE, "be_trigger_pct": 10, "be_level_pct": 3},
    "移停 8%（最高收盤）": {**BASE, "pre_trail_pct": 8},
    "移停 10%": {**BASE, "pre_trail_pct": 10},
    "移停 12%": {**BASE, "pre_trail_pct": 12},
    "移停 15%": {**BASE, "pre_trail_pct": 15},
}
CUR = "現行（固定停損）"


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


def run_all(label, S, snaps, cal, N, ew, mkt5):
    sim, features = make(S, N, fees, lots, tax, mkt5, ew)
    gd = gate_days_of(S, snaps, N, ew, mkt5)
    feats = {(i, s["code"]): features(s, i) for i, _, sigs in gd for s in sigs}
    events = []
    for i, _, _ in gd:
        if events and i - events[-1][1] <= 10: events[-1][1] = i
        else: events.append([i, i])
    print(f"\n==================== {label}：閘門日 {len(gd)}、事件 {len(events)} ====================")
    L1, L2 = {}, {}
    for name, rule in RULES.items():
        tr = []
        for i, tier, sigs in gd:
            for s in sigs:
                res = sim(s["code"], i, rule, feats[(i, s["code"])])
                if res and res["status"] == "closed": tr.append({"i": i, "tier": tier, "sig": s, "res": res})
        L1[name] = tr
        L2[name] = layer2(gd, lambda c, i, f, rule=rule: sim(c, i, rule, f), feats, CAP, scfg["dedup_days"], scfg["gate"].get("t1_max_new"))
    print("--- 層一（閘門日全部訊號）---")
    for name in RULES: print(summ(L1[name], name, cal))
    print("--- 層二（槽位實際取用）---")
    for name in RULES: print(summ(L2[name], name, cal))
    for lay, L in (("層一", L1), ("層二", L2)):
        wins = defaultdict(int); tot = 0
        lines = []
        for s0, e0 in events:
            rb = [t["res"]["ret_pct"] for t in L[CUR] if s0 <= t["i"] <= e0 and t["res"]["status"] == "closed"]
            if not rb: continue
            tot += 1
            line = f"  {cal[s0]}~{cal[e0][5:]:<6}"
            for name in RULES:
                if name == CUR: continue
                rr = [t["res"]["ret_pct"] for t in L[name] if s0 <= t["i"] <= e0 and t["res"]["status"] == "closed"]
                if rr:
                    d = sum(rr) / len(rr) - sum(rb) / len(rb); wins[name] += d > 0.05
                    line += f" {name[:7]}{d:>+6.2f}"
            lines.append(line + f"  [現行 n={len(rb)} 均{sum(rb)/len(rb):+.2f}%]")
        print(f"--- 逐事件（{lay}）：各規則 − 現行 的單筆均差（百分點）---")
        for ln in lines: print(ln)
        print("  改善事件數：" + "  ".join(f"{n}={wins[n]}/{tot}" for n in RULES if n != CUR))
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
print(f"\n==================== 模組實際取用 {len(taken)} 筆：各規則下兩者皆已平倉的同一批單逐筆比較 ====================")
res_all = {name: [sim_o(s["code"], i, rule, feat_o(s, i)) for i, s in taken] for name, rule in RULES.items()}
base = res_all[CUR]
for name in RULES:
    pairs = [(b, r) for b, r in zip(base, res_all[name]) if b and r and b["status"] == "closed" and r["status"] == "closed"]
    tot_b = sum(b["ret_pct"] for b, _ in pairs); tot_r = sum(r["ret_pct"] for _, r in pairs)
    better = sum(r["ret_pct"] > b["ret_pct"] + 0.05 for b, r in pairs); worse = sum(r["ret_pct"] < b["ret_pct"] - 0.05 for b, r in pairs)
    raised = sum(1 for _, r in pairs if r["reason"] == "raised")
    print(f"  {name:16} 同批 {len(pairs):>3} 筆：合計 {tot_r:>+7.1f}%（現行 {tot_b:>+7.1f}%，差 {tot_r - tot_b:>+6.1f}）變好 {better} 變差 {worse}・上移停損出場 {raised} 筆")
