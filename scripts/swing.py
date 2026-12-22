"""崩跌反彈波段模組（swing）。

研究結論（docs/swing_research.md，3 年全市場日K ＋ 官方快照複核）：
「持股 ≥1 週、+15%」的機會集中在**市場急跌後的反彈日**，平時所有動能／突破型態皆無正期望。
故本模組平時待命、只在閘門開啟日產生波段建議單，並以官方日K逐日模擬持倉（悲觀順序）。

  市場壓力計：流動股等權日報酬 EW、近 5 日累計 MKT5（%）
  閘門 T1：MKT5 ≤ −13%（深跌）——**2026-12-23 起關閉**（t1_enabled=false）：2012～2026 重放 T1 單 40 筆平均僅 +2.5%、
            還佔走反彈日名額；關掉後每筆 +9.5%→+13.1%、獲利因子 3.7→5.7（docs/structure_research_2026-12-22.md）
  閘門 T2：MKT5 ≤ −3% 且當日 EW ≥ +3%（反彈確認日；2012～2026 共 9 次事件）。2026-12-23 起只買 R1（t2_setups）：9/9 事件為正
  型態 R1 ：收盤漲停（漲幅 ≥9.5%）且收盤離 60 日高 ≥20%（深跌後漲停，優先）
  型態 R2c：5 日跌幅 ≥15% 且今日收紅（急跌後首根紅K）
  排序　　：綜合分＝同日分位數加權「離 60 日高深度（深好）／量比（低好）／20 日均成交值（大好）」
            （config swing.ranking.weights；三項各有獨立實證，法人籌碼與 20 日報酬經檢驗無增益故不用）；
            同日最多取「空槽數」檔，其餘列候補
  進場　　：隔日開盤市價；開盤價 ≥ 漲停價（跳動單位取整）視為買不到
  出場　　：停損 −7%（跳空以開盤價、跌停鎖死延後到次日開盤）；第 5 日起 +15% 停利；
            第 10 日收盤時間出場（前 5 日只停損＝至少持有一週）
  成本　　：手續費 0.1425%×折數 ×2 ＋ 證交稅 0.3%（非當沖）
  規則隨單寫入：每筆訊號記錄當時的出場參數，復盤依單上欄位重放（與當沖模組同模式）
  閒置資金：閘門沒開時，反彈單以外的資金停泊在 0050；0050 收盤跌破半年線（120 日均線）改現金、站回再買（idle_parking）

資料流：
  data/swing/ledger.json  逐日壓力計／閘門／訊號（append-only；--rebuild 全量重建）
  data/swing/state.json   由 ledger ＋ 官方日K重算的持倉、已平倉、事件績效（每次重寫）

用法：python scripts/swing.py [--rebuild]
"""
import json
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from indicators import round_tick, market_breadth_ma_series
from review import limit_up_price, limit_down_price

ROOT = Path(__file__).resolve().parent.parent
SWING_DIR = ROOT / "data" / "swing"
LEDGER = SWING_DIR / "ledger.json"
STATE = SWING_DIR / "state.json"
TAIPEI = timezone(timedelta(hours=8))

DEFAULT_CFG = {
    "enabled": True,
    "gate": {"mkt5_le": -8.0, "mkt5_le_rebound": -5.0, "rebound_day_ge": 3.0, "warn_mkt5_le": -5.0,
             # T1（只看深度、不問當日方向）的限制——3 年引擎 A/B（4 事件）：T1 日取用的單 +2.6%／勝率 43%、
             # 佔走槽位使反彈確認日只剩 1~2 槽；T2 日 +17%／勝率 94%。預設值＝舊行為（不限制）。
             "t1_enabled": True, "t1_setups": None, "t1_max_new": 0,
             # T2 只出指定型態（None＝不限）。2012～2026 共 9 次反彈日事件：只做 R1 9/9 事件為正、R1＋R2c 7/9
             "t2_setups": None},
    "liquidity": {"min_val_ma": 50_000_000, "min_price": 10, "max_price": 1000, "val_window": 20, "min_val_days": 5},
    "setups": {
        "R1": {"enabled": True, "min_chg_pct": 9.5, "min_drawdown_pct": 20, "lookback": 60, "min_lookback": 40},
        "R2c": {"enabled": True, "drop_days": 5, "min_drop_pct": 15},
    },
    "exit": {"stop_pct": 7, "target_pct": 15, "min_hold_days": 5, "max_hold_days": 10},
    "ranking": {"weights": {"drawdown": 1.0, "low_vol_ratio": 0.0, "val_ma": 0.0}},   # 預設＝僅深度（舊行為）
    "max_positions": 20,
    "t2_max_positions": 30,
    "position_pct": 5,
    "lots": 1,
    "dedup_days": 10,
    "breaker": {"enabled": True, "stop_ratio": 0.5, "block_entries": False},
    "swing_tax": 0.003,
    "history_days": 80,
    # 閒置資金停泊（2026-12-15 採納）：預設關閉＝舊行為（閒置資金放現金）
    # share_pct：停泊部分占波段資金比例（2026-12-23 起 50，另一半放月營收動能組合，見 revenue_book.py）
    "idle": {"enabled": False, "etf": "0050", "ma_days": 120, "etf_tax": 0.001, "share_pct": 100},
}
SETUP_META = {
    "R1": {"name": "深跌後漲停", "desc": "收盤漲停（漲幅 ≥9.5%）且收盤離 60 日高 ≥20%"},
    "R2c": {"name": "急跌後首根紅K", "desc": "5 日跌幅 ≥15% 且今日收紅（收盤 > 開盤）"},
}


def _merge(base, over):
    out = dict(base)
    for k, v in (over or {}).items():
        out[k] = _merge(base[k], v) if isinstance(v, dict) and isinstance(base.get(k), dict) else v
    return out


def swing_cfg(cfg):
    return _merge(DEFAULT_CFG, cfg.get("swing") or {})


def load_json(p, default):
    p = Path(p)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default


def save_json(p, obj):
    Path(p).parent.mkdir(parents=True, exist_ok=True)
    Path(p).write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


# ---------------------------------------------------------------- 資料
def build_series(snaps):
    """快照 → 每檔對齊日期索引的 OHLC/成交值序列（缺日為 None）；排除 00 開頭 ETF。"""
    n = len(snaps)
    S = {}
    for i, s in enumerate(snaps):
        for code, k in s["stocks"].items():
            if code.startswith("00"):
                continue
            r = S.get(code)
            if r is None:
                r = S[code] = {"n": k["n"], "m": k["m"], "o": [None] * n, "h": [None] * n,
                               "l": [None] * n, "c": [None] * n, "a": [None] * n}
            if k.get("c") and k.get("o") and k.get("h") and k.get("l"):
                r["o"][i], r["h"][i], r["l"][i], r["c"][i], r["a"][i] = k["o"], k["h"], k["l"], k["c"], k.get("a") or 0
            r["n"], r["m"] = k["n"], k["m"]
    for r in S.values():   # 成交值前綴和 → 流動性 O(1)
        cs, cn, acc, cnt = [0.0] * (n + 1), [0] * (n + 1), 0.0, 0
        for i in range(n):
            if r["a"][i] is not None:
                acc += r["a"][i]
                cnt += 1
            cs[i + 1], cn[i + 1] = acc, cnt
        r["cs"], r["cn"] = cs, cn
    return S


def val_ma(r, i, win, min_days):
    lo = max(0, i - win + 1)
    cnt = r["cn"][i + 1] - r["cn"][lo]
    if cnt < min_days:
        return None
    return (r["cs"][i + 1] - r["cs"][lo]) / cnt


def is_liquid(r, i, lq):
    c = r["c"][i]
    if c is None or not (lq["min_price"] <= c <= lq["max_price"]):
        return False
    v = val_ma(r, i, lq["val_window"], lq["min_val_days"])
    return v is not None and v >= lq["min_val_ma"]


# ---------------------------------------------------------------- 壓力計／閘門
def compute_gauge(S, snaps, scfg):
    """回傳 (ew, mkt5, breadth5)：等權日報酬（小數）、近 5 日累計（%）、漲跌家數寬度 5 日均。"""
    n = len(snaps)
    lq = scfg["liquidity"]
    ew = [None] * n
    for i in range(1, n):
        tot, cnt = 0.0, 0
        for r in S.values():
            c0, c1 = r["c"][i - 1], r["c"][i]
            if c0 and c1 and is_liquid(r, i, lq):
                tot += c1 / c0 - 1
                cnt += 1
        ew[i] = tot / cnt if cnt >= 100 else None
    mkt5 = [None] * n
    for i in range(5, n):
        w = ew[i - 4: i + 1]
        if all(x is not None for x in w):
            mkt5[i] = sum(w) * 100
    breadth5 = [None] + market_breadth_ma_series(snaps, 5)
    return ew, mkt5, breadth5


def gate_state(mkt5, ew, g):
    if mkt5 is None or ew is None:
        return "na", None
    # 反彈確認日（T2）優先：同一天兩者皆符合時以 T2 計（T2 的槽位與型態不受 T1 限制）
    if mkt5 <= g["mkt5_le_rebound"] and ew * 100 >= g["rebound_day_ge"]:
        return "open", "T2"
    if g.get("t1_enabled", True) and mkt5 <= g["mkt5_le"]:
        return "open", "T1"
    if mkt5 <= g["warn_mkt5_le"]:
        return "warn", None
    return "idle", None


# ---------------------------------------------------------------- 閒置資金停泊
def idle_parking(snaps, scfg, fees_cfg, positions, pending, closed):
    """閒置資金停泊（2026-12-15 使用者採納；研究 docs/swing_idle_research_2026-12-15.md）。

    閘門多數時間沒開（3 年只開 1.5% 的交易日），資金大多閒置。規則：反彈單以外的資金停泊在 0050；
    0050 收盤 ≤ N 日均線（含當天、未還原收盤＝一般看盤軟體的半年線）就下一交易日開盤賣出改放現金，站回再買。
    閘門開、有反彈單時，每筆從 0050 撥出總資金 position_pct%；反彈單出場後若仍在均線上就買回。
    研究：3 年 +338%（只放現金 +75%）、2026-05～12 官方 +31.6%（+29.2%），最大回撤 −21%～−22%（現金 −5%～−20%）；
    均線改用還原價結果相同（3 年 +345%、官方 +31.6%）。報酬來自承擔大盤漲跌，不是選股優勢。

    回傳 state 的 idle 區塊：今天收盤的判斷（適用下一交易日）、下一交易日要做的動作、切換紀錄與停泊期間報酬。
    切換執行價＝判斷日隔天開盤；報酬含手續費與 ETF 證交稅、不含配息。"""
    ic = scfg.get("idle") or {}
    if not ic.get("enabled"):
        return None
    code, n_ma = ic.get("etf", "0050"), int(ic.get("ma_days", 120))
    n = len(snaps)
    dates = [x["date"] for x in snaps]
    c, o, name = [None] * n, [None] * n, None
    for i, x in enumerate(snaps):
        k = x["stocks"].get(code)
        if k and k.get("c"):
            c[i], o[i], name = k["c"], k.get("o"), k.get("n") or name
    # 分割／合併（單日價格比超出 ±25%；台股漲跌幅 10%）→ 以當日比值回溯調整之前的價格，避免均線失真
    prev = None
    for i in range(n):
        if c[i] is None:
            continue
        if prev is not None and not (0.75 <= c[i] / c[prev] <= 1.33):
            f = c[i] / c[prev]
            for j in range(i):
                c[j] = c[j] * f if c[j] is not None else None
                o[j] = o[j] * f if o[j] is not None else None
        prev = i
    ma = [None] * n
    for i in range(n):
        if c[i] is None:
            continue
        w = [(j, c[j]) for j in range(max(0, i - n_ma - 10), i + 1) if c[j] is not None][-n_ma:]
        if len(w) == n_ma:
            ma[i] = sum(v for _, v in w) / n_ma
    st = [None if ma[i] is None else ("park" if c[i] > ma[i] else "cash") for i in range(n)]
    last = n - 1
    if st[last] is None:
        return {"enabled": True, "etf": code, "etf_name": name, "ma_days": n_ma, "date": dates[last], "state": "na",
                "close": c[last], "adopted": ic.get("adopted")}
    adopted = ic.get("adopted") or "9999-99-99"
    # 第一個「實盤」判斷日＝採納日前最後一個交易日（它的判斷適用採納日）；之前的切換為回算
    live_from = max((i for i in range(n) if dates[i] < adopted), default=0)

    fee = fees_cfg["fee_rate"] * fees_cfg["default_discount"]
    tax = ic.get("etf_tax", 0.001)
    switches, periods, cur = [], [], None
    first = next(i for i in range(n) if st[i] is not None)
    for i in range(first, n):
        if st[i] is None:
            continue
        prev_st = next((st[j] for j in range(i - 1, first - 1, -1) if st[j] is not None), None)
        if i > first and st[i] != prev_st:
            switches.append({"date": dates[i], "to": st[i], "close": round(c[i], 2), "ma": round(ma[i], 2),
                             "dist_pct": round((c[i] / ma[i] - 1) * 100, 2), "live": i >= live_from})
        starts = st[i] == "park" and (i == first or st[i] != prev_st)
        if starts:
            cur = {"start": dates[i], "start_idx": i, "since_data_start": i == first}
        elif cur and st[i] == "cash" and st[i] != prev_st:
            cur["end"], cur["end_idx"] = dates[i], i
            periods.append(cur)
            cur = None
    if cur:
        periods.append(cur)

    def exec_px(i):   # 判斷日 i 的動作在隔天開盤執行
        return o[i + 1] if i + 1 < n and o[i + 1] else None

    out_periods = []
    for p in periods:
        buy = exec_px(p["start_idx"])
        if buy is None:   # 今天才站上：明天開盤才買
            continue
        if p.get("end_idx") is not None and exec_px(p["end_idx"]) is not None:
            sell, done = exec_px(p["end_idx"]), True
        else:
            sell, done = c[last], False   # 停泊中（或今天剛跌破、明天才賣）：以最新收盤計
        gross = sell / buy - 1
        net = (1 - fee) * (sell / buy) * (1 - (fee + tax if done else 0)) - 1
        out_periods.append({"start": p["start"], "buy_date": dates[p["start_idx"] + 1], "buy": round(buy, 2),
                            "end": p.get("end"), "sell_date": dates[p["end_idx"] + 1] if done else None,
                            "sell": round(sell, 2), "done": done, "since_data_start": p["since_data_start"],
                            "days": (p["end_idx"] + 1 if done else last) - (p["start_idx"] + 1),
                            "gross_pct": round(gross * 100, 2), "net_pct": round(net * 100, 2)})
    comp = 1.0
    for p in out_periods:
        comp *= 1 + p["net_pct"] / 100
    bh_from = first + 1 if first + 1 <= last and o[first + 1] else None
    state, prev_state = st[last], next((st[j] for j in range(last - 1, first - 1, -1) if st[j] is not None), None)
    changed = prev_state is not None and state != prev_state
    since = next((sw["date"] for sw in reversed(switches)), dates[first])

    # 下一交易日要做的事
    pp = scfg["position_pct"]
    sh = ic.get("share_pct", 100)
    cash_txt = "閒置資金（總資金扣掉持倉中的反彈單）" if sh >= 100 else f"波段資金的 {sh}%（另 {100 - sh}% 是月營收動能組合）"
    exits_today = [r for r in closed if r.get("exit_date") == dates[last]]
    lock_next = [r for r in positions if r.get("lock")]
    actions = []
    if state == "park" and (changed or last == live_from):
        what = "0050 收盤站上半年線" if changed else f"開始採用閒置資金停泊（{adopted}）"
        actions.append({"kind": "buy_all", "text": f"{what} → 開盤把{cash_txt}買進 {code}"
                        + (f"；要買的 {len(pending)} 筆反彈單資金先預留" if pending else "")})
    elif state == "cash" and changed:
        actions.append({"kind": "sell_all", "text": f"{code} 收盤跌破半年線 → 開盤賣出全部停泊的 {code}，改放現金"})
    elif state == "park":
        if pending:
            actions.append({"kind": "fund_entries", "text": f"開盤要買 {len(pending)} 筆反彈單：每筆資金（總資金 {pp}%）先從 {code} 賣出撥用"
                            + ("" if sh >= 100 else "，不夠再賣月營收組合名次最後的")})
        if exits_today:
            actions.append({"kind": "rebuy", "text": f"今天出場 {len(exits_today)} 筆反彈單：資金開盤買回 {code}"})
        if lock_next:
            actions.append({"kind": "rebuy", "text": f"{len(lock_next)} 筆跌停鎖死、開盤出場：出場後資金買回 {code}"})
    if state == "cash" and pending:
        actions.append({"kind": "fund_entries", "text": f"開盤要買 {len(pending)} 筆反彈單：每筆總資金 {pp}%，先用現金"
                        + ("" if sh >= 100 else "，不夠再賣月營收組合名次最後的")})
    if not actions:
        actions.append({"kind": "hold", "text": (f"維持：續抱 {code}" if state == "park" else f"維持：放現金（{code} 在半年線下）")
                        + ("" if sh >= 100 else f"——這部分占波段資金 {sh}%")})
    return {
        "enabled": True, "etf": code, "etf_name": name, "ma_days": n_ma, "adopted": ic.get("adopted"),
        "date": dates[last], "close": round(c[last], 2), "ma": round(ma[last], 2),
        "dist_pct": round((c[last] / ma[last] - 1) * 100, 2), "state": state, "prev_state": prev_state,
        "changed": changed, "since": since, "actions": actions,
        "position_pct": pp, "share_pct": sh, "fee_pct": round(fee * 100, 4), "tax_pct": round(tax * 100, 3),
        "switches": switches[::-1], "periods": out_periods[::-1],
        "record": {"from": dates[first], "n_switches": len(switches),
                   "park_days": sum(p["days"] for p in out_periods),
                   "park_ret_pct": round((comp - 1) * 100, 2),
                   "bh_from": dates[bh_from] if bh_from else None,
                   "bh_ret_pct": round((c[last] / o[bh_from] - 1) * 100, 2) if bh_from else None},
    }


# ---------------------------------------------------------------- 訊號
def detect_signals(S, snaps, i, scfg):
    lq, st, ex = scfg["liquidity"], scfg["setups"], scfg["exit"]
    r1, r2 = st["R1"], st["R2c"]
    punish = set(snaps[i].get("punish") or [])
    out = []
    for code, r in S.items():
        c, o = r["c"][i], r["o"][i]
        if c is None or o is None or i < 1 or not r["c"][i - 1] or code in punish:
            continue
        if not is_liquid(r, i, lq):
            continue
        chg = (c / r["c"][i - 1] - 1) * 100
        highs = [h for h in r["h"][max(0, i - r1["lookback"]): i] if h is not None]
        hi = max(highs) if highs else None
        dd = (1 - c / hi) * 100 if hi else None
        d5 = None
        if i >= r2["drop_days"] and r["c"][i - r2["drop_days"]]:
            d5 = (c / r["c"][i - r2["drop_days"]] - 1) * 100
        setups = []
        if (r1["enabled"] and chg >= r1["min_chg_pct"] and len(highs) >= r1["min_lookback"]
                and dd is not None and dd >= r1["min_drawdown_pct"]):
            setups.append("R1")
        if r2["enabled"] and d5 is not None and d5 <= -r2["min_drop_pct"] and c > o:
            setups.append("R2c")
        if not setups:
            continue
        # 量比：訊號日成交量 / 前 20 日均量（實證：量比低者反彈較佳——量能失控的反彈日反而弱）
        vols = []
        for j in range(max(0, i - 20), i):
            kj = snaps[j]["stocks"].get(code)
            if kj and kj.get("v"):
                vols.append(kj["v"])
        v_today = (snaps[i]["stocks"].get(code) or {}).get("v")
        vol_ratio = round(v_today / (sum(vols) / len(vols)), 2) if (vols and v_today) else None
        hi_inc = max(highs + ([r["h"][i]] if r["h"][i] is not None else [])) if (highs or r["h"][i] is not None) else None
        tp = _target_pct(ex, c, hi_inc) or ex.get("target_pct")
        out.append({
            "code": code, "name": r["n"], "market": r["m"], "setup": setups[0], "setups": setups,
            "close": c, "chg_pct": round(chg, 2),
            "drop5_pct": round(d5, 2) if d5 is not None else None,
            "drawdown_pct": round(dd, 2) if dd is not None else None, "hi_days": len(highs),
            "val_ma": int(val_ma(r, i, lq["val_window"], lq["min_val_days"]) or 0),
            "vol_ratio": vol_ratio,
            "limit_up_next": limit_up_price(c),
            "ref_stop": round_tick(c * (1 - ex["stop_pct"] / 100), "down"),
            "ref_target": round_tick(c * (1 + tp / 100), "up") if tp else None,
            "ref_target_pct": round(tp, 1) if tp else None,   # 鎖利地板（%）：retrace 模式每檔不同
            "rules": dict(ex),
        })
    _rank_signals(out, scfg.get("ranking") or {})
    return out


def _pct_rank(vals):
    """同日分位數 0~1（大=高）；None 視為中位（不加分不扣分）。"""
    idx = [k for k, v in enumerate(vals) if v is not None]
    out = [0.5] * len(vals)
    if len(idx) == 1:
        out[idx[0]] = 1.0
    elif idx:
        order = sorted(idx, key=lambda k: vals[k])
        for pos, k in enumerate(order):
            out[k] = pos / (len(order) - 1)
    return out


def _rank_signals(out, rcfg):
    """綜合分排序：深度（深好）／量比（低好）／成交值（大好）依權重加總同日分位數 → 0~100。
    檢驗（2026 官方資料 346 筆閘門內/深桶已平倉訊號）：深度 ρ=+0.38 最強、量比 ρ=−0.17（低者 +10.4% vs
    高者 +4.9%）、閘門內成交值 ρ=+0.25；20 日報酬與深度重疊、融資偏噪音、法人買賣超 ρ≈0 無排序力。
    日內排序力本就有限（ρ 0.1~0.2）——閘門對不對遠比挑哪幾檔重要。"""
    w = (rcfg.get("weights") or {})
    wd, wv, wa = w.get("drawdown", 1.0) or 0, w.get("low_vol_ratio", 0) or 0, w.get("val_ma", 0) or 0
    tot = (wd + wv + wa) or 1.0
    pd = _pct_rank([x["drawdown_pct"] for x in out])
    pv = _pct_rank([(-x["vol_ratio"]) if x.get("vol_ratio") is not None else None for x in out])
    pa = _pct_rank([x["val_ma"] for x in out])
    for k, x in enumerate(out):
        x["score"] = round((wd * pd[k] + wv * pv[k] + wa * pa[k]) / tot * 100, 1)
        x["score_parts"] = {"drawdown": round(pd[k] * 100), "low_vol_ratio": round(pv[k] * 100), "val_ma": round(pa[k] * 100)}
    out.sort(key=lambda x: (-x["score"], -(x["drawdown_pct"] or 0), x["drop5_pct"] if x["drop5_pct"] is not None else 0))
    for k, x in enumerate(out, 1):
        x["rank"] = k


# ---------------------------------------------------------------- 模擬
def swing_net(buy, sell, lots, fees_cfg, tax_rate, discount=None):
    shares = lots * 1000
    disc = discount if discount is not None else fees_cfg["default_discount"]
    fee_b = max(int(buy * shares * fees_cfg["fee_rate"] * disc), fees_cfg["min_fee"])
    fee_s = max(int(sell * shares * fees_cfg["fee_rate"] * disc), fees_cfg["min_fee"])
    tax = int(sell * shares * tax_rate)
    gross = int(round((sell - buy) * shares))
    return gross - fee_b - fee_s - tax, fee_b + fee_s + tax


def _hi60(r, t, lookback=60):
    """訊號日（含）往前 lookback 根的最高價＝起跌高點（地板式停利的空間參考）。"""
    hs = [x for x in r["h"][max(0, t - lookback + 1):t + 1] if x is not None]
    return max(hs) if hs else None


def _target_pct(rules, ref_px, hi):
    """停利／地板百分比。固定模式＝target_pct；target_mode="retrace"＝回到起跌高點的 retrace_r（預設 50%），
    夾在 target_min_pct～target_max_pct（預設 8～30%）——跌得越深、離前高越遠，反彈空間越大
    （3 年 1,316 筆：距 60 日高的空間與 10 日內高點 ρ +0.32；ATR +0.38；解釋力約一成，只能分級）。"""
    if rules.get("target_mode") == "retrace" and hi and ref_px:
        room = (hi / ref_px - 1) * 100
        pct = (rules.get("retrace_r") or 0.5) * room
        return max(rules.get("target_min_pct", 8), min(rules.get("target_max_pct", 30), pct))
    return rules.get("target_pct")


def simulate_signal(S, code, t, rules, fees_cfg, lots, tax_rate):
    """訊號日 t（索引）→ 隔日開盤進場、日K悲觀順序模擬到資料末端。

    出場規則（rules 隨單寫入，舊單照舊規則重放）：
    - 停損 −stop_pct%（任何一天；跳空以開盤價出場、跌停鎖死順延次日開盤）
    - 固定停利模式（無 lock_trail_pct）：第 min_hold_days 日起觸及 target 停利；max_hold_days 日收盤時間出場
    - 鎖利移停模式（lock_trail_pct > 0，2026-11-05 採納）：target 是「地板」不是賣點——第 min_hold_days 日起
      盤中觸及且收盤守住 → 鎖利，之後出場水位＝max(地板, 收盤高點×(1−lock_trail))，觸及即出（跳空以開盤價）；
      觸及地板但當天收盤又跌回地板下 → 照固定模式在地板賣。未鎖利者 max_hold_days 日時間出場、鎖利後
      max_hold_locked 日。地板可為固定 target_pct 或 target_mode=retrace 的自適應值（見 _target_pct）。
      依據：3 年引擎重放 4 事件 3/4 改善、官方與實際 64 筆反事實皆優於固定 +15%（docs/swing_exit_research_2026-11-05.md）
    - 地板遞減（floor_decay_start／floor_decay_pp，2026-12-11 採納）：未鎖利者第 floor_decay_start 日之後（d > start），
      地板每日降 floor_decay_pp 個百分點、最低 target_min_pct；碰到當日地板的處理同上（收盤守住鎖利、守不住在地板賣）。
      依據：漲 20%+ 卻差幾點沒碰到地板、到第 10 日吐回的單；3 年 3/3 事件、官方 2/2 事件、實際 87 筆反事實皆改善
    - 純移停模式（trail_pct > 0，研究用、未採用）：停損水位＝max(硬停損, 進場後最高收盤×(1−trail))、不設停利"""
    r = S.get(code)
    n = len(r["c"])
    fi = t + 1
    if fi >= n:
        return {"status": "pending"}
    if r["o"][fi] is None or r["c"][fi] is None:
        return {"status": "unfilled", "reason": "nobar"}
    lu = limit_up_price(r["c"][t])
    if r["o"][fi] >= lu - 1e-9:
        return {"status": "unfilled", "reason": "limitup", "open_next": r["o"][fi], "limit_up": lu}
    fill = r["o"][fi]
    hard = round_tick(fill * (1 - rules["stop_pct"] / 100), "down")
    trail = (rules.get("trail_pct") or 0) / 100
    lock_trail = (rules.get("lock_trail_pct") or 0) / 100
    stop, peak = hard, fill
    tgt_pct = _target_pct(rules, fill, _hi60(r, t)) if not trail else None
    target = round_tick(fill * (1 + tgt_pct / 100), "up") if tgt_pct else None
    min_hold = rules.get("min_hold_days", 0)
    max_hold = rules["max_hold_days"]
    max_hold_locked = rules.get("max_hold_locked") or max_hold
    decay_start, decay_pp = rules.get("floor_decay_start"), rules.get("floor_decay_pp") or 0
    decay_min = rules.get("target_min_pct", 8)

    def floor_at(d):
        """第 d 日（進場日 d0）未鎖利時的地板價：floor_decay 規則下第 start 日之後每日降 pp 點、最低 target_min_pct。"""
        if target is None or not decay_pp or decay_start is None or d <= decay_start:
            return target
        return min(target, round_tick(fill * (1 + max(decay_min, tgt_pct - decay_pp * (d - decay_start)) / 100), "up"))

    res = {"status": "open", "fill": fill, "fill_idx": fi, "stop": stop, "stop0": hard, "target": target,
           "target_pct": round(tgt_pct, 2) if tgt_pct else None,
           "mfe_pct": 0.0, "mae_pct": 0.0, "lock": False, "trail_pct": rules.get("trail_pct") or None,
           "locked": False, "floor": None, "peak": None}
    prevc, pend, last_j = r["c"][t], False, fi
    locked_mode, floor = False, None
    for j in range(fi, n):
        o, h, l, c = r["o"][j], r["h"][j], r["l"][j], r["c"][j]
        if o is None or c is None:
            continue   # 停牌日不計
        d = j - fi
        last_j = j
        exit_px = reason = None
        if pend:
            exit_px, reason = o, "stop_lock"
        else:
            locked = prevc is not None and c <= limit_down_price(prevc) + 1e-9 and l == c
            cur_stop = max(floor, round_tick(peak * (1 - lock_trail), "down")) if locked_mode else stop
            stop_reason = "trail" if (locked_mode or (trail and stop > hard + 1e-9)) else "stop"
            if d >= 1 and o <= cur_stop:
                if locked and o == c:
                    pend = True
                else:
                    exit_px, reason = o, stop_reason
            elif l <= cur_stop:
                if locked:
                    pend = True
                else:
                    exit_px, reason = cur_stop, stop_reason
            tgt = floor_at(d) if not locked_mode else target   # 當日地板（地板遞減規則下隨天數下降）
            if exit_px is None and not pend and tgt is not None and not locked_mode and d >= min_hold \
                    and (o >= tgt or h >= tgt):
                if tgt < target - 1e-9:
                    res["floor_eff"] = tgt   # 碰到的是遞減後的地板
                if lock_trail and c >= tgt:
                    locked_mode, floor, peak = True, tgt, c   # 鎖利：地板成立、開始追蹤收盤高點
                    res.update({"locked": True, "floor": floor, "peak": peak, "lock_idx": j,
                                "stop": max(floor, round_tick(peak * (1 - lock_trail), "down"))})
                else:
                    exit_px, reason = (o if o >= tgt else tgt), "target"
            if exit_px is None and not pend and d >= (max_hold_locked if locked_mode else max_hold):
                exit_px, reason = c, "time"
        res["mfe_pct"] = round(max(res["mfe_pct"], (h / fill - 1) * 100), 2)
        res["mae_pct"] = round(min(res["mae_pct"], (l / fill - 1) * 100), 2)
        if exit_px is not None:
            net, fees = swing_net(fill, exit_px, lots, fees_cfg, tax_rate)
            res.update({"status": "closed", "exit": exit_px, "exit_idx": j, "reason": reason, "days": d,
                        "net": net, "fees": fees, "ret_pct": round(net / (fill * lots * 1000) * 100, 2)})
            return res
        if trail and not pend:
            peak = max(peak, c)
            stop = max(stop, round_tick(peak * (1 - trail), "down"))
            res["stop"], res["peak"] = stop, peak   # 持倉中顯示目前移停水位
        elif locked_mode and not pend:
            peak = max(peak, c)
            res["peak"], res["stop"] = peak, max(floor, round_tick(peak * (1 - lock_trail), "down"))
        prevc = c
    res.update({"days": last_j - fi, "last": r["c"][last_j], "last_idx": last_j, "lock": pend,
                "ret_pct": round((r["c"][last_j] / fill - 1) * 100, 2)})   # 未實現（未扣費）
    if not locked_mode and target is not None:
        nxt = floor_at(last_j - fi + 1)   # 下一個交易日適用的地板（地板遞減規則下每天更新）
        res.update({"target_next": nxt, "target_next_pct": round((nxt / fill - 1) * 100, 2)})
    return res


# ---------------------------------------------------------------- 主流程
def process(cfg, snaps, days, allow_new=True):
    """逐日處理：既有 ledger 日期照紀錄重放；新日期偵測訊號並寫入 days（append-only）。
    回傳 (days, state)。allow_new=False 供審計重算用（不新增日期）。"""
    scfg = swing_cfg(cfg)
    fees_cfg, lots, tax = cfg["fees"], scfg["lots"], scfg["swing_tax"]
    n = len(snaps)
    dates = [s["date"] for s in snaps]
    S = build_series(snaps)
    ew, mkt5, breadth5 = compute_gauge(S, snaps, scfg)
    taken = []       # {date, idx, sig, res}
    unfilled = []
    gate_days = []   # 閘門開啟日索引
    events = []      # [{start, end, idxs}]

    def open_at(i):
        return [x for x in taken if x["res"]["status"] in ("open", "closed")
                and x["res"]["fill_idx"] <= i and (x["res"]["status"] == "open" or x["res"]["exit_idx"] > i)]

    def recently_traded(code, i):
        for x in taken:
            if x["sig"]["code"] != code:
                continue
            st = x["res"]["status"]
            if st == "pending" or (st == "open" and x["res"]["fill_idx"] <= i):
                return True
            if st == "closed" and (x["res"]["exit_idx"] > i or i - x["idx"] <= scfg["dedup_days"]):
                return True
        return False

    def breaker_active(i, tier):
        """同一事件內最近兩批（已全部平倉）停損比例皆 ≥ 門檻 → 斷路器；反彈確認日（T2）解除。"""
        bk = scfg["breaker"]
        if not bk["enabled"] or tier == "T2" or not events:
            return False
        settled = []
        for idx in events[-1]["idxs"]:
            batch = [x for x in taken if x["idx"] == idx and x["res"]["status"] in ("open", "closed")]
            if not batch:
                continue
            if any(x["res"]["status"] == "open" or x["res"]["exit_idx"] > i for x in batch):
                continue
            settled.append(sum(x["res"]["reason"].startswith("stop") for x in batch) / len(batch))
        return len(settled) >= 2 and all(r >= bk["stop_ratio"] for r in settled[-2:])

    for i in range(n):
        d = dates[i]
        state, tier = gate_state(mkt5[i], ew[i], scfg["gate"])
        rec = days.get(d)
        if rec is None:
            if not allow_new:
                continue
            rec = {"date": d, "mkt5": round(mkt5[i], 2) if mkt5[i] is not None else None,
                   "ew": round(ew[i] * 100, 2) if ew[i] is not None else None,
                   "breadth5": round(breadth5[i], 3) if breadth5[i] is not None else None,
                   "state": state, "tier": tier, "signals": [], "breaker": False}
            if state == "open":
                if events and i - events[-1]["end"] <= scfg["dedup_days"]:
                    events[-1]["end"] = i
                    events[-1]["idxs"].append(i)
                else:
                    events.append({"start": i, "end": i, "idxs": [i]})
                sigs = [s for s in detect_signals(S, snaps, i, scfg) if not recently_traded(s["code"], i)]
                g = scfg["gate"]
                if tier == "T1" and g.get("t1_setups"):
                    # T1 日只出指定型態（預設 R2c：投降日的急跌首紅K有效、深跌後漲停在非反彈日為負）
                    sigs = [s for s in sigs if s["setup"] in g["t1_setups"]]
                if tier == "T2" and g.get("t2_setups"):
                    sigs = [s for s in sigs if s["setup"] in g["t2_setups"]]
                for k, s in enumerate(sigs, 1):
                    s["rank"] = k
                brk = breaker_active(i, tier)
                rec["breaker"] = brk
                # 槽位上限：一般日 max_positions；反彈確認日（T2）可擴到 t2_max_positions（不低於一般上限）
                cap = max(scfg["max_positions"], scfg["t2_max_positions"]) if tier == "T2" else scfg["max_positions"]
                rec["cap"] = cap
                free = max(0, cap - len(open_at(i)))
                if tier == "T1" and g.get("t1_max_new"):
                    free = min(free, int(g["t1_max_new"]))   # T1 日新進場上限：把容量留給反彈確認日
                    rec["t1_cap"] = int(g["t1_max_new"])
                slot = 0
                for s in sigs:
                    s["blocked"] = bool(brk and scfg["breaker"]["block_entries"])
                    s["taken"] = (not s["blocked"]) and slot < free
                    slot += s["taken"]
                rec["signals"] = sigs
                rec["open_before"] = len(open_at(i))
            days[d] = rec
        else:
            if rec.get("state") == "open":
                if events and i - events[-1]["end"] <= scfg["dedup_days"]:
                    events[-1]["end"] = i
                    events[-1]["idxs"].append(i)
                else:
                    events.append({"start": i, "end": i, "idxs": [i]})
        if rec.get("state") == "open":
            gate_days.append(i)
        for s in rec.get("signals", []):
            if not s.get("taken"):
                continue
            res = simulate_signal(S, s["code"], i, s.get("rules") or scfg["exit"], fees_cfg, lots, tax)
            x = {"date": d, "idx": i, "sig": s, "res": res}
            taken.append(x)
            if res["status"] == "unfilled":
                unfilled.append(x)

    # ---------- 輸出 state ----------
    _bf_cache = {}

    def backfill_score(i, code):
        """綜合分上線（2026-10-20）前的舊訊號當時依離高深度排序、沒有綜合分。此處以現行公式對當日全部偵測訊號
        重算同日分位數，只供前端分析對照（標示「回算」），不寫回 ledger（ledger 保留當時的紀錄）。"""
        if i not in _bf_cache:
            _bf_cache[i] = {y["code"]: y["score"] for y in detect_signals(S, snaps, i, scfg)}
        return _bf_cache[i].get(code)

    def row(x):
        s, r = x["sig"], x["res"]
        base = {"signal_date": x["date"], "tier": (days.get(x["date"]) or {}).get("tier"),   # 訊號日閘門層級 T1/T2
                "code": s["code"], "name": s["name"], "market": s["market"],
                "setup": s["setup"], "setups": s["setups"], "rank": s.get("rank"), "close": s["close"],
                "score": s.get("score"), "score_parts": s.get("score_parts"),
                "score_bf": None if s.get("score") is not None else backfill_score(x["idx"], s["code"]),
                # 建議當時卡片上的參考價（依訊號日收盤推算），供「最初預估 vs 最終結果」對照
                "ref_stop": s.get("ref_stop"), "ref_target": s.get("ref_target"), "ref_target_pct": s.get("ref_target_pct"),
                "drawdown_pct": s["drawdown_pct"], "drop5_pct": s["drop5_pct"], "status": r["status"]}
        if r["status"] == "unfilled":
            base.update({"reason": r["reason"], "open_next": r.get("open_next"), "limit_up": r.get("limit_up"),
                         "fill_date": dates[x["idx"] + 1] if x["idx"] + 1 < n else None})
        elif r["status"] in ("open", "closed"):
            rl = s.get("rules") or scfg["exit"]
            base.update({"fill": r["fill"], "fill_date": dates[r["fill_idx"]], "stop": r["stop"], "stop0": r.get("stop0"),
                         "target": r["target"],
                         "target_pct": r.get("target_pct"), "locked": bool(r.get("locked")),
                         "floor": r.get("floor"), "peak": r.get("peak"), "floor_eff": r.get("floor_eff"),
                         "mfe_pct": r["mfe_pct"], "mae_pct": r["mae_pct"], "days": r["days"], "ret_pct": r["ret_pct"],
                         "rules": rl})
            if r["status"] == "closed":
                base.update({"exit": r["exit"], "exit_date": dates[r["exit_idx"]], "reason": r["reason"],
                             "net": r["net"], "fees": r["fees"]})
            else:
                mh = (rl.get("max_hold_locked") or rl["max_hold_days"]) if r.get("locked") else rl["max_hold_days"]
                base.update({"last": r["last"], "last_date": dates[r["last_idx"]], "lock": r["lock"],
                             "remaining_days": max(0, mh - r["days"]),
                             "target_next": r.get("target_next"), "target_next_pct": r.get("target_next_pct")})
        return base

    # 歷史最高同時持倉：只是事實紀錄——舊規則時期（上限 20／30 檔、每檔 5%）的峰值不能乘上現行每檔比重當資金需求
    open_counts = [len(open_at(i)) for i in range(n)]
    peak_open = max(open_counts, default=0)
    peak_i = open_counts.index(peak_open) if peak_open else None
    peak_cap = None
    if peak_i is not None:
        for j in range(peak_i, -1, -1):   # 峰值當時適用的槽位上限＝最近一個開閘日紀錄的上限
            c = (days.get(dates[j]) or {}).get("cap")
            if c:
                peak_cap = c
                break
    closed = [row(x) for x in taken if x["res"]["status"] == "closed"]
    positions = [row(x) for x in taken if x["res"]["status"] == "open"]
    pending = [row(x) for x in taken if x["res"]["status"] == "pending"]
    unf = [row(x) for x in unfilled]
    pp = scfg["position_pct"] / 100

    def stats(rows):
        c = [r for r in rows if r["status"] == "closed"]
        if not c:
            return {"n_closed": 0}
        rets = [r["ret_pct"] for r in c]
        return {"n_closed": len(c), "win_rate": round(sum(x > 0 for x in rets) / len(c) * 100, 1),
                "hit_rate": round(sum(r["reason"] in ("target", "trail") for r in c) / len(c) * 100, 1),   # 達標＝觸及停利／地板
                "stop_rate": round(sum(r["reason"].startswith("stop") for r in c) / len(c) * 100, 1),
                "mean_ret_pct": round(sum(rets) / len(c), 2),
                "median_days": sorted(r["days"] for r in c)[len(c) // 2],
                "hold5_rate": round(sum(r["days"] >= 5 for r in c) / len(c) * 100, 1),
                "contrib_pct": round(sum(x * pp for x in rets), 2),
                "net_ntd": sum(r["net"] for r in c)}

    def by_tier(rows):
        """依訊號日閘門層級拆分績效（T1 深跌日／T2 反彈確認日），供前端比較兩種進場日的表現。"""
        return {t: stats([r for r in rows if r.get("tier") == t]) for t in ("T1", "T2")}

    ev_out = []
    for k, e in enumerate(events, 1):
        idxs = set(e["idxs"])
        rows_e = [row(x) for x in taken if x["idx"] in idxs]
        n_sig = sum(len(days[dates[i]]["signals"]) for i in e["idxs"])
        ev_out.append({"id": k, "start": dates[e["start"]], "end": dates[e["end"]],
                       "days": [{"date": dates[i], "tier": days[dates[i]]["tier"], "mkt5": days[dates[i]]["mkt5"],
                                 "ew": days[dates[i]]["ew"], "n_signals": len(days[dates[i]]["signals"]),
                                 "n_taken": sum(1 for s in days[dates[i]]["signals"] if s.get("taken")),
                                 "cap": days[dates[i]].get("cap"), "open_before": days[dates[i]].get("open_before"),
                                 "breaker": days[dates[i]].get("breaker", False)} for i in e["idxs"]],
                       "n_signals": n_sig, "n_taken": len(rows_e),
                       "n_unfilled": sum(r["status"] == "unfilled" for r in rows_e),
                       "n_open": sum(r["status"] == "open" for r in rows_e),
                       "n_pending": sum(r["status"] == "pending" for r in rows_e),
                       "stats": dict(stats(rows_e), by_tier=by_tier(rows_e)), "trades": rows_e})
    today = days.get(dates[-1]) or {"date": dates[-1], "state": state, "tier": tier, "signals": []}
    hist = [{"date": dates[i], "mkt5": round(mkt5[i], 2) if mkt5[i] is not None else None,
             "ew": round(ew[i] * 100, 2) if ew[i] is not None else None,
             "breadth5": round(breadth5[i], 3) if breadth5[i] is not None else None,
             # 已入 ledger 的日子沿用當時紀錄的閘門狀態（門檻日後調整不改寫歷史標記，與事件／交易紀錄一致）
             "state": (days.get(dates[i]) or {}).get("state") or gate_state(mkt5[i], ew[i], scfg["gate"])[0]}
            for i in range(max(0, n - scfg["history_days"]), n)]
    g_state, g_tier = gate_state(mkt5[-1], ew[-1], scfg["gate"])
    state_doc = {
        "generated_on": dates[-1], "updated_at": datetime.now(TAIPEI).isoformat(timespec="seconds"),
        "gauge": {"date": dates[-1], "mkt5": hist[-1]["mkt5"], "ew": hist[-1]["ew"], "breadth5": hist[-1]["breadth5"],
                  "state": g_state, "tier": g_tier, "breaker": today.get("breaker", False),
                  "open_positions": len(positions), "max_positions": scfg["max_positions"],
                  "cap_today": today.get("cap") or scfg["max_positions"]},
        "history": hist,
        "today": {"date": today["date"], "state": today.get("state"), "tier": today.get("tier"),
                  "breaker": today.get("breaker", False), "signals": today.get("signals", [])},
        "positions": sorted(positions, key=lambda r: r["fill_date"]),
        "pending": pending,
        "trades": sorted(closed, key=lambda r: (r["exit_date"], r["code"]), reverse=True),
        "unfilled": sorted(unf, key=lambda r: r["signal_date"], reverse=True)[:60],
        "events": ev_out[::-1],
        "summary": {**stats(closed), "by_tier": by_tier(closed), "n_events": len(ev_out), "n_gate_days": len(gate_days),
                    "n_taken": len(taken), "n_unfilled": len(unf), "n_open": len(positions), "peak_open": peak_open,
                    "peak_open_date": dates[peak_i] if peak_i is not None else None, "peak_open_cap": peak_cap},
        "idle": idle_parking(snaps, scfg, fees_cfg, positions, pending, closed),
        "rules": {"gate": scfg["gate"], "exit": scfg["exit"], "max_positions": scfg["max_positions"],
                  "t2_max_positions": max(scfg["max_positions"], scfg["t2_max_positions"]),
                  "position_pct": scfg["position_pct"], "lots": lots, "setups": SETUP_META,
                  "ranking": scfg.get("ranking") or {},
                  "breaker": scfg["breaker"], "dedup_days": scfg["dedup_days"]},
    }
    return days, state_doc


def run_swing(cfg, snaps, rebuild=False):
    scfg = swing_cfg(cfg)
    if not scfg["enabled"]:
        print("[swing] 已停用")
        return None
    ledger = {} if rebuild else load_json(LEDGER, {})
    days = {} if rebuild else dict(ledger.get("days") or {})
    days, state = process(cfg, snaps, days, allow_new=True)
    save_json(LEDGER, {"version": 1, "last_date": snaps[-1]["date"], "days": days})
    save_json(STATE, state)
    g, sm = state["gauge"], state["summary"]
    tier = f"（{g['tier']}）" if g["tier"] else ""
    print(f"[swing] {g['date']} 等權5日 {g['mkt5']:+.2f}% 當日 {g['ew']:+.2f}% → 閘門 {g['state']}{tier}；"
          f"今日訊號 {len(state['today']['signals'])}（取 {sum(1 for s in state['today']['signals'] if s.get('taken'))}）、"
          f"持倉 {sm['n_open']}、事件 {sm['n_events']}、已平倉 {sm.get('n_closed', 0)} 筆"
          + (f"（勝率 {sm['win_rate']}%、達標 {sm['hit_rate']}%、單筆均 {sm['mean_ret_pct']:+.2f}%）" if sm.get("n_closed") else ""))
    idle = state.get("idle")
    if idle and idle.get("state") in ("park", "cash"):
        print(f"[swing] 閒置資金：{'停泊 ' + idle['etf'] if idle['state'] == 'park' else '現金'}"
              f"（{idle['etf']} 收盤 {idle['close']}、{idle['ma_days']} 日線 {idle['ma']}、{idle['dist_pct']:+.2f}%）"
              + "；" + "／".join(a["text"] for a in idle["actions"]))
    return state


if __name__ == "__main__":
    import twstock
    cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    run_swing(cfg, twstock.load_snapshots(), rebuild="--rebuild" in sys.argv)
