#!/usr/bin/env python3
"""DE 独立复算 A 流主指标与事实错误率。不复用 gen_sandbox_data.py 的任何代码。

    de_recalc.py                      # 默认读 _sandbox/data
    de_recalc.py 路径                  # 读指定目录（真数据放 docs/diag/_real/）
    de_recalc.py 路径 --min 50         # 改样本门槛
    de_recalc.py 路径 --clock-tol 0.3  # 改掐表核对门槛（默认 30%）
    de_recalc.py 路径 --brief          # 只留件数、合格率、主指标；不印分层明细、不做掐表核对

独立性：只读数据文件，不读 summary.json，不 import 生成脚本；主指标两种算法互校
（直接均值与品类分层加权）。
取样不足门槛（默认 50 件，见 DEC-20261212-001）时只输出「样本不足」，不出指标。

结构：六个小节各一个 section_* 函数，按行序调用；check() 打印并记失败项；
任何一节缺列或缺文件只跳过本节，不中断其它节。
"""

import argparse
import csv
import statistics
import sys
from pathlib import Path

DEFAULT_DIR = Path(__file__).resolve().parent / "data"
TOL = 0.05  # 与交付值的差异门槛
HANDOVER = {"主指标": 43.48, "事实错误率": 0.0289, "样本数": 60, "合格件数": 56}
CLOCK_COLS = (("M1撰写分钟", "M2自查分钟"), ("M1分钟", "M2分钟"))

FAILED = []


def check(ok, msg):
    print(("  [过] " if ok else "  [不过] ") + msg)
    if not ok:
        FAILED.append(msg)


def skip(msg):
    print(f"  [跳过] {msg}")


def find_file(data_dir, *prefixes):
    """按前缀找唯一文件，认 csv 与 xlsx。前缀按顺序试，先具体的后宽的。

    同名多个（如主表 + 副表）算错，不猜。都没找到返回 None。
    """
    files = [p for p in data_dir.iterdir()
             if p.is_file() and p.suffix.lower() in (".csv", ".xlsx")]
    for prefix in prefixes:
        hits = sorted(p for p in files if p.stem.startswith(prefix))
        if hits:
            if len(hits) > 1:
                sys.exit(f"错误：{data_dir} 里匹配 {prefix}* 的文件有 {len(hits)} 个，"
                         f"只能放一个：{[h.name for h in hits]}")
            return hits[0]
    return None


def read_rows(path):
    if path.suffix.lower() == ".csv":
        with path.open(encoding="utf-8-sig") as f:
            return list(csv.DictReader(f))
    try:
        from openpyxl import load_workbook
    except ImportError:
        sys.exit("错误：读 xlsx 需要 openpyxl。请先把表另存为 CSV，"
                 "或用 /tmp/xlsxenv/bin/python 运行。")
    it = load_workbook(path, data_only=True).active.iter_rows(values_only=True)
    head = [str(c).strip() if c is not None else "" for c in next(it)]
    return [dict(zip(head, ["" if v is None else str(v).strip() for v in row]))
            for row in it]


def minutes_between(t0, t1):
    """两个时刻相差多少分钟；任一为空或格式不认就返回 None。"""
    fmts = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M:%S",
            "%Y/%m/%d %H:%M", "%Y-%m-%d", "%Y/%m/%d")
    import datetime as _dt

    def _p(s):
        s = (s or "").strip()
        for f in fmts:
            try:
                return _dt.datetime.strptime(s, f)
            except ValueError:
                continue
        return None

    a, b = _p(t0), _p(t1)
    if not a or not b:
        return None
    return (b - a).total_seconds() / 60


def require(rows, cols, fname):
    if rows and all(c in rows[0] for c in cols):
        return
    missing = [c for c in cols if c not in (rows[0] if rows else {})]
    sys.exit(f"错误：{fname} 缺列 {missing}。\n"
             f"　现有列：{list(rows[0]) if rows else '（空表）'}\n"
             f"　列名要求见 docs/diag/_real/README.md §二")


def sums_by_cat(rows, cols):
    """按品类把若干列的数值加总。非数字行跳过。"""
    out = {}
    for r in rows:
        try:
            v = sum(float(r[c]) for c in cols)
        except ValueError:
            continue
        out.setdefault(r["品类"], []).append(v)
    return out


def section_main(ok_rows, brief=False):
    """第二节：主指标两种算法。返回直接均值。brief 时不印分层明细。"""
    print("\n二、主指标两种算法（合格件）")
    f = [float(r["人工分钟F"]) for r in ok_rows]
    m1 = statistics.mean(f)
    by_cat = sums_by_cat(ok_rows, ("人工分钟F",))
    m3 = statistics.mean(statistics.mean(by_cat[r["品类"]]) for r in ok_rows)

    print(f"  M1 直接均值      = {m1:.4f}（{sum(f):.0f}/{len(f)}）")
    print(f"  M3 品类分层加权  = {m3:.4f}")
    check(abs(m1 - m3) <= 1e-4, "M1 与 M3 一致（分层加权后收敛）")
    print(f"  中位数 = {statistics.median(f):.1f}　区间 = {min(f):.0f}–{max(f):.0f}")
    if brief:
        if len(set(f)) == 1:
            print(f"\n  分层明细不印：每件都是 {f[0]:.0f} 分，标准差 0，分层后各类一样。")
        else:
            print("\n  分层明细不印（--brief）。")
        return m1

    print("\n  分层明细：")
    for c in sorted(by_cat):
        v = by_cat[c]
        print(f"    {c}　n={len(v):2d}　均值 {sum(v)/len(v):6.2f}　中位 {statistics.median(v):5.1f}")
    return m1


def section_errors(a):
    """第三节：事实错误率。返回合并率；抽查数为 0 时返回 None。"""
    print("\n三、事实错误率")
    claims = sum(int(float(r["抽查宣称数"])) for r in a)
    wrong = sum(int(float(r["错误放行数"])) for r in a)
    if claims == 0:
        print("  样本不足：抽查宣称数为 0，算不出错误率。")
        return None

    pooled = wrong / claims
    print(f"  合并率 = {wrong}/{claims} = {pooled:.4f}")
    for c in sorted({r["品类"] for r in a}):
        cl = sum(int(float(r["抽查宣称数"])) for r in a if r["品类"] == c)
        wr = sum(int(float(r["错误放行数"])) for r in a if r["品类"] == c)
        print(f"    {c}　{wr}/{cl} = {(wr / cl if cl else 0):.4f}")
    check(claims >= len(a), f"抽查宣称数不少于件数（{claims} ≥ {len(a)}）")
    return pooled


def section_integrity(a, rework_f):
    """第四节：数据自洽。"""
    print("\n四、完整性")
    ids = [r["件号"] for r in a]
    check(len(ids) == len(set(ids)), f"件号无重复（{len(ids)} 行 / {len(set(ids))} 个）")

    parts = ("M1M2分钟", "M3审核分钟", "M4返工分钟")
    if all(c in a[0] for c in parts):
        bad, blank = [], 0
        for r in a:
            try:
                total = sum(float(r[c]) for c in parts)
                f = float(r["人工分钟F"])
            except ValueError:
                blank += 1  # 空值或非数字，跳过，不当成 0
                continue
            if abs(total - f) > 0.01:
                bad.append(r["件号"])
        check(not bad, f"F 等于三段之和（不一致 {len(bad)} 行）")
        if blank:
            skip(f"{blank} 行的三段列或 F 为空值，未参与核对")
    else:
        skip("主表无三段列，无法核对 F 的构成")

    if rework_f is None:
        return
    rw = read_rows(rework_f)
    if not rw or "件号" not in rw[0]:
        skip("返工明细无「件号」列")
        return
    orphan = sorted({r["件号"] for r in rw if r.get("件号")} - set(ids))
    check(not orphan, f"返工明细的件号都在主表里（孤儿 {len(orphan)} 个）")


def section_clock(clock_f, rows, tol):
    """第五节：掐表 M1+M2 与主表 M1M2 的品类中位数比对。返回超门槛的品类名。"""
    print("\n五、掐表核对（M1+M2，按品类比中位数）")
    cw = read_rows(clock_f)
    pair = next((p for p in CLOCK_COLS
                 if cw and "品类" in cw[0] and all(c in cw[0] for c in p)), None)
    if pair is None:
        skip(f"掐表缺列。需要「品类」+ M1撰写分钟 + M2自查分钟；"
             f"现有列：{list(cw[0]) if cw else '（空表）'}")
        return []
    if "M1M2分钟" not in rows[0]:
        skip("主表无 M1M2分钟 列，无法比对")
        return []

    clock = sums_by_cat(cw, pair)
    main = sums_by_cat(rows, ("M1M2分钟",))
    print(f"  {'品类':<6}{'掐表中位':>9}{'n':>4}　{'主表中位':>9}{'n':>4}　{'差异':>8}　判定")

    over = []
    compared = 0
    for c in sorted(set(clock) | set(main)):
        cv, mv = clock.get(c), main.get(c)
        if not cv or not mv:
            mid = f"{statistics.median(cv or mv):>9.1f}"
            print(f"  {c:<6}{mid if cv else '—':>9}{len(cv or []):>4}　"
                  f"{mid if mv else '—':>9}{len(mv or []):>4}　{'—':>8}　"
                  f"{'仅掐表有' if cv else '仅主表有'}")
            continue
        cm, mm = statistics.median(cv), statistics.median(mv)
        diff = (cm - mm) / mm
        over_cat = abs(diff) > tol
        compared += 1
        print(f"  {c:<6}{cm:>9.1f}{len(cv):>4}　{mm:>9.1f}{len(mv):>4}　"
              f"{diff:>+7.2%}　{'超门槛' if over_cat else '在门槛内'}")
        if over_cat:
            over.append(c)

    if over:
        print(f"\n  {len(over)} 个品类差异超过 {tol:.0%}，需人工核对："
              "要么掐表样本偏小，要么主表 M1M2 不是同一口径（含排队/返工）。")
        print("  本条不判 J6，只提示。")
    elif compared:
        print(f"\n  全部品类差异在 {tol:.0%} 内。")
    else:
        print("\n  没有可比的品类：两边品类名一个都对不上，未做核对。")
    return over


def section_handover(data_dir, a, ok_rows, m1, pooled):
    """第六节：与 AIP 交付值比对。只对沙盘目录做（那里有 summary.json）。"""
    if not (data_dir / "summary.json").exists():
        print("\n六、与交付值比对：跳过（真数据目录无交付值可比）")
        return

    print("\n六、与 AIP 交付值比对（门槛 5%）")
    check(len(a) == HANDOVER["样本数"] and len(ok_rows) == HANDOVER["合格件数"],
          "样本数与合格件数一致")
    d1 = abs(m1 - HANDOVER["主指标"]) / HANDOVER["主指标"]
    check(d1 <= TOL, f"主指标差异 {d1:.4%}（{m1:.2f} vs {HANDOVER['主指标']}）")
    if pooled is not None:
        d2 = abs(pooled - HANDOVER["事实错误率"]) / HANDOVER["事实错误率"]
        check(d2 <= TOL,
              f"事实错误率差异 {d2:.4%}（{pooled:.4%} vs {HANDOVER['事实错误率']:.2%}）")


def main():
    ap = argparse.ArgumentParser(description="DE 独立复算（A 流）")
    ap.add_argument("data_dir", nargs="?", default=str(DEFAULT_DIR),
                    help="数据目录，默认 _sandbox/data")
    ap.add_argument("--min", type=int, default=50, dest="min_n",
                    help="主表最少件数，默认 50")
    ap.add_argument("--clock-tol", type=float, default=0.30,
                    help="掐表与主表 M1+M2 中位数的差异门槛，默认 0.30（30%%）")
    ap.add_argument("--brief", action="store_true",
                    help="只留件数、合格率、主指标；不印分层明细，不做掐表核对")
    args = ap.parse_args()

    data_dir = Path(args.data_dir).expanduser().resolve()
    if not data_dir.is_dir():
        sys.exit(f"错误：目录不存在 {data_dir}")
    main_f = find_file(data_dir, "A_采样_主表", "A_采样_")
    if main_f is None:
        sys.exit(f"错误：{data_dir} 里没有采样主表（文件名以 A_采样_主表 或 A_采样_ 开头）")
    rework_f = find_file(data_dir, "A_返工明细")
    clock_f = find_file(data_dir, "A_掐表")

    print(f"数据目录：{data_dir}")
    print(f"　主表：{main_f.name}")
    print(f"　返工：{rework_f.name if rework_f else '（无，跳过返工交叉核对）'}")
    print(f"　掐表：{clock_f.name if clock_f else '（无）'}\n")

    a = read_rows(main_f)

    # OPS 直接导出没有「人工分钟F」：有开始/关闭时间就推，并标明这是上限值。
    # 不自作主张：两个时间都缺才报缺列。
    if a and "人工分钟F" not in a[0]:
        t0c = next((c for c in ("开始时间", "创建时间") if c in a[0]), None)
        t1c = next((c for c in ("关闭时间", "验收时间", "审核完成时间") if c in a[0]), None)
        if t0c and t1c:
            bad = 0
            for r in a:
                m = minutes_between(r.get(t0c, ""), r.get(t1c, ""))
                r["人工分钟F"] = "" if m is None else f"{m:.1f}"
                bad += m is None
            print(f"注：人工分钟F 由「{t0c}→{t1c}」推得（上限值，含排队）。"
                  + (f"　推不出 {bad} 行，已留空。" if bad else ""))

    require(a, ["件号", "品类", "是否合格", "人工分钟F"], main_f.name)
    for r in a:
        r["是否合格"] = r["是否合格"].strip()

    if len(a) < args.min_n:
        print(f"样本不足：{len(a)} 件，低于门槛 {args.min_n} 件。")
        print("按口径不出主指标、不出事实错误率，也不做与交付值的比对。")
        print("处置：诊断表与基线表写「样本不足」，并写明实际件数与门槛。")
        return 0

    ok_rows = [r for r in a if r["是否合格"] == "是"]
    print(f"一、样本　共 {len(a)} 件：合格 {len(ok_rows)}，不合格 {len(a) - len(ok_rows)}")
    if not ok_rows:
        print("\n样本不足：一件合格件都没有，算不出单位合格产出耗时。")
        return 0

    m1 = section_main(ok_rows, args.brief)
    pooled = section_errors(a)
    section_integrity(a, rework_f)
    if args.brief:
        print("\n五、掐表核对：跳过（--brief）。")
        over = []
    else:
        over = section_clock(clock_f, a, args.clock_tol) if clock_f else []
    section_handover(data_dir, a, ok_rows, m1, pooled)

    good = not FAILED
    print(f"\n七、结论：{'一致，可判 J6 过' if good else f'{len(FAILED)} 项不一致，J6 不过'}")
    if over:
        print(f"　另：掐表核对有 {len(over)} 个品类超门槛（{'、'.join(over)}），"
              "需人工看，不影响本条结论。")
    return 0 if good else 1


if __name__ == "__main__":
    raise SystemExit(main())
