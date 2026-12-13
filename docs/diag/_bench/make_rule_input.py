#!/usr/bin/env python3
"""把 _bench/raw 的公开商品表转成规则校验最小版的输入（件号,标题,五点）。

只做列名映射：Name/Title → 标题，Description/Body (HTML) → 五点（去标签、按句断行）。
不造工时、不造事实表。产出只用来验列名与误报形状，不算准确率。

    python3 _bench/make_rule_input.py     # 生成 listing_input_公开.csv
"""

import csv
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
RAW = HERE / "raw"
OUT = HERE / "listing_input_公开.csv"


def strip_tags(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html or "")).strip()


def split_points(body, limit=5):
    """按句号/换行切，取前 5 句当五点。切不出来就把整段放进第一点。"""
    parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+|\n+", body) if p.strip()]
    return parts[:limit] or [body]


def read(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def main():
    rows = []

    # WooCommerce：variable 母体带 Description，变体沿用
    desc, cat = "", ""
    for r in read(RAW / "woocommerce_products.csv"):
        if r["Type"] == "variable":
            desc, cat = r["Description"], (r["Categories"] or "").split(">")[-1].strip()
        if not r["SKU"].strip():
            continue
        rows.append((r["SKU"], r["Name"], desc if r["Type"] != "variable" else r["Description"]))

    # Shopify：标题与正文按 Handle 向下补
    title, body = "", ""
    for r in read(RAW / "shopify_products.csv"):
        if r["Title"].strip():
            title, body = r["Title"], r["Body (HTML)"]
        sku = r["Variant SKU"].strip() or r["Handle"]
        rows.append((sku, title, body))

    with OUT.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["件号", "标题", "五点"])
        for sku, t, b in rows:
            w.writerow([sku, (t or "").strip(), "|".join(split_points(strip_tags(b)))])

    print(f"写出 {OUT.name}：{len(rows)} 行")
    print("列名映射：Name/Title → 标题；Description/Body (HTML) → 五点（去标签、按句切 5 句）")


if __name__ == "__main__":
    main()
