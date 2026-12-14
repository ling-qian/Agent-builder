#!/usr/bin/env python3
"""把真数据回填补进 `assets/基线表_v1.0.xlsx` 的 A 表，另存为新文件（不改原件）。

没有真数据时也能用：给沙盘 CSV 也能跑，用来验流程。

用法：
    # 1) 先干跑：只打印会算出的数，不写文件
    /tmp/xlsxenv/bin/python docs/diag/_sandbox/fill_baseline.py 回填.csv --dry

    # 2) 真写：复制原件 → 填 A 表第 5 行起 → 存成新文件
    /tmp/xlsxenv/bin/python docs/diag/_sandbox/fill_baseline.py 回填.csv \
        --out assets/基线表_真数据_v1.0.xlsx

回填 CSV 要有的列（列名对上即可，顺序随意）：
    件号, 处理人, 开始时间, 验收通过时间, 人工分钟, 等待分钟, 是否合格, 返工次数,
    备注, 抽查宣称数, 错误放行数
「人工分钟」不含等待；缺这一列就填不进去（不替你估）。

纪律：
- 原件 `基线表_v1.0.xlsx` 永不改；只写 `--out` 指定的新文件。
- 行数超过 60 直接报错，不截断（截断就是把样本悄悄变小）。
- 件号重复、是否合格不是「是/否」、验收早于开始，全部报错退出。
- 需要 openpyxl。本机在 /tmp/xlsxenv 里；没有就 `pip3 install openpyxl`。

退出码：0 成功，1 数据有问题，2 环境/文件问题。
"""

import argparse
import csv
import shutil
import sys
from datetime import datetime
from pathlib import Path

FIRST_ROW = 5          # A 表数据从第 5 行开始
MAX_ROWS = 60          # 模板预留到第 64 行
COLS = {
    "件号": "B", "处理人": "C", "开始时间": "D", "验收通过时间": "E",
    "人工分钟": "F", "等待分钟": "G", "是否合格": "H", "返工次数": "I",
    "备注": "J", "抽查宣称数": "K", "错误放行数": "L",
}
ALIAS = {
    "件号": ("件号", "SKU", "sku", "件号 / SKU", "件号/SKU"),
    "处理人": ("处理人", "负责人"),
    "开始时间": ("开始时间", "开始"),
    "验收通过时间": ("验收通过时间", "验收时间", "结束时间"),
    "人工分钟": ("人工分钟", "人工分钟F", "人工分钟（不含等待）"),
    "等待分钟": ("等待分钟", "等待分钟G", "等待上游"),
    "是否合格": ("是否合格", "合格"),
    "返工次数": ("返工次数",),
    "备注": ("备注",),
    "抽查宣称数": ("抽查宣称数",),
    "错误放行数": ("错误放行数",),
}
TIMES = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M")


def pick(row, keys):
    for k in keys:
        for name in row:
            if name and name.strip() == k:
                return (row[name] or "").strip()
    return ""


def num(s, default=0.0):
    s = (s or "").strip()
    if not s:
        return default
    try:
        return float(s)
    except ValueError:
        return None


def parse_time(s):
    s = (s or "").strip()
    if not s:
        return None
    for f in TIMES:
        try:
            return datetime.strptime(s, f)
        except ValueError:
            continue
    return None


def load(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    recs, bad = [], []
    for i, r in enumerate(rows, 2):
        sid = pick(r, ALIAS["件号"])
        ok = pick(r, ALIAS["是否合格"])
        mins = num(pick(r, ALIAS["人工分钟"]))
        wait = num(pick(r, ALIAS["等待分钟"]), 0.0)
        rework = num(pick(r, ALIAS["返工次数"]), 0.0)
        t0 = parse_time(pick(r, ALIAS["开始时间"]))
        t1 = parse_time(pick(r, ALIAS["验收通过时间"]))
        if not sid:
            bad.append((i, "缺件号"))
            continue
        if ok not in ("是", "否"):
            bad.append((i, f"{sid} 是否合格只能是「是」或「否」，现在={ok or '空'}"))
            continue
        if mins is None or mins < 0:
            bad.append((i, f"{sid} 人工分钟缺或不是数字（{pick(r, ALIAS['人工分钟']) or '空'}）"))
            continue
        if t0 and t1 and t1 < t0:
            bad.append((i, f"{sid} 验收时间早于开始时间"))
            continue
        recs.append({
            "件号": sid,
            "处理人": pick(r, ALIAS["处理人"]),
            "开始时间": t0,
            "验收通过时间": t1,
            "人工分钟": mins,
            "等待分钟": wait,
            "是否合格": ok,
            "返工次数": int(rework),
            "备注": pick(r, ALIAS["备注"]),
            # 未取到就留 None（空单元格），不写 0：写 0 等于说「零错误」
            "抽查宣称数": int(num(pick(r, ALIAS["抽查宣称数"]), 0.0))
                           if pick(r, ALIAS["抽查宣称数"]) else None,
            "错误放行数": int(num(pick(r, ALIAS["错误放行数"]), 0.0))
                          if pick(r, ALIAS["错误放行数"]) else None,
        })
    seen, dup = set(), []
    for rc in recs:
        if rc["件号"] in seen:
            dup.append(rc["件号"])
        seen.add(rc["件号"])
    return recs, bad, dup


def stats(recs):
    n = len(recs)
    good = [r for r in recs if r["是否合格"] == "是"]
    mins = [r["人工分钟"] for r in good]
    stat = {
        "N2 样本数": n,
        "N3 合格件数": len(good),
        "N4 合格率": round(len(good) / n, 4) if n else "",
        "N5 单位合格产出耗时": round(sum(mins) / len(mins), 4) if mins else "",
        "N6 等待合计": round(sum(r["等待分钟"] for r in recs), 1),
        "N7 返工件数": sum(1 for r in recs if r["返工次数"] > 0),
        "N8 返工总次数": sum(r["返工次数"] for r in recs),
        "N9 抽查宣称数": sum(r["抽查宣称数"] or 0 for r in recs),
        "N10 错误放行数": sum(r["错误放行数"] or 0 for r in recs),
    }
    stat["N11 事实错误率"] = (round(stat["N10 错误放行数"] / stat["N9 抽查宣称数"], 4)
                          if stat["N9 抽查宣称数"] else "")
    return stat


def main():
    ap = argparse.ArgumentParser(description="真数据回填 A 表（另存新文件）")
    ap.add_argument("csv")
    ap.add_argument("--out", help="输出 xlsx；不给就只干跑")
    ap.add_argument("--template", default="assets/基线表_v1.0.xlsx")
    ap.add_argument("--dry", action="store_true", help="只打印统计，不写文件")
    a = ap.parse_args()

    src = Path(a.csv)
    if not src.is_file():
        print(f"[错] 找不到 {a.csv}")
        return 2
    tpl = Path(a.template)
    if not tpl.is_file():
        print(f"[错] 找不到模板 {a.template}（从 git 根运行）")
        return 2

    recs, bad, dup = load(src)
    if bad or dup:
        print(f"[错] {len(bad)} 行不合格 / {len(dup)} 个重复件号", file=sys.stderr)
        for i, why in bad[:20]:
            print(f"  L{i} {why}", file=sys.stderr)
        if dup:
            print("  重复：" + "、".join(sorted(set(dup))[:10]), file=sys.stderr)
        return 1
    if len(recs) == 0:
        print("[错] 没有可用行")
        return 1
    if len(recs) > MAX_ROWS:
        print(f"[错] {len(recs)} 行超过模板预留的 {MAX_ROWS} 行。先分批，或先改模板。")
        return 1

    st = stats(recs)
    for k, v in st.items():
        print(f"{k}: {v}")
    print(f"\n质量提示：返工件 {st['N7 返工件数']} / {len(recs)}，合格率 {st['N4 合格率']}")
    if a.dry or not a.out:
        print("\n干跑结束，未写文件。")
        return 0

    try:
        import openpyxl
    except ImportError:
        print("[错] 没有 openpyxl。用 /tmp/xlsxenv/bin/python 跑，或 pip3 install openpyxl")
        return 2

    out = Path(a.out)
    shutil.copyfile(tpl, out)
    wb = openpyxl.load_workbook(out)
    ws = wb["A_Listing上架质检"]
    for r in range(FIRST_ROW, FIRST_ROW + MAX_ROWS):   # 先清空模板里的旧数
        for col in COLS.values():
            ws[f"{col}{r}"] = None
    for n, rc in enumerate(recs):
        r = FIRST_ROW + n
        ws[f"A{r}"] = n + 1
        ws[f"B{r}"] = rc["件号"]
        ws[f"C{r}"] = rc["处理人"]
        ws[f"D{r}"] = rc["开始时间"].strftime("%Y-%m-%d %H:%M") if rc["开始时间"] else ""
        ws[f"E{r}"] = rc["验收通过时间"].strftime("%Y-%m-%d %H:%M") if rc["验收通过时间"] else ""
        ws[f"F{r}"] = rc["人工分钟"]
        ws[f"G{r}"] = rc["等待分钟"]
        ws[f"H{r}"] = rc["是否合格"]
        ws[f"I{r}"] = rc["返工次数"]
        ws[f"J{r}"] = rc["备注"]
        ws[f"K{r}"] = rc["抽查宣称数"]
        ws[f"L{r}"] = rc["错误放行数"]
    wb.save(out)
    print(f"\n已写出 {out}：A 表填 {len(recs)} 行（第 {FIRST_ROW}–{FIRST_ROW + len(recs) - 1} 行）。")
    print("打开后在 Excel / Numbers 里让公式重算一次，再核 N2–N11 是否等于上面这几个数。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
