#!/usr/bin/env python3
"""把一线的自记时间戳（L1）转成 `A_掐表.csv`（列名同 `_real/README.md` §二）。

没有现场掐表时用它：一线在返工登记里记「开始 / 初稿保存 / 提交审核」三个时刻，
这里算成 M1、M2 分钟。

口径（与现场掐表一致）：
- M1 撰写 = 初稿保存 − 开始
- M2 自查 = 提交审核 − 初稿保存 − 等他人
- 等他人先冲 M2，冲不完的部分再从 M1 扣（否则 M1+M2 会把等人算成工时）
- 分钟取整；负数报错，不吞

用法：
    python3 docs/diag/_sandbox/make_clock_from_log.py 自记.csv
    python3 docs/diag/_sandbox/make_clock_from_log.py 自记.csv --out docs/diag/_real/A_掐表.csv

输入列：件号,品类,开始时间,初稿保存时间,提交审核时间,等他人分钟,含返工
输出列：件号,品类,掐表日期,M1撰写分钟,M2自查分钟,等他人分钟,是否含返工
退出码：0 成功，1 有坏行（已跳过），2 文件读不到。
"""

import argparse
import csv
import sys
from datetime import datetime
from pathlib import Path

FORMATS = ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M", "%m-%d %H:%M")


def parse_time(s):
    s = (s or "").strip()
    if not s:
        return None
    for f in FORMATS:
        try:
            return datetime.strptime(s, f)
        except ValueError:
            continue
    return None


def first(row, *names):
    for n in names:
        for k in row:
            if k and k.strip() == n:
                return (row[k] or "").strip()
    return ""


def main():
    ap = argparse.ArgumentParser(description="自记时间戳 → 掐表 CSV")
    ap.add_argument("csv")
    ap.add_argument("--out", help="输出文件；不填就打到屏幕")
    a = ap.parse_args()

    p = Path(a.csv)
    if not p.is_file():
        print(f"[错] 找不到文件：{a.csv}")
        return 2

    with open(p, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))

    out, bad = [], []
    for i, r in enumerate(rows, 2):
        sid = first(r, "件号", "SKU", "sku")
        cat = first(r, "品类", "品类/类型")
        t0 = parse_time(first(r, "开始时间", "开始时刻", "开始"))
        t1 = parse_time(first(r, "初稿保存时间", "初稿保存时刻", "初稿保存"))
        t2 = parse_time(first(r, "提交审核时间", "提交审核时刻", "提交审核"))
        if not (sid and t0 and t1 and t2):
            bad.append((i, sid, "时间不全（开始 / 初稿 / 提交 三个都要）"))
            continue
        if not (t0 <= t1 <= t2):
            bad.append((i, sid, "时刻顺序不对（开始 ≤ 初稿 ≤ 提交）"))
            continue

        wait = first(r, "等他人分钟", "等他人", "等他人（分钟）")
        wait = float(wait) if wait.replace(".", "", 1).isdigit() else 0.0

        m1 = (t1 - t0).total_seconds() / 60
        m2 = (t2 - t1).total_seconds() / 60 - wait
        if m2 < 0:
            # 等人比自查段还长：多出来的从 M1 扣
            m1 += m2
            m2 = 0
        if m1 < 0:
            bad.append((i, sid, f"等他人 {wait:.0f} 分比整件时间还长，数据可疑"))
            continue

        rework = first(r, "含返工", "是否含返工") or "否"
        out.append([sid, cat, t2.strftime("%Y-%m-%d"),
                    int(round(m1)), int(round(m2)), int(round(wait)), rework])

    head = ["件号", "品类", "掐表日期", "M1撰写分钟", "M2自查分钟", "等他人分钟", "是否含返工"]
    if a.out:
        op = Path(a.out)
        op.parent.mkdir(parents=True, exist_ok=True)
        with op.open("w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(head)
            w.writerows(out)
        print(f"写出 {op}：{len(out)} 行")
    else:
        w = csv.writer(sys.stdout)
        w.writerow(head)
        w.writerows(out)

    if bad:
        print(f"\n[跳过 {len(bad)} 行]", file=sys.stderr)
        for i, sid, why in bad:
            print(f"  L{i} {sid}: {why}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
