# -*- coding: utf-8 -*-
"""考公脑库 Cloudflare Python Worker 入口。

复用 server.py 的全部业务逻辑（1691 行），只做三件事：
1. 注入 D1 兼容层（run_sync 把 D1 异步 API 同步化）
2. 用轻量 Handler 实例接收 Worker 请求，把 _send/_file 捕获为 Worker Response
3. 静态资源从打包的 static/ 目录读取
"""
import os, sys, json, io, re, urllib.parse

# ===== 0. Pyodide 兼容补丁：补上缺失的 hashlib.pbkdf2_hmac（密码哈希必需）=====
import compat

# ===== 1. 注入 D1 兼容层，必须在 import server 之前 =====
import d1shim
import assets

# 静态资源目录（打包进 Worker 的模块资源）
HERE = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(HERE, "static")

# 读静态文件的辅助：Python Worker 不打包普通资源文件，改用内嵌字典
def _read_resource(path):
    # path 形如 /workspace/cf-deploy/static/style.css → 取文件名拼 key
    key = "/static/" + os.path.basename(path)
    if key in assets.ASSETS:
        return assets.ASSETS[key]
    # sw.js 等直接按 basename 再试
    with open(path, "rb") as f:
        return f.read()

import server as S

# 猴子补丁：让 server 的连接层走 D1
S.db = d1shim.get_conn
S.borrow = lambda: None
S.unborrow = lambda: None
# 关键：q_one/q_all 内部调用 db().execute()，已自动走 D1 shim

# app_ver：从内嵌资源读 index.html 版本号，避免 Worker 里 open() 绝对路径失败
def _app_ver():
    html = assets.ASSETS.get("/static/index.html", b"").decode("utf-8", "replace")
    m = re.search(r'name="kg-app-ver"\s+content="([^"]+)"', html)
    return m.group(1) if m else "0"
S.app_ver = _app_ver

# ===== 2. 轻量 Handler：复用 server.Handler 的业务方法 =====
class Resp:
    def __init__(self):
        self.code = 200
        self.headers = {}
        self.body = b""

class FakeHandler(S.Handler):
    """绕过 BaseHTTPRequestHandler.__init__，手工构造一个能跑业务方法的实例。"""
    def __init__(self, method, path, headers, body_bytes):
        self.command = method
        self.path = path
        self.headers = _Headers(headers)
        self.rfile = io.BytesIO(body_bytes)
        self.wfile = io.BytesIO()
        self.client_address = ("0.0.0.0", 0)
        self.resp = Resp()
        self._GZ_CACHE = {}
        self._GZ_TYPES = S.Handler._GZ_TYPES

    def send_response(self, code, *a):
        self.resp.code = code

    def send_header(self, k, v):
        self.resp.headers[k] = v

    def end_headers(self):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8", extra=None, gz_key=None):
        # 覆盖：捕获响应，不写 wfile
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        elif isinstance(body, str):
            body = body.encode("utf-8")
        self.resp.code = code
        self.resp.body = body
        self.resp.headers["Content-Type"] = ctype
        self.resp.headers["Access-Control-Allow-Origin"] = "*"
        self.resp.headers["Cache-Control"] = "no-store"
        for k, v in (extra or {}).items():
            self.resp.headers[k] = v

    def _file(self, path, cache=True, max_age=86400, revalidate=False):
        # 覆盖：从打包资源读取，忽略 os.stat（Worker 里 mtime 不可靠）
        try:
            data = _read_resource(path)
        except Exception:
            return self._send(404, {"error": "not found"})
        ctype = "application/octet-stream"
        if path.endswith(".html"): ctype = "text/html"
        elif path.endswith(".js"): ctype = "application/javascript"
        elif path.endswith(".css"): ctype = "text/css"
        elif path.endswith(".webp"): ctype = "image/webp"
        elif path.endswith(".png"): ctype = "image/png"
        if ctype.startswith("text/") or "javascript" in ctype:
            ctype += "; charset=utf-8"
        extra = {}
        if revalidate:
            extra["Cache-Control"] = "no-cache"
        elif cache:
            extra["Cache-Control"] = "public, max-age=%d" % max_age
        return self._send(200, data, ctype, extra=extra)

class _Headers(dict):
    """大小写不敏感的 headers，兼容 self.headers.get()。"""
    def get(self, k, d=None):
        k = k.lower()
        for key, v in self.items():
            if key.lower() == k:
                return v
        return d

# ===== 3. Worker 入口 =====
from workers import WorkerEntrypoint, Response

class Default(WorkerEntrypoint):
    async def fetch(self, request):
        d1shim.set_db(self.env.DB)
        try:
            method = request.method
            url = urllib.parse.urlparse(request.url)
            path = url.path
            qs = urllib.parse.parse_qs(url.query)
            hdrs = dict(request.headers)
            body = await request.bytes() if method in ("POST", "PUT", "PATCH") else b""

            # sw.js 在 server.py 里是直接 open() 读的，Worker 不支持 → 前置拦截
            if method == "GET" and path == "/sw.js":
                data = assets.ASSETS.get("/static/sw.js", b"")
                data = data.replace(b"__APP_VER__", S.app_ver().encode())
                return Response(data, status=200, headers={
                    "Content-Type": "application/javascript; charset=utf-8",
                    "Cache-Control": "no-cache", "Service-Worker-Allowed": "/"})

            # do_GET/do_POST 内部会 urlparse(self.path) 取 query，必须传含 query 的完整路径
            full_path = url.path + ("?" + url.query if url.query else "")
            h = FakeHandler(method, full_path, hdrs, body)
            if method == "GET":
                h.do_GET()
            elif method == "POST":
                h.do_POST()
            else:
                h._send(405, {"error": "method not allowed"})

            r = h.resp
            # 构造 Worker Response（去掉 hop-by-hop 头）
            headers = {k: v for k, v in r.headers.items()
                       if k.lower() not in ("content-length",)}
            return Response(r.body, status=r.code, headers=headers)
        except Exception as e:
            import traceback
            tb = traceback.format_exc()
            return Response(json.dumps({"error": str(e), "tb": tb[-800:]}, ensure_ascii=False),
                            status=500, headers={"Content-Type": "application/json; charset=utf-8"})
