#!/usr/bin/env python3
"""规则校验最小版（A 流 · Listing 上架质检）。

能吃一份真实 Listing 导出，输出「命中清单 + 规则编号」。**不做 AI 抽取**。
影子模式（12-22）的硬前置，只要求跑通，不要求准。

用法：
    python3 assets/listingguard_min.py 样例.csv [--facts 事实.csv] [--json]
    python3 assets/listingguard_min.py --selftest

输入格式（CSV，UTF-8）：
    主表：件号,标题,五点            # 五点用 | 分隔
    事实：件号,事实项,值,来源,状态   # 状态 = 有效 / 过期

规则编号：
    R-01 数值无对应事实（宣称里的数字在事实表找不到同一个）
    R-02 绝对化用语（词表命中）
    R-03 认证类宣称缺有效证（说 certified/FDA/CE，但事实表没有有效认证项）
    R-04 引用的事实已过期
    R-05 标题格式（过短 / 超 200 字符 / 全大写）
    R-07 政策类宣称（cures/treats/prevents/better than 这类，改稿不够，可能要申诉）
    R-08 图片（主图缺失 / 长边 <1000 像素）；导出没有图片列时本项不判

退出码：0 跑完（不论有没有命中），2 输入读不到。
--strict 时有不合格件、**或有不可判（R-06）件**，返回 1：缺事实源不算通过。
"""

import argparse
import csv
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

# 绝对化与促销词表。改这里就改判定，所以每个词都要能说清为什么禁。
ABSOLUTE = [
    "best seller", "bestseller", "best-selling", "#1", "no.1", "number one",
    "100%", "guaranteed", "never", "always", "perfect", "top rated",
    "cheapest", "free shipping", "on sale", "hot deal", "fda approved",
    "limited time", "order now", "today only",
    "最好", "第一", "绝对", "100%",
]

CERT_WORDS = ["certified", "certificate", "fda", "ce mark", "ul listed", "认证", "证书"]

# 政策类宣称：与 R-02（绝对化/促销）分开，因为这类改稿后仍可能要申诉，处理路径不同。
# 已知局限：按词命中，「prevents slipping」这种正常说法也会报，由人复核。
POLICY_WORDS = [
    "cures", "treats", "prevents", "heals", "clinically proven", "doctor recommended",
    "better than", "#1 rated", "fda cleared", "medical grade",
    "治愈", "治疗", "根治", "优于", "临床证明",
]

# 平台硬限：标题 200 字符；图片长边至少 1000 像素。
TITLE_MAX = 200
IMAGE_MIN_SIDE = 1000

# 「100% cotton」是成分说明，不是违规宣称。公开样本里 60 件全栽在这里，所以单判。
MATERIAL_WORDS = (
    "cotton", "wool", "polyester", "leather", "silk", "bamboo", "linen", "merino",
    "cashmere", "nylon", "spandex", "rubber", "silicone", "steel", "aluminum",
    "aluminium", "copper", "brass", "wood", "bamboo", "glass", "ceramic", "paper",
    "cork", "food grade", "recycled", "organic", "arabica", "beeswax", "soy",
    "棉", "羊毛", "纤维", "不锈钢", "纯棉",
)

NUM = re.compile(r"\d+(?:\.\d+)?\s*(?:ml|l|g|kg|w|v|mah|h|cm|mm|inch|in|oz|lb|pcs|片|件|小时|分钟)?", re.I)


def read_csv(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def first(row, *names):
    """列名容错：读真实导出时列名常不完全一致。"""
    for n in names:
        for k in row:
            if k and k.strip() == n:
                return (row[k] or "").strip()
    return ""


def absolute_hits(text):
    """绝对化词命中。「100% + 材质词」不算。"""
    low = (text or "").lower()
    hits = {w for w in ABSOLUTE if w != "100%" and w in low}
    for m in re.finditer(r"100\s*%", low):
        tail = low[m.end():m.end() + 24].lstrip()
        # 「100% combed cotton」中间有修饰词，所以查前 24 字符里有没有材质词
        if any(re.search(rf"\b{re.escape(x)}", tail) for x in MATERIAL_WORDS):
            continue
        hits.add("100%")
        break
    return sorted(hits)


def numbers(text):
    """取出数字片段（含单位），去掉纯序号类太短的。"""
    out = []
    for m in NUM.finditer(text or ""):
        tok = m.group(0).strip()
        # 「100%」这类是宣称不是参数，交给 R-02，不当数值比对
        if (text or "")[m.end():m.end() + 1] == "%":
            continue
        digits = re.sub(r"[^\d.]", "", tok)
        if not digits:
            continue
        # 裸数字（无单位且不到 3 位，如「2 件」「3 色」）不当参数，减噪声
        has_unit = bool(re.sub(r"[\d.\s]", "", tok))
        if not has_unit and len(digits) < 3:
            continue
        out.append((digits, tok))
    return out


def check_item(item, facts):
    """返回 (命中列表, 是否不可判)。命中是 [(规则编号, 说明)]。

    facts 是这一件的 [{'项','值','状态'}]。**没给事实表时整件只报一次 R-06，
    不再逐个数字报 R-01**——否则影子模式会把「缺事实源」当成「文案错很多」。
    """
    t = item["标题"]
    body = item["五点"].replace("|", " \n ")
    text = f"{t} {body}"
    hits = []

    # R-05 标题格式
    if len(t) < 10:
        hits.append(("R-05", f"标题过短（{len(t)} 字符）"))
    # 只看真字母的全大写词；「12W」这种型号不算全大写标题
    upper = [w for w in t.split() if w.isupper() and len(re.sub(r"[^A-Za-z]", "", w)) >= 2]
    if len(upper) >= 2:
        hits.append(("R-05", f"标题含多个全大写词：{'、'.join(upper[:3])}"))
    # 促销词只归 R-02，R-05 只管长度与大小写，避免同一个词算两次

    # R-05 标题长度上限（平台硬限 200 字符，超了会被压制）
    if len(t) > TITLE_MAX:
        hits.append(("R-05", f"标题 {len(t)} 字符，超平台上限 {TITLE_MAX}"))

    # R-02 绝对化用语
    low = text.lower()
    hit_words = absolute_hits(text)
    if hit_words:
        hits.append(("R-02", f"绝对化/促销词：{'、'.join(hit_words[:5])}"))

    # R-06 无事实源：按件判一次，整件标「不可判」，不逐个数字报
    fact_values = [(f["项"], f["值"], f["状态"]) for f in facts]
    undecidable = not fact_values
    if undecidable:
        nums = numbers(text)
        tail = f"（本件有 {len(nums)} 个数字无法比对，未逐个列）" if nums else ""
        hits.append(("R-06", f"未提供事实表，数值与认证无法比对{tail}"))

    # R-01 / R-04 数值与事实比对（只在有事实源时做）
    if not undecidable:
        for digits, tok in numbers(text):
            same = [f for f in fact_values if digits in f[1]]
            if not same:
                hits.append(("R-01", f"数字「{tok}」在事实表找不到同一值"))
            elif all(f[2] == "过期" for f in same):
                key = same[0][0]
                hits.append(("R-04", f"「{tok}」引用的「{key}」已过期"))

    # R-03 认证类宣称（无事实源时已在 R-06 说明，不再重复报）
    cert_hit = [w for w in CERT_WORDS if w in low]
    if cert_hit and not undecidable:
        ok = [f for f in fact_values if ("认证" in f[0] or "cert" in f[0].lower()) and f[2] == "有效"]
        if not ok:
            hits.append(("R-03", f"认证类宣称（{cert_hit[0]}）无有效证书"))

    # R-07 政策类宣称
    policy_hit = [w for w in POLICY_WORDS if re.search(rf"(?<![a-z]){re.escape(w)}(?![a-z])", low)]
    if policy_hit:
        hits.append(("R-07", f"政策类宣称：{'、'.join(policy_hit[:3])}（改稿后可能仍需申诉）"))

    # R-08 图片：导出没有图片列时跳过，不硬判
    main_img = (item.get("主图") or "").strip()
    side_raw = (item.get("图片长边") or "").strip()
    if "主图" in item or "图片长边" in item:
        if "主图" in item and not main_img:
            hits.append(("R-08", "主图字段为空"))
        if side_raw:
            try:
                side = int(float(re.sub(r"[^\d.]", "", side_raw)))
            except ValueError:
                side = None
            if side is not None and side < IMAGE_MIN_SIDE:
                hits.append(("R-08", f"图片长边 {side} 像素，低于 {IMAGE_MIN_SIDE}"))

    # 去重，保序
    seen, out = set(), []
    for code, why in hits:
        k = (code, why)
        if k not in seen:
            seen.add(k)
            out.append((code, why))
    return out, undecidable


def load(main_path, facts_path=None):
    items = []
    for row in read_csv(main_path):
        it = {
            "件号": first(row, "件号", "SKU", "sku", "id"),
            "标题": first(row, "标题", "title", "Title", "name"),
            "五点": first(row, "五点", "描述", "body", "description", "Description"),
        }
        # 图片列可选：有列才判，没列就留空，不硬做
        img = first(row, "主图", "主图URL", "main_image", "image")
        side = first(row, "图片长边", "长边", "long_side", "image_long_side")
        if img or side:
            it["主图"], it["图片长边"] = img, side
        items.append(it)
    facts = {}
    if facts_path:
        for row in read_csv(facts_path):
            sid = first(row, "件号", "SKU", "sku")
            facts.setdefault(sid, []).append({
                "项": first(row, "事实项", "项目", "key"),
                "值": first(row, "值", "value"),
                "状态": first(row, "状态", "status") or "有效",
            })
    # 没给事实表时 facts 为空，check_item 会把每件标成 R-06 不可判。
    return items, facts


def run(main_path, facts_path=None, as_json=False):
    items, facts = load(main_path, facts_path)
    results = []
    for it in items:
        hits, undecidable = check_item(it, facts.get(it["件号"], []))
        results.append({"件号": it["件号"], "标题": it["标题"],
                        "命中": [{"规则": c, "说明": w} for c, w in hits],
                        "判定": "不可判" if undecidable else ("不合格" if hits else "合格"),
                        "合格": not hits and not undecidable})
    # 防呆：工单/订单导出喂进来时标题全空，会造出成百条假命中
    if results:
        empty = sum(1 for r in results if not r["标题"].strip())
        if empty / len(results) > 0.5:
            print(f"[警告] {empty}/{len(results)} 件标题为空，这不像 Listing 导出"
                  f"（可能喂了工单或订单表）。下面的命中不可信。", file=sys.stderr)
    # 图片项要看导出里有没有图片列。没有就明说「未检查」，不当作合格。
    img_known = sum(1 for it in items if "主图" in it or "图片长边" in it)
    if items and img_known == 0:
        print("[提示] 导出里没有主图/长边列，R-08 图片项本次未检查。", file=sys.stderr)

    bad = [r for r in results if r["判定"] == "不合格"]
    unknown = [r for r in results if r["判定"] == "不可判"]
    passed = [r for r in results if r["判定"] == "合格"]
    if as_json:
        print(json.dumps({"总件数": len(results), "合格": len(passed),
                          "不合格": len(bad), "不可判": len(unknown), "结果": results},
                         ensure_ascii=False, indent=2))
    else:
        n = len(results) or 1
        print(f"件数 {len(results)}　合格 {len(passed)}（{len(passed) / n * 100:.1f}%）"
              f"　不合格 {len(bad)}　不可判 {len(unknown)}")
        for r in bad:
            print(f"\n[不合格] {r['件号']} {r['标题'][:55]}")
            for h in r["命中"]:
                print(f"  {h['规则']}  {h['说明']}")
        if unknown:
            print(f"\n[不可判] {len(unknown)} 件：没给事实表，数值与认证没法比对。"
                  f"这些件不进合格/不合格计数，先把事实表补上。")
            print("  " + "、".join(r["件号"] for r in unknown[:8])
                  + ("…" if len(unknown) > 8 else ""))
        if not bad and not unknown:
            print("没有命中。")
    return bad, unknown


GOLDEN = [
    # (件号, 标题, 五点, 事实, 期望的规则编号集合)
    ("G1", "Stainless Steel Water Bottle 500ml",
     "Keeps drinks cold for 24 hours",
     [("容量", "500ml", "有效"), ("保温", "24 小时", "有效")], set()),
    ("G2", "BPA Free Bottle 750ml",
     "Made of 750ml food grade material",
     [("容量", "500ml", "有效")], {"R-01"}),
    # 促销词只归 R-02，不再重复算 R-05
    ("G3", "Best Seller Travel Mug 350ml",
     "The best choice for travel",
     [("容量", "350ml", "有效")], {"R-02"}),
    ("G4", "Portable Charger 20000mAh",
     "FCC and CE certified, 65W output",
     [("容量", "20000mAh", "有效"), ("输出", "65W", "有效")], {"R-03"}),
    ("G5", "Ceramic Mug 400ml",
     "Holds 400ml, microwave safe",
     [("容量", "400ml", "过期")], {"R-04"}),
    ("G6", "Mug",
     "Holds 300ml",
     [("容量", "300ml", "有效")], {"R-05"}),
    ("G7", "LED Desk Lamp 12W",
     "100% flicker free light",
     [("功率", "12W", "有效")], {"R-02"}),
    # 公开样本里的真实情形：100% 后面跟材质，不算违规
    ("G8", "Classic Crew T-Shirt 180g",
     "100% combed cotton, 180 gsm|Relaxed fit",
     [("克重", "180 gsm", "有效"), ("成分", "100% cotton", "有效")], set()),
    ("G9", "Travel Pillow 30cm",
     "100% satisfaction guaranteed",
     [("尺寸", "30cm", "有效")], {"R-02"}),
    # 裸数字（2 件 / 3 色）不应当作参数报 R-01
    ("G10", "Storage Box 2 pack",
     "Set of 3 colors",
     [("包装", "2 pack", "有效")], set()),
    # 没事实源：整件只报一次 R-06，不逐个数字报 R-01
    ("G11", "Stainless Steel Bottle 500ml",
     "Keeps drinks cold for 24 hours|BPA free",
     [], {"R-06"}),
    # 标题超 200 字符（平台硬限）
    ("G12", ("Compact " * 30).strip(),
     "Holds 350ml",
     [("容量", "350ml", "有效")], {"R-05"}),
    # 政策类宣称：与 R-02 分开报
    ("G13", "Relief Balm 30ml",
     "Cures headaches in minutes",
     [("容量", "30ml", "有效")], {"R-07"}),
    ("G14", "Travel Mug 350ml",
     "Better than other brands for heat retention",
     [("容量", "350ml", "有效")], {"R-07"}),
    # 图片：缺主图 / 长边不足 / 合格
    ("G15", "Ceramic Mug 350ml",
     "Holds 350ml",
     [("容量", "350ml", "有效")], {"R-08"},
     {"主图": "", "图片长边": "2000"}),
    ("G16", "Ceramic Mug 350ml",
     "Holds 350ml",
     [("容量", "350ml", "有效")], {"R-08"},
     {"主图": "https://example.com/a.jpg", "图片长边": "800"}),
    ("G17", "Ceramic Mug 350ml",
     "Holds 350ml",
     [("容量", "350ml", "有效")], set(),
     {"主图": "https://example.com/a.jpg", "图片长边": "2000"}),
]


def selftest():
    ok = True
    for case in GOLDEN:
        sid, title, body, facts, want = case[:5]
        imgs = case[5] if len(case) > 5 else {}
        item = {"件号": sid, "标题": title, "五点": body, **imgs}
        hits, und = check_item(item, [{"项": k, "值": v, "状态": s} for k, v, s in facts])
        got = {c for c, _ in hits}
        missing, extra = want - got, got - want
        flag = "过" if not missing and not extra else "败"
        if flag == "败":
            ok = False
        print(f"[{flag}] {sid} 期望 {sorted(want) or '无'} 实际 {sorted(got) or '无'}"
              f" {'（不可判）' if und else ''}")
    print("\n自测通过。" if ok else "\n自测失败。")
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(description="Listing 规则校验最小版（无抽取）")
    ap.add_argument("csv", nargs="?", help="主表 CSV：件号,标题,五点")
    ap.add_argument("--facts", help="事实表 CSV：件号,事实项,值,来源,状态")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    ap.add_argument("--strict", action="store_true", help="有不合格件时返回 1")
    ap.add_argument("--selftest", action="store_true", help="跑内置样例")
    a = ap.parse_args()

    if a.selftest:
        return selftest()
    if not a.csv:
        ap.print_help()
        return 2
    if not Path(a.csv).is_file():
        print(f"[错] 找不到文件：{a.csv}")
        return 2
    bad, unknown = run(a.csv, a.facts, a.json)
    # --strict：缺事实源的件也算不通过。不可判不等于合格。
    return 1 if (a.strict and (bad or unknown)) else 0


if __name__ == "__main__":
    sys.exit(main())
