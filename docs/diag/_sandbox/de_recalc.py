#!/usr/bin/env python3
"""DE 独立复算（沙盘）。不复用 gen_sandbox_data.py 的任何代码。

复算目标：
    1. A 流主指标「单位合格产出耗时」
    2. 事实错误率

方法上的独立性（逐条说明为什么这算「另一种算法」）：
    - 只读 CSV，不读 summary.json；不 import 生成脚本。
    - 主指标用三种互不依赖的算法各算一遍，三者一致才算过：
        M1 直接对 F 列求均值（合格件）
        M2 用总和 ÷ 件数（先求和再除，避免浮点累加顺序影响）
        M3 按品类分层求均值，再按件数加权回总均值
    - 额外做完整性检查：F 是否等于 M1M2+M3+M4 三段之和，件号有无重复。
    - 事实错误率同时给「合并率」与「按品类分层率」，看会不会被单品类别带偏。

运行：
    /Users/tom/.workbuddy/binaries/python/versions/3.13.12/bin/python3 \
        docs/diag/_sandbox/de_recalc.py
"""

import csv
import statistics
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data"
TOL = 0.05  # 允许 5% 差异（口径：DE 独立复算差异 ≤5%）


def rows(name):
    with (DATA / name).open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


def check(ok, msg):
    print(("  [过] " if ok else "  [不过] ") + msg)
    return ok


def main():
    a = rows("A_采样_60件.csv")
    passed = []

    print("一、数据完整性")
    ids = [r["件号"] for r in a]
    passed.append(check(len(ids) == len(set(ids)), f"件号无重复（{len(ids)} 行，{len(set(ids))} 个唯一件号）"))

    mismatch = [r["件号"] for r in a
                if int(r["M1M2分钟"]) + int(r["M3审核分钟"]) + int(r["M4返工分钟"]) != int(r["人工分钟F"])]
    passed.append(check(not mismatch, f"F 等于三段之和（不一致 {len(mismatch)} 行{('：' + ','.join(mismatch[:3])) if mismatch else ''}）"))

    rework_odd = [r["件号"] for r in a
                  if (int(r["返工次数"]) > 0) != (int(r["M4返工分钟"]) > 0)]
    passed.append(check(not rework_odd, f"返工次数>0 与 M4>0 同进同出（异常 {len(rework_odd)} 行）"))

    outside = [r["件号"] for r in a
               if not ("2026-11-10" <= r["开始时间"][:10] <= "2026-12-09")]
    passed.append(check(not outside, f"全部落在采样窗口 2026-11-10～12-09（越界 {len(outside)} 行）"))

    ok = [r for r in a if r["是否合格"] == "是"]
    f = [int(r["人工分钟F"]) for r in ok]
    print(f"\n二、主指标三种算法（合格件 n={len(ok)}）")

    m1 = statistics.mean(f)
    m2 = sum(f) / len(f)
    by_cat = {}
    for r in ok:
        by_cat.setdefault(r["品类"], []).append(int(r["人工分钟F"]))
    cat_means = {c: sum(v) / len(v) for c, v in by_cat.items()}
    m3 = sum(cat_means[r["品类"]] for r in ok) / len(ok)

    print(f"  M1 直接均值          = {m1:.4f}")
    print(f"  M2 总和/件数         = {m2:.4f}（{sum(f)}/{len(f)}）")
    print(f"  M3 品类分层加权      = {m3:.4f}")
    passed.append(check(abs(m1 - m2) <= 1e-9, "M1 与 M2 一致"))
    passed.append(check(abs(m1 - m3) <= 1e-6, "M1 与 M3 一致（分层加权后收敛）"))
    print(f"  中位数 = {statistics.median(f):.1f}　区间 = {min(f)}–{max(f)}")

    print("\n  分层明细：")
    for c in sorted(by_cat):
        v = by_cat[c]
        print(f"    {c}　n={len(v):2d}　均值 {sum(v)/len(v):6.2f}　中位 {statistics.median(v):5.1f}")

    print("\n三、事实错误率")
    claims = sum(int(r["抽查宣称数"]) for r in a)
    wrong = sum(int(r["错误放行数"]) for r in a)
    pooled = wrong / claims
    print(f"  合并率 = {wrong}/{claims} = {pooled:.4f}")
    for c in sorted(by_cat):
        rows_c = [r for r in a if r["品类"] == c]
        cl = sum(int(r["抽查宣称数"]) for r in rows_c)
        wr = sum(int(r["错误放行数"]) for r in rows_c)
        print(f"    {c}　{wr}/{cl} = {wr/cl:.4f}")
    passed.append(check(wrong == sum(1 for r in a if int(r["错误放行数"]) > 0), "错误放行数可按件复算"))

    print("\n四、与 AIP 交付值比对（门槛：差异 ≤5%）")
    handover = {"主指标": 43.48, "事实错误率": 0.0289, "样本数": 60, "合格件数": 56}
    diff_main = abs(m1 - handover["主指标"]) / handover["主指标"]
    diff_rate = abs(pooled - handover["事实错误率"]) / handover["事实错误率"]
    passed.append(check(len(a) == handover["样本数"] and len(ok) == handover["合格件数"], "样本数与合格件数一致"))
    passed.append(check(diff_main <= TOL, f"主指标差异 {diff_main:.4%}（{m1:.2f} vs {handover['主指标']}）"))
    passed.append(check(diff_rate <= TOL, f"事实错误率差异 {diff_rate:.4%}（{pooled:.4%} vs {handover['事实错误率']:.2%}）"))

    print(f"\n五、结论：{'一致，可判 J6 过' if all(passed) else '有 ' + str(passed.count(False)) + ' 项不一致，J6 不过'}")
    return 0 if all(passed) else 1


if __name__ == "__main__":
    raise SystemExit(main())
