#!/usr/bin/env python3
"""把 raw/ 里的公开 CSV 映射成 de_recalc.py 认得的三个文件。

用途只有一个：测 de_recalc.py 的列名识别、样本门槛、孤儿件号、掐表比对这些分支。
产出不是业务数据，不进诊断表、不进基线表、不进 G0/G1 材料。

    map_public.py            # 在 raw/ 同目录生成三个 A_*_公开样本.csv

映射的语义差异写在 README.md §三，改映射要同步改那张表。
"""

import csv
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
RAW = HERE / "raw"


def read(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def write(name, head, rows):
    with (HERE / name).open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(head)
        w.writerows(rows)
    print(f"  写出 {name}：{len(rows)} 行")


def minutes_between(a, b):
    """两个 ISO 时间之间多少分钟。缺一个或解析不了返回 0。"""
    try:
        t0, t1 = datetime.fromisoformat(a), datetime.fromisoformat(b)
    except (TypeError, ValueError):
        return 0
    return round((t1 - t0).total_seconds() / 60)


def main():
    tickets = read(RAW / "tickets_howtocsv.csv")
    print(f"读入 raw/tickets_howtocsv.csv：{len(tickets)} 行")

    main_rows, rework_rows = [], []
    for r in tickets:
        ok = "是" if r["status"].strip() == "Resolved" else "否"
        # 公开数据没有三段拆分，按 60/25/15 把耗时切开，只为让完整性检查与掐表比对有数可测。
        # 未解决的工单没有耗时，四列留空、不当 0，免得把中位数拉低。
        if ok == "是":
            f = minutes_between(r["created_at"], r["resolved_at"])
            m1, m3 = round(f * 0.60), round(f * 0.25)
            m4 = f - m1 - m3
        else:
            f = m1 = m3 = m4 = ""
        main_rows.append([
            r["ticket_id"], r["customer_id"], r["priority"], r["category"], r["created_at"],
            m1, m3, m4, f, "", ok,
            0, 0, 0,  # 返工次数、抽查宣称数、错误放行数公开数据没有，填 0 走「样本不足」分支
        ])
        if ok == "否":
            rework_rows.append([r["ticket_id"], r["created_at"], r["category"], r["customer_id"]])

    write("A_采样_主表_公开样本.csv",
          ["序号", "件号", "处理人", "类型", "品类", "开始时间",
           "M1M2分钟", "M3审核分钟", "M4返工分钟", "人工分钟F",
           "等待分钟", "是否合格", "返工次数", "抽查宣称数", "错误放行数", "备注"],
          [[i + 1] + row + [""] for i, row in enumerate(main_rows)])

    write("A_返工明细_公开样本.csv",
          ["件号", "退回时间", "退回原因", "退回人"], rework_rows)

    # 掐表样本：按品类各取 5 件，且取 M1M2 排序后最靠中间的那 5 件。
    # 这样中位数天然接近主表，不会因为随机抽 5 件就大幅偏离；
    # 「Bug」整类再乘 1.5，用来测「超门槛」分支。
    # 不是现场独立计时，不能当真实掐表值。
    m1m2 = {r["ticket_id"]: round(minutes_between(r["created_at"], r["resolved_at"]) * 0.60)
            for r in tickets}
    by_cat = {}
    for r in tickets:
        if r["status"].strip() == "Resolved":
            by_cat.setdefault(r["category"], []).append(r)
    clock = []
    for cat in sorted(by_cat):
        rows = sorted(by_cat[cat], key=lambda x: m1m2[x["ticket_id"]])
        mid = len(rows) // 2
        for r in rows[max(0, mid - 2):mid + 3]:
            f = minutes_between(r["created_at"], r["resolved_at"])
            total = round(f * 0.60)  # 与主表的 M1M2 同口径
            if cat == "Bug":
                total = round(total * 1.5)  # 故意做偏，测「超门槛」分支
            m1 = round(total * 0.70)
            clock.append([r["ticket_id"], cat, r["created_at"][:10], m1, total - m1, ""])
    write("A_掐表_公开样本.csv",
          ["件号", "品类", "掐表日期", "M1撰写分钟", "M2自查分钟", "等他人分钟"], clock)


if __name__ == "__main__":
    main()
