#!/usr/bin/env python3
"""把规则校验结果预填成影子模式记录行，少手抄一遍。

一件一行，规则能算的列先填好：件号、命中条数、R-06 备注。
**人工才能填的列留空**：草稿档、改动字数占比、事实错误条数、人工分钟、等他人分钟、真问题数。

用法：
    PY=/Users/tom/.workbuddy/binaries/python/versions/3.13.12/bin/python3
    $PY assets/listingguard_min.py 当天件.csv --facts 事实.csv --json > /tmp/check.json
    $PY docs/diag/_shadow/prefill_records.py --check /tmp/check.json \
        --out docs/diag/_shadow/影子模式记录_2026-12-22.csv

可选 --meta 一张补充表（列名对上即可）：
    件号, 品类/类型, 草稿档, 改动字数占比, 事实错误条数, 人工分钟, 等他人分钟, 备注
给了就把这些列一起填上；没给的列留空。

「命中条数/真问题」写成 `N/?`：N 是规则报的条数，`?` 是真问题数——**只有人看过草稿才能填**，
脚本不替你判。R-06 的件按记录规矩写成 `0/0` 并在备注写 `R-06 不可判`。

退出码：0 成功，1 输入有问题，2 文件读不到。
"""

import argparse
import csv
import json
import sys
from pathlib import Path

HEAD = ["件号", "品类/类型", "草稿档", "改动字数占比", "事实错误条数",
        "命中条数/真问题", "人工分钟", "等他人分钟", "未授权动作", "备注"]
META_ALIAS = {
    "品类/类型": ("品类/类型", "品类", "类型"),
    "草稿档": ("草稿档", "档"),
    "改动字数占比": ("改动字数占比", "改动占比"),
    "事实错误条数": ("事实错误条数",),
    "人工分钟": ("人工分钟",),
    "等他人分钟": ("等他人分钟", "等他人"),
    "备注": ("备注",),
}


def pick(row, names):
    for n in names:
        for k in row:
            if k and k.strip() == n:
                return (row[k] or "").strip()
    return ""


def main():
    ap = argparse.ArgumentParser(description="预填影子模式记录")
    ap.add_argument("--check", required=True, help="listingguard --json 的输出")
    ap.add_argument("--meta", help="补充表（人工填的列）")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    try:
        data = json.loads(Path(a.check).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        print(f"[错] 读不了 {a.check}：{e}")
        return 2
    results = data.get("结果") or []
    if not results:
        print("[错] JSON 里没有「结果」")
        return 1

    meta = {}
    if a.meta:
        try:
            with open(a.meta, encoding="utf-8-sig", newline="") as f:
                for r in csv.DictReader(f):
                    sid = (r.get("件号") or "").strip()
                    if sid:
                        meta[sid] = r
        except OSError as e:
            print(f"[错] 读不了 {a.meta}：{e}")
            return 2

    rows, need, noid = [], [], []
    for i, it in enumerate(results, 1):
        sid = (it.get("件号") or "").strip()
        if not sid:
            noid.append(i)
            continue
        hits = [h for h in (it.get("命中") or []) if h.get("规则") != "R-06"]
        r06 = any(h.get("规则") == "R-06" for h in (it.get("命中") or []))
        m = meta.get(sid, {})
        note = pick(m, META_ALIAS["备注"])
        if r06:
            hitcell = "0/0"          # 记录规矩：R-06 件命中列写 0/0，不进采纳率分母
            extra = f"另有 {len(hits)} 条其他命中" if hits else ""
            note = "；".join(x for x in ("R-06 不可判", extra, note) if x)
        else:
            hitcell = f"{len(hits)}/?"
        row = {
            "件号": sid,
            "品类/类型": pick(m, META_ALIAS["品类/类型"]),
            "草稿档": pick(m, META_ALIAS["草稿档"]),
            "改动字数占比": pick(m, META_ALIAS["改动字数占比"]),
            "事实错误条数": pick(m, META_ALIAS["事实错误条数"]),
            "命中条数/真问题": hitcell,
            "人工分钟": pick(m, META_ALIAS["人工分钟"]),
            "等他人分钟": pick(m, META_ALIAS["等他人分钟"]),
            "未授权动作": "无",
            "备注": note,
        }
        rows.append(row)
        blanks = [k for k in ("草稿档", "人工分钟") if not row[k]]
        if blanks:
            need.append(sid)

    if noid:
        print(f"[错] 有 {len(noid)} 件没有件号（第 {noid[0]} 条起），回查源 CSV 是否漏了表头。",
              file=sys.stderr)
        return 1
    if not rows:
        print("[错] 没有可写行", file=sys.stderr)
        return 1

    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=HEAD)
        w.writeheader()
        w.writerows(rows)

    print(f"写出 {out}：{len(rows)} 行")
    hit_rows = sum(1 for r in rows if r["命中条数/真问题"] not in ("", "0/0"))
    r06_rows = sum(1 for r in rows if "R-06" in r["备注"])
    print(f"规则命中 {hit_rows} 件，R-06 不可判 {r06_rows} 件"
          + (f"（其中 {sum(1 for r in rows if '另有' in r['备注'])} 件 R-06 另有命中，看备注）"
             if any("另有" in r["备注"] for r in rows) else ""))
    if need:
        print(f"还要人填（草稿档 / 人工分钟）：{len(need)} 件，先填再跑 tally.py")
    print("「真问题数」是 `?` 的，人看过草稿再填；没填完 tally.py 会拒判准确率。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
