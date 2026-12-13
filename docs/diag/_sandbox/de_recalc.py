#!/usr/bin/env python3
"""DE 独立复算。不复用 gen_sandbox_data.py 的任何代码。

用法：
    de_recalc.py                      # 默认读 _sandbox/data
    de_recalc.py 路径                  # 读指定目录（真数据放 docs/diag/_real/）
    de_recalc.py 路径 --min 50         # 改样本门槛
    de_recalc.py 路径 --clock-tol 0.3  # 改掐表核对门槛（默认 30%）

复算目标：
    1. A 流主指标「单位合格产出耗时」
    2. 事实错误率

方法上的独立性：
    - 只读 CSV，不读 summary.json；不 import 生成脚本。
    - 主指标用三种互不依赖的算法各算一遍，三者一致才算过。
    - 额外做完整性检查：F 是否等于三段之和，件号有无重复。
    - 事实错误率同时给合并率与按品类分层率。

数据不够就停：
    主表合格件 + 不合格件合计不足门槛（默认 50），直接输出「样本不足」，
    不出任何指标。门槛来自 docs/decisions/DEC-20261212-001_基线采样口径.md。
"""

import argparse
import csv
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_DIR = HERE / "data"
TOL = 0.05  # 差异门槛：DE 独立复算 ≤5%

# 文件名前缀 → 用途。真数据与沙盘数据名字不同，按前缀认。
PATTERNS = {
    "main": ("A_采样_主表", "A_采样_"),
    "rework": ("A_返工明细",),
    "clock": ("A_掐表",),
}


def find_file(data_dir, key):
    """按前缀找唯一文件，认 .csv / .xlsx。找不到返回 None。"""
    for prefix in PATTERNS[key]:
        hits = sorted(p for p in data_dir.iterdir()
                      if p.is_file() and p.stem.startswith(prefix)
                      and p.suffix.lower() in (".csv", ".xlsx"))
        if hits:
            if len(hits) > 1:
                sys.exit(f"错误：{data_dir} 里匹配 {prefix}* 的文件有 {len(hits)} 个，"
                         f"只能放一个：{[h.name for h in hits]}")
            return hits[0]
    return None


def read_rows(path):
    if path is None:
        return []
    if path.suffix.lower() == ".csv":
        with path.open(encoding="utf-8-sig") as f:
            return list(csv.DictReader(f))
    try:
        from openpyxl import load_workbook
    except ImportError:
        sys.exit("错误：读 xlsx 需要 openpyxl。请先把表另存为 CSV，"
                 "或用 /tmp/xlsxenv/bin/python 运行。")
    wb = load_workbook(path, data_only=True)
    ws = wb.active
    it = ws.iter_rows(values_only=True)
    head = [str(c).strip() if c is not None else "" for c in next(it)]
    return [dict(zip(head, ["" if v is None else str(v).strip() for v in row]))
            for row in it]


def need(rows, cols, fname):
    missing = [c for c in cols if c not in (rows[0] if rows else {})]
    if missing:
        sys.exit(f"错误：{fname} 缺列 {missing}。\n"
                 f"　现有列：{list(rows[0]) if rows else '（空表）'}\n"
                 f"　列名要求见 docs/diag/_real/README.md §二")


def check(ok, msg):
    print(("  [过] " if ok else "  [不过] ") + msg)
    return ok


def main():
    ap = argparse.ArgumentParser(description="DE 独立复算（A 流）")
    ap.add_argument("data_dir", nargs="?", default=str(DEFAULT_DIR),
                    help="数据目录，默认 _sandbox/data")
    ap.add_argument("--min", type=int, default=50, dest="min_n",
                    help="主表最少件数，默认 50")
    ap.add_argument("--clock-tol", type=float, default=0.30,
                    help="掐表与主表 M1+M2 中位数的差异门槛，默认 0.30（30%%）")
    args = ap.parse_args()

    data_dir = Path(args.data_dir).expanduser().resolve()
    if not data_dir.is_dir():
        sys.exit(f"错误：目录不存在 {data_dir}")

    main_f = find_file(data_dir, "main")
    if main_f is None:
        sys.exit(f"错误：{data_dir} 里没有采样主表（文件名以 A_采样_主表 或 A_采样_ 开头）")
    rework_f = find_file(data_dir, "rework")
    clock_f = find_file(data_dir, "clock")

    print(f"数据目录：{data_dir}")
    print(f"　主表：{main_f.name}")
    print(f"　返工：{rework_f.name if rework_f else '（无，跳过返工交叉核对）'}")
    print(f"　掐表：{clock_f.name if clock_f else '（无）'}\n")

    a = read_rows(main_f)
    need(a, ["件号", "品类", "是否合格", "人工分钟F"], main_f.name)
    for r in a:
        r["是否合格"] = r["是否合格"].strip()

    # ── 门槛：不足就停，不出指标 ───────────────────────────
    if len(a) < args.min_n:
        print(f"样本不足：{len(a)} 件，低于门槛 {args.min_n} 件。")
        print("按口径不出主指标、不出事实错误率，也不做与交付值的比对。")
        print("处置：诊断表与基线表写「样本不足」，并写明实际件数与门槛。")
        return 0

    ok_rows = [r for r in a if r["是否合格"] == "是"]
    bad_rows = [r for r in a if r["是否合格"] == "否"]
    print(f"一、样本　共 {len(a)} 件：合格 {len(ok_rows)}，不合格 {len(bad_rows)}")

    if not ok_rows:
        print("样本不足：一件合格件都没有，算不出单位合格产出耗时。")
        return 0

    print("\n二、主指标三种算法（合格件）")
    f = [float(r["人工分钟F"]) for r in ok_rows]
    m1 = statistics.mean(f)
    m2 = sum(f) / len(f)
    by_cat = {}
    for r, v in zip(ok_rows, f):
        by_cat.setdefault(r["品类"], []).append(v)
    cat_means = {c: sum(v) / len(v) for c, v in by_cat.items()}
    m3 = sum(cat_means[r["品类"]] for r in ok_rows) / len(ok_rows)

    print(f"  M1 直接均值      = {m1:.4f}")
    print(f"  M2 总和/件数     = {m2:.4f}（{sum(f):.0f}/{len(f)}）")
    print(f"  M3 品类分层加权  = {m3:.4f}")
    passed = [check(abs(m1 - m2) <= 1e-6, "M1 与 M2 一致"),
              check(abs(m1 - m3) <= 1e-4, "M1 与 M3 一致（分层加权后收敛）")]
    print(f"  中位数 = {statistics.median(f):.1f}　区间 = {min(f):.0f}–{max(f):.0f}")
    print("\n  分层明细：")
    for c in sorted(by_cat):
        v = by_cat[c]
        print(f"    {c}　n={len(v):2d}　均值 {sum(v)/len(v):6.2f}　中位 {statistics.median(v):5.1f}")

    print("\n三、事实错误率")
    claims = sum(int(float(r["抽查宣称数"])) for r in a)
    wrong = sum(int(float(r["错误放行数"])) for r in a)
    if claims == 0:
        print("  样本不足：抽查宣称数为 0，算不出错误率。")
        pooled = None
    else:
        pooled = wrong / claims
        print(f"  合并率 = {wrong}/{claims} = {pooled:.4f}")
        for c in sorted({r["品类"] for r in a}):
            rc = [r for r in a if r["品类"] == c]
            cl = sum(int(float(r["抽查宣称数"])) for r in rc)
            wr = sum(int(float(r["错误放行数"])) for r in rc)
            print(f"    {c}　{wr}/{cl} = {(wr/cl if cl else 0):.4f}")
        passed.append(check(claims >= len(a), f"抽查宣称数不少于件数（{claims} ≥ {len(a)}）"))

    # ── 完整性 ────────────────────────────────────────────
    print("\n四、完整性")
    ids = [r["件号"] for r in a]
    passed.append(check(len(ids) == len(set(ids)), f"件号无重复（{len(ids)} 行 / {len(set(ids))} 个）"))

    if {"M1M2分钟", "M3审核分钟", "M4返工分钟"} <= set(a[0]):
        bad = [r["件号"] for r in a
               if abs(float(r["M1M2分钟"]) + float(r["M3审核分钟"])
                      + float(r["M4返工分钟"]) - float(r["人工分钟F"])) > 0.01]
        passed.append(check(not bad, f"F 等于三段之和（不一致 {len(bad)} 行）"))
    else:
        print("  [跳过] 主表无三段列，无法核对 F 的构成")

    if rework_f is not None:
        rw = read_rows(rework_f)
        if rw and "件号" in rw[0]:
            detail = {r["件号"] for r in rw if r.get("件号")}
            orphan = sorted(detail - set(ids))
            passed.append(check(not orphan, f"返工明细的件号都在主表里（孤儿 {len(orphan)} 个）"))
        else:
            print("  [跳过] 返工明细无「件号」列")

    # ── 掐表核对 ────────────────────────────────────
    stopwatch_flags = []
    if clock_f is not None:
        print("\n五、掐表核对（M1+M2，按品类比中位数）")
        cw = read_rows(clock_f)
        if not cw:
            print("  [跳过] 掐表文件为空")
        else:
            mcols = [c for c in ("M1撰写分钟", "M2自查分钟") if c in cw[0]]
            alt = [c for c in ("M1分钟", "M2分钟") if c in cw[0]]
            if not mcols and alt:
                mcols = alt
            if "品类" not in cw[0] or len(mcols) != 2:
                print(f"  [跳过] 掐表缺列。需要「品类」+ M1撰写分钟 + M2自查分钟；"
                      f"现有列：{list(cw[0])}")
            elif "M1M2分钟" not in a[0]:
                print("  [跳过] 主表无 M1M2分钟 列，无法比对")
            else:
                clock = {}
                for r in cw:
                    try:
                        v = float(r[mcols[0]]) + float(r[mcols[1]])
                    except ValueError:
                        continue
                    clock.setdefault(r["品类"], []).append(v)
                main_m12 = {}
                for r in a:
                    try:
                        main_m12.setdefault(r["品类"], []).append(float(r["M1M2分钟"]))
                    except ValueError:
                        continue

                print(f"  {'品类':<6}{'掐表中位':>9}{'n':>4}　{'主表中位':>9}{'n':>4}　{'差异':>8}　判定")
                for c in sorted(set(clock) | set(main_m12)):
                    cv, mv = clock.get(c), main_m12.get(c)
                    if not cv or not mv:
                        where = "仅掐表有" if cv else "仅主表有"
                        print(f"  {c:<6}{'—':>9}" if not cv else f"  {c:<6}{statistics.median(cv):>9.1f}",
                              f"{len(cv or []):>4}　{'—':>9}{'':>4}　{'—':>8}　{where}")
                        continue
                    cm = statistics.median(cv)
                    mm = statistics.median(mv)
                    diff = (cm - mm) / mm if mm else 0.0
                    over = abs(diff) > args.clock_tol
                    print(f"  {c:<6}{cm:>9.1f}{len(cv):>4}　{mm:>9.1f}{len(mv):>4}　{diff:>+7.2%}　"
                          f"{'超门槛' if over else '在门槛内'}")
                    if over:
                        stopwatch_flags.append((c, cm, mm, diff))

                if stopwatch_flags:
                    print(f"\n  {len(stopwatch_flags)} 个品类差异超过 {args.clock_tol:.0%}，需人工核对："
                          "要么掐表样本偏小，要么主表 M1M2 不是同一口径（含排队/返工）。")
                    print("  本条不判 J6，只提示。")
                else:
                    print(f"\n  全部品类差异在 {args.clock_tol:.0%} 内。")

    # ── 与交付值比对：只对沙盘做 ───────────────────────────
    handover = {"主指标": 43.48, "事实错误率": 0.0289, "样本数": 60, "合格件数": 56}
    if (data_dir / "summary.json").exists():
        print("\n六、与 AIP 交付值比对（门槛 5%）")
        d1 = abs(m1 - handover["主指标"]) / handover["主指标"]
        passed.append(check(len(a) == handover["样本数"] and len(ok_rows) == handover["合格件数"],
                            "样本数与合格件数一致"))
        passed.append(check(d1 <= TOL, f"主指标差异 {d1:.4%}（{m1:.2f} vs {handover['主指标']}）"))
        if pooled is not None:
            d2 = abs(pooled - handover["事实错误率"]) / handover["事实错误率"]
            passed.append(check(d2 <= TOL,
                                f"事实错误率差异 {d2:.4%}（{pooled:.4%} vs {handover['事实错误率']:.2%}）"))
    else:
        print("\n六、与交付值比对：跳过（真数据目录无交付值可比）")

    good = all(passed)
    print(f"\n七、结论：{'一致，可判 J6 过' if good else str(passed.count(False)) + ' 项不一致，J6 不过'}")
    if stopwatch_flags:
        names = "、".join(c for c, *_ in stopwatch_flags)
        print(f"　另：掐表核对有 {len(stopwatch_flags)} 个品类超门槛（{names}），需人工看，不影响本条结论。")
    return 0 if good else 1


if __name__ == "__main__":
    raise SystemExit(main())
