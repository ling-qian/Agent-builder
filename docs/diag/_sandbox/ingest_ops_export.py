#!/usr/bin/env python3
"""把 OPS 的导出件拼成 `fill_baseline.py` 能吃的回填 CSV。

OPS 导出的列名不会和我们一致，这份脚本负责「认列名、合并、报缺」，不负责猜数。

用法：
    python3 docs/diag/_sandbox/ingest_ops_export.py 上架主表.xlsx 返工明细.xlsx \\
        --out docs/diag/_real/回填.csv

    # 先看认得哪几列、缺哪几列，不写文件
    python3 docs/diag/_sandbox/ingest_ops_export.py 主表.csv 明细.csv --dry

输入支持 .csv / .xlsx（xlsx 要 openpyxl，本机在 /tmp/xlsxenv/bin/python）。

输出的列（fill_baseline.py 要的那 11 列 + 「类型」备查）：
    件号, 处理人, 开始时间, 验收通过时间, 人工分钟, 等待分钟, 是否合格, 返工次数,
    类型, 备注, 抽查宣称数, 错误放行数

可选列（有就取，没就报一笔，不算错）：类型、抽查宣称数、错误放行数、再提交时间。
抽查数未取到时输出留空，不写 0（写 0 等于说「零错误」）。

三个硬规矩：
1. 「人工分钟」只用导出里的 创建时间 → 关闭时间，**是上限值**（含排队），备注里写明。
   导出没有这两个时间 → 直接报错，让你去要自记四列，不拿别的列凑。
2. 「是否合格」「件号」缺列 → 报错。这两个字段没有替代口径。
3. 同一意思的列出现两个（例如既有「退回原因」又有「原因码」）→ 报错，列出候选，让人定。

退出码：0 成功，1 数据/列名有问题，2 环境问题。
"""

import argparse
import csv
import sys
from datetime import datetime
from pathlib import Path

# 列名别名：左边是我们要的字段，右边是认得的写法（比较时去掉空格、转小写）
ALIAS = {
    "件号": ("件号", "sku", "sku号", "商品编码", "产品编码", "itemid", "seller sku", "msku"),
    "处理人": ("处理人", "负责人", "运营", "sku负责人", "上架人"),
    "创建时间": ("创建时间", "建立时间", "createdat", "建档时间", "开始时间"),
    "提交时间": ("提交时间", "提交审核时间", "送审时间", "submittedat"),
    "关闭时间": ("关闭时间", "完结时间", "审核完成时间", "审核通过时间", "验收时间", "结束时间", "完成时间", "closedat"),
    "是否合格": ("是否合格", "合格", "审核结果", "结果", "通过状态"),
    "品类": ("品类", "类目", "category"),
    "类型": ("类型", "上架类型", "款式类型", "款式", "业务类型", "type"),
    "抽查宣称数": ("抽查宣称数", "宣称数", "抽查数", "抽检数", "抽查宣称条数"),
    "错误放行数": ("错误放行数", "错误数", "误放数", "错误条数"),
    "再提交时间": ("再提交时间", "重新提交时间", "再次提交时间", "resubmittedat"),
    "退回时间": ("退回时间", "驳回时间", "退回日期", "驳回日期", "rejectedat"),
    "退回原因": ("退回原因", "驳回原因", "原因", "原因码", "reason"),
    "退回人": ("退回人", "驳回人", "审核人", "reviewer"),
}
# 有则取、无则不报错的列（`_real/README.md` §二 里叫「更好」「按实际」的那几个）
MAIN_OPT = ("类型", "抽查宣称数", "错误放行数")
REWORK_OPT = ("再提交时间",)
TIMES = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M:%S",
         "%Y/%m/%d %H:%M", "%Y-%m-%d", "%Y/%m/%d")
OK_YES = ("是", "合格", "通过", "pass", "ok", "y", "1")
OK_NO = ("否", "不合格", "退回", "驳回", "fail", "ng", "n", "0")


def norm(s):
    return "".join((s or "").split()).lower()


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


def read_rows(path):
    """读 csv 或 xlsx，返回 (列名列表, 行字典列表)。"""
    p = Path(path)
    if p.suffix.lower() == ".csv":
        with open(p, encoding="utf-8-sig", newline="") as f:
            rd = csv.DictReader(f)
            return list(rd.fieldnames or []), list(rd)
    if p.suffix.lower() in (".xlsx", ".xlsm"):
        try:
            import openpyxl
        except ImportError:
            print("[错] 读 xlsx 要 openpyxl。用 /tmp/xlsxenv/bin/python 跑，或改导成 csv", file=sys.stderr)
            raise SystemExit(2)
        wb = openpyxl.load_workbook(p, data_only=True, read_only=True)
        ws = wb[wb.sheetnames[0]]
        it = ws.iter_rows(values_only=True)
        head = [str(c).strip() if c is not None else "" for c in next(it)]
        rows = []
        for vals in it:
            if all(v is None or str(v).strip() == "" for v in vals):
                continue
            rows.append({head[i]: ("" if v is None else str(v).strip())
                         for i, v in enumerate(vals) if i < len(head)})
        return head, rows
    print(f"[错] 不认的文件类型：{p.suffix}（只支持 .csv / .xlsx）", file=sys.stderr)
    raise SystemExit(2)


def map_columns(head, need, where):
    """把导出列名映到我们要的字段。返回 (映射, 问题列表)。"""
    idx = {norm(h): h for h in head if h}
    mapping, problems = {}, []
    for field in need:
        hits = [idx[a] for a in ALIAS[field] if norm(a) in idx]
        # 去重：同一个导出列不重复算
        hits = list(dict.fromkeys(hits))
        if len(hits) == 1:
            mapping[field] = hits[0]
        elif len(hits) == 0:
            problems.append(f"{where}：缺「{field}」列（认得的写法：{'、'.join(ALIAS[field][:4])}…）")
        else:
            problems.append(f"{where}：「{field}」有 {len(hits)} 个候选列 —— {'、'.join(hits)}，请只留一个")
    return mapping, problems


def get(row, mapping, field):
    col = mapping.get(field)
    return (row.get(col) or "").strip() if col else ""


def main():
    ap = argparse.ArgumentParser(description="OPS 导出 → 回填 CSV")
    ap.add_argument("main_export", help="上架主表")
    ap.add_argument("rework_export", help="返工明细")
    ap.add_argument("--out", help="输出回填 CSV；不给就只检查列名")
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()

    for f in (a.main_export, a.rework_export):
        if not Path(f).is_file():
            print(f"[错] 找不到 {f}")
            return 2

    m_head, m_rows = read_rows(a.main_export)
    r_head, r_rows = read_rows(a.rework_export)

    m_map, m_bad = map_columns(m_head, ("件号", "是否合格", "创建时间", "关闭时间", "处理人", "品类"),
                              "主表")
    r_map, r_bad = map_columns(r_head, ("件号", "退回时间", "退回原因", "退回人"), "返工明细")
    problems = m_bad + r_bad

    # 可选列：有就取，没就记一笔，不算错
    m_opt, m_opt_miss = map_columns(m_head, MAIN_OPT, "主表")
    r_opt, r_opt_miss = map_columns(r_head, REWORK_OPT, "返工明细")
    m_map.update({k: v for k, v in m_opt.items() if k not in m_map})
    r_map.update({k: v for k, v in r_opt.items() if k not in r_map})
    missing_opt = [p.split("：缺「")[1].split("」")[0] for p in m_opt_miss + r_opt_miss]

    print("== 认到的列 ==")
    for f, c in list(m_map.items()):
        print(f"  主表    {f:<6} ← {c}")
    for f, c in list(r_map.items()):
        print(f"  返工明细 {f:<6} ← {c}")

    if missing_opt:
        print("\n== 可选列未取到（不算错）==")
        print("  " + "、".join(missing_opt))
        if "抽查宣称数" in missing_opt or "错误放行数" in missing_opt:
            print("  注：抽查两列未取到时，基线表 K/L 留空，N11 事实错误率写「测不到」，不当 0。")

    if problems:
        print("\n== 缺列 / 有歧义 ==")
        for p in problems:
            print(f"  {p}")
        print("\n没有替代口径的三个字段：件号、是否合格、创建时间+关闭时间。")
        print("缺它们就回一句给 OPS 要这三样，不要用别的列凑。")
        return 1

    # 返工次数按件号数
    rework = {}
    bad_rows = []
    for i, r in enumerate(r_rows, 2):
        sid = get(r, r_map, "件号")
        if not sid:
            bad_rows.append((i, "明细缺件号"))
            continue
        rework.setdefault(sid, []).append(r)

    out, used = [], 0
    for i, r in enumerate(m_rows, 2):
        sid = get(r, m_map, "件号")
        if not sid:
            bad_rows.append((i, "主表缺件号"))
            continue
        ok_raw = norm(get(r, m_map, "是否合格"))
        if ok_raw in [norm(x) for x in OK_YES]:
            ok = "是"
        elif ok_raw in [norm(x) for x in OK_NO]:
            ok = "否"
        else:
            bad_rows.append((i, f"{sid} 是否合格认不出：{ok_raw or '空'}"))
            continue
        t0 = parse_time(get(r, m_map, "创建时间"))
        t1 = parse_time(get(r, m_map, "关闭时间"))
        if not t0 or not t1:
            bad_rows.append((i, f"{sid} 创建/关闭时间缺一个：{t0} / {t1}"))
            continue
        if t1 < t0:
            bad_rows.append((i, f"{sid} 关闭时间早于创建时间"))
            continue
        mins = round((t1 - t0).total_seconds() / 60, 1)
        cnt = len(rework.get(sid, []))
        note = "系统导出；人工分钟=创建→关闭上限值（含排队，未扣等待）"
        claim = get(r, m_map, "抽查宣称数")
        wrong = get(r, m_map, "错误放行数")
        if not claim and not wrong:
            note += "；抽查数未取到"
        out.append({
            "件号": sid,
            "处理人": get(r, m_map, "处理人"),
            "开始时间": t0.strftime("%Y-%m-%d %H:%M"),
            "验收通过时间": t1.strftime("%Y-%m-%d %H:%M"),
            "人工分钟": mins,
            "等待分钟": 0,
            "是否合格": ok,
            "返工次数": cnt,
            "类型": get(r, m_map, "类型"),
            "备注": note,
            "抽查宣称数": claim,
            "错误放行数": wrong,
        })
        used += 1

    if bad_rows:
        print(f"\n[错] {len(bad_rows)} 行有问题，先看前 10 行：")
        for i, why in bad_rows[:10]:
            print(f"  L{i} {why}")
        return 1
    if not out:
        print("[错] 主表没有可用行")
        return 1

    print(f"\n== 结果 == 主表 {len(m_rows)} 行 → 可用 {used} 行；返工明细 {len(r_rows)} 行，"
          f"涉及 {len(rework)} 个件号")
    print("   人工分钟是上限值（创建→关闭，含排队）。要拆 M1/M2 得靠自记四列，导出拆不出来。")
    hot = sorted((x for x in out if x["返工次数"] > 0),
                 key=lambda x: -x["返工次数"])[:5]
    if hot:
        print("   返工最多：" + "，".join("%s 退 %d 次" % (x["件号"], x["返工次数"]) for x in hot))
    else:
        print("   返工最多：无（主表件号在返工明细里一条也没出现）")

    if a.dry or not a.out:
        print("\n未写文件。")
        return 0

    dst = Path(a.out)
    dst.parent.mkdir(parents=True, exist_ok=True)
    with open(dst, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0].keys()))
        w.writeheader()
        w.writerows(out)
    print(f"\n已写出 {dst}（{len(out)} 行）。下一步：")
    print(f"  /tmp/xlsxenv/bin/python docs/diag/_sandbox/fill_baseline.py {dst} --dry")
    return 0


if __name__ == "__main__":
    sys.exit(main())
