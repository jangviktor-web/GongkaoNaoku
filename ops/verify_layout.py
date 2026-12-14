#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""逐页显示修复验收：1440x900 / 390x844 逐页截图 + 溢出/异常/HTTP 检查。
只读取页面显示，不写业务数据（登录态用一次性验证账号 token）。"""
import os, sys, json, time
from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:3000"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHOT = os.path.join(ROOT, "docs", "screenshots", "逐页修复_20261215a")
TOKEN = open("/tmp/vlayout_token.txt").read().strip()

ROUTES = [
    ("总览", "#/"), ("练习", "#/study"), ("复习", "#/review"),
    ("模考", "#/exam"), ("浏览", "#/browse"), ("考点", "#/kadian"),
    ("材料", "#/materials"), ("错题", "#/wrongbook"), ("收藏", "#/favorites"),
    ("疑点", "#/doubts"), ("统计", "#/stats"), ("设置", "#/settings"),
]

results = {"desktop": {}, "mobile": {}, "themes": {}, "fonts": {}, "checks": {}}

def install(ctx):
    ctx.add_init_script("window.__token=" + json.dumps(TOKEN) + ";localStorage.setItem('kg_token',window.__token);")

def metrics(page):
    return page.evaluate("""() => ({
        sw: document.documentElement.scrollWidth,
        cw: document.documentElement.clientWidth,
        bodyFont: getComputedStyle(document.body).fontSize,
        htmlFont: getComputedStyle(document.documentElement).fontSize,
        fs: getComputedStyle(document.documentElement).getPropertyValue('--fs').trim()
    })""")

def goto(page, hash_):
    page.evaluate("h => { location.hash = h; }", hash_)
    page.wait_for_timeout(700)
    # 触发 hashchange（部分页首次需 dispatch）
    page.evaluate("window.dispatchEvent(new HashChangeEvent('hashchange'))")
    page.wait_for_timeout(700)

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True, executable_path="/usr/bin/chromium",
                                args=["--no-sandbox", "--disable-dev-shm-usage"])

    for label, vw, vh in [("desktop", 1440, 900), ("mobile", 390, 844)]:
        ctx = browser.new_context(viewport={"width": vw, "height": vh}, device_scale_factor=1)
        install(ctx)
        page = ctx.new_page()
        errs, http_errs = [], []
        page.on("pageerror", lambda e: errs.append(str(e)))
        def on_resp(r):
            if r.status >= 400 and "/api/" in r.url:
                http_errs.append(f"{r.status} {r.url}")
        page.on("response", on_resp)
        page.goto(BASE + "/", wait_until="networkidle", timeout=60000)
        page.wait_for_timeout(1500)
        for name, route in ROUTES:
            try:
                goto(page, route)
                m = metrics(page)
                page.screenshot(path=os.path.join(SHOT, label, f"{name}.png"), full_page=True)
                results[label][name] = {**m, "overflow": m["sw"] > m["cw"]}
            except Exception as e:
                results[label][name] = {"error": str(e)}
        results["checks"][label + "_js_errors"] = errs
        results["checks"][label + "_http_errors"] = http_errs
        ctx.close()

    # 四主题抽查：总览 + 作答页（作答页用练习首题点一个选项进入 answer 态）
    for th in ["A", "B", "C", "D"]:
        ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=1)
        install(ctx)
        page = ctx.new_page()
        page.goto(BASE + "/", wait_until="networkidle", timeout=60000)
        page.evaluate("t => { localStorage.setItem('kg_theme_v2', t); }", th)
        page.reload(wait_until="networkidle"); page.wait_for_timeout(1200)
        page.screenshot(path=os.path.join(SHOT, f"theme_{th}_总览.png"), full_page=False)
        results["themes"][th] = page.evaluate("document.documentElement.getAttribute('data-theme')")
        ctx.close()

    # 字号 14/15/19 对照（设置页点选后看题干 body 字号 + localStorage）
    for px in [14, 15, 19]:
        ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=1)
        install(ctx)
        page = ctx.new_page()
        page.goto(BASE + "/", wait_until="networkidle", timeout=60000)
        page.evaluate("px => { localStorage.setItem('kg_fontscale', String(px)); }", px)
        page.reload(wait_until="networkidle"); page.wait_for_timeout(1000)
        goto(page, "#/study")
        m = metrics(page)
        page.screenshot(path=os.path.join(SHOT, f"font_{px}_练习.png"), full_page=False)
        results["fonts"][str(px)] = m
        ctx.close()

    # 专项：专注模式退出按钮、热力图、更多面板、桌面题目宽度
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=1)
    install(ctx)
    page = ctx.new_page()
    page.goto(BASE + "/", wait_until="networkidle", timeout=60000)
    page.wait_for_timeout(1000)
    # 专注模式
    page.evaluate("document.documentElement.setAttribute('data-focus','1')")
    page.wait_for_timeout(400)
    focus = page.evaluate("""() => {
        const e=document.querySelector('.focus-exit'), n=document.querySelector('.mobile-nav');
        const r=e.getBoundingClientRect();
        return {exitVisible:getComputedStyle(e).display!=='none', exitBottom:Math.round(r.bottom),
                exitH:Math.round(r.height), navDisplay:getComputedStyle(n).display,
                z:getComputedStyle(e).zIndex};
    }""")
    page.screenshot(path=os.path.join(SHOT, "专项_专注模式.png"), full_page=False)
    # 退出后恢复
    page.evaluate("document.documentElement.removeAttribute('data-focus')")
    page.wait_for_timeout(300)
    focus_after = page.evaluate("getComputedStyle(document.querySelector('.mobile-nav')).display")
    results["checks"]["focus"] = {**focus, "nav_after_exit": focus_after}
    # 更多面板滚动
    page.evaluate("document.getElementById('mnav-more').click()")
    page.wait_for_timeout(400)
    more = page.evaluate("""() => {
        const p=document.querySelector('.mnav-sheet-panel');
        const links=[...p.querySelectorAll('.mnav-sheet-links a')];
        const last=links[links.length-1], r=last.getBoundingClientRect();
        return {scrollH:p.scrollHeight, clientH:p.clientHeight, scrollable:p.scrollHeight>p.clientHeight,
                lastText:last.textContent.trim(), lastBottom:Math.round(r.bottom), vh:innerHeight};
    }""")
    page.screenshot(path=os.path.join(SHOT, "专项_更多面板.png"), full_page=False)
    results["checks"]["more_panel"] = more
    ctx.close()

    # 桌面题目区宽度
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=1)
    install(ctx)
    page = ctx.new_page()
    page.goto(BASE + "/", wait_until="networkidle", timeout=60000)
    goto(page, "#/study")
    # 进入作答态：点第一个选项
    try:
        page.evaluate("document.querySelector('.opt[data-key]') && document.querySelector('.opt[data-key]').click()")
        page.wait_for_timeout(800)
    except Exception:
        pass
    w = page.evaluate("""() => {
        const o=document.querySelector('.opts'), s=document.querySelector('.stem');
        return {optsW:o?Math.round(o.getBoundingClientRect().width):null,
                stemW:s?Math.round(s.getBoundingClientRect().width):null,
                vw:innerWidth};
    }""")
    page.screenshot(path=os.path.join(SHOT, "专项_桌面作答宽度.png"), full_page=False)
    results["checks"]["desktop_answer_width"] = w
    ctx.close()

    browser.close()

json.dump(results, open(os.path.join(SHOT, "report.json"), "w"), ensure_ascii=False, indent=2)
print(json.dumps(results, ensure_ascii=False, indent=2))
