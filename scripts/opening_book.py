"""開盤書（opening book）：當沖主名單，2026-12-22 採納。

研究（docs/structure_research_2026-12-22.md，15 年全市場日K）：台股高波動流動股「開盤→收盤」平均 −0.33%（t −14），
2012～2026 每一年都是負的；利多在開盤跳空時一次反映、盤中回吐。所以當沖的結構性方向是「開盤放空、收盤回補」，
做多只有在隔夜美股大跌（恐慌開盤）時才有利。舊系統用寬度／隔夜漲跌決定多空，方向剛好相反（隔夜大漲日做多最慘）。

  方向　：隔夜美股加權（費半50＋S&P30＋那指20）> −2% → 放空；≤ −3% → 做多；中間不做。清晨 05:10 起確定。
  排序　：7 個因子的同日名次（−1～+1）加權（權重＝2012～2025 岭回歸，2026 起為樣本外）；做多＝同一分數反過來排。
  　　　　關鍵是避開「昨天漲停」的股票（隔天容易再鎖漲停、空單回補不了）。
  進場　：開盤價。放空只做開盤價在「昨收～昨收 +2%」的股票，依名次取前 max_exec 檔；其餘為候補。
  出場　：停損 4%（自成交價）；沒停損就收盤回補（13:25 集合競價）。不設停利——跌勢平均延續到收盤。
  模擬　：進場在開盤、只有停損與收盤兩種出場，先後沒有歧義 → 官方日K即可精確重放，不需要 5 分K。
  　　　　停損成交多算 1 檔滑價；收盤鎖死回補不了者另計 7% 罰則（應付券差借券費上限）。

資料：data/opening/latest.json（明日名單）、data/opening/reviews.json（逐日復盤；adopted 之前為回算 backfill=true）。
用法：python scripts/opening_book.py --rebuild（以官方快照重建全部回算紀錄與名單）
"""
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from indicators import round_tick, tick_size
from review import _pnl, limit_down_price, limit_up_price

ROOT = Path(__file__).resolve().parent.parent
OPEN_DIR = ROOT / "data" / "opening"
LATEST = OPEN_DIR / "latest.json"
REVIEWS = OPEN_DIR / "reviews.json"
TAIPEI = timezone(timedelta(hours=8))

# 權重（bps／單位名次；lu1、ld1 為 0/1）。2012～2025 訓練、2026 樣本外；每年初以 docs/research/structure/coef7.py 重訓
COEF = {"o2c1": 12.67, "gap1": 10.0, "on20": 6.58, "o2c20": -10.0, "volr": -6.98, "lu1": -49.57, "ld1": -4.79}
RANKED = ("o2c1", "gap1", "on20", "o2c20", "volr")
DEFAULT_CFG = {
    "enabled": True, "adopted": "2026-12-23",
    "max_exec": 8, "max_list": 20, "gap_lo_pct": 0.0, "gap_hi_pct": 2.0, "stop_pct": 4.0,
    "short_overnight_gt": -2.0, "long_overnight_le": -3.0, "lock_penalty_pct": 7.0,
    "price_min": 10, "price_max": 1000, "min_val5": 50_000_000, "min_vol5": 2_000_000, "min_amp30": 0.025,
}
LOOKBACK = 32


def opening_cfg(cfg):
    out = dict(DEFAULT_CFG)
    out.update(cfg.get("opening_book") or {})
    return out


def load_json(p, default):
    p = Path(p)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default


def save_json(p, obj):
    Path(p).parent.mkdir(parents=True, exist_ok=True)
    Path(p).write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


# ---------------------------------------------------------------- 因子與排序
def _mean(vals, minp):
    v = [x for x in vals if x is not None]
    return sum(v) / len(v) if len(v) >= minp else None


def features(snaps, i, ocfg):
    """第 i 個快照收盤後可知的因子（與訓練程式同定義）。只回傳通過流動性／波動濾網的個股（排除 ETF）。"""
    win = snaps[max(0, i - LOOKBACK): i + 1]
    out = {}
    for code, k0 in win[-1]["stocks"].items():
        if code.startswith("00") or not k0.get("c") or not k0.get("o"):
            continue
        if not (ocfg["price_min"] <= k0["c"] <= ocfg["price_max"]):
            continue
        ks = [s["stocks"].get(code) for s in win]
        ks = [k if (k and k.get("c") and k.get("o") and k.get("h") and k.get("l")) else None for k in ks]
        if _bad(_mean([k.get("a") if k else None for k in ks[-5:]], 4), ocfg["min_val5"]) \
                or _bad(_mean([k.get("v") if k else None for k in ks[-5:]], 4), ocfg["min_vol5"]) \
                or _bad(_mean([(k["h"] - k["l"]) / k["o"] if k else None for k in ks[-30:]], 15), ocfg["min_amp30"]):
            continue
        o2c = [k["c"] / k["o"] - 1 if k else None for k in ks]
        gap = [None] + [(b["o"] / a["c"] - 1) if (a and b) else None for a, b in zip(ks, ks[1:])]
        prev = ks[-2] if len(ks) > 1 else None
        chg = k0["c"] / prev["c"] - 1 if prev else None
        vbase = _mean([k.get("v") if k else None for k in ks[-6:-1]], 4)
        out[code] = {
            "o2c1": o2c[-1], "gap1": gap[-1], "on20": _mean(gap[-20:], 15), "o2c20": _mean(o2c[-20:], 15),
            "volr": (k0.get("v") or 0) / vbase if vbase else None,
            "lu1": 1.0 if (chg is not None and chg >= 0.0985) else 0.0,
            "ld1": 1.0 if (chg is not None and chg <= -0.0985) else 0.0,
            "chg": chg,
        }
    return out


def _bad(x, thr):
    return x is None or x < thr


def _ranks(vals):
    """名次換成 −1～+1；同值取平均名次；缺值給 0（中性）。"""
    idx = sorted((k for k, v in enumerate(vals) if v is not None), key=lambda k: vals[k])
    out, n, a = [0.0] * len(vals), len(idx), 0
    if n < 2:
        return out
    while a < n:
        b = a
        while b + 1 < n and vals[idx[b + 1]] == vals[idx[a]]:
            b += 1
        for q in idx[a: b + 1]:
            out[q] = (a + b) / 2 / (n - 1) * 2 - 1
        a = b + 1
    return out


def scores(feats):
    codes = sorted(feats)
    tot = [COEF["lu1"] * feats[c]["lu1"] + COEF["ld1"] * feats[c]["ld1"] for c in codes]
    for f in RANKED:
        for q, r in enumerate(_ranks([feats[c][f] for c in codes])):
            tot[q] += COEF[f] * r
    return {c: round(t, 3) for c, t in zip(codes, tot)}


def build_lists(snaps, i, cfg):
    """回傳 (short, long)：各 max_list 檔，依分數排序。"""
    oc = opening_cfg(cfg)
    snap = snaps[i]
    fe = features(snaps, i, oc)
    sc = scores(fe)
    banned = set(snap.get("punish") or []) | set(snap.get("notice") or [])
    dt_ok, dt_sus = set(snap.get("dt_ok") or []), set(snap.get("dt_sus") or [])
    fees = cfg["fees"]
    cost = fees["fee_rate"] * fees["default_discount"] * 2 + fees["daytrade_tax"]
    limit = (cfg.get("risk") or {}).get("daily_loss_limit") if (cfg.get("risk") or {}).get("screen_tradeable", True) else None

    def pick(code, side, rank):
        k = snap["stocks"][code]
        c, f = k["c"], fe[code]
        worst = c * 1000 * (oc["stop_pct"] / 100 + cost)
        p = {"rank": rank, "code": code, "name": k["n"], "market": k["m"], "side": side, "close": c, "score": sc[code],
             "chg_pct": _pc(f["chg"]), "o2c1_pct": _pc(f["o2c1"]), "gap1_pct": _pc(f["gap1"]), "on20_pct": _pc(f["on20"]),
             "volr": round(f["volr"], 2) if f["volr"] is not None else None, "worst_1lot": int(round(worst)),
             "ref_stop": round_tick(c * (1 + oc["stop_pct"] / 100), "up") if side == "short"
             else round_tick(c * (1 - oc["stop_pct"] / 100), "down")}
        if side == "short":
            p["open_min"] = round_tick(c * (1 + oc["gap_lo_pct"] / 100), "up")
            p["open_max"] = round_tick(c * (1 + oc["gap_hi_pct"] / 100), "down")
        else:
            p["open_min"] = None
            p["open_max"] = round_tick(limit_up_price(c) - tick_size(limit_up_price(c)), "down")
        return p

    ok = [c for c in sc if c not in banned and (not dt_ok or c in dt_ok)
          and (not limit or snap["stocks"][c]["c"] * 1000 * (oc["stop_pct"] / 100 + cost) <= limit)]
    sh = sorted((c for c in ok if c not in dt_sus), key=lambda c: (-sc[c], c))[: oc["max_list"]]
    lo = sorted(ok, key=lambda c: (sc[c], c))[: oc["max_list"]]
    return [pick(c, "short", r) for r, c in enumerate(sh, 1)], [pick(c, "long", r) for r, c in enumerate(lo, 1)]


def _pc(x):
    return round(x * 100, 2) if x is not None else None


def mode_of(w, cfg):
    """隔夜美股加權 % → 今天做哪一邊。None＝尚未收盤（清晨才知道）。"""
    oc = opening_cfg(cfg)
    if w is None:
        return "pending"
    if w > oc["short_overnight_gt"]:
        return "short"
    return "long" if w <= oc["long_overnight_le"] else "none"


# ---------------------------------------------------------------- 模擬
def simulate(p, k, oc, fees, lots=1):
    """單筆：開盤進場、停損或收盤出場。回傳欄位 dict（status: exec／void）。"""
    o, h, l, c, side = k["o"], k["h"], k["l"], k["c"], p["side"]
    r = {"open": o, "high": h, "low": l, "day_close": c}
    if p.get("open_min") is not None and o < p["open_min"] - 1e-9:
        return {**r, "status": "void", "why": "gap_low"}
    if p.get("open_max") is not None and o > p["open_max"] + 1e-9:
        return {**r, "status": "void", "why": "gap_high"}
    sp, up, dn = oc["stop_pct"] / 100, limit_up_price(p["close"]), limit_down_price(p["close"])
    if side == "short":
        stop = round_tick(o * (1 + sp), "up")
        if h >= stop:
            ex, why = min(stop + tick_size(stop), max(up, stop)), "stop"
        elif c >= up - 1e-9 and h <= c:
            ex, why = c * (1 + oc["lock_penalty_pct"] / 100), "lock"
        else:
            ex, why = c, "close"
    else:
        stop = round_tick(o * (1 - sp), "down")
        if l <= stop and stop > dn:
            ex, why = max(stop - tick_size(stop), min(dn, stop)), "stop"
        elif c <= dn + 1e-9 and l >= c:
            ex, why = c * (1 - oc["lock_penalty_pct"] / 100), "lock"
        else:
            ex, why = c, "close"
    ex = round(ex, 2)
    _, cost, net, _ = _pnl(side, o, ex, lots, fees)
    return {**r, "status": "exec", "fill": o, "stop": stop, "exit": ex, "why": why, "net": net, "fees": cost,
            "ret_pct": round(net / (o * lots * 1000) * 100, 2)}


def review_day(picks, mode, w, snap, gen, cfg, backfill):
    """一天的復盤：依名次模擬，前 max_exec 檔符合開盤條件者為執行，其餘符合者為候補（reserve，不計損益）。"""
    oc, rows, n = opening_cfg(cfg), [], 0
    for p in picks:
        k = snap["stocks"].get(p["code"])
        base = {f: p.get(f) for f in ("rank", "code", "name", "market", "side", "close", "score", "open_min", "open_max")}
        if not k or not k.get("o") or not k.get("c"):
            rows.append({**base, "status": "nodata"})
            continue
        r = simulate(p, k, oc, cfg["fees"])
        if r["status"] == "exec":
            n += 1
            if n > oc["max_exec"]:
                r["status"] = "reserve"
        rows.append({**base, **r})
    ex = [r for r in rows if r["status"] == "exec"]
    return {"date": snap["date"], "generated_on": gen, "mode": mode, "w": w, "backfill": bool(backfill),
            "n_list": len(rows), "n_exec": len(ex), "n_win": sum(r["net"] > 0 for r in ex),
            "n_stop": sum(r["why"] == "stop" for r in ex), "net": sum(r["net"] for r in ex),
            "notional": int(sum(r["fill"] for r in ex) * 1000),
            "avg_ret_pct": round(sum(r["ret_pct"] for r in ex) / len(ex), 3) if ex else None, "picks": rows}


def stats_of(days):
    ex = [r for d in days for r in d["picks"] if r["status"] == "exec"]
    if not ex:
        return {"n_days": len(days), "n": 0}
    eq = peak = mdd = 0
    for d in sorted(days, key=lambda d: d["date"]):
        eq += d["net"]
        peak = max(peak, eq)
        mdd = min(mdd, eq - peak)
    act = [d for d in days if d["n_exec"]]
    return {"n_days": len(days), "n_active": len(act), "n": len(ex), "net": sum(r["net"] for r in ex),
            "avg_ret_pct": round(sum(r["ret_pct"] for r in ex) / len(ex), 3), "win_rate": round(sum(r["net"] > 0 for r in ex) / len(ex) * 100, 1),
            "stop_rate": round(sum(r["why"] == "stop" for r in ex) / len(ex) * 100, 1), "day_avg": round(sum(d["net"] for d in act) / len(act)),
            "day_worst": min(d["net"] for d in act), "day_best": max(d["net"] for d in act), "mdd": mdd,
            "avg_notional": int(sum(d["notional"] for d in act) / len(act))}


# ---------------------------------------------------------------- 每日流程
def _us_key(tw_date, doc):
    d = datetime.fromisoformat(tw_date).date()
    return next((k for k in ((d - timedelta(days=b)).isoformat() for b in range(1, 6)) if k in doc), None)


def fresh_overnight(trade_date, prev_trade_date, doc=None):
    """台股交易日 trade_date 的隔夜訊號。若和前一個台股交易日用的是同一場美股（美股休市）→ 早已反映，視為 0。無資料回 None。"""
    from overnight import load_overnight
    doc = load_overnight() if doc is None else doc
    key = _us_key(trade_date, doc)
    if key is None:
        return None
    if prev_trade_date and key == _us_key(prev_trade_date, doc):
        return {"w": 0.0, "us_date": key, "holiday": True}
    return {**doc[key], "us_date": key}


def _latest_doc(cfg, snaps, on_row, days, dawn_at=None):
    oc = opening_cfg(cfg)
    sh, lo = build_lists(snaps, len(snaps) - 1, cfg)
    w = (on_row or {}).get("w")
    live = [d for d in days if not d["backfill"]]
    return {"generated_on": snaps[-1]["date"], "updated_at": datetime.now(TAIPEI).isoformat(timespec="seconds"),
            "mode": mode_of(w, cfg), "w": w, "overnight": on_row, "dawn_at": dawn_at, "short": sh, "long": lo,
            "rules": {k: oc[k] for k in ("max_exec", "max_list", "gap_lo_pct", "gap_hi_pct", "stop_pct", "short_overnight_gt",
                                         "long_overnight_le", "adopted")},
            "stats": {"live": stats_of(live), "backfill": stats_of([d for d in days if d["backfill"]]), "last20": stats_of(days[-20:])}}


def run_opening(cfg, snaps, on_row=None, rebuild=False):
    """晚間：復盤前一份名單（或補齊缺漏日）→ 產生下一交易日名單。on_row：下一交易日的隔夜訊號（晚間通常還沒有）。"""
    oc = opening_cfg(cfg)
    if not oc["enabled"]:
        return None
    days = [] if rebuild else load_json(REVIEWS, [])
    done = {d["date"] for d in days}
    stored = {} if rebuild else load_json(LATEST, {})
    start = LOOKBACK if (rebuild or not days) else max(LOOKBACK, len(snaps) - 6)   # 平日只補最近幾天的缺漏
    for i in range(start, len(snaps)):
        d, gen = snaps[i]["date"], snaps[i - 1]["date"]
        if d in done:
            continue
        w = (fresh_overnight(d, gen) or {}).get("w", 0.0)      # 查無資料（斷檔）→ 視為平盤
        mode = mode_of(w, cfg)
        if stored.get("generated_on") == gen:
            sh, lo = stored["short"], stored["long"]     # 用當時實際給出的名單復盤
        else:
            sh, lo = build_lists(snaps, i - 1, cfg)
        days.append(review_day({"short": sh, "long": lo, "none": []}[mode], mode, w, snaps[i], gen, cfg, d < oc["adopted"]))
    days.sort(key=lambda d: d["date"])
    save_json(REVIEWS, days)
    doc = _latest_doc(cfg, snaps, on_row, days)
    save_json(LATEST, doc)
    s = stats_of(days)
    print(f"[opening] {doc['generated_on']} 名單：空 {len(doc['short'])}／多 {len(doc['long'])}，方向 {doc['mode']}；"
          f"復盤 {len(days)} 日、執行 {s['n']} 筆、每筆 {s.get('avg_ret_pct', 0):+.3f}%、每檔 1 張合計 {s.get('net', 0):+,}")
    return doc


def opening_dawn(cfg, trade_date, now=None):
    """清晨：美股收盤後確定 trade_date 做哪一邊（名單不變，只定方向）。"""
    if not opening_cfg(cfg)["enabled"]:
        return None
    doc = load_json(LATEST, None)
    if not doc:
        return None
    now = now or datetime.now(TAIPEI)
    on_row = fresh_overnight(trade_date, doc["generated_on"])
    if not on_row:
        return doc
    w = on_row["w"]
    if doc.get("w") == w and doc.get("dawn_at"):
        return doc
    doc.update({"w": w, "overnight": on_row, "mode": mode_of(w, cfg), "dawn_at": now.isoformat(timespec="minutes"), "dawn_late": now.hour >= 9})
    save_json(LATEST, doc)
    print(f"[opening] 隔夜 {w:+}% → 今天 {({'short': '開盤放空', 'long': '恐慌開盤做多', 'none': '不做'}).get(doc['mode'], doc['mode'])}")
    return doc


if __name__ == "__main__":
    import twstock
    _cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    run_opening(_cfg, twstock.load_snapshots(), rebuild="--rebuild" in sys.argv)
