#!/usr/bin/env python3
"""G0 上会前体检：五件套齐不齐、真数据到没到、日期有没有被写成「已定」。

用法：
    python3 assets/g0_precheck.py            # 打印一张体检表
    python3 assets/g0_precheck.py --strict   # 有任何红灯就 exit 1

它只查「文件在不在、写没写、几份真数据」，不判内容对不对。内容要人看。

退出码：0 全绿（或只有黄灯），1 有红灯（--strict 下），2 文件读不到。
"""

import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# G0 五件套（DEC-20261213-003 §六）+ 上会附件
ITEMS = [
    ("1 口径追认签字", "docs/基线口径_v1.0.md", "代签"),
    ("2 诊断表 A 定稿", "docs/diag/诊断表_A_Listing 上架质检_v1.0.md", None),
    ("3 基线表", "assets/基线表_v1.0.xlsx", None),
    ("3 基线表交付说明", "docs/diag/基线表_交付说明_v1.0.md", None),
    ("4 不做什么清单", "docs/diag/不做什么清单_v0.1.md", None),
    ("5 一页纸结论", "docs/diag/G0结论一页纸_2026-12-21_v0.1.md", "代签"),
    ("附 跑通判定", "docs/diag/跑通判定_A_v1.0.md", None),
    ("附 选型结论表", "docs/选型结论表_v1.0.md", None),
    ("附 人工边界清单", "docs/diag/人工边界清单_2026-12-18_v0.1.md", None),
    ("附 KPI 提案", "docs/KPI改动提案_2026-12-21_v0.1.md", None),
    ("附 代签台账", "docs/decisions/台账_代签_2026-12-13_v1.0.md", None),
    ("附 G0 纪要模板", "docs/decisions/G0纪要_2026-12-21_模板.md", None),
]
REAL_DIR = "docs/diag/_real"


def count_real():
    """`_real/` 里的 csv 份数与行数（不含表头）。"""
    d = ROOT / REAL_DIR
    files = sorted(p for p in d.glob("*.csv")) if d.is_dir() else []
    rows = 0
    for p in files:
        try:
            rows += max(sum(1 for _ in open(p, encoding="utf-8-sig")) - 1, 0)
        except OSError:
            pass
    return files, rows


def has_signature(path: Path):
    """找签字两字附近有没有代号或下划线。粗查，只为提示。"""
    text = path.read_text(encoding="utf-8", errors="ignore")
    return bool(re.search(r"(签字|签\s*名).{0,40}(AIP|OPS|老板|代签|____)", text))


def run_dates():
    r = subprocess.run([sys.executable, str(ROOT / "assets" / "check_commit_dates.py")],
                       capture_output=True, text=True)
    return r.returncode, (r.stdout or "").strip() + (r.stderr or "").strip()


def main():
    ap = argparse.ArgumentParser(description="G0 上会前体检")
    ap.add_argument("--strict", action="store_true", help="有红灯就 exit 1")
    a = ap.parse_args()

    red = 0
    print("== 一、五件套与附件 ==")
    for label, rel, need in ITEMS:
        p = ROOT / rel
        if not p.is_file():
            print(f"[红] {label}：缺文件 {rel}")
            red += 1
            continue
        size = p.stat().st_size
        note = ""
        if need and p.suffix == ".md":
            note = "，有签字栏" if has_signature(p) else "，**没找到签字栏**"
        print(f"[绿] {label}：{rel}（{size // 1024 or 1} KB{note}）")

    print("\n== 二、真数据 ==")
    files, rows = count_real()
    if not files:
        print(f"[红] {REAL_DIR}/ 没有 csv。本店基线为空，只有外部参照（DEC-20261215-001）")
        print("     基线按老板 12-15 指示取外部参照 40 分/件（区间 30–50），引用必写「外部参照」")
        red += 1
    else:
        print(f"[黄] {REAL_DIR}/ 有 {len(files)} 份 csv，共 {rows} 行不含表头")
        print("     先跑 de_recalc.py --brief 与 fill_baseline.py --dry，再判断能不能上会")

    print("\n== 三、交件日期 ===")
    code, out = run_dates()
    if code == 0:
        print("[绿] check_commit_dates.py 通过：12-18 / 12-20 没被写成「已定」")
    else:
        print("[红] 日期检查失败：")
        for line in out.splitlines():
            if line.strip():
                print("     " + line)
        red += 1

    print("\n== 四、口径一致性（降幅到底相对谁判）==")
    # 12-15 基线改用外部参照后，旧说法若还留着，会上会自相矛盾
    CONSIST = [
        ("docs/diag/G0结论一页纸_2026-12-21_v0.1.md", ["外部参照"]),
        ("docs/diag/G0一页纸_2026-12-21_打印版.html", ["外部参照"]),
        ("docs/diag/G1判定表_2027-01-08_模板.md", ["外部参照"]),
        ("docs/decisions/G0纪要_2026-12-21_模板.md", ["外部参照"]),
    ]
    # 旧日期也算旧说法：G1 已定 2027-01-08，2027-01-19 不得回流到上会材料
    STALE = ("不能进 G1 的降幅", "基线口径未定前不判", "26.1 分/件", "2027-01-19")
    for rel, need in CONSIST:
        p = Path(rel)
        if not p.is_file():
            print(f"[红] 缺文件：{rel}")
            red += 1
            continue
        txt = p.read_text(encoding="utf-8", errors="ignore")
        miss = [w for w in need if w not in txt]
        old = [w for w in STALE if w in txt]
        if miss or old:
            print(f"[红] {rel}：" + (f"缺关键词 {'、'.join(miss)}；" if miss else "")
                  + (f"还留着旧说法 {'、'.join(old)}" if old else ""))
            red += 1
        else:
            print(f"[绿] {rel}：写法一致（降幅相对外部参照）")

    print("\n== 五、门结论只能写哪一条 ==")
    if red:
        print("[结论] 有红灯：G0 写成「有条件通过（条件：真数据到位后重报基线）」或不通过。不许写「通过」。")
        print("       可批：范围、流程、目标值（目标以外部参照 40 → ≤24 分/件 计）；不批：降幅。")
        print("       降幅口径三处必须一致：G0 不批降幅；G1 判相对外部参照 40 分/件。")
    else:
        print("[结论] 材料与数据都到：可按一页纸 §二 报数，G0 可批范围与流程 + 基线。")
        print("       降幅仍不在 G0 判，留给 G1（2027-01-08，D30）。")

    return 1 if (a.strict and red) else 0


if __name__ == "__main__":
    sys.exit(main())
