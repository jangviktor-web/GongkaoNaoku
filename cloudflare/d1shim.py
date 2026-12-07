# -*- coding: utf-8 -*-
"""D1 兼容层：让 server.py 的同步 sqlite3 代码透明跑在 Cloudflare D1 上。

原理：
- Pyodide 的 run_sync 把 D1 的异步 Promise 同步化（JSPI stack switching）
- 用 D1 binding 实现 sqlite3.Connection/Cursor 的最小接口：execute/fetchone/fetchall
- commit/rollback 是 no-op（D1 语句自动提交）
- SQL 里的 qdb. 前缀去掉（两库已合并进单个 D1）
"""
import re
from pyodide.ffi import run_sync

_DB = None  # 当前请求的 D1 binding（由 worker.py 注入）

def set_db(binding):
    global _DB, _conn
    _DB = binding
    _conn = None   # 每个请求 binding 可能不同，必须重置连接缓存

def _strip_prefix(sql):
    # qdb.questions -> questions；qdb.review_verified -> review_verified
    return sql.replace("qdb.", "")

class Cursor:
    def __init__(self, rows, lastrowid=None):
        self._rows = rows
        self._i = 0
        self.lastrowid = lastrowid
        self.rowcount = len(rows)

    def fetchone(self):
        if self._i >= len(self._rows):
            return None
        r = self._rows[self._i]
        self._i += 1
        return r

    def fetchall(self):
        rest = self._rows[self._i:]
        self._i = len(self._rows)
        return rest

    def __iter__(self):
        return iter(self._rows)

class Connection:
    def __init__(self, binding):
        self._b = binding
        self.in_transaction = False

    def execute(self, sql, args=()):
        sql = _strip_prefix(sql)
        try:
            stmt = self._b.prepare(sql)
            if args:
                stmt = stmt.bind(*tuple(args))
            # 写操作必须用 .run() 才会真正提交；.all() 对 INSERT/UPDATE 不会持久化
            head = sql.lstrip().upper()
            is_write = head.startswith(("INSERT", "UPDATE", "DELETE", "REPLACE"))
            if is_write:
                res = run_sync(stmt.run())
                return Cursor([], lastrowid=None)
            res = run_sync(stmt.all())
            rows = []
            raw = res.get("results") if isinstance(res, dict) else None
            if raw is None:
                try:
                    raw = res.results
                except Exception:
                    raw = []
            for r in (raw or []):
                rows.append(_Row(r))
            return Cursor(rows)
        except Exception as e:
            raise

    def commit(self):
        pass  # D1 自动提交

    def rollback(self):
        pass  # D1 无客户端事务回滚

    def executescript(self, script):
        # 启动建表用，Worker 环境表已预建，这里逐条执行
        for stmt in script.split(";"):
            s = stmt.strip()
            if s and not s.startswith("--"):
                try:
                    run_sync(self._b.prepare(_strip_prefix(s)).run())
                except Exception:
                    pass  # 建表语句幂等容错

    def close(self):
        pass

class _Row(dict):
    """既支持 dict 访问 r['x']，也支持位置访问 r[0]。"""
    def __getitem__(self, key):
        if isinstance(key, int):
            return list(self.values())[key]
        return dict.__getitem__(self, key)

_conn = None

def get_conn():
    global _conn
    if _conn is None:
        _conn = Connection(_DB)
    return _conn
