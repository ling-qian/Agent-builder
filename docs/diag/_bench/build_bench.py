#!/usr/bin/env python3
"""把公开跨境店铺商品表做成 A 流行业基准数据（60 件），供 de_recalc.py 复算。

两种性质分开写清：
- 标题、描述、品类：真实公开数据（WooCommerce / Shopify 示例店铺，CC0）。
- 工时：假设参数（PARAMS），公开数据没有工时，必须由现场实测替换。

    build_bench.py     # 生成 A_采样_主表_行业基准.csv 等三份
"""

import csv
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
RAW = HERE / "raw"

# 工时参数：假设值，不是公开数据。改这里，三份产出一起变。
PARAMS = {
    "撰写分钟": 18,  # 写标题 + 五点描述 + 属性（统一值，不随文案长短变）
    "自查分钟": 4,   # 对照规格书核数值
    "审核分钟": 10,  # 主管看一遍，含排队
    "返工分钟": 22,  # 每次退回后的重做
}

PROMO = ("best ", "free shipping", "on sale", "hot deal", "cheapest", "guaranteed")


def read(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def strip_tags(html):
    return re.sub(r"<[^>]+>", " ", html or "").strip()


def rules(title, body):
    """上架质检规则。返回命中的规则名，空表示通过。"""
    t, b = (title or "").strip(), strip_tags(body)
    hits = []
    if len(t) < 10:
        hits.append("标题过短")
    if sum(1 for w in t.split() if w.isupper() and len(w) > 1) >= 2:
        hits.append("标题全大写")
    if len(b) < 120:
        hits.append("描述信息不足")
    if any(p in f"{t} {b}".lower() for p in PROMO):
        hits.append("含促销词")
    return hits


def woo_listings():
    """每个 SKU 算一件；变体沿用母体的品类与描述。"""
    rows = read(RAW / "woocommerce_products.csv")
    out, cat, desc = [], "未分类", ""
    for r in rows:
        if r["Type"] == "variable":
            cat = (r["Categories"] or "").split(">")[-1].strip() or "未分类"
            desc = r["Description"]
        if not r["SKU"].strip():
            continue
        out.append((r["SKU"], r["Name"], desc if r["Type"] != "variable" else r["Description"], cat))
    return out


def shopify_listings():
    """每个变体 SKU 算一件；标题与描述按 Handle 向下补。"""
    rows = read(RAW / "shopify_products.csv")
    out, title, body, typ = [], "", "", "未分类"
    for r in rows:
        if r["Title"].strip():
            title, body, typ = r["Title"], r["Body (HTML)"], r["Type"].strip() or "未分类"
        sku = r["Variant SKU"].strip() or r["Handle"]
        out.append((sku, title, body, typ))
    return out


def main():
    items = woo_listings() + shopify_listings()
    print(f"母体 listing：WooCommerce + Shopify 共 {len(items)} 件")

    main_rows, rework_rows, clock_rows, picked = [], [], [], {}
    for i, (sid, title, body, cat) in enumerate(items, 1):
        pickle = f"BENCH-{i:04d}"
        hits = rules(title, body)
        ok = "否" if hits else "是"
        rework = 1 if hits else 0
        # 每件工时都取同一个假设值，不按文案长短微调：
        # 公开数据里没有工时，任何「按字数折算」都是编出来的精度。
        m1, m2 = PARAMS["撰写分钟"], PARAMS["自查分钟"]
        m3, m4 = PARAMS["审核分钟"], rework * PARAMS["返工分钟"]
        f = m1 + m2 + m3 + m4
        main_rows.append([i, pickle, "shopsample", "新品", cat, "",
                          m1 + m2, m3, m4, f, "", ok, rework, 0, 0, ""])
        if hits:
            rework_rows.append([pickle, "", hits[0], "QA"])
        # 掐表取 20 件，按品类轮流取，避免全落在一个品类
        picked.setdefault(cat, 0)
        if len(clock_rows) < 20 and picked[cat] < 3:
            picked[cat] += 1
            clock_rows.append([pickle, cat, "2026-12-13", m1, m2, ""])

    write("A_采样_主表_行业基准.csv",
          ["序号", "件号", "处理人", "类型", "品类", "开始时间",
           "M1M2分钟", "M3审核分钟", "M4返工分钟", "人工分钟F",
           "等待分钟", "是否合格", "返工次数", "抽查宣称数", "错误放行数", "备注"],
          main_rows)
    write("A_返工明细_行业基准.csv",
          ["件号", "退回时间", "退回原因", "退回人"], rework_rows)
    write("A_掐表_行业基准.csv",
          ["件号", "品类", "掐表日期", "M1撰写分钟", "M2自查分钟", "等他人分钟"], clock_rows)

    bad = len(rework_rows)
    print(f"规则判定：合格 {len(items) - bad}，不合格 {bad}，合格率 {(len(items) - bad) / len(items):.1%}")


def write(name, head, rows):
    with (HERE / name).open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(head)
        w.writerows(rows)
    print(f"  写出 {name}：{len(rows)} 行")


if __name__ == "__main__":
    main()
