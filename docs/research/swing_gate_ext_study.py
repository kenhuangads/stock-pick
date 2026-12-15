# -*- coding: utf-8 -*-
"""波段閘門擴充研究（2026-12-15）。
使用者情境：外資只拉台積電撐盤、其他股票慢慢跌 → 等權 5 日跌幅到不了 −13%、也少有 +3% 反彈日 → 模組長期待命。
（註：壓力計只算 10～1,000 元的流動股等權，台積電股價 >1,000 本來就不在壓力計內。）

做法：現行閘門（T1：MKT5≤−13 只 R2c 且新進場 ≤3；T2：MKT5≤−3 且當日等權≥+3）之外，加「候選閘門日」，
只計現行閘門沒開的日子（增量），型態與出場同現行（R1/R2c；出場＝現行含地板遞減），看：
  層一：增量日全部訊號的單筆均、逐事件（10 日內相鄰為同一事件）與逐年是否一致為正；
  層二：現行閘門日＋增量日共用 10 個槽位後的權益，是否優於只用現行閘門（會不會佔掉崩跌日的好位子）。
另附：台積電領漲、等權落後（窄幅行情）的期間，事後閘門有沒有開、等權後 20 日表現。

用法：python swing_gate_ext_study.py [--yahoo=含 yahoo3y 的資料夾]"""
import json, sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import swing, twstock
from exitsim import make, layer2

OPT = dict(a[2:].split("=", 1) for a in sys.argv[1:] if a.startswith("--") and "=" in a)
YDIR = Path(OPT.get("yahoo", Path(__file__).parent))   # 需 yahoo3y/*.json（3 年 Yahoo 日K，不在 repo）
cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
scfg = swing.swing_cfg(cfg)
fees, lots, tax, CAP = cfg["fees"], scfg["lots"], scfg["swing_tax"], scfg["max_positions"]
G, LQ, EX = scfg["gate"], scfg["liquidity"], scfg["exit"]
RULE = {"stop_pct": EX["stop_pct"], "target_pct": None, "target_mode": "retrace", "r": EX["retrace_r"],
        "tmin": EX["target_min_pct"], "tmax": EX["target_max_pct"], "min_hold_days": EX["min_hold_days"],
        "max_hold_days": EX["max_hold_days"], "lock_trail_pct": EX["lock_trail_pct"], "max_hold_locked": EX["max_hold_locked"],
        "decay_start": EX.get("floor_decay_start"), "decay_pp": EX.get("floor_decay_pp")}

# 候選閘門（皆為「現行閘門沒開」的增量日）：名稱 → (說明, 條件函式(x) → bool)；x 為當日指標 dict
CANDS = {}
for X in (6, 8, 10, 12):
    for Y in (1.5, 2, 3):
        CANDS[f"A 20日等權≤−{X}%＋當日≥+{Y}%"] = (lambda x, X=X, Y=Y: x["mkt20"] is not None and x["mkt20"] <= -X and x["ewp"] >= Y)
for X in (6, 8):
    for Y in (2, 3):
        CANDS[f"E 10日等權≤−{X}%＋當日≥+{Y}%"] = (lambda x, X=X, Y=Y: x["mkt10"] is not None and x["mkt10"] <= -X and x["ewp"] >= Y)
for Z in (0.75, 0.8, 0.85, 0.9):
    for Y in (1.5, 2):
        CANDS[f"B 前日跌破20MA比率≥{int(Z*100)}%＋當日≥+{Y}%"] = (lambda x, Z=Z, Y=Y: x["below_prev"] is not None and x["below_prev"] >= Z and x["ewp"] >= Y)
for D in (8, 12, 16):
    for Y in (1.5, 2):
        CANDS[f"C 台積電20日領先等權≥{D}點＋等權20日≤−3%＋當日≥+{Y}%"] = (
            lambda x, D=D, Y=Y: x["div20"] is not None and x["div20"] >= D and x["mkt20"] <= -3 and x["ewp"] >= Y)
for M, Y in ((2, 2), (2, 2.5), (1, 2), (3, 2), (3, 2.5)):
    CANDS[f"D 放寬T2：5日≤−{M}%＋當日≥+{Y}%"] = (lambda x, M=M, Y=Y: x["mkt5"] is not None and x["mkt5"] <= -M and x["ewp"] >= Y)
CANDS["Z 對照：非閘門日全部（不設條件）"] = (lambda x: True)


def load_3y():
    raw = {f.stem: json.loads(f.read_text(encoding="utf-8")) for f in sorted((YDIR / "yahoo3y").glob("*.json"))}
    cal = sorted({d for r in raw.values() for d in r["d"] if d >= "2023-10-01"})
    di = {d: i for i, d in enumerate(cal)}
    N = len(cal)
    S, V = {}, {}
    for code, r in raw.items():
        o = [None] * N; h = [None] * N; l = [None] * N; c = [None] * N; a = [None] * N; v = [None] * N
        for k, d in enumerate(r["d"]):
            i = di.get(d)
            if i is None:
                continue
            o[i], h[i], l[i], c[i], v[i] = r["o"][k], r["h"][k], r["l"][k], r["c"][k], r["v"][k]
            a[i] = r["c"][k] * r["v"][k]
        cs, cn, acc, cnt = [0.0] * (N + 1), [0] * (N + 1), 0.0, 0
        for i in range(N):
            if a[i] is not None:
                acc += a[i]; cnt += 1
            cs[i + 1], cn[i + 1] = acc, cnt
        S[code] = {"n": r.get("n", code), "m": r.get("m"), "o": o, "h": h, "l": l, "c": c, "a": a, "cs": cs, "cn": cn}
        V[code] = v

    class DayStocks:
        def __init__(self, i): self.i = i
        def get(self, code, default=None):
            s = S.get(code)
            if not s or s["c"][self.i] is None:
                return default
            return {"c": s["c"][self.i], "v": V[code][self.i]}
        def items(self):
            for code, s in S.items():
                if s["c"][self.i] is not None:
                    yield code, {"c": s["c"][self.i], "v": V[code][self.i]}
        def __contains__(self, code): return code in S

    snaps = [{"date": d, "stocks": DayStocks(i), "punish": []} for i, d in enumerate(cal)]
    return S, snaps, cal


def indicators(S, N, ew, mkt5):
    """每日：等權 10/20 日累計、跌破 20MA 的流動股比率、台積電 20 日報酬與領先等權的點數。"""
    mkt10 = [None] * N; mkt20 = [None] * N
    for i in range(N):
        if i >= 9 and all(ew[j] is not None for j in range(i - 9, i + 1)):
            mkt10[i] = sum(ew[i - 9:i + 1]) * 100
        if i >= 19 and all(ew[j] is not None for j in range(i - 19, i + 1)):
            mkt20[i] = sum(ew[i - 19:i + 1]) * 100
    below_n = [0] * N; below_d = [0] * N
    for r in S.values():
        c = r["c"]; s = 0.0; k = 0; win = []
        for i in range(N):
            win.append(c[i])
            if c[i] is not None:
                s += c[i]; k += 1
            if len(win) > 20:
                old = win.pop(0)
                if old is not None:
                    s -= old; k -= 1
            if i >= 19 and c[i] is not None and k >= 15 and swing.is_liquid(r, i, LQ):
                below_d[i] += 1
                below_n[i] += c[i] < s / k
    below = [below_n[i] / below_d[i] if below_d[i] >= 100 else None for i in range(N)]
    t = S.get("2330")
    tsmc20 = [None] * N
    if t:
        for i in range(20, N):
            if t["c"][i] and t["c"][i - 20]:
                tsmc20[i] = (t["c"][i] / t["c"][i - 20] - 1) * 100
    out = []
    for i in range(N):
        out.append({"ewp": ew[i] * 100 if ew[i] is not None else -99, "mkt5": mkt5[i], "mkt10": mkt10[i], "mkt20": mkt20[i],
                    "below": below[i], "below_prev": below[i - 1] if i >= 1 else None,
                    "tsmc20": tsmc20[i], "div20": (tsmc20[i] - mkt20[i]) if (tsmc20[i] is not None and mkt20[i] is not None) else None})
    return out


def clusters(days, gap=10):
    ev = []
    for i in days:
        if ev and i - ev[-1][-1] <= gap:
            ev[-1].append(i)
        else:
            ev.append([i])
    return ev


def stat(rets):
    if not rets:
        return None
    w = [x for x in rets if x > 0]; lo = [x for x in rets if x <= 0]
    return {"n": len(rets), "mean": sum(rets) / len(rets), "win": len(w) / len(rets) * 100,
            "pf": (sum(w) / -sum(lo)) if lo and sum(lo) else 99.0}


def equity(trades):
    cl = sorted([t for t in trades if t["res"]["status"] == "closed"], key=lambda t: t["res"]["exit_idx"])
    eq = 1.0; peak = 1.0; dd = 0.0
    for t in cl:
        eq *= 1 + 0.10 * t["res"]["ret_pct"] / 100
        peak = max(peak, eq); dd = min(dd, eq / peak - 1)
    return (eq - 1) * 100, dd * 100, len(cl)


def run(label, S, snaps, cal, last_entry_i=None):
    N = len(cal)
    ew, mkt5, _ = swing.compute_gauge(S, snaps, scfg)
    X = indicators(S, N, ew, mkt5)
    sim, features = make(S, N, fees, lots, tax, mkt5, ew)
    last_i = (last_entry_i if last_entry_i is not None else N - 2)
    cur = {}
    for i in range(60, last_i + 1):
        st, tier = swing.gate_state(mkt5[i], ew[i], G)
        if st == "open":
            cur[i] = tier
    sig_cache, res_cache = {}, {}

    def sigs_at(i):
        if i not in sig_cache:
            sig_cache[i] = swing.detect_signals(S, snaps, i, scfg)
        return sig_cache[i]

    def simr(code, i, feat=None):
        k = (code, i)
        if k not in res_cache:
            res_cache[k] = sim(code, i, RULE, feat)
        return res_cache[k]

    def gate_list(days_tiers):
        out = []
        for i, tier in sorted(days_tiers):
            s = sigs_at(i)
            if tier == "T1" and G.get("t1_setups"):
                s = [x for x in s if x["setup"] in G["t1_setups"]]
            out.append((i, tier, s))
        return out

    print(f"\n{'=' * 22} {label}（{cal[60]}～{cal[last_i]}，{last_i - 59} 個交易日）{'=' * 22}")
    open_days = sorted(cur)
    evs = clusters(open_days)
    print(f"現行閘門開啟 {len(open_days)} 日（{len(open_days) / (last_i - 59) * 100:.1f}% 的交易日）、{len(evs)} 個事件："
          + "、".join(f"{cal[e[0]]}～{cal[e[-1]][5:]}（{len(e)} 日）" for e in evs))
    gaps = [(cal[evs[k][-1]], cal[evs[k + 1][0]], evs[k + 1][0] - evs[k][-1]) for k in range(len(evs) - 1)]
    if evs:
        gaps = [("期初", cal[evs[0][0]], evs[0][0] - 60)] + gaps + [(cal[evs[-1][-1]], "期末", last_i - evs[-1][-1])]
        print("事件間隔（交易日）：" + "、".join(f"{a}→{b} {g}" for a, b, g in gaps))
    base_gd = gate_list(cur.items())
    feats = {}
    for i, _, ss in base_gd:
        for s in ss:
            feats[(i, s["code"])] = features(s, i)
    base_l2 = layer2(base_gd, lambda c, i, f: simr(c, i, f), feats, CAP, scfg["dedup_days"], G.get("t1_max_new"))
    beq, bdd, bn = equity(base_l2)
    base_l1 = [simr(s["code"], i, feats[(i, s["code"])]) for i, _, ss in base_gd for s in ss]
    b1 = stat([r["ret_pct"] for r in base_l1 if r and r["status"] == "closed"])
    print(f"現行（基準）：層一 {b1['n']} 筆 均 {b1['mean']:+.2f}% 勝 {b1['win']:.0f}%；層二 {bn} 筆 權益 {beq:+.1f}% 回撤 {bdd:+.1f}%")

    print("\n候選閘門（只計增量日；層一＝增量日全部訊號已出場者；事件＝10 日內相鄰；層二＝與現行閘門共用 10 槽）")
    print("| 候選 | 增量日 | 事件 | 訊號 | 單筆均 | 勝率 | PF | 正事件 | 逐年單筆均 | 層二權益（Δ vs 現行） | 層二回撤 |")
    print("| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    results = {}
    for name, (fn) in CANDS.items():
        inc = [i for i in range(60, last_i + 1) if i not in cur and fn(X[i])]
        if not inc:
            print(f"| {name} | 0 | – | – | – | – | – | – | – | – | – |")
            continue
        if name.startswith("Z"):
            # 對照組：非閘門日全部訊號，只算層一（太多，抽每 3 日一日）
            inc = inc[::3]
        rets, by_year, by_ev = [], defaultdict(list), defaultdict(list)
        ev = clusters(inc)
        ev_of = {i: k for k, e in enumerate(ev) for i in e}
        n_open = 0
        for i in inc:
            for s in sigs_at(i):
                f = feats.get((i, s["code"])) or features(s, i)
                feats[(i, s["code"])] = f
                r = simr(s["code"], i, f)
                if not r or r["status"] == "unfilled":
                    continue
                if r["status"] != "closed":
                    n_open += 1
                    continue
                rets.append(r["ret_pct"]); by_year[cal[i][:4]].append(r["ret_pct"]); by_ev[ev_of[i]].append(r["ret_pct"])
        st = stat(rets)
        pos_ev = sum(1 for v in by_ev.values() if sum(v) / len(v) > 0)
        yr = " ".join(f"{y}:{sum(v) / len(v):+.1f}%({len(v)})" for y, v in sorted(by_year.items()))
        if name.startswith("Z"):
            l2txt, ddtxt = "–", "–"
        else:
            gd = gate_list(list(cur.items()) + [(i, "T3") for i in inc])
            l2 = layer2(gd, lambda c, i, f: simr(c, i, f), feats, CAP, scfg["dedup_days"], G.get("t1_max_new"))
            eq, dd, n2 = equity(l2)
            n_inc_taken = sum(1 for t in l2 if t["tier"] == "T3" and t["res"]["status"] == "closed")
            l2txt = f"{eq:+.1f}%（{eq - beq:+.1f}；增量取 {n_inc_taken} 筆）"
            ddtxt = f"{dd:+.1f}%"
        if st:
            print(f"| {name} | {len(inc)} | {len(ev)} | {st['n']}{f'（持有中 {n_open}）' if n_open else ''} | {st['mean']:+.2f}% | {st['win']:.0f}% | "
                  f"{min(st['pf'], 99):.2f} | {pos_ev}/{len(by_ev)} | {yr} | {l2txt} | {ddtxt} |")
        else:
            print(f"| {name} | {len(inc)} | {len(ev)} | 0 | – | – | – | – | – | {l2txt} | {ddtxt} |")
        results[name] = {"inc_days": [cal[i] for i in inc], "events": [[cal[e[0]], cal[e[-1]]] for e in ev], "stat": st,
                         "by_event": {f"{cal[ev[k][0]]}~{cal[ev[k][-1]]}": (len(v), sum(v) / len(v)) for k, v in by_ev.items()},
                         "by_year": {y: (len(v), sum(v) / len(v)) for y, v in by_year.items()}, "l2": l2txt}

    # 窄幅行情（台積電 20 日領先等權 ≥10 點）期間：閘門事後有沒有開、等權後 20 日
    print("\n窄幅行情期間（台積電 20 日報酬領先等權 20 日累計 ≥10 個百分點）：")
    nd = [i for i in range(60, N) if X[i]["div20"] is not None and X[i]["div20"] >= 10]
    print("| 期間 | 天數 | 台積電20日（最高） | 等權20日（最低） | 期間內閘門開 | 結束後 20 日內閘門開 | 起點後等權 20 日 |")
    print("| --- | --- | --- | --- | --- | --- | --- |")
    for e in clusters(nd, gap=5):
        s0, e0 = e[0], e[-1]
        inside = [cal[i] for i in range(s0, e0 + 1) if i in cur]
        after = [cal[i] for i in range(e0 + 1, min(N, e0 + 21)) if i in cur]
        fwd = sum(ew[j] for j in range(s0 + 1, min(N, s0 + 21)) if ew[j] is not None) * 100
        print(f"| {cal[s0]}～{cal[e0]} | {len(e)} | {max(X[i]['tsmc20'] for i in e):+.1f}% | {min(X[i]['mkt20'] for i in e):+.1f}% | "
              f"{inside[0] + ' 起 ' + str(len(inside)) + ' 日' if inside else '無'} | {after[0] if after else '無'} | {fwd:+.1f}% |")
    return results


if __name__ == "__main__":
    out = {}
    S3, snaps3, cal3 = load_3y()
    out["3y"] = run("3 年 Yahoo", S3, snaps3, cal3)
    snaps = twstock.load_snapshots()
    So = swing.build_series(snaps)
    out["official"] = run("官方快照", So, snaps, [s["date"] for s in snaps])
