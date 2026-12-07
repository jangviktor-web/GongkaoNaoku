#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 static/ 目录的文件内嵌成 Python 模块 assets.py。
Python Worker 的打包器不会自动带 .css/.js 等资源，必须内嵌成代码常量。"""
import os, base64

STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets.py")

lines = ["# -*- coding: utf-8 -*-", '"""静态资源内嵌（由 gen_assets.py 生成，勿手改）"""', "import base64", "", "ASSETS = {"]
for name in sorted(os.listdir(STATIC)):
    fp = os.path.join(STATIC, name)
    if not os.path.isfile(fp):
        continue
    with open(fp, "rb") as f:
        data = f.read()
    b64 = base64.b64encode(data).decode("ascii")
    lines.append("    %r: base64.b64decode(%r)," % ("/static/" + name, b64))
lines.append("}")
lines.append("")
with open(OUT, "w", encoding="utf-8") as f:
    f.write("\n".join(lines))
print("生成 assets.py，包含", len([n for n in os.listdir(STATIC) if os.path.isfile(os.path.join(STATIC,n))]), "个文件")
print("大小:", os.path.getsize(OUT), "bytes")
