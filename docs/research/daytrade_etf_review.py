# -*- coding: utf-8 -*-
"""當沖名單中的 ETF 檢視（2026-12-15）：反向／槓桿／其他 ETF 上榜次數與模擬結果，與個股對照。
資料：data/reviews.json（實際下單者用 net；影子單／反向候補用 raw 的模擬結果）。
限制：5 分K 快取只存當天上榜股票，排除 ETF 後「改由哪檔遞補、遞補結果」無法重放，這裡只看 ETF 本身。"""
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
revs = json.loads((ROOT / "data" / "reviews.json").read_text(encoding="utf-8"))


def kind(code):
    if not code.startswith("00"):
        return "個股"
    if code.endswith("R"):
        return "反向ETF"
    if code.endswith("L"):
        return "槓桿ETF"
    return "其他ETF"


A = defaultdict(lambda: defaultdict(list))
rows = []
for r in revs:
    for t in r["picks"]:
        k = kind(t["code"])
        raw = (t.get("raw") or {}) if t.get("shadow") else t
        filled, net = raw.get("filled"), raw.get("net")
        A[k]["all"].append(1)
        if filled:
            A[k]["net"].append(net or 0)
            A[k]["net_" + t["side"]].append(net or 0)
        if k != "個股":
            tag = "影子" if t.get("shadow") else ("逆勢配額" if t.get("counter") else "主方向")
            res = f"{net:+,}" if filled else (t.get("raw_reason") or t.get("exit_reason") or "未成交")
            rows.append(f"| {r['date']} | {t['code']} {t.get('name')} | {k} | {'做多' if t['side'] == 'long' else '做空'} | {tag} | {res} |")

print(f"復盤 {len(revs)} 日（{revs[0]['date']}～{revs[-1]['date']}）\n")
print("| 類別 | 上榜 | 模擬成交 | 成交率 | 平均淨損益/筆 | 勝率 | 做多 平均（筆） | 做空 平均（筆） |")
print("| --- | --- | --- | --- | --- | --- | --- | --- |")
for k in ("個股", "反向ETF", "槓桿ETF", "其他ETF"):
    a = A[k]; n = len(a["all"]); f = a["net"]
    if not n:
        continue
    avg = sum(f) / len(f) if f else 0
    win = sum(x > 0 for x in f) / len(f) * 100 if f else 0
    lo, sh = a["net_long"], a["net_short"]
    print(f"| {k} | {n} | {len(f)} | {len(f) / n * 100:.0f}% | {avg:+,.0f} | {win:.0f}% | "
          f"{(sum(lo) / len(lo)) if lo else 0:+,.0f}（{len(lo)}） | {(sum(sh) / len(sh)) if sh else 0:+,.0f}（{len(sh)}） |")
print("\n| 日期 | ETF | 類別 | 方向 | 身分 | 結果（元／未成交原因） |")
print("| --- | --- | --- | --- | --- | --- |")
print("\n".join(rows))
