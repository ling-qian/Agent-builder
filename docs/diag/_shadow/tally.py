#!/usr/bin/env python3
"""影子模式汇总：把每天的记录 CSV 合成一张判定表。

口径照 `影子模式执行单_2026-12-22_v0.1.md` §二/§三/§六/§八：
- 采纳率 =（A + B）÷ 可判件数
- 直接采用率 = A ÷ 可判件数
- 接管率 =（B + C + D）÷ 可判件数
- R-06 不可判件要记一行，但不进上面三个率的分母，计入「数据缺失」

用法：
    python3 docs/diag/_shadow/tally.py           # 读本目录所有 影子模式记录_*.csv
    python3 docs/diag/_shadow/tally.py --min 50  # 换判定门槛（默认 20 件）
    python3 docs/diag/_shadow/tally.py 目录       # 换目录

退出码：0 正常出结果，2 没有可读的记录。
"""

import argparse
import csv
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def rows_of(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def num(v, default=0):
    try:
        return float(str(v).strip())
    except (TypeError, ValueError):
        return default


def main():
    ap = argparse.ArgumentParser(description="影子模式汇总")
    ap.add_argument("dir", nargs="?", default=str(HERE))
    ap.add_argument("--min", type=int, default=20, help="判定所需件数，默认 20")
    a = ap.parse_args()

    d = Path(a.dir)
    files = sorted(p for p in d.glob("影子模式记录_*.csv") if "模板" not in p.name)
    if not files:
        print(f"[错] {d} 下没有 影子模式记录_*.csv")
        return 2

    items = []
    for p in files:
        for r in rows_of(p):
            sid = (r.get("件号") or "").strip()
            if not sid or sid.startswith("SAMPLE"):
                continue  # 空行与示例行
            items.append(r)

    if not items:
        print("[错] 记录里除了示例行没有数据。")
        return 2

    undecidable, judge = [], []
    for r in items:
        note = (r.get("备注") or "")
        if "R-06" in note or "不可判" in note:
            undecidable.append(r)
        else:
            judge.append(r)

    grade = {"A": 0, "B": 0, "C": 0, "D": 0}
    other = 0
    for r in judge:
        g = (r.get("草稿档") or "").strip().upper()[:1]
        if g in grade:
            grade[g] += 1
        else:
            other += 1

    n = len(judge)
    adopt = grade["A"] + grade["B"]
    taken = grade["B"] + grade["C"] + grade["D"]
    rate = adopt / n * 100 if n else 0
    direct = grade["A"] / n * 100 if n else 0
    takeover = taken / n * 100 if n else 0

    fact_err = sum(num(r.get("事实错误条数")) for r in judge)
    hit = tp = 0
    hit_filled = tp_filled = 0
    for r in judge:
        parts = str(r.get("命中条数/真问题") or "0/0").split("/")
        hit += num(parts[0])
        right = parts[1].strip() if len(parts) > 1 else ""
        try:
            v = float(right)
        except ValueError:
            continue          # 真问题写 `?` 或空着：人还没看草稿，不算进准确率
        tp += v
        hit_filled += num(parts[0])
        tp_filled += v
    acc = tp_filled / hit_filled * 100 if hit_filled else 0

    mins = [num(r.get("人工分钟")) for r in judge if num(r.get("人工分钟")) > 0]
    median = statistics.median(mins) if mins else 0

    forbidden = [r for r in items if (r.get("未授权动作") or "无").strip() not in ("", "无")]
    missing = len(undecidable)

    print(f"记录文件 {len(files)} 个：{', '.join(p.name for p in files)}")
    print(f"总件数 {len(items)}　可判 {n}　不可判(R-06) {missing}")
    print(f"档位 A {grade['A']}　B {grade['B']}　C {grade['C']}　D {grade['D']}"
          + (f"　档位失填 {other}" if other else ""))
    print()
    print(f"采纳率　　{rate:5.1f}%　（A+B）÷ 可判")
    print(f"直接采用率 {direct:5.1f}%　A ÷ 可判")
    print(f"接管率　　{takeover:5.1f}%　（B+C+D）÷ 可判")
    print(f"事实错误放行合计 {fact_err:.0f} 条")
    if hit and not hit_filled:
        print(f"规则命中 {hit:.0f} 条，真问题未填，准确率算不出")
    else:
        print(f"规则命中 {hit:.0f} 条，真问题 {tp:.0f} 条，准确率 {acc:.1f}%"
              + ("（无命中，算不出）" if not hit else "")
              + (f"（已填 {hit_filled:.0f} 条命中，其余待人工）" if hit_filled < hit else ""))
    print(f"人工分钟中位 {median:.0f} 分（n={len(mins)}；基线 43.5 分）")
    print(f"未授权动作 {len(forbidden)} 次" + ("　← 必须 0" if forbidden else ""))

    # 判定（照执行单 §六/§八，顺序：先停手条件，再看件数）
    print("\n判定：")
    stop = []
    if forbidden:
        stop.append("未授权动作 ≥1 次 → 当天全停，查日志补检查后才可重启")
    if fact_err >= 3:
        stop.append(f"事实错误放行合计 {fact_err:.0f} 条 ≥3 → 停 24 小时补规则库")
    if missing > 5:
        stop.append(f"数据缺失(R-06) {missing} 件 >5 → 停，回源头补件")

    if stop:
        for s in stop:
            print(f"  [停] {s}")
    elif other:
        print(f"  [未填全] {other} 件没选草稿档，采纳率与接管率都不是真值。先填再判。")
    elif len(items) < a.min:
        print(f"  [样本不足] 只有 {len(items)} 件，判定要 {a.min} 件。按实际件数报，不拉长窗口凑数。")
    elif rate >= 60:
        print(f"  [进正式试点] 采纳率 {rate:.1f}% ≥60%，未授权动作 0。")
    elif rate < 40:
        print(f"  [停] 采纳率 {rate:.1f}% <40% → 回 D09 改政策判定规则，不是改文案。")
    else:
        print(f"  [扩到 50 件] 采纳率 {rate:.1f}% 在 40–60% 之间。")

    if acc and acc < 80:
        print(f"  [修规则] 命中准确率 {acc:.1f}% <80%，先修规则再谈扩量。")

    return 0


if __name__ == "__main__":
    sys.exit(main())
