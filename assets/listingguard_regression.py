#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ListingGuard 原型回归探针（Playwright）

断言的是原型自称的行为，不是我的想象：
1. 未生成草稿时点「运行事实核验」必须被拦住（alert「请先生成草稿」）
2. 生成后审批按钮仍不可用
3. 事实核验：HB-24 应为 3 条无来源 + 1 条事实过期
4. 合规预检：HB-24 应为 2 项阻断
5. 把所有可处理项都点掉后，mBad/mWarn 归零，但审批仍不可用 —— 证明合规阻断独立生效
6. 切换 SKU 会重置
7. 全程无 JS 报错
"""
import sys
from playwright.sync_api import sync_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8765/index.html"
results = []


def check(name, ok, detail=""):
    results.append((name, ok, detail))
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"   [{detail}]" if detail else ""))


def main():
    errors = []
    dialogs = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append(f"console.{m.type}: {m.text}") if m.type == "error" else None)
        page.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))

        page.goto(URL)
        page.wait_for_load_state("networkidle")

        # 1 结构
        check("页面标题含 ListingGuard", "ListingGuard" in page.title(), page.title())
        for bid in ("gen", "verify", "compliance", "approve", "reset"):
            check(f"按钮 {bid} 存在", page.locator(f"#{bid}").count() == 1)
        check("审批按钮初始不可用", page.locator("#approve").is_disabled())

        # 2 未生成就核验 → 必须被拦
        page.click("#verify")
        page.wait_for_timeout(120)
        check("未生成先核验被拦截", len(dialogs) == 1 and "请先生成草稿" in dialogs[0],
              dialogs[0] if dialogs else "无弹窗")
        check("被拦截后草稿区仍为空", "点击「生成" in page.inner_html("#draft"))

        # 3 生成
        page.click("#gen")
        page.wait_for_timeout(120)
        n_claims = page.locator("#draft .claim").count()
        check("生成草稿得到 7 条宣称", n_claims == 7, f"实际 {n_claims}")

        # 4 事实核验
        page.click("#verify")
        page.wait_for_timeout(150)
        m_bad = page.inner_text("#mBad")
        m_warn = page.inner_text("#mWarn")
        check("核验后无来源声明 = 3", m_bad == "3", m_bad)
        check("核验后过期事实 = 1", m_warn == "1", m_warn)
        check("核验后审批仍不可用", page.locator("#approve").is_disabled())
        check("每句宣称都带依据行", page.locator("#draft .ev").count() == 7,
              f"{page.locator('#draft .ev').count()} 条")

        # 5 合规预检
        page.click("#compliance")
        page.wait_for_timeout(150)
        m_comp = page.inner_text("#mComp")
        check("合规阻断 = 2", m_comp == "2", m_comp)
        check("合规阻断后审批仍不可用", page.locator("#approve").is_disabled())
        gate = page.inner_text("#gate")
        check("门槛文案显示未满足", "审批门槛" in gate, gate[:20])

        # 6 把可处理项全部标记已处理（逐个点，因为列表不缩短）
        n_btns = page.locator("#findings button").count()
        for i in range(n_btns):
            cur = page.locator("#findings button").count()
            if cur == 0:
                break
            page.locator("#findings button").nth(min(i, cur - 1)).click()
            page.wait_for_timeout(90)
        m_bad2 = page.inner_text("#mBad")
        m_warn2 = page.inner_text("#mWarn")
        check("全部处理后无来源归零", m_bad2 == "0", m_bad2)
        check("全部处理后过期归零", m_warn2 == "0", m_warn2)
        check("合规阻断仍在，审批依旧不可用（独立生效）",
              page.inner_text("#mComp") == "2" and page.locator("#approve").is_disabled())

        # 6b 观察项：已处理项是否在界面上可辨识（不计入失败）
        left = page.locator("#findings button").count()
        if left > 0 and m_bad2 == "0":
            print(f"WARN  已处理项仍留在列表：计数已归零，但 findings 仍有 {left} 个「已处理」按钮，"
                  f"界面无法区分哪些还没处理")

        # 7 切 SKU 重置
        page.select_option("#sku", "PB20")
        page.wait_for_timeout(150)
        check("切换 SKU 后审批重置为不可用", page.locator("#approve").is_disabled())
        check("切换 SKU 后指标重置", page.inner_text("#mBad") == "—", page.inner_text("#mBad"))
        page.click("#gen")
        page.wait_for_timeout(120)
        n2 = page.locator("#draft .claim").count()
        check("PB-20 生成 6 条宣称", n2 == 6, f"实际 {n2}")

        # 8 重置
        page.click("#reset")
        page.wait_for_timeout(120)
        check("重置后草稿区回到提示语", "点击「生成" in page.inner_html("#draft"))

        check("全程无 JS 报错", len(errors) == 0, "; ".join(errors[:3]))
        browser.close()


main()
failed = [r for r in results if not r[1]]
print(f"\nSUMMARY total={len(results)} pass={len(results) - len(failed)} fail={len(failed)}")
sys.exit(1 if failed else 0)
