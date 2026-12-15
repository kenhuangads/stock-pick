# -*- coding: utf-8 -*-
"""波段候選型態「法人連買」樣本外驗證（2026-12-15）。
2026-10-18 研究（docs/swing_research.md §8）：法人連 3 日買超（各 ≥300 張、合計 ≥1,500）且 3 日漲幅 <5%，
2026-03-31～09-14 官方資料 692 筆、+1.0%～+1.6%、7/7 月正，但 +15% 達標僅 15～17% → 只列候選池。
本腳本：同定義＋幾個變體，在 09-15 之後（樣本外）重算；出場比較現行規則（含地板遞減）與固定地板；
並和「同日全部流動股」的隨機進場基準比較，分閘門狀態（崩跌閘門開／未開）。
資料：官方快照（三大法人合計買賣超，上市 2026-02 起、上櫃 2026-07 起）。"""
import json, sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import swing, twstock
from exitsim import make, layer2

cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
scfg = swing.swing_cfg(cfg)
fees, lots, tax, CAP = cfg["fees"], scfg["lots"], scfg["swing_tax"], scfg["max_positions"]
G, LQ, EX = scfg["gate"], scfg["liquidity"], scfg["exit"]
CUR = {"stop_pct": 7, "target_pct": None, "target_mode": "retrace", "r": EX["retrace_r"], "tmin": EX["target_min_pct"],
       "tmax": EX["target_max_pct"], "min_hold_days": 1, "max_hold_days": 10, "lock_trail_pct": 8, "max_hold_locked": 20,
       "decay_start": EX.get("floor_decay_start"), "decay_pp": EX.get("floor_decay_pp")}
RULES = {
    "現行出場（地板 8~30%＋遞減）": CUR,
    "固定地板 +10%（鎖利移停）": {"stop_pct": 7, "target_pct": 10, "min_hold_days": 1, "max_hold_days": 10, "lock_trail_pct": 8, "max_hold_locked": 20},
    "固定地板 +15%（鎖利移停）": {"stop_pct": 7, "target_pct": 15, "min_hold_days": 1, "max_hold_days": 10, "lock_trail_pct": 8, "max_hold_locked": 20},
    "舊出場 F（+15% 第5日起、10日）": {"stop_pct": 7, "target_pct": 15, "min_hold_days": 5, "max_hold_days": 10},
}
IS_END = "2026-09-14"

snaps = twstock.load_snapshots()
dates = [s["date"] for s in snaps]
N = len(dates)
S = swing.build_series(snaps)
ew, mkt5, _ = swing.compute_gauge(S, snaps, scfg)
sim, features = make(S, N, fees, lots, tax, mkt5, ew)
gate = {}
for i in range(N):
    st, tier = swing.gate_state(mkt5[i], ew[i], G)
    gate[i] = st
inst = [{c: v.get("inst") for c, v in s["stocks"].items()} for s in snaps]
vol = [{c: v.get("v") for c, v in s["stocks"].items()} for s in snaps]


def avg_vol_lots(code, i, win=20):
    vs = [vol[j].get(code) for j in range(max(0, i - win), i)]
    vs = [v for v in vs if v]
    return (sum(vs) / len(vs) / 1000) if vs else None


VARIANTS = {
    "原定義：連3日各≥300張、合計≥1,500、3日漲<5%": dict(each=300, total=1500, ret3_max=5, rel=None),
    "加嚴：連3日各≥500、合計≥3,000、3日漲<5%": dict(each=500, total=3000, ret3_max=5, rel=None),
    "相對量：連3日各≥均量5%、合計≥均量25%、3日漲<5%": dict(each=None, total=None, ret3_max=5, rel=(0.05, 0.25)),
    "原定義但不限3日漲幅": dict(each=300, total=1500, ret3_max=None, rel=None),
}


def signals(i, p):
    out = []
    punish = set(snaps[i].get("punish") or [])
    for code, r in S.items():
        if code in punish or i < 3 or not swing.is_liquid(r, i, LQ):
            continue
        a = [inst[j].get(code) for j in (i - 2, i - 1, i)]
        if any(x is None for x in a):
            continue
        if p["rel"]:
            av = avg_vol_lots(code, i)
            if not av:
                continue
            if not (all(x >= p["rel"][0] * av for x in a) and sum(a) >= p["rel"][1] * av):
                continue
        else:
            if not (all(x >= p["each"] for x in a) and sum(a) >= p["total"]):
                continue
        c, c3 = r["c"][i], r["c"][i - 3]
        if not c or not c3:
            continue
        ret3 = (c / c3 - 1) * 100
        if p["ret3_max"] is not None and ret3 >= p["ret3_max"]:
            continue
        out.append({"code": code, "name": r["n"], "market": r["m"], "setup": "INST", "inst3": sum(a), "ret3": ret3})
    out.sort(key=lambda s: -s["inst3"])
    return out


def stat(rets):
    if not rets:
        return "n=0"
    w = [x for x in rets if x > 0]; lo = [x for x in rets if x <= 0]
    pf = (sum(w) / -sum(lo)) if lo and sum(lo) else 99
    return f"n={len(rets):>4} 均{sum(rets) / len(rets):+6.2f}% 勝{len(w) / len(rets) * 100:3.0f}% PF{min(pf, 99):5.2f}"


def equity(trades):
    cl = sorted([t for t in trades if t["res"]["status"] == "closed"], key=lambda t: t["res"]["exit_idx"])
    eq = 1.0; peak = 1.0; dd = 0.0
    for t in cl:
        eq *= 1 + 0.10 * t["res"]["ret_pct"] / 100
        peak = max(peak, eq); dd = min(dd, eq / peak - 1)
    return (eq - 1) * 100, dd * 100, len(cl)


first_i = next(i for i in range(N) if dates[i] >= "2026-03-01")
last_i = N - 2
# 基準：同日全部流動股（每 3 個交易日抽一日），同出場
base = defaultdict(list)
for i in range(first_i, last_i + 1, 3):
    for code, r in S.items():
        if swing.is_liquid(r, i, LQ):
            res = sim(code, i, CUR)
            if res and res["status"] == "closed":
                key = ("IS" if dates[i] <= IS_END else "OOS", "閘門開" if gate[i] == "open" else "閘門未開")
                base[key].append(res["ret_pct"])
print("基準（全部流動股、每 3 日抽一日、現行出場）：")
for k in sorted(base):
    print(f"  {k[0]:3} {k[1]}: {stat(base[k])}")

for vname, p in VARIANTS.items():
    print(f"\n==================== {vname} ====================")
    sig_days = {i: signals(i, p) for i in range(first_i, last_i + 1)}
    n_sig = sum(len(v) for v in sig_days.values())
    print(f"訊號 {n_sig} 筆、{sum(1 for v in sig_days.values() if v)} 日有訊號")
    for rname, rule in RULES.items():
        buckets = defaultdict(list); months = defaultdict(list); mkts = defaultdict(list); reach = defaultdict(int); n_open = 0
        for i, ss in sig_days.items():
            per = "IS" if dates[i] <= IS_END else "OOS"
            g = "閘門開" if gate[i] == "open" else "閘門未開"
            for s in ss:
                res = sim(s["code"], i, rule)
                if not res or res["status"] == "unfilled":
                    continue
                if res["status"] != "closed":
                    n_open += 1
                    continue
                buckets[(per, g)].append(res["ret_pct"]); months[dates[i][:7]].append(res["ret_pct"])
                mkts[(per, s["market"])].append(res["ret_pct"])
                if res.get("mfe", 0) >= 15:
                    reach[per] += 1
        print(f"--- 出場：{rname}（持有中未計 {n_open}）")
        for k in sorted(buckets):
            print(f"    {k[0]:3} {k[1]}: {stat(buckets[k])}")
        for k in sorted(mkts):
            print(f"    {k[0]:3} {k[1]}: {stat(mkts[k])}")
        print("    逐月（訊號月）：" + "  ".join(f"{m[5:]}:{sum(v) / len(v):+.1f}%({len(v)})" for m, v in sorted(months.items())))
        if rname.startswith("現行"):
            # 層二：每日依法人買超量排序、10 槽、同檔 10 日不重複；只在閘門未開的日子進場
            gd = [(i, "T3", ss) for i, ss in sorted(sig_days.items()) if gate[i] != "open" and ss]
            for per, lo_d, hi_d in (("IS", "0000", IS_END), ("OOS", IS_END + "z", "9999")):
                g2 = [x for x in gd if lo_d <= dates[x[0]] <= hi_d]
                tr = layer2(g2, lambda c, i, f: sim(c, i, rule), {}, CAP, scfg["dedup_days"], None)
                eq, dd, n2 = equity(tr)
                rets = [t["res"]["ret_pct"] for t in tr if t["res"]["status"] == "closed"]
                print(f"    層二（閘門未開日、10 槽）{per}: {n2} 筆 {stat(rets)} 權益 {eq:+.1f}% 回撤 {dd:+.1f}%")
