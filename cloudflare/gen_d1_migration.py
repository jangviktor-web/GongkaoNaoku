#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把本地 kaogong.db + users.db 合并导出为 D1 可导入的 SQL 文件。

D1 不支持 ATTACH 跨库，因此把题库表(questions/review_verified 等)和用户表
合并进同一个库，去掉 qdb. 前缀。生成：
  d1_out/schema.sql      —— 全部表结构 + 索引
  d1_out/data_*.sql      —— 分批 INSERT（每批约 1000 行，控制单文件大小）
"""
import os, sqlite3, json, math

SRC = "/workspace/kaogong-webapp"
OUT = "/workspace/cf-poc/d1_out"
os.makedirs(OUT, exist_ok=True)

# 要迁移的表 -> 来源文件。按后端实际使用 + 前端可能用到，全量带上。
TABLES = [
    ("kaogong.db", "questions"),
    ("kaogong.db", "review_verified"),
    ("kaogong.db", "materials"),
    ("kaogong.db", "appearances"),
    ("users.db", "users"),
    ("users.db", "srs"),
    ("users.db", "reviews"),
    ("users.db", "notes"),
    ("users.db", "favorites"),
    ("users.db", "doubt_status"),
    ("users.db", "settings"),
    ("users.db", "exam_history"),
    ("users.db", "cloud_accounts"),
    ("users.db", "cloud_meta"),
    ("users.db", "cloud_srs"),
    ("users.db", "cloud_reviews"),
    ("users.db", "cloud_notes"),
    ("users.db", "cloud_favorites"),
    ("users.db", "cloud_doubt_status"),
    ("users.db", "cloud_exam_history"),
]

def q(v):
    """把 Python 值转成 SQL 字面量（D1 execute 走原始 SQL）。"""
    if v is None:
        return "NULL"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        return repr(v)
    # TEXT / BLOB：转义单引号
    if isinstance(v, bytes):
        v = v.decode("utf-8", "replace")
    return "'" + str(v).replace("'", "''") + "'"

# ---------- 1. schema ----------
schema_lines = ["-- 考公脑库 D1 合并库 schema（由 gen_d1_migration.py 生成）", ""]
seen = set()
for fn, tbl in TABLES:
    if tbl in seen:
        continue
    seen.add(tbl)
    c = sqlite3.connect("file:%s?mode=ro" % os.path.join(SRC, fn), uri=True)
    row = c.execute("select sql from sqlite_master where type='table' and name=?", (tbl,)).fetchone()
    if row and row[0]:
        ddl = row[0].strip().rstrip(";")
        schema_lines.append(ddl + ";")
        # 索引
        for (idxsql,) in c.execute("select sql from sqlite_master where type='index' and tbl_name=? and sql is not null", (tbl,)):
            schema_lines.append(idxsql.strip().rstrip(";") + ";")
        schema_lines.append("")
    c.close()
with open(os.path.join(OUT, "schema.sql"), "w", encoding="utf-8") as f:
    f.write("\n".join(schema_lines))
print("schema.sql 已生成")

# ---------- 2. 数据分批 ----------
BATCH = 500
manifest = []
for fn, tbl in TABLES:
    c = sqlite3.connect("file:%s?mode=ro" % os.path.join(SRC, fn), uri=True)
    c.row_factory = sqlite3.Row
    cols = [r[1] for r in c.execute('pragma table_info("%s")' % tbl)]
    collist = ",".join('"%s"' % x for x in cols)
    total = c.execute('select count(*) from "%s"' % tbl).fetchone()[0]
    if total == 0:
        c.close()
        continue
    batches = math.ceil(total / BATCH)
    written = 0
    for b in range(batches):
        offset = b * BATCH
        rows = c.execute('select * from "%s" limit %d offset %d' % (tbl, BATCH, offset)).fetchall()
        if not rows:
            break
        # 每行一条独立 INSERT —— D1 对单条语句有大小上限，不能把多行拼成一条
        lines = []
        for r in rows:
            lines.append("INSERT OR REPLACE INTO \"%s\" (%s) VALUES (%s);" % (
                tbl, collist, ",".join(q(r[x]) for x in cols)))
        name = "data_%s_%03d.sql" % (tbl, b)
        with open(os.path.join(OUT, name), "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        manifest.append(name)
        written += len(rows)
    c.close()
    print("  %-22s %7d 行 -> %d 批" % (tbl, written, batches))

with open(os.path.join(OUT, "manifest.json"), "w", encoding="utf-8") as f:
    json.dump({"schema": "schema.sql", "data": manifest}, f, indent=2)
print("\n完成：%d 个数据文件，清单见 manifest.json" % len(manifest))
print("输出目录：", OUT)
