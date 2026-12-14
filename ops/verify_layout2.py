#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""补充专项验收：热力图/桌面作答宽度/选项去重/材料分页/自评栏留白。"""
import os, json
from playwright.sync_api import sync_playwright
BASE="http://127.0.0.1:3000"; ROOT=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHOT=os.path.join(ROOT,"docs","screenshots","逐页修复_20261215a")
TOKEN=open("/tmp/vlayout_token.txt").read().strip()
R={}

def ctx_new(browser,w,h):
    c=browser.new_context(viewport={"width":w,"height":h},device_scale_factor=1)
    c.add_init_script("localStorage.setItem('kg_token',"+json.dumps(TOKEN)+");")
    return c

def go(page,h,wait=900):
    page.evaluate("h=>{location.hash=h;window.dispatchEvent(new HashChangeEvent('hashchange'))}",h)
    page.wait_for_timeout(wait)

with sync_playwright() as p:
    browser=p.chromium.launch(headless=True,executable_path="/usr/bin/chromium",args=["--no-sandbox","--disable-dev-shm-usage"])

    # 问题2：热力图（统计页）
    c=ctx_new(browser,390,844); page=c.new_page()
    page.goto(BASE+"/",wait_until="networkidle",timeout=60000); page.wait_for_timeout(1000)
    go(page,"#/stats",1200)
    heat=page.evaluate("""() => {
        const w=document.querySelector('.heat-wrap'), g=document.querySelector('.heat-grid');
        if(!w||!g) return {found:false};
        const wr=w.getBoundingClientRect(), gr=g.getBoundingClientRect();
        return {found:true, wrapW:Math.round(wr.width), gridW:Math.round(gr.width),
                wrapRight:Math.round(wr.right), gridRight:Math.round(gr.right),
                canScroll:w.scrollWidth>w.clientWidth, sw:document.documentElement.scrollWidth,
                cw:document.documentElement.clientWidth,
                overflow:document.documentElement.scrollWidth>document.documentElement.clientWidth};
    }""")
    # 滚动到热力图区域再截，便于目视确认整张图可横滑查看
    page.evaluate("document.querySelector('.heat-wrap')?.scrollIntoView({block:'center'})")
    page.wait_for_timeout(400)
    page.screenshot(path=os.path.join(SHOT,"专项_手机热力图.png"),full_page=False)
    R["heatmap"]=heat; c.close()

    # 问题9 + 问题8：桌面作答页宽度 + 选项去重
    c=ctx_new(browser,1440,900); page=c.new_page()
    page.goto(BASE+"/",wait_until="networkidle",timeout=60000); page.wait_for_timeout(1000)
    go(page,"#/study",1200)
    # 点绿色「开始练习」进入作答页
    page.evaluate("""() => { const b=[...document.querySelectorAll('.btn')].find(x=>x.textContent.includes('开始练习')); b&&b.click(); }""")
    page.wait_for_timeout(1500)
    before=page.evaluate("""() => ({opts:!!document.querySelector('.opts'),
        keys:[...document.querySelectorAll('.opt .k')].map(e=>e.textContent.trim()),
        bodies:[...document.querySelectorAll('.opt .body')].map(e=>e.textContent.trim())})""")
    # 点第一个选项进入作答态
    page.evaluate("document.querySelector('.opt[data-key]')?.click()")
    page.wait_for_timeout(1200)
    after=page.evaluate("""() => {
        const o=document.querySelector('.opts'), s=document.querySelector('.stem');
        return {optsW:o?Math.round(o.getBoundingClientRect().width):null,
                stemW:s?Math.round(s.getBoundingClientRect().width):null,
                vw:innerWidth,
                optsLeft:o?Math.round(o.getBoundingClientRect().left):null,
                optsRight:o?Math.round(o.getBoundingClientRect().right):null};
    }""")
    page.screenshot(path=os.path.join(SHOT,"专项_桌面作答页.png"),full_page=False)
    R["desktop_answer"]={"before":before,"after":after}; c.close()

    # 问题8：详情页选项去重（找一道选项 html==key 的题 id=1）
    c=ctx_new(browser,1440,900); page=c.new_page()
    page.goto(BASE+"/",wait_until="networkidle",timeout=60000); page.wait_for_timeout(1000)
    go(page,"#/detail?id=1",1200)
    detail=page.evaluate("""() => ({
        keys:[...document.querySelectorAll('.opt .k')].map(e=>e.textContent.trim()),
        bodies:[...document.querySelectorAll('.opt .body')].map(e=>e.textContent.trim()),
        full:[...document.querySelectorAll('.opt')].map(e=>e.textContent.trim()),
        doubtTags:[...document.querySelectorAll('.qhead .tag')].map(e=>e.textContent.trim())
    })""")
    R["detail_dedup"]=detail; c.close()

    # 问题6：材料分页（首屏 DOM 卡片数）
    c=ctx_new(browser,1440,900); page=c.new_page()
    page.goto(BASE+"/",wait_until="networkidle",timeout=60000); page.wait_for_timeout(1000)
    go(page,"#/materials",1500)
    mat=page.evaluate("""() => ({
        cards:document.querySelectorAll('.grid.g2 .kd-card').length,
        pager:document.querySelector('.pager')?.textContent.trim()||'',
        hasNext:[...document.querySelectorAll('.pager a')].some(a=>a.textContent.includes('下一页'))
    })""")
    R["materials_paging"]=mat; c.close()

    # 问题10：手机作答态自评栏与解析末尾留白
    c=ctx_new(browser,390,844); page=c.new_page()
    page.goto(BASE+"/",wait_until="networkidle",timeout=60000); page.wait_for_timeout(1000)
    go(page,"#/study",1200)
    # 点绿色「开始练习」进入作答页
    page.evaluate("""() => { const b=[...document.querySelectorAll('.btn')].find(x=>x.textContent.includes('开始练习')); b&&b.click(); }""")
    page.wait_for_timeout(1500)
    # 点第一个选项进入作答态
    page.evaluate("document.querySelector('.opt[data-key]')?.click()")
    page.wait_for_timeout(1200)
    ans=page.evaluate("""() => {
        const app=document.getElementById('app'), g=document.querySelector('.grade'), rv=document.querySelector('.reveal');
        return {appPadBottom:getComputedStyle(app).paddingBottom,
                gradeFound:!!g, gradePos:g?getComputedStyle(g).position:null,
                gradeBottom:g?getComputedStyle(g).bottom:null,
                revealFound:!!rv, revealMargin:rv?getComputedStyle(rv).marginBottom:null};
    }""")
    page.screenshot(path=os.path.join(SHOT,"专项_手机作答自评.png"),full_page=False)
    # 滚到页面底部，确认解析末尾不被固定自评栏遮挡
    page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
    page.wait_for_timeout(500)
    tail = page.evaluate("""() => {
        const secs=[...document.querySelectorAll('.reveal .sec')];
        const last=secs[secs.length-1], g=document.querySelector('.grade');
        return {lastSec:last?last.textContent.trim().slice(0,20):null,
                lastBottom:last?Math.round(last.getBoundingClientRect().bottom):null,
                gradeTop:g?Math.round(g.getBoundingClientRect().top):null,
                clear:last&&g ? last.getBoundingClientRect().bottom <= g.getBoundingClientRect().top : null};
    }""")
    page.screenshot(path=os.path.join(SHOT,"专项_手机作答自评_底部.png"),full_page=False)
    R["mobile_answer"]={**ans,"tail":tail}; c.close()
    browser.close()

json.dump(R,open(os.path.join(SHOT,"report2.json"),"w"),ensure_ascii=False,indent=2)
print(json.dumps(R,ensure_ascii=False,indent=2))
