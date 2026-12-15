# -*- coding: utf-8 -*-
"""波段模組閒置資金研究（2026-12-15）：閘門沒開時資金放現金（現行） vs 停泊在 0050，閘門開時賣出 10%/檔去接反彈單、
出場後買回 0050。逐日模擬（收盤計價），與 0050 買進持有對照。

部位：每筆反彈單用「當時總權益 10%」（同層二），最多 10 檔，同檔 10 日不重複；訊號／出場＝現行規則（含地板遞減）。
停泊：0050 還原權值收盤（含配息、2025-06 一拆四已還原）；切換成本＝賣 0050 手續費 0.04%＋證交稅 0.1%、買回 0.04%，
於進場時一次扣 0.18%。進場以前一日收盤的 0050 市值計算（忽略當日 0050 開盤跳空）。持有中的單以最新收盤計。
趨勢濾網：前一日收盤站上 n 日均線才停泊、否則現金（trend60／trend120）；L 版＝訊號晚一天才換（保守，避免「看收盤、用同一個收盤成交」）。
用法：python docs/research/swing_idle_parking.py --yahoo=含 yahoo3y 的資料夾 [--etf=0050.json] [--ma=raw]"""
import json, sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import swing_gate_ext_study as gx   # 重用資料載入與設定（含 --yahoo）
import swing, twstock
from exitsim import make, layer2

SWITCH_COST = 0.0018
# 0050 日K（Yahoo chart API 的 d/c/adj），預設 <--yahoo 資料夾>/yahoo_etf/0050.json，可用 --etf=檔案 指定（不在 repo）
etf = json.loads(Path(gx.OPT.get("etf", Path(gx.YDIR) / "yahoo_etf" / "0050.json")).read_text(encoding="utf-8"))
ADJ = {d: a for d, a in zip(etf["d"], etf["adj"]) if a}
_ED = sorted(ADJ)
# --ma=raw：均線改用未還原收盤（工具實際採用；報酬仍用還原價）。預設 adj＝研究原版
MA_PX = {d: c for d, c in zip(etf["d"], etf["c"]) if c and d in ADJ} if gx.OPT.get("ma") == "raw" else ADJ


def ma_above(d, n):
    """d 當天收盤後判斷：0050 收盤 > n 日均線（還原或未還原，見 --ma；資料不足回 None）。"""
    k = _ED.index(d) if d in MA_PX else None
    if k is None or k < n - 1:
        return None
    w = [MA_PX[x] for x in _ED[k - n + 1:k + 1]]
    return MA_PX[d] > sum(w) / n


def simulate(label, S, snaps, cal, start=None, end=None):
    N = len(cal)
    ew, mkt5, _ = swing.compute_gauge(S, snaps, gx.scfg)
    sim, features = make(S, N, gx.fees, gx.lots, gx.tax, mkt5, ew)
    s0 = max(60, cal.index(start) if start in cal else 60)
    e0 = min(N - 1, max(i for i, d in enumerate(cal) if d in ADJ))
    if end:
        e0 = min(e0, max(i for i, d in enumerate(cal) if d <= end))
    gd = []
    for i in range(s0, e0):
        st, tier = swing.gate_state(mkt5[i], ew[i], gx.G)
        if st != "open":
            continue
        ss = swing.detect_signals(S, snaps, i, gx.scfg)
        if tier == "T1" and gx.G.get("t1_setups"):
            ss = [x for x in ss if x["setup"] in gx.G["t1_setups"]]
        gd.append((i, tier, ss))
    feats = {(i, s["code"]): features(s, i) for i, _, ss in gd for s in ss}
    trades = layer2(gd, lambda c, i, f: sim(c, i, gx.RULE, f), feats, gx.CAP, gx.scfg["dedup_days"], gx.G.get("t1_max_new"))
    by_entry = defaultdict(list)
    for t in trades:
        by_entry[t["res"]["fill_idx"]].append(t)

    def run(mode):
        park = 1.0   # 現金或 0050 市值
        pos = []     # [trade, value, cost]
        peak, mdd, curve = 1.0, 0.0, {}
        prev_adj = None
        in_etf = mode == "park"
        n_switch = 0
        for k in range(s0, e0 + 1):
            d = cal[k]
            a = ADJ.get(d)
            if mode.startswith("trend"):
                # 趨勢濾網：前一日收盤站上 n 日均線才停泊 0050，否則現金；切換時對整個停泊部位扣成本
                n_ma, lag = (int(mode[5:-1]), 2) if mode.endswith("L") else (int(mode[5:]), 1)
                want = ma_above(cal[k - lag], n_ma) if cal[k - lag] in ADJ else None   # L＝晚一天才換（保守）
                want = bool(want)
                if want != in_etf:
                    park *= 1 - (0.0014 if in_etf else 0.0004)
                    in_etf = want; n_switch += 1
            total_prev = park + sum(p[1] for p in pos)
            # 開盤進場：從停泊部位撥出「前一日總權益 10%」
            for t in by_entry.get(k, []):
                cost = min(0.10 * total_prev, park)
                if cost <= 0:
                    continue
                park -= cost
                if in_etf:
                    park -= cost * SWITCH_COST
                pos.append([t, cost, cost])
            # 停泊部位當日報酬
            if in_etf and a and prev_adj:
                park *= a / prev_adj
            if a:
                prev_adj = a
            # 持倉計價與出場
            keep = []
            for p in pos:
                t, val, cost = p
                r = S[t["sig"]["code"]]; fi = t["res"]["fill_idx"]
                if t["res"]["status"] == "closed" and k == t["res"]["exit_idx"]:
                    park += cost * (1 + t["res"]["ret_pct"] / 100)
                    continue
                c = r["c"][k]
                if c is not None:
                    if k == fi:
                        val = cost * c / t["res"]["fill"]
                    else:
                        cp = next((r["c"][j] for j in range(k - 1, fi - 1, -1) if r["c"][j] is not None), None)
                        if cp:
                            val = val * c / cp
                p[1] = val
                keep.append(p)
            pos = keep
            tot = park + sum(p[1] for p in pos)
            curve[d] = tot
            peak = max(peak, tot); mdd = min(mdd, tot / peak - 1)
        return curve, mdd, n_switch

    cash_curve, cash_dd, _ = run("cash")
    park_curve, park_dd, _ = run("park")
    tr60, tr60_dd, sw60 = run("trend60")
    tr120, tr120_dd, sw120 = run("trend120")
    tr60L, tr60L_dd, _ = run("trend60L")
    tr120L, tr120L_dd, _ = run("trend120L")
    a0 = ADJ[cal[s0]] if cal[s0] in ADJ else None
    bh = {d: ADJ[d] / a0 for d in cash_curve if d in ADJ} if a0 else {}
    peak, bh_dd = 1.0, 0.0
    for d in sorted(bh):
        peak = max(peak, bh[d]); bh_dd = min(bh_dd, bh[d] / peak - 1)
    last = max(cash_curve)
    print(f"\n{'=' * 18} {label}：{cal[s0]}～{last}（閘門日 {len(gd)}、反彈單 {len(trades)} 筆）{'=' * 18}")
    print("| 做法 | 期間總報酬 | 最大回撤 |")
    print("| --- | --- | --- |")
    print(f"| 現行：閒置放現金 | {(cash_curve[last] - 1) * 100:+.1f}% | {cash_dd * 100:+.1f}% |")
    print(f"| 閒置停泊 0050、閘門開才換反彈單 | {(park_curve[last] - 1) * 100:+.1f}% | {park_dd * 100:+.1f}% |")
    print(f"| 停泊 0050，但跌破季線（60 日）改現金（切換 {sw60} 次） | {(tr60[last] - 1) * 100:+.1f}% | {tr60_dd * 100:+.1f}% |")
    print(f"| 停泊 0050，但跌破半年線（120 日）改現金（切換 {sw120} 次） | {(tr120[last] - 1) * 100:+.1f}% | {tr120_dd * 100:+.1f}% |")
    print(f"| 　同上（季線）但訊號晚一天才換 | {(tr60L[last] - 1) * 100:+.1f}% | {tr60L_dd * 100:+.1f}% |")
    print(f"| 　同上（半年線）但訊號晚一天才換 | {(tr120L[last] - 1) * 100:+.1f}% | {tr120L_dd * 100:+.1f}% |")
    print(f"| 對照：0050 買進持有 | {(bh[last] - 1) * 100:+.1f}% | {bh_dd * 100:+.1f}% |")
    # 逐年／分段
    yrs = sorted({d[:4] for d in cash_curve})
    print("逐年報酬（現金／停泊／季線濾網／半年線濾網／0050）：" + "  ".join(
        f"{y}: {seg(cash_curve, y):+.1f} / {seg(park_curve, y):+.1f} / {seg(tr60, y):+.1f} / {seg(tr120, y):+.1f} / {seg(bh, y):+.1f}" for y in yrs))
    return {"cash": (cash_curve[last] - 1) * 100, "cash_dd": cash_dd * 100, "park": (park_curve[last] - 1) * 100,
            "park_dd": park_dd * 100, "bh": (bh[last] - 1) * 100, "bh_dd": bh_dd * 100}


def seg(curve, y):
    ds = sorted(d for d in curve if d[:4] == y)
    if not ds:
        return 0.0
    prev = [d for d in curve if d < ds[0]]
    base = curve[max(prev)] if prev else 1.0
    return (curve[ds[-1]] / base - 1) * 100


if __name__ == "__main__":
    S3, snaps3, cal3 = gx.load_3y()
    simulate("3 年 Yahoo", S3, snaps3, cal3)
    snaps = twstock.load_snapshots()
    So = swing.build_series(snaps)
    cal = [s["date"] for s in snaps]
    simulate("官方快照", So, snaps, cal)
    simulate("官方快照・台積電撐盤期（2026-09-15 起）", So, snaps, cal, start=next(d for d in cal if d >= "2026-09-15"))
