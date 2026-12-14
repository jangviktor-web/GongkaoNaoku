#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""补齐逐页截图：题目详情 / 作答后 / 待自评（桌面+手机）+ 四主题作答页 + 疑点状态拆分。
只读取页面显示与一次性验证账号数据，不写题库、不写 SRS 参数。"""
import os, json
from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:3000"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHOT = os.path.join(ROOT, "docs", "screenshots", "逐页修复_20261215a")
TOKEN = open("/tmp/vlayout_token.txt").read().strip()
R = {}

def ctx_new(browser, w, h, theme=None):
    pre = "localStorage.setItem('kg_token'," + json.dumps(TOKEN) + ");"
    if theme:
        pre += "localStorage.setItem('kg_theme_v2','%s');" % theme
    c = browser.new_context(viewport={"width": w, "height": h}, device_scale_factor=1)
    c.add_init_script(pre)
    return c

def go(page, h, wait=1100):
    page.evaluate("h=>{location.hash=h;window.dispatchEvent(new HashChangeEvent('hashchange'))}", h)
    page.wait_for_timeout(wait)

def boot(page):
    page.goto(BASE + "/", wait_until="networkidle", timeout=60000)
    page.wait_for_timeout(1000)

def metric(page):
    return page.evaluate("""() => ({
        sw: document.documentElement.scrollWidth,
        cw: document.documentElement.clientWidth,
        overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth
    })""")

def watch(page, errs, http):
    page.on("pageerror", lambda e: errs.append(str(e)))
    page.on("response", lambda r: http.append(f"{r.status} {r.url}") if r.status >= 400 and "/api/" in r.url else None)

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True, executable_path="/usr/bin/chromium",
                                args=["--no-sandbox", "--disable-dev-shm-usage"])

    # ---- 桌面 / 手机：题目详情、作答后、待自评 ----
    for label, w, h in [("desktop", 1440, 900), ("mobile", 390, 844)]:
        c = ctx_new(browser, w, h); page = c.new_page()
        errs, http = [], []
        watch(page, errs, http)
        boot(page)

        # 题目详情（id=29 带疑点内容，能同时展示状态拆分；选项去重已在 report2 用 id=1 验证）
        go(page, "#/detail?id=29", 1300)
        detail = page.evaluate("""() => ({
            keys: [...document.querySelectorAll('.opt .k')].map(e=>e.textContent.trim()),
            bodies: [...document.querySelectorAll('.opt .body')].map(e=>e.textContent.trim()),
            doubtTag: [...document.querySelectorAll('.qhead .tag')].map(e=>e.textContent.trim())
                        .filter(t=>t.includes('疑点')),
            doubtBtn: document.getElementById('d-doubt')?.textContent.trim() || ''
        })""")
        page.screenshot(path=os.path.join(SHOT, label, "题目详情.png"), full_page=False)
        R.setdefault(label, {})["题目详情"] = {**metric(page), **detail, "js": list(errs), "http": list(http)}

        # 作答后：进入练习作答页，点一个选项进入 answer 态
        go(page, "#/study", 1100)
        page.evaluate("""() => { const b=[...document.querySelectorAll('.btn')].find(x=>x.textContent.includes('开始练习')); b&&b.click(); }""")
        page.wait_for_timeout(1300)
        page.evaluate("document.querySelector('.opt[data-key]')?.click()")
        page.wait_for_timeout(1200)
        ans_state = page.evaluate("""() => ({
            reveal: !!document.querySelector('.reveal'),
            grade: !!document.querySelector('.grade'),
            opts: !!document.querySelector('.opts'),
            answered: document.querySelectorAll('.opt.show-ans,.opt.correct,.opt.wrong').length
        })""")
        page.screenshot(path=os.path.join(SHOT, label, "作答后.png"), full_page=False)
        R[label]["作答后"] = {**metric(page), **ans_state, "js": list(errs), "http": list(http)}

        # 待自评：上一步作答已落 attempts，进入 pending 页
        go(page, "#/pending", 1300)
        pending = page.evaluate("""() => ({
            heading: document.querySelector('#app h1')?.textContent.trim() || '',
            rows: document.querySelectorAll('#pending-list .grade').length,
            empty: !!document.querySelector('#app .empty')
        })""")
        page.screenshot(path=os.path.join(SHOT, label, "待自评.png"), full_page=False)
        R[label]["待自评"] = {**metric(page), **pending, "js": list(errs), "http": list(http)}

        c.close()

    # ---- 四主题作答页 ----
    R.setdefault("themes_answer", {})
    for th in ["A", "B", "C", "D"]:
        c = ctx_new(browser, 390, 844, theme=th); page = c.new_page()
        errs, http = [], []
        watch(page, errs, http)
        boot(page)
        go(page, "#/study", 1100)
        page.evaluate("""() => { const b=[...document.querySelectorAll('.btn')].find(x=>x.textContent.includes('开始练习')); b&&b.click(); }""")
        page.wait_for_timeout(1300)
        page.evaluate("document.querySelector('.opt[data-key]')?.click()")
        page.wait_for_timeout(1200)
        page.screenshot(path=os.path.join(SHOT, f"theme_{th}_作答.png"), full_page=False)
        R["themes_answer"][th] = {
            "theme": page.evaluate("document.documentElement.getAttribute('data-theme')"),
            **metric(page), "js": list(errs), "http": list(http)
        }
        c.close()

    # ---- 疑点状态拆分：待复核 → 已复核 → 撤销（验证账号，最后清理） ----
    c = ctx_new(browser, 390, 844); page = c.new_page()
    errs, http = [], []
    watch(page, errs, http)
    boot(page)
    go(page, "#/detail?id=29", 1300)
    read_state = """() => ({
        tag: document.getElementById('d-doubt-tag')?.textContent.trim() || '',
        btn: document.getElementById('d-doubt')?.textContent.trim() || ''
    })"""
    s0 = page.evaluate(read_state)
    page.screenshot(path=os.path.join(SHOT, "专项_疑点待复核.png"), full_page=False)
    page.evaluate("document.getElementById('d-doubt')?.click()")
    page.wait_for_timeout(900)
    s1 = page.evaluate(read_state)
    page.screenshot(path=os.path.join(SHOT, "专项_疑点已复核.png"), full_page=False)
    # 撤销复核，尽量恢复原状
    page.evaluate("document.getElementById('d-doubt')?.click()")
    page.wait_for_timeout(700)
    s2 = page.evaluate(read_state)
    R["doubt_state"] = {"初始": s0, "点复核后": s1, "撤销后": s2, "js": list(errs), "http": list(http)}
    c.close()

    browser.close()

json.dump(R, open(os.path.join(SHOT, "report3.json"), "w"), ensure_ascii=False, indent=2)
print(json.dumps(R, ensure_ascii=False, indent=2))
