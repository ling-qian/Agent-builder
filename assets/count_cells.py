#!/usr/bin/env python3
"""诊断表待填格计数（供取证矩阵复算）。

取证矩阵的 DoD 写着「格数与诊断表实际格数一致，可复算」。
可复算的意思是：读文档的人不必相信我写的数字，跑这个脚本就能得到同一个数。

计数口径（三条，改动任何一条都会让总数变化，故写死在此处）：
  1. 计入：正文表格中含 ○ 或 ◐ 的单元格。一格算一个待填位，即使格里出现多个符号
     （如「○ 件 / ○ 周」也只算 1 格——一个格就是一个待填位）。
  2. 计入：正文非表格段落里的待填位（如 1.4 问题陈述的 ○、2.3 差距陈述的 ○），
     以「行」为单位，一行算 1 处。
  3. 不计入：附录 A「待填位追踪表」的状态列。它记的是各待填位的完成状态，
     是索引不是内容位；计入会与正文重复计数。
  4. 不计入：填写规则说明行（含「○/◐」连写的符号释义行），那是图例不是待填位。

用法：
    python3 assets/count_cells.py            # 打印各表与合计
    python3 assets/count_cells.py --check 205  # 与预期总数比对，不一致返回码 1
"""
import argparse
import glob
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATTERN = os.path.join(ROOT, "docs", "diag", "诊断表_*_v0.1.md")
MARK = ("○", "◐")
# 图例/说明行：不是待填位，两种形态都要排掉
#   ① 「○/◐」连写的符号释义；② 一行里 ●○◐ 三种符号齐全，那是表格顶部的图例行
LEGEND = re.compile(r"[○◐]\s*/\s*[○◐]")


def is_legend(line):
    if LEGEND.search(line):
        return True
    return all(m in line for m in ("●", "○", "◐"))


def count_file(path):
    lines = open(path, encoding="utf-8").read().splitlines()
    app_a = next((i for i, l in enumerate(lines) if l.startswith("## 附录 A")), len(lines))

    table_cells, prose_slots = [], []
    sec = "HEAD"
    for i, raw in enumerate(lines[:app_a], start=1):
        line = raw.rstrip()
        if line.startswith("## ") or line.startswith("### "):
            sec = line.lstrip("# ").strip()
            continue
        if line.strip().startswith("|"):
            for j, cell in enumerate(line.strip().strip("|").split("|"), start=1):
                if any(m in cell for m in MARK):
                    table_cells.append((i, j, sec, cell.strip()))
        else:
            if any(m in line for m in MARK) and not is_legend(line):
                prose_slots.append((i, sec, line.strip()))
    return table_cells, prose_slots


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", type=int, default=None,
                    help="与预期总格数比对；不一致返回码 1")
    ap.add_argument("-v", "--verbose", action="store_true", help="打印每格明细")
    a = ap.parse_args()

    files = sorted(glob.glob(PATTERN))
    if not files:
        print(f"✗ 没找到诊断表：{PATTERN}")
        return 1

    tot_t = tot_p = 0
    print(f"{'诊断表':10s} {'表格格':>7s} {'非表格处':>9s} {'小计':>6s}")
    for f in files:
        name = os.path.basename(f).split("_")[1]
        t, p = count_file(f)
        tot_t += len(t)
        tot_p += len(p)
        print(f"{name:10s} {len(t):>7d} {len(p):>9d} {len(t)+len(p):>6d}")
        if a.verbose:
            for i, j, sec, cell in t:
                print(f"    L{i:<4d} c{j}  [{sec[:18]}]  {cell[:50]}")
            for i, sec, line in p:
                print(f"    L{i:<4d} ---  [{sec[:18]}]  {line[:50]}")

    total = tot_t + tot_p
    print(f"{'合计':10s} {tot_t:>7d} {tot_p:>9d} {total:>6d}")

    if a.check is not None:
        ok = total == a.check
        print(f"\n{'✓' if ok else '✗'} 预期 {a.check}，实得 {total}")
        return 0 if ok else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
