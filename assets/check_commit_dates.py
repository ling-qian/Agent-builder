#!/usr/bin/env python3
"""检查交件日期有没有被写成「已定」。

只查两份文件：G0 一页纸、诊断排期表。
含 12-18 / 12-20 的行，若出现「已定 / 已排定 / 已确认」且没同时写「代签」和「待」，
就报错。因为日期目前只是代签，OPS 本人没点头。

用法：
    python3 assets/check_commit_dates.py            # 查默认两份
    python3 assets/check_commit_dates.py a.md b.md  # 查指定文件

退出码：0 干净，1 发现问题，2 文件读不到。
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

DEFAULTS = [
    "docs/diag/G0结论一页纸_2026-12-21_v0.1.md",
    "docs/诊断排期表_v1.0.md",
]

DATE = re.compile(r"12-18|12-20|12月18|12月20|2026-12-18|2026-12-20")
BAD = re.compile(r"已排定|已定|已排期|已锁定|已确认")
CLEAN = re.compile(r"代签")


def shown(path: Path) -> str:
    """项目内的文件显示相对路径，项目外的显示原路径。"""
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def check(path: Path):
    """返回问题列表，每项是 (行号, 原文)。"""
    problems = []
    for no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not DATE.search(line):
            continue
        if not BAD.search(line):
            continue
        # 复核中：同时有「代签」和「待」，算合规。
        if CLEAN.search(line) and "待" in line:
            continue
        problems.append((no, line.strip()))
    return problems


def main(argv):
    names = argv[1:] or DEFAULTS
    total = 0
    for name in names:
        path = Path(name)
        if not path.is_absolute():
            path = ROOT / name
        if not path.is_file():
            print(f"[错] 找不到文件：{name}")
            return 2
        problems = check(path)
        if problems:
            total += len(problems)
            print(f"[失败] {shown(path)}：{len(problems)} 行把日期写成「已定」")
            for no, line in problems:
                print(f"  L{no}: {line}")
        else:
            print(f"[过] {shown(path)}")
    if total:
        print(f"\n共 {total} 处。改成「代签已定，待 OPS 本人确认」，或删掉「已定」。")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
