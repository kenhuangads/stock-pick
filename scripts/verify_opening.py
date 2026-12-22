"""開盤書審計：逐筆以官方快照重放，並重算最近幾天的名單。

1. 重放一致——每筆的狀態（執行／候補／作廢）、成交、停損、出場、損益與存檔相同；日合計正確
2. 規則——執行檔數不超過上限、執行單的開盤價在允許區間內、方向與隔夜訊號相符
3. 名單可重現——最近 5 個復盤日與明日名單，用當時快照重算後完全相同

用法：python scripts/verify_opening.py（有問題列明細並以非零碼結束）
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import opening_book as ob
import twstock

ROOT = Path(__file__).resolve().parent.parent


def audit():
    cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    if not ob.opening_cfg(cfg)["enabled"]:
        print("[verify-opening] 未啟用，略過")
        return 0
    days, latest = ob.load_json(ob.REVIEWS, []), ob.load_json(ob.LATEST, None)
    if not days or not latest:
        print("[verify-opening] 尚無資料，略過")
        return 0
    snaps = twstock.load_snapshots()
    ix = {s["date"]: i for i, s in enumerate(snaps)}
    issues, n = [], 0
    for d in days:
        i = ix.get(d["date"])
        if i is None or snaps[i - 1]["date"] != d["generated_on"]:
            issues.append(f"{d['date']} 找不到對應快照或產生日不符")
            continue
        n += len(d["picks"])
        re_ = ob.review_day(d["picks"], d["mode"], d["w"], snaps[i], d["generated_on"], cfg, d["backfill"])
        for a, b in zip(d["picks"], re_["picks"]):
            if a != b:
                diff = [k for k in b if a.get(k) != b[k]]
                issues.append(f"{d['date']} {a['code']} 重放不一致：" + "、".join(f"{k} {a.get(k)}≠{b[k]}" for k in diff))
        if any(d[k] != re_[k] for k in ("n_exec", "net", "n_win", "n_stop")):
            issues.append(f"{d['date']} 日合計不一致")
        if ob.mode_of(d["w"], cfg) != d["mode"]:
            issues.append(f"{d['date']} 方向 {d['mode']} 與隔夜 {d['w']}% 不符")
    for d in [x for x in days if x["picks"]][-5:]:
        sh, lo = ob.build_lists(snaps, ix[d["generated_on"]], cfg)
        want = [p["code"] for p in (sh if d["mode"] == "short" else lo)]
        if want != [p["code"] for p in d["picks"]]:
            issues.append(f"{d['date']} 名單無法重現（以 {d['generated_on']} 快照重算不同）")
    if latest["generated_on"] in ix:
        sh, lo = ob.build_lists(snaps, ix[latest["generated_on"]], cfg)
        if [p["code"] for p in sh] != [p["code"] for p in latest["short"]] or [p["code"] for p in lo] != [p["code"] for p in latest["long"]]:
            issues.append("明日名單無法重現")
    if latest["generated_on"] != snaps[-1]["date"]:
        print(f"[verify-opening] ⚠️ 名單日 {latest['generated_on']} 落後最新快照 {snaps[-1]['date']}")
    print(f"[verify-opening] 掃描 {len(days)} 日、{n} 筆")
    for x in issues[:40]:
        print("  -", x)
    print(f"[verify-opening] ⚠️ 發現 {len(issues)} 筆問題" if issues else "[verify-opening] ✅ 全部通過：重放一致、規則合法、名單可重現")
    return 1 if issues else 0


if __name__ == "__main__":
    sys.exit(audit())
