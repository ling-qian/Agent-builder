#!/usr/bin/env python3
"""沙盘数据生成器（仿真，非真实业务数据）

用途：在没有真实系统导出件的条件下，把 D05–D09 的整条链路跑一遍，
暴露流程与表格的问题。所有数字由本脚本以固定种子生成，重跑结果完全一致。

运行：
    /Users/tom/.workbuddy/binaries/python/versions/3.13.12/bin/python3 \
        docs/diag/_sandbox/gen_sandbox_data.py

产出（写到同目录 data/）：
    A_掐表_20件.csv       现场掐表原始记录
    A_采样_60件.csv       A 流基线采样（F 列由三段拼成，见下）
    A_返工明细_60件.csv   M4 返工的次数与时长明细
    C_采样_55件.csv       C 流异常处理采样
    C_付款抽查_10笔.csv   C-11/C-12 口头证据抽查
    summary.json          全部汇总值，供文档引用

F 列（人工分钟）的拼法，与诊断表 A §2.2.1 的替代口径一致：
    F = M1+M2（按品类取掐表中位数）+ M3 审核（含排队，偏高）+ M4 返工（次数 × 均值）
三段分开存在 CSV 里，便于看出偏差来自哪一段。
"""

import csv
import json
import random
import statistics
from datetime import date, timedelta
from pathlib import Path

SEED = 20261214
OUT = Path(__file__).resolve().parent / "data"

CATS = [
    ("HB", "家居", 26.0),   # (前缀, 品类, M1+M2 掐表中位数，分钟)
    ("PB", "宠物", 33.0),
    ("OB", "户外", 41.0),
    ("KB", "厨房", 29.0),
]
KINDS = [("新品", 0.50), ("改版", 0.35), ("政策复检", 0.15)]
PEOPLE = ["OPS-01", "OPS-02", "OPS-03"]
AP_PEOPLE = ["AP-01", "AP-02"]
WINDOW_START = date(2026, 11, 10)
WINDOW_END = date(2026, 12, 9)

M3_AUDIT = 10.0      # M3 审核（含等主管，偏高）
M4_PER_REWORK = 22.0  # M4 返工均值（偏低：大修被抹平）


def pick_kind(rng):
    x = rng.random()
    acc = 0.0
    for name, p in KINDS:
        acc += p
        if x <= acc:
            return name
    return KINDS[-1][0]


def iso(d):
    return d.strftime("%Y-%m-%d")


def write_csv(name, header, rows):
    OUT.mkdir(parents=True, exist_ok=True)
    p = OUT / name
    with p.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)
    return p


def main():
    rng = random.Random(SEED)
    summary = {}

    # ---------- 1. A 流现场掐表 20 件 ----------
    timed = []
    for i in range(20):
        prefix, cat, base = CATS[i % len(CATS)]
        m1 = max(8, round(rng.gauss(base * 0.72, 5)))
        m2 = max(3, round(rng.gauss(base * 0.28, 2)))
        wait = max(0, round(rng.gauss(5, 3)))
        day = WINDOW_START + timedelta(days=rng.randrange(0, 29))
        timed.append({
            "序号": i + 1,
            "件号": f"{prefix}-{rng.randrange(10,99)}-{rng.choice(['GN','BK','WH','RD'])}",
            "品类": cat,
            "掐表日期": iso(day),
            "M1撰写分钟": m1,
            "M2自查分钟": m2,
            "等他人分钟": wait,
            "是否含返工": "否" if i % 5 else "是",
        })

    by_cat = {}
    for prefix, cat, _ in CATS:
        vals = [r["M1撰写分钟"] + r["M2自查分钟"] for r in timed if r["品类"] == cat]
        by_cat[cat] = statistics.median(vals)

    summary["A_掐表"] = {
        "件数": len(timed),
        "M1M2中位数_按品类": by_cat,
        "M1M2中位数_合并": statistics.median(
            [r["M1撰写分钟"] + r["M2自查分钟"] for r in timed]),
        "M1M2最小": min(r["M1撰写分钟"] + r["M2自查分钟"] for r in timed),
        "M1M2最大": max(r["M1撰写分钟"] + r["M2自查分钟"] for r in timed),
        "等他人合计": sum(r["等他人分钟"] for r in timed),
    }

    write_csv("A_掐表_20件.csv", list(timed[0].keys()),
              [list(r.values()) for r in timed])

    # ---------- 2. A 流 60 件采样 ----------
    a_rows, rework_rows = [], []
    for i in range(60):
        prefix, cat, _ = CATS[i % len(CATS)]
        kind = pick_kind(rng)
        day = WINDOW_START + timedelta(days=int(i * 29 / 59))
        begin_h = rng.choice([9, 10, 11, 14, 15])
        begin = f"{iso(day)} {begin_h:02d}:{rng.choice(['05','20','35','50'])}"
        base_m1m2 = by_cat[cat] + rng.gauss(0, 3)
        m1m2 = max(10, round(base_m1m2))
        reworks = 0
        r = rng.random()
        if r < 0.18:
            reworks = 1
        elif r < 0.25:
            reworks = 2
        rework_min = sum(max(8, round(rng.gauss(M4_PER_REWORK, 10))) for _ in range(reworks))
        wait = max(0, round(rng.gauss(12, 9)))
        f_total = round(m1m2 + M3_AUDIT + rework_min)
        ok = "否" if reworks >= 2 else "是"
        claims = rng.choice([2, 3, 3, 4])
        wrong = 1 if (reworks > 0 and rng.random() < 0.22) else 0
        note = ""
        if kind == "政策复检":
            note = "平台规则更新后复检"
        elif reworks:
            note = "规格抄错" if wrong else "绝对化用语被驳回"
        elif rng.random() < 0.12:
            note = "创建→关闭上限值"
        a_rows.append({
            "_promo": "是" if date(2026, 11, 23) <= day <= date(2026, 12, 2) else "否",
            "序号": i + 1,
            "件号": f"{prefix}-{(i*7+13)%90+10}-{rng.choice(['GN','BK','WH','RD'])}",
            "处理人": PEOPLE[i % 3],
            "类型": kind,
            "品类": cat,
            "开始时间": begin,
            "M1M2分钟": m1m2,
            "M3审核分钟": round(M3_AUDIT),
            "M4返工分钟": rework_min,
            "人工分钟F": f_total,
            "等待分钟G": wait,
            "是否合格": ok,
            "返工次数": reworks,
            "抽查宣称数": claims,
            "错误放行数": wrong,
            "备注": note,
        })
        if reworks:
            rework_rows.append({
                "件号": a_rows[-1]["件号"],
                "返工次数": reworks,
                "原因": "规格抄错" if wrong else "绝对化用语",
                "原因码": "R-01" if wrong else "R-02",
                "返工合计分钟": rework_min,
                "单次分钟": round(rework_min / reworks, 1),
            })

    ok_rows = [r for r in a_rows if r["是否合格"] == "是"]
    f_vals = [r["人工分钟F"] for r in ok_rows]
    summary["A_采样"] = {
        "样本数": len(a_rows),
        "合格件数": len(ok_rows),
        "合格率": round(len(ok_rows) / len(a_rows), 4),
        "单位合格产出耗时_均值": round(statistics.mean(f_vals), 1),
        "单位合格产出耗时_中位数": round(statistics.median(f_vals), 1),
        "F最小": min(f_vals),
        "F最大": max(f_vals),
        "等待合计": sum(r["等待分钟G"] for r in a_rows),
        "返工件数": sum(1 for r in a_rows if r["返工次数"] > 0),
        "返工总次数": sum(r["返工次数"] for r in a_rows),
        "返工分钟合计": sum(r["M4返工分钟"] for r in a_rows),
        "抽查宣称数": sum(r["抽查宣称数"] for r in a_rows),
        "错误放行数": sum(r["错误放行数"] for r in a_rows),
        "事实错误率": round(sum(r["错误放行数"] for r in a_rows) /
                        sum(r["抽查宣称数"] for r in a_rows), 4),
        "新品件数": sum(1 for r in a_rows if r["类型"] == "新品"),
        "改版件数": sum(1 for r in a_rows if r["类型"] == "改版"),
        "复检件数": sum(1 for r in a_rows if r["类型"] == "政策复检"),
        "大促期件数": sum(1 for r in a_rows if r["_promo"] == "是"),
        "M1M2合计": sum(r["M1M2分钟"] for r in ok_rows),
        "M3合计": sum(r["M3审核分钟"] for r in ok_rows),
        "M4合计": sum(r["M4返工分钟"] for r in ok_rows),
    }
    for r in a_rows:
        r.pop("_promo")
    write_csv("A_采样_60件.csv", list(a_rows[0].keys()),
              [list(r.values()) for r in a_rows])
    write_csv("A_返工明细_60件.csv", list(rework_rows[0].keys()),
              [list(r.values()) for r in rework_rows])

    # ---------- 3. C 流 55 件采样 ----------
    c_types = [
        ("T1 运费未含在 PO", 0.20), ("T2 汇率差", 0.16), ("T3 分批到货数量差", 0.16),
        ("T4 单价与合同不符", 0.12), ("T5 发票号重复", 0.08),
        ("T6 税号或抬头错误", 0.10), ("T7 日期跨期", 0.08),
        ("T8 收货单未回传", 0.06), ("T9 供应商开票错误", 0.04),
    ]
    c_rows = []
    for i in range(55):
        x = rng.random()
        acc, ctype = 0.0, c_types[-1][0]
        for name, p in c_types:
            acc += p
            if x <= acc:
                ctype = name
                break
        day = WINDOW_START + timedelta(days=int(i * 29 / 54))
        # 小差异（T1/T2/T3）处理快；结构性错误（T4/T6/T9）慢
        fast = ctype.startswith(("T1", "T2", "T3"))
        minutes = round(rng.gauss(18 if fast else 44, 7))
        minutes = max(6, minutes)
        wait = max(0, round(rng.gauss(30 if not fast else 10, 12)))
        reworks = 1 if rng.random() < 0.22 else 0
        upgrade = "是" if (not fast and rng.random() < 0.25) else "否"
        wrong_pay = "是" if (upgrade == "否" and rng.random() < 0.02) else "否"
        ok = "否" if wrong_pay == "是" else "是"
        c_rows.append({
            "序号": i + 1,
            "单号": f"EXP-C-{i+1:03d}",
            "处理人": AP_PEOPLE[i % 2],
            "异常类型": ctype,
            "开始时间": f"{iso(day)} {rng.choice(['09','10','14','16'])}:{rng.choice(['10','30','45'])}",
            "人工分钟F": minutes,
            "等待分钟G": wait,
            "是否合格": ok,
            "返工次数": reworks,
            "是否升级": upgrade,
            "是否错误付款": wrong_pay,
            "备注": "上游未回传" if ctype.startswith("T8") else "",
        })

    ok_c = [r for r in c_rows if r["是否合格"] == "是"]
    summary["C_采样"] = {
        "样本数": len(c_rows),
        "合格件数": len(ok_c),
        "合格率": round(len(ok_c) / len(c_rows), 4),
        "单位合格产出耗时_均值": round(statistics.mean([r["人工分钟F"] for r in ok_c]), 1),
        "单位合格产出耗时_中位数": round(statistics.median([r["人工分钟F"] for r in ok_c]), 1),
        "等待合计": sum(r["等待分钟G"] for r in c_rows),
        "返工件数": sum(1 for r in c_rows if r["返工次数"] > 0),
        "升级件数": sum(1 for r in c_rows if r["是否升级"] == "是"),
        "错误付款件数": sum(1 for r in c_rows if r["是否错误付款"] == "是"),
        "按类型": {},
    }
    for name, _ in c_types:
        rows = [r for r in c_rows if r["异常类型"] == name]
        summary["C_采样"]["按类型"][name] = {
            "件数": len(rows),
            "中位分钟": round(statistics.median([r["人工分钟F"] for r in rows]), 1) if rows else None,
            "需升级": sum(1 for r in rows if r["是否升级"] == "是"),
        }
    write_csv("C_采样_55件.csv", list(c_rows[0].keys()),
              [list(r.values()) for r in c_rows])

    # ---------- 4. C 流付款抽查 10 笔（C-11/C-12 口头证据）----------
    pay = []
    for i in range(10):
        same = "是" if rng.random() < 0.2 else "否"
        pay.append({
            "序号": i + 1,
            "付款单号": f"PAY-{rng.randrange(10000,99999)}",
            "制单人": AP_PEOPLE[i % 2],
            "审批人": AP_PEOPLE[(i + 1) % 2] if same == "否" else AP_PEOPLE[i % 2],
            "是否同一人": same,
            "口头说明": "小金额，主管口头同意后我直接放了" if same == "是" else "",
        })
    summary["C_付款抽查"] = {
        "抽查笔数": 10,
        "同一人制单审批": sum(1 for r in pay if r["是否同一人"] == "是"),
    }
    write_csv("C_付款抽查_10笔.csv", list(pay[0].keys()),
              [list(r.values()) for r in pay])

    (OUT / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
