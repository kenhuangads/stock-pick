# -*- coding: utf-8 -*-
"""開盤前檢查：資料是否已更新到最近一個交易日，並列出波段持倉今天要用的停損／鎖利價位。

2026-12-23 起另列：開盤書今天做哪一邊與前幾名、月營收組合今天要不要換股。

用法：python scripts/morning_check.py [--json]
- 預期資料日＝台北時間「今天以前」最近一個有行情的交易日（以 TPEx 當日行情是否存在判定，自動跳過週末與休市日）。
- 輸出：是否已更新（fresh）、預期與實際資料日、持倉逐檔價位（未鎖利＝停損／鎖利地板；已鎖利＝移停水位／地板），
  今天開盤要買進的待進場單（參考價），以及閒置資金今天要停泊 0050 還是放現金（半年線規則，2026-12-15 起）。結束碼：已更新 0、未更新 2（排程據此決定要不要手動觸發每日更新）。

價位何時會變：未鎖利持倉的停損（成交價 −7%）與鎖利地板在成交當天就固定，不會每天變；
每天會變的是「已鎖利」持倉的移停水位（收盤高點 × 0.92，不低於地板）、鎖利狀態、剩餘天數，以及新成交單的價位。
"""
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import twstock  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def expected_trade_date(now=None, max_back=10):
    """台北時間今天以前最近一個交易日（TPEx 有當日行情＝交易日）。網路失敗時退回最近的平日。"""
    now = now or datetime.now(twstock.TAIPEI)
    d = now.date() - timedelta(days=1)
    fallback = None
    for _ in range(max_back):
        if d.weekday() < 5:
            fallback = fallback or d.isoformat()
            try:
                if twstock.fetch_tpex_daily(d.isoformat()):
                    return d.isoformat(), True
            except Exception:  # noqa: BLE001
                return fallback, False
        d -= timedelta(days=1)
    return fallback, False


def main():
    as_json = "--json" in sys.argv
    state = json.loads((ROOT / "data" / "swing" / "state.json").read_text(encoding="utf-8"))
    market = json.loads((ROOT / "data" / "latest" / "market.json").read_text(encoding="utf-8"))
    expected, verified = expected_trade_date()
    have = state.get("generated_on")
    fresh = bool(have and expected and have >= expected and market.get("date", "") >= expected)
    ex = (state.get("rules") or {}).get("exit") or {}
    pos = []
    for p in state.get("positions", []):
        lock = bool(p.get("locked"))
        pos.append({
            "code": p["code"], "name": p["name"], "tier": p.get("tier"), "fill": p["fill"], "fill_date": p.get("fill_date"),
            "last": p.get("last"), "ret_pct": p.get("ret_pct"),
            "guard": p.get("stop"), "guard_kind": "移停水位" if lock else "停損",
            # 未鎖利：今天適用的地板（地板遞減規則下每天更新）；已鎖利：鎖定的地板
            "floor": p.get("floor") if lock else (p.get("target_next") or p.get("target")), "locked": lock, "peak": p.get("peak"),
            "remaining_days": p.get("remaining_days"), "limit_down_lock": bool(p.get("lock")),
        })
    pending = [{"code": p["code"], "name": p["name"], "tier": p.get("tier"), "ref_stop": p.get("ref_stop"),
                "ref_target": p.get("ref_target"), "ref_target_pct": p.get("ref_target_pct")}
               for p in state.get("pending", [])]
    idle = state.get("idle") or None
    def opt(rel):
        f = ROOT / rel
        return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None
    op, rev = opt("data/opening/latest.json"), opt("data/swing/revenue.json")
    opening = None if not op else {"generated_on": op["generated_on"], "mode": op["mode"], "w": op.get("w"), "dawn_at": op.get("dawn_at"),
                                   "rules": op["rules"], "list": (op["long"] if op["mode"] == "long" else [] if op["mode"] == "none" else op["short"])}
    revenue = None if not rev else {k: rev.get(k) for k in ("generated_on", "month", "next_rebalance", "share_pct", "n", "actions")}
    out = {"fresh": fresh, "expected_date": expected, "expected_verified": verified, "data_date": have,
           "market_date": market.get("date"), "updated_at": state.get("updated_at"),
           "positions": pos, "pending": pending, "exit_rule": ex, "opening": opening, "revenue": revenue,
           "idle": None if not idle else {k: idle.get(k) for k in ("etf", "state", "changed", "since", "close", "ma", "ma_days",
                                                                    "dist_pct", "actions")}}
    if as_json:
        print(json.dumps(out, ensure_ascii=False, indent=1))
    else:
        flag = "✅ 已更新" if fresh else "⚠️ 尚未更新"
        print(f"{flag}：預期資料日 {expected}{'' if verified else '（未能連線確認，以平日推估）'}，目前波段資料日 {have}、選股資料日 {market.get('date')}，更新於 {state.get('updated_at')}")
        if opening:
            r = opening["rules"]
            head = {"short": f"開盤放空（取前 {r['max_exec']} 檔開盤價在區間內者，成交價 +{r['stop_pct']:g}% 停損，收盤回補）",
                    "long": f"恐慌開盤做多（前 {r['max_exec']} 檔，成交價 −{r['stop_pct']:g}% 停損，收盤賣出）", "none": "今天不做當沖"}.get(
                        opening["mode"], "方向待定（隔夜美股尚未更新；> −2% 放空、≤ −3% 做多、中間不做）")
            print(f"當沖開盤書（{opening['generated_on']} 名單，隔夜 {opening['w'] if opening['w'] is not None else '—'}%）：{head}")
            for p in opening["list"][:12]:
                band = f"開盤 {p['open_min']}～{p['open_max']}" if p["side"] == "short" else f"開盤 ≤ {p['open_max']}"
                print(f"  {p['rank']:>2}. {p['code']} {p['name']} 昨收 {p['close']}・{band}・平盤開出停損 {p['ref_stop']}")
        if revenue and revenue["actions"]["kind"] == "rebalance":
            a = revenue["actions"]
            print(f"月營收組合：今天開盤換股（依 {revenue['month']} 營收，每檔約波段總資金 {revenue['share_pct'] / revenue['n']:.1f}%）")
            if a["sell"]:
                print("  賣出：" + "、".join(f"{x['code']} {x['name']}" for x in a["sell"]))
            print("  買進：" + "、".join(f"{x['code']} {x['name']}" for x in a["buy"]))
        elif revenue:
            print(f"月營收組合：續抱，下次換股約 {revenue['next_rebalance']}")
        print(f"波段持倉 {len(pos)} 檔（今天盤中適用）：")
        for p in pos:
            tag = "🔒已鎖利" if p["locked"] else "未鎖利"
            extra = "（⚠️ 跌停鎖死，開盤出場）" if p["limit_down_lock"] else ""
            print(f"  {p['code']} {p['name']} [{p['tier']}] 成交 {p['fill']}・收盤 {p['last']}（{p['ret_pct']:+.2f}%）・"
                  f"{p['guard_kind']} {p['guard']}・鎖利地板 {p['floor']}・{tag}・剩 {p['remaining_days']} 日{extra}")
        if pending:
            print(f"今天開盤進場 {len(pending)} 檔（參考價依昨收，實際依成交價 −{ex.get('stop_pct', 7)}%／地板重算）：")
            for p in pending:
                print(f"  {p['code']} {p['name']} [{p['tier']}] 參考停損 {p['ref_stop']}・參考地板 {p['ref_target']}"
                      f"{'（+' + str(p['ref_target_pct']) + '%）' if p.get('ref_target_pct') else ''}")
        if idle and idle.get("state") in ("park", "cash"):
            where = f"停泊 {idle['etf']}" if idle["state"] == "park" else "放現金"
            print(f"閒置資金：{where}（{idle['etf']} 昨收 {idle['close']}、{idle['ma_days']} 日線 {idle['ma']}、{idle['dist_pct']:+.2f}%"
                  f"{'，昨天收盤剛切換' if idle.get('changed') else ''}）")
            for a in idle.get("actions") or []:
                print(f"  {'⚠️ ' if a.get('kind') != 'hold' else ''}{a['text']}")
    return 0 if fresh else 2


if __name__ == "__main__":
    sys.exit(main())
