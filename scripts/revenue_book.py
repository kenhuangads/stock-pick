"""月營收動能組合：波段的底倉，2026-12-22 採納。

研究（docs/structure_research_2026-12-22.md，2013～2026、流動股、含成本與滑價）：每月 10 日營收公告截止後，買「營收年增率高＋
股價接近一年高點＋近 3 月營收高於近 12 月平均」的前 20 檔、抱到下個月換股。前 20 檔每月超額報酬 +2.2%（t 6.6，三個子期間都成立），
11 種換股日的年化中位數 +33%（最差 +28%），同期 0050 一直抱 +19%、0050＋半年線 +14%；代價是最大回撤約 −40%。
因此只放波段資金的一半（share_pct），另一半照舊停泊 0050／現金（swing.idle），整體回撤約 −31%。
獲利右偏：拿掉最好的 5% 交易後單筆幾乎不賺 → 一定要整籃買、讓贏家續抱，不能只挑幾檔。

  訊號日：每月 10 日（含）後第一個交易日收盤，且當月營收公告家數夠齊；隔日開盤換股。
  選股　：流動股（20 日均成交值 ≥5,000 萬、股價 10～1,000、非 ETF、非處置股）三項名次平均，取前 n 檔。
  權重　：每檔＝組合淨值 ÷ n；續留的不重新平衡。開盤漲停買不到就保留現金到下次換股。
  模擬　：官方快照開盤成交、收盤評價；每邊成本 0.29%（手續費、證交稅攤到兩邊、滑價 0.1%）；未計入股利（低估）。
          減資／分割日（單日 ±11% 以外）以前後收盤連續處理。

資料：data/revenue/YYYY-MM.json（公開資訊觀測站月營收）、data/swing/revenue_ledger.json（每次換股名單，append-only）、
      data/swing/revenue.json（由 ledger＋快照重算的持股、換股動作、淨值）。
用法：python scripts/revenue_book.py [--rebuild | --probe]
"""
import json
import re
import sys
import time
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from review import limit_up_price

ROOT = Path(__file__).resolve().parent.parent
REV_DIR = ROOT / "data" / "revenue"
LEDGER = ROOT / "data" / "swing" / "revenue_ledger.json"
STATE = ROOT / "data" / "swing" / "revenue.json"
TAIPEI = timezone(timedelta(hours=8))
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"}

DEFAULT_CFG = {"enabled": True, "adopted": "2026-12-23", "share_pct": 50, "n": 20, "signal_day": 10,
               "hi_days": 250, "min_hi_days": 180, "min_companies": 1500, "cost_side_pct": 0.29}


def rev_cfg(cfg):
    out = dict(DEFAULT_CFG)
    out.update((cfg.get("swing") or {}).get("revenue") or {})
    return out


def load_json(p, default):
    p = Path(p)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default


def save_json(p, obj):
    Path(p).parent.mkdir(parents=True, exist_ok=True)
    Path(p).write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


# ---------------------------------------------------------------- 月營收資料
def shift_month(ym, k):
    y, m = int(ym[:4]), int(ym[5:7]) - 1 + k
    return f"{y + m // 12}-{m % 12 + 1:02d}"


def _num(s):
    try:
        return int(float(str(s).replace(",", "")))
    except ValueError:
        return None


def _get(url, tries=3):
    for k in range(tries):
        try:
            return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30).read()
        except Exception as e:  # noqa: BLE001
            err = e
            time.sleep(2 * (k + 1))
    print(f"[revenue] 抓取失敗 {url}：{err}")
    return None


def _fetch_mops(ym):
    """公開資訊觀測站彙總表（上市／上櫃 × 本國／外國）：{code: [當月, 上月, 去年同月]}（千元）。"""
    rows = {}
    for mkt in ("sii", "otc"):
        for kind in (0, 1):
            b = _get(f"https://mopsov.twse.com.tw/nas/t21/{mkt}/t21sc03_{int(ym[:4]) - 1911}_{int(ym[5:7])}_{kind}.html")
            for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", (b or b"").decode("big5", "replace"), flags=re.S | re.I):
                td = [re.sub(r"<[^>]+>|&nbsp;", "", x).strip() for x in re.findall(r"<td[^>]*>(.*?)</td>", tr, flags=re.S | re.I)]
                if len(td) >= 10 and re.fullmatch(r"\d{4}", td[0]):
                    rows[td[0]] = [_num(td[2]), _num(td[3]), _num(td[4])]
            time.sleep(0.5)
    return rows


def _fetch_openapi(ym):
    """備援：證交所／櫃買 OpenAPI（只有最新一個月）。"""
    rows, want = {}, f"{int(ym[:4]) - 1911}{ym[5:7]}"
    for url in ("https://openapi.twse.com.tw/v1/opendata/t187ap05_L", "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap05_O"):
        b = _get(url)
        for r in (json.loads(b) if b else []):
            if r.get("資料年月") == want and re.fullmatch(r"\d{4}", r.get("公司代號", "")):
                rows[r["公司代號"]] = [_num(r.get(k, "")) for k in ("營業收入-當月營收", "營業收入-上月營收", "營業收入-去年當月營收")]
    return rows


def ensure_month(ym, min_companies, refresh=False):
    """回傳該月營收 {code: [當月, 上月, 去年同月]}；家數不足（還在公告期）回 None。"""
    p = REV_DIR / f"{ym}.json"
    doc = load_json(p, None)
    if doc and not refresh and doc["n"] >= min_companies:
        return doc["rows"]
    rows, src = _fetch_mops(ym), "mops"
    if len(rows) < min_companies:
        alt = _fetch_openapi(ym)
        if len(alt) > len(rows):
            rows, src = alt, "openapi"
    if len(rows) < min_companies:
        print(f"[revenue] {ym} 只有 {len(rows)} 家公告（需 {min_companies}），之後再抓")
        return None
    save_json(p, {"month": ym, "source": src, "fetched_at": datetime.now(TAIPEI).isoformat(timespec="minutes"), "n": len(rows), "rows": rows})
    print(f"[revenue] {ym} 營收 {len(rows)} 家（{src}）")
    return rows


# ---------------------------------------------------------------- 選股
def _pct(vals):
    """0～1 名次；同值平均名次；缺值 0（視為最差）。"""
    idx = sorted((k for k, v in enumerate(vals) if v is not None), key=lambda k: vals[k])
    out, n, a = [0.0] * len(vals), len(idx), 0
    while a < n:
        b = a
        while b + 1 < n and vals[idx[b + 1]] == vals[idx[a]]:
            b += 1
        for q in idx[a: b + 1]:
            out[q] = (a + b) / 2 / (n - 1) if n > 1 else 0.5
        a = b + 1
    return out


def _near_high(snaps, i, code, rc):
    """收盤 ÷ 一年內最高價（減資／分割日回溯調整）；資料不足回 None。"""
    hi, prev, cnt = None, None, 0
    for s in snaps[max(0, i - rc["hi_days"] + 1): i + 1]:
        k = s["stocks"].get(code)
        if not k or not k.get("c") or not k.get("h"):
            continue
        if prev and hi and abs(k["c"] / prev - 1) > 0.11:
            hi *= k["c"] / prev
        hi = max(hi or 0, k["h"])
        prev, cnt = k["c"], cnt + 1
    return prev / hi if (hi and cnt >= rc["min_hi_days"]) else None


def build_targets(snaps, i, ym, cfg):
    """第 i 個快照收盤後，用 ym 月營收選前 n 檔。資料不足回 None。"""
    rc, lq = rev_cfg(cfg), ((cfg.get("swing") or {}).get("liquidity") or {})
    months = [ensure_month(shift_month(ym, -k), rc["min_companies"]) for k in range(12)]
    if months[0] is None or sum(m is not None for m in months) < 11:
        return None
    snap, punish = snaps[i], set(snaps[i].get("punish") or [])
    win = snaps[max(0, i - 19): i + 1]
    rows = []
    for code, k in sorted(snap["stocks"].items()):
        c = k.get("c")
        if code.startswith("00") or code in punish or not c or not (lq.get("min_price", 10) <= c <= lq.get("max_price", 1000)):
            continue
        val = [s["stocks"][code]["a"] for s in win if code in s["stocks"] and s["stocks"][code].get("a")]
        if len(val) < 15 or sum(val) / len(val) < lq.get("min_val_ma", 50_000_000):
            continue
        cur = months[0].get(code)
        r = [(m or {}).get(code, [None])[0] for m in months]
        has = [x for x in r if x is not None]
        r3 = [x for x in r[:3] if x is not None]
        yoy = cur[0] / cur[2] - 1 if (cur and cur[0] is not None and cur[2] and cur[2] > 1000) else None
        rr = (sum(r3) / len(r3)) / (sum(has) / len(has)) if (len(r3) == 3 and len(has) >= 10 and sum(has) > 0) else None
        rows.append({"code": code, "name": k["n"], "market": k["m"], "close": c, "val_ma": int(sum(val) / len(val)),
                     "yoy": yoy, "rr": rr, "hi": _near_high(snaps, i, code, rc)})
    ranks = [_pct([r[f] for r in rows]) for f in ("yoy", "hi", "rr")]
    for q, r in enumerate(rows):
        r["score"] = round(sum(x[q] for x in ranks) / 3 * 100, 1)
    rows.sort(key=lambda r: (-r["score"], r["code"]))
    out = [{**r, "rank": q, "yoy": _r(r["yoy"], 100, 1), "rr": _r(r["rr"], 1, 2), "hi": _r(r["hi"], 100, 1)} for q, r in enumerate(rows[: rc["n"]], 1)]
    return {"month": ym, "n_companies": len(months[0]), "n_universe": len(rows), "targets": out}


def _r(x, k, d):
    return round(x * k, d) if x is not None else None


# ---------------------------------------------------------------- 換股日與模擬
def signal_indices(dates, day):
    """每月 day 日（含）後第一個交易日的索引。"""
    out = []
    for i, d in enumerate(dates):
        if int(d[8:10]) >= day and (i == 0 or dates[i - 1][:7] != d[:7] or int(dates[i - 1][8:10]) < day):
            out.append(i)
    return out


def next_signal_date(last, day):
    y, m, d = map(int, last.split("-"))
    if d >= day:
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    t = date(y, m, day)
    while t.weekday() >= 5:
        t += timedelta(days=1)
    return t.isoformat()


def simulate(snaps, rebalances, rc):
    """由換股名單重放：回傳 (holdings, trades, nav, missed)。淨值以 1.0 起算。"""
    dates = [s["date"] for s in snaps]
    pos_ix = {d: i for i, d in enumerate(dates)}
    cost, n = rc["cost_side_pct"] / 100, rc["n"]
    todo = {pos_ix[r["signal_date"]] + 1: r for r in rebalances if r["signal_date"] in pos_ix}
    if not todo:
        return [], [], [], []
    cash, H, trades, nav, missed, bench0 = 1.0, {}, [], [], [], None
    for i in range(min(todo), len(snaps)):
        st = snaps[i]["stocks"]
        for h in H.values():      # 公司行動：單日 ±11% 以外視為減資／分割，單位數等比調整
            k = st.get(h["code"])
            if k and k.get("c") and abs(k["c"] / h["last"] - 1) > 0.11:
                f = k["c"] / h["last"]
                h["units"], h["buy_px"] = h["units"] / f, h["buy_px"] * f
                h["last"] = k["c"]
        reb = todo.get(i)
        if reb:
            tgt = {t["code"]: t for t in reb["targets"]}
            total = cash + sum(h["units"] * ((st.get(c) or {}).get("o") or h["last"]) for c, h in H.items())
            for c in [c for c in H if c not in tgt]:
                k = st.get(c)
                if not k or not k.get("o"):
                    continue            # 停牌：留到下次換股
                h = H.pop(c)
                cash += h["units"] * k["o"] * (1 - cost)
                trades.append({"code": c, "name": h["name"], "buy_date": h["buy_date"], "buy_px": round(h["buy_px"], 2), "sell_date": dates[i],
                               "sell_px": k["o"], "days": i - h["buy_ix"], "ret_pct": round((k["o"] * (1 - cost) / (h["buy_px"] * (1 + cost)) - 1) * 100, 2)})
            for c, t in tgt.items():
                if c in H:
                    H[c].update(rank=t["rank"], score=t["score"], yoy=t["yoy"], hi=t["hi"], rr=t["rr"])
                    continue
                k = st.get(c)
                if not k or not k.get("o") or k["o"] >= limit_up_price(t["close"]) - 1e-9:
                    missed.append({"code": c, "name": t["name"], "date": dates[i], "why": "limitup" if k and k.get("o") else "nobar"})
                    continue
                amt = min(total / n, cash / (1 + cost))
                if amt <= total / n * 0.3:
                    continue
                cash -= amt * (1 + cost)
                H[c] = {"code": c, "name": t["name"], "market": t["market"], "rank": t["rank"], "score": t["score"], "yoy": t["yoy"], "hi": t["hi"],
                        "rr": t["rr"], "buy_date": dates[i], "buy_ix": i, "buy_px": k["o"], "units": amt / k["o"], "last": k["o"]}
        for h in H.values():
            k = st.get(h["code"])
            if k and k.get("c"):
                h["last"] = k["c"]
        v = cash + sum(h["units"] * h["last"] for h in H.values())
        b = (st.get("0050") or {})
        if bench0 is None and b.get("o"):
            bench0 = b["o"]
        nav.append({"date": dates[i], "nav": round(v, 5), "bench": round(b["c"] / bench0, 5) if (bench0 and b.get("c")) else None})
    last_v = nav[-1]["nav"] if nav else 1.0
    hold = [{**{f: h[f] for f in ("rank", "code", "name", "market", "score", "yoy", "hi", "rr", "buy_date", "last")}, "buy_px": round(h["buy_px"], 2),
             "days": len(snaps) - 1 - h["buy_ix"], "ret_pct": round((h["last"] * (1 - cost) / (h["buy_px"] * (1 + cost)) - 1) * 100, 2),
             "weight_pct": round(h["units"] * h["last"] / last_v * 100, 2)} for h in H.values()]
    hold.sort(key=lambda h: h["rank"])
    return hold, trades, nav, missed


def compute_state(cfg, snaps, ledger):
    rc = rev_cfg(cfg)
    reb = ledger.get("rebalances") or []
    dates = [s["date"] for s in snaps]
    live = [r for r in reb if not r.get("backfill")]
    hold, trades, nav, missed = simulate(snaps, live, rc)
    last = live[-1] if live else None
    pending = bool(last and last["signal_date"] == dates[-1])
    held = {h["code"] for h in hold}
    tgt = {t["code"]: t for t in last["targets"]} if last else {}
    actions = {"kind": "hold", "buy": [], "sell": []}
    if pending:
        actions = {"kind": "rebalance", "buy": [t for c, t in tgt.items() if c not in held],
                   "sell": [{k: h[k] for k in ("code", "name", "last", "ret_pct")} for h in hold if h["code"] not in tgt]}
    bh, bt, bnav, _ = simulate(snaps, [r for r in reb if r.get("backfill")], rc)
    return {"generated_on": dates[-1], "adopted": rc["adopted"], "share_pct": rc["share_pct"], "n": rc["n"], "signal_date": last["signal_date"] if last else None,
            "month": last["month"] if last else None, "n_universe": last["n_universe"] if last else None,
            "next_rebalance": next_signal_date(dates[-1], rc["signal_day"]), "targets": last["targets"] if last else [], "actions": actions,
            "holdings": hold, "trades": sorted(trades, key=lambda t: t["sell_date"], reverse=True)[:200], "missed": missed[-20:],
            "nav": nav, "stats": _stats(nav, trades),
            "backfill": {"nav": bnav, "stats": _stats(bnav, bt), "from": bnav[0]["date"] if bnav else None}, "cost_side_pct": rc["cost_side_pct"]}


def _stats(nav, trades):
    if not nav:
        return {"n_trades": 0}
    peak, mdd = 0, 0
    for x in nav:
        peak = max(peak, x["nav"])
        mdd = min(mdd, x["nav"] / peak - 1)
    r = [t["ret_pct"] for t in trades]
    return {"ret_pct": round((nav[-1]["nav"] - 1) * 100, 2), "bench_pct": round((nav[-1]["bench"] - 1) * 100, 2) if nav[-1]["bench"] else None,
            "mdd_pct": round(mdd * 100, 2), "days": len(nav), "n_trades": len(r), "avg_trade_pct": round(sum(r) / len(r), 2) if r else None,
            "win_rate": round(sum(x > 0 for x in r) / len(r) * 100, 1) if r else None, "hit15": round(sum(x >= 15 for x in r) / len(r) * 100, 1) if r else None}


def run_revenue(cfg, snaps, rebuild=False):
    rc = rev_cfg(cfg)
    if not rc["enabled"]:
        return None
    dates = [s["date"] for s in snaps]
    ledger = {} if rebuild else load_json(LEDGER, {})
    reb = list(ledger.get("rebalances") or [])
    have = {(r["month"], bool(r.get("backfill"))) for r in reb}
    sig = signal_indices(dates, rc["signal_day"])
    if rebuild or not ledger:
        for i in sig:            # 採納前：能算的月份回算（一年高點至少需 min_hi_days 日，早期月份自然略過）
            ym = shift_month(dates[i][:7], -1)
            if dates[i] < rc["adopted"] and i + 1 >= rc["min_hi_days"] and (ym, True) not in have:
                t = build_targets(snaps, i, ym, cfg)
                if t:
                    reb.append({"signal_date": dates[i], "backfill": True, **t})
    live = [r for r in reb if not r.get("backfill")]
    n = len(dates) - 1
    start_ix = max((i for i, d in enumerate(dates) if d < rc["adopted"]), default=n)     # 採納日前最後一個交易日＝首次建倉訊號
    if not live and n >= start_ix:
        i = start_ix
        ym = shift_month(dates[i][:7], -1 if int(dates[i][8:10]) >= rc["signal_day"] else -2)
        t = build_targets(snaps, i, ym, cfg)
        if t:
            reb.append({"signal_date": dates[i], "kind": "initial", **t})
    elif live:
        cur = [i for i in sig if dates[i] > live[-1]["signal_date"]]
        if cur:                  # 本月換股：公告家數不足就等，之後的交易日再試
            ym = shift_month(dates[cur[-1]][:7], -1)
            if ym > live[-1]["month"]:
                t = build_targets(snaps, n, ym, cfg)
                if t:
                    reb.append({"signal_date": dates[n], "kind": "monthly", **t})
    reb.sort(key=lambda r: (r["signal_date"], not r.get("backfill")))
    ledger = {"version": 1, "rebalances": reb}
    save_json(LEDGER, ledger)
    st = compute_state(cfg, snaps, ledger)
    st["updated_at"] = datetime.now(TAIPEI).isoformat(timespec="seconds")
    save_json(STATE, st)
    a = st["actions"]
    print(f"[revenue] {st['generated_on']} 依 {st['month']} 營收（訊號 {st['signal_date']}）持股 {len(st['holdings'])} 檔；"
          + (f"下一交易日換股：買 {len(a['buy'])}、賣 {len(a['sell'])}" if a["kind"] == "rebalance" else f"續抱，下次換股約 {st['next_rebalance']}"))
    return st


if __name__ == "__main__":
    import twstock
    _cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    if "--probe" in sys.argv:        # 只測兩個營收來源連不連得到，不寫檔
        _ym = shift_month(datetime.now(TAIPEI).strftime("%Y-%m"), -1)
        print(f"[revenue] 連線檢查 {_ym}：公開資訊觀測站 {len(_fetch_mops(_ym))} 家、OpenAPI {len(_fetch_openapi(_ym))} 家")
        sys.exit(0)
    run_revenue(_cfg, twstock.load_snapshots(), rebuild="--rebuild" in sys.argv)
