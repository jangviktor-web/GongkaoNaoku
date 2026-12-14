#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""考公间隔重复系统 - 零依赖后端 (Python 标准库)
启动:  python server.py    然后浏览器打开 http://127.0.0.1:8300
"""
import os, re, sys, json, gzip, shutil, sqlite3, datetime, mimetypes, urllib.parse, threading, email.utils, hashlib, secrets, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sm2
import migrate_v2

# ---------- 多用户（纯本地身份标识，最多 3 个账号） ----------
DEFAULT_UID = "u1"
MAX_USERS = 3

VAULT_ROOT = os.environ.get("KAOGONG_VAULT") or os.path.abspath(os.path.join(HERE, "..", "kaogongzhentizhengliu-main"))
DB_PATH = os.path.join(HERE, "kaogong.db")          # 题库（只读，ATTACH 为 qdb）
USERS_DB_PATH = os.path.join(HERE, "users.db")      # 用户库（主连接：账号/学习记录，首次启动自动生成）
# 图片优先读本目录内的自包含副本（WebP），没有再回退到原题库
_LOCAL_IMG = os.path.join(HERE, "90-图片")
IMG_ROOT = _LOCAL_IMG if os.path.isdir(_LOCAL_IMG) else os.path.join(VAULT_ROOT, "90-图片")
STATIC = os.path.join(HERE, "static")
OPS_DIR = os.path.join(HERE, "ops")          # 运营面板静态页（与用户端完全分离）
PORT = int(os.environ.get("PORT") or os.environ.get("KAOGONG_PORT") or "8300")
mimetypes.add_type("image/webp", ".webp")

_Q_TOTAL = None               # 题库总题数缓存
_LOCK = threading.RLock()      # 进程内写串行：绝不让两条连接同时写 users.db

# 第 11 条：attempt_key 必须是客户端生成的随机 UUID（v4；也接受其他版本 UUID）。
_UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
# 自评合法档位：忘记=1 / 困难=3 / 一般=4 / 熟悉=5（SM-2 四档，勿改成 1..4 以免禁用"熟悉"）
VALID_GRADES = (1, 3, 4, 5)
_conn_local = threading.local()  # 当前请求借到的那条连接

def _new_conn():
    # timeout / busy_timeout 都放到 30s：外部（备份、sqlite3 命令行、另一实例）短暂占锁时
    # 宁可等一等，也不要把 "database is locked" 直接甩给用户
    c = sqlite3.connect(USERS_DB_PATH, timeout=30, check_same_thread=False)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA busy_timeout=30000")
    # ATTACH 必须在事务外（此刻刚 connect，无未决事务）；不支持参数绑定，' 需双写转义
    c.execute("ATTACH DATABASE '%s' AS qdb" % DB_PATH.replace("'", "''"))
    return c

class _Conn:
    """一条连接的生命周期：借出 → 用 → 关掉。
    用一条新建、用完即关，换来两件事：线程之间绝不共用同一条 SQLite 连接
    （之前所有线程共用一条，交叉提交/读未提交事务正是 locked 的放大器），
    且任何异常都不会把半截事务留在进程里把库锁死。"""
    def __enter__(self):
        self._c = _new_conn()
        _conn_local.c = self._c   # 临时借用也挂到线程上：db() 后续取用不会拿到已关闭的连接
        return self._c
    def __exit__(self, et, ev, tb):
        c, self._c = self._c, None
        if c is None:
            return False
        try:
            if c.in_transaction:
                c.rollback()
        finally:
            c.close()
        if getattr(_conn_local, "c", None) is c:
            _conn_local.c = None
        return False

def db():
    """主连接 = 用户库 users.db；题库 kaogong.db 以别名 qdb ATTACH 进来。
    题库表一律写 qdb.questions 等带前缀引用；跨库 JOIN/事务由 SQLite 主日志保证。"""
    t = getattr(_conn_local, "c", None)
    if t is None:   # 未显式借用（启动校验等）→ 临时一条，语句级自动提交
        with _Conn() as c:
            return c
    return t

def borrow():
    """一个请求内复用同一条连接（含事务）。"""
    ctx = _Conn()
    _conn_local.c = ctx.__enter__()
    return ctx

def unborrow():
    c = getattr(_conn_local, "c", None)
    if c is not None:
        _conn_local.c = None
        try:
            if c.in_transaction:
                c.rollback()
        finally:
            c.close()

def today():
    return datetime.date.today().isoformat()

def now():
    return datetime.datetime.now().isoformat(timespec="seconds")

# 排雷批3：SRS 自然日固定按 UTC+8（不依赖部署机时区配置），用于同日同题去重。
_CST = datetime.timezone(datetime.timedelta(hours=8))

def srs_day_now():
    """UTC+8 自然日 YYYY-MM-DD。"""
    return datetime.datetime.now(_CST).date().isoformat()

def srs_due_cap():
    """interval 封顶后的统一 due：UTC+8 今天 + 365 天。"""
    return (datetime.date.fromisoformat(srs_day_now()) + datetime.timedelta(days=365)).isoformat()

# 排雷批3：有效学习事件过滤——同日重复轨迹(day_dup=1)/未推进轨迹(srs_applied=0)
# 不得进入 streak / studied_today / heatmap 等聚合统计。旧数据无这两列(NULL)按有效计入。
VALID_REVIEW = "IFNULL(srs_applied,1)=1 AND IFNULL(day_dup,0)=0"

def study_events(uid):
    """统一「有效学习事件」口径：attempts（作答即计，含未自评）+ reviews（有效评分，
    排除 day_dup 轨迹），按 (用户, 日期, qid) 去重。UNION 天然去重。
    返回 (子查询SQL, 参数元组)，子查询列: qid, d(date)。供 studied_today/streak/heatmap 共用，
    确保今日与历史日期口径完全一致。"""
    sql = ("(SELECT qid, date(ts) d FROM attempts WHERE user_id=? "
           "UNION SELECT qid, date(ts) d FROM reviews WHERE user_id=? AND " + VALID_REVIEW + ")")
    return sql, (uid, uid)

_APP_VER = {"v": None, "mtime": None}

def app_ver():
    """当前前端版本号：以 index.html 的 kg-app-ver 为唯一来源。"""
    fp = os.path.join(STATIC, "index.html")
    try:
        mt = os.stat(fp).st_mtime
        if _APP_VER["mtime"] == mt and _APP_VER["v"]:
            return _APP_VER["v"]
        with open(fp, encoding="utf-8") as f:
            m = re.search(r'name="kg-app-ver"\s+content="([^"]+)"', f.read())
        v = m.group(1) if m else "0"
        _APP_VER.update(v=v, mtime=mt)
        return v
    except Exception:
        return _APP_VER["v"] or "0"

def q_one(sql, args=()):
    r = db().execute(sql, args).fetchone()
    return dict(r) if r else None

def _int(v, d):
    """query 参数安全取整：非数字/空 → 默认值（防 ?size=abc 直接 500）"""
    try:
        return int(v)
    except (TypeError, ValueError):
        return d

def q_all(sql, args=()):
    return [dict(r) for r in db().execute(sql, args).fetchall()]

class Unauthorized(Exception):
    """未登录 / token 失效。由 do_GET / do_POST 统一捕获并返回 401。"""


def auth_uid(token):
    """由 token 反查账号 id；无效或缺失返回 None。
    注意：绝不采信客户端传来的 u= 参数，避免越权访问他人数据。"""
    tok = (token or "").strip()
    if not tok:
        return None
    r = q_one("SELECT id FROM users WHERE token=? AND IFNULL(token,'')<>''", (tok,))
    return r["id"] if r else None


def need_uid(token):
    """解析 token → 账号 id；失败抛 Unauthorized（上层转 401）。"""
    uid = auth_uid(token)
    if not uid:
        raise Unauthorized()
    return uid


def ensure_user(uid):
    """确保账号存在；不存在则按默认名创建。返回用户行。"""
    r = q_one("SELECT * FROM users WHERE id=?", (uid,))
    if not r:
        db().execute("INSERT INTO users(id,name,created) VALUES(?,?,?)",
                     (uid, "用户" + uid[-1], now()))
        db().commit()
        r = q_one("SELECT * FROM users WHERE id=?", (uid,))
    return r


def ensure_srs_rows(uid, qids):
    """给指定题补齐空白进度行（已存在的跳过）。抽题/看详情时按需调用，
    一条语句完成、耗时毫秒级，取代过去注册时一次性铺 2.7 万行。"""
    qids = [q for q in (qids or []) if q]
    if not qids:
        return
    vals = ",".join("(?,?,?)" for _ in qids)
    args = []
    for q in qids:
        args += [q, uid, "new"]
    with _LOCK:
        try:
            db().execute("INSERT OR IGNORE INTO srs(qid,user_id,status) VALUES " + vals, args)
            db().commit()
        except Exception:
            db().rollback()
            raise


def learned_qids(uid):
    """该账号已接触过的 qid 集合（有进度行即算）。"""
    return {r["qid"] for r in q_all("SELECT qid FROM srs WHERE user_id=?", (uid,))}


def q_total():
    """题库总题数（进程内缓存，题库是只读的）。"""
    global _Q_TOTAL
    if _Q_TOTAL is None:
        _Q_TOTAL = q_one("SELECT COUNT(*) n FROM qdb.questions")["n"]
    return _Q_TOTAL


# ============ 云端账号：密码哈希 / token 鉴权 ============
def pw_hash(pw):
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), salt, 200000)
    return f"{salt.hex()}$200000${dk.hex()}"


def pw_verify(pw, stored):
    try:
        salt_hex, it, hash_hex = stored.split("$")
        dk = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), bytes.fromhex(salt_hex), int(it))
        return secrets.compare_digest(dk.hex(), hash_hex)
    except Exception:
        return False


def new_token():
    return secrets.token_hex(24)


def cloud_uid(token):
    """由 token 反查云端账号 id（即用户名）；无效返回 None。"""
    if not token:
        return None
    r = q_one("SELECT id FROM cloud_accounts WHERE token=?", (token,))
    return r["id"] if r else None


# ============ 数据导出 / 导入（同步载体，支持本地与云端两套命名空间） ============
def _read_ns(prefix, uid_col, uid):
    """从指定命名空间（本地 srs / 云端 cloud_srs）读取某账号的全量业务数据。
    uid_col 为该命名空间的账号列名（本地为 user_id，云端为 uid）。"""
    return {
        "srs": q_all(f"""SELECT qid,status,ease,interval,repetitions,lapses,due,last_review,
                                correct,wrong,wb_status,wb_streak,last_choice
                         FROM {prefix}srs WHERE {uid_col}=?""", (uid,)),
        "reviews": q_all(f"""SELECT id,qid,grade,ts,interval_before,interval_after,ease,timeout
                           FROM {prefix}reviews WHERE {uid_col}=?""", (uid,)),
        "notes": q_all(f"SELECT qid,text,updated FROM {prefix}notes WHERE {uid_col}=?", (uid,)),
        "favorites": q_all(f"SELECT qid,added FROM {prefix}favorites WHERE {uid_col}=?", (uid,)),
        "doubt_status": q_all(f"SELECT qid,status,note,updated FROM {prefix}doubt_status WHERE {uid_col}=?", (uid,)),
        "exam_history": q_all(f"SELECT id,title,total,correct,score,duration,ts FROM {prefix}exam_history WHERE {uid_col}=?", (uid,)),
    }


def _write_ns(prefix, uid_col, uid, data):
    """把全量业务数据覆盖写入指定命名空间。全量覆盖（个人单用户、最后写入优先）。"""
    if not isinstance(data, dict):
        return
    with _LOCK:
        # 一次性长事务（原来逐表 commit，中途失败会留下半截数据）
        # srs：保留 qid 维度，按账号覆盖
        db().execute(f"DELETE FROM {prefix}srs WHERE {uid_col}=?", (uid,))
        for r in (data.get("srs") or []):
            db().execute(f"""INSERT OR REPLACE INTO {prefix}srs
                (qid,{uid_col},status,ease,interval,repetitions,lapses,due,last_review,
                 correct,wrong,wb_status,wb_streak,last_choice)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (r["qid"], uid, r.get("status", "new"), r.get("ease", 2.5), r.get("interval", 0),
                 r.get("repetitions", 0), r.get("lapses", 0), r.get("due"), r.get("last_review"),
                 r.get("correct", 0), r.get("wrong", 0), r.get("wb_status", "active"),
                 r.get("wb_streak", 0), r.get("last_choice")))
        db().execute(f"DELETE FROM {prefix}reviews WHERE {uid_col}=?", (uid,))
        for r in (data.get("reviews") or []):
            db().execute(f"""INSERT OR REPLACE INTO {prefix}reviews
                (id,qid,{uid_col},grade,ts,interval_before,interval_after,ease,timeout)
                VALUES(?,?,?,?,?,?,?,?,?)""",
                (r.get("id"), r.get("qid"), uid, r.get("grade"), r.get("ts"),
                 r.get("interval_before"), r.get("interval_after"), r.get("ease"), r.get("timeout", 0)))
        db().execute(f"DELETE FROM {prefix}notes WHERE {uid_col}=?", (uid,))
        for r in (data.get("notes") or []):
            db().execute(f"INSERT OR REPLACE INTO {prefix}notes(qid,{uid_col},text,updated) VALUES(?,?,?,?)",
                         (r["qid"], uid, r.get("text"), r.get("updated")))
        db().execute(f"DELETE FROM {prefix}favorites WHERE {uid_col}=?", (uid,))
        for r in (data.get("favorites") or []):
            db().execute(f"INSERT OR REPLACE INTO {prefix}favorites(qid,{uid_col},added) VALUES(?,?,?)",
                         (r["qid"], uid, r.get("added")))
        db().execute(f"DELETE FROM {prefix}doubt_status WHERE {uid_col}=?", (uid,))
        for r in (data.get("doubt_status") or []):
            db().execute(f"INSERT OR REPLACE INTO {prefix}doubt_status(qid,{uid_col},status,note,updated) VALUES(?,?,?,?,?)",
                         (r["qid"], uid, r.get("status"), r.get("note"), r.get("updated")))
        db().execute(f"DELETE FROM {prefix}exam_history WHERE {uid_col}=?", (uid,))
        for r in (data.get("exam_history") or []):
            db().execute(f"""INSERT OR REPLACE INTO {prefix}exam_history
                (id,title,total,correct,score,duration,ts,{uid_col}) VALUES(?,?,?,?,?,?,?,?)""",
                (r.get("id"), r.get("title"), r.get("total"), r.get("correct"),
                 r.get("score"), r.get("duration"), r.get("ts"), uid))
        db().commit()


def export_data(uid):
    """导出本地某账号（u1..u3）的全部学习数据。"""
    return _read_ns("", "user_id", uid)


def import_data(uid, data):
    """用 data 覆盖本地某账号的全部学习数据。"""
    _write_ns("", "user_id", uid, data)


def export_cloud(uid):
    """导出云端某账号的全部学习数据。"""
    return _read_ns("cloud_", "uid", uid)


def import_cloud(uid, data):
    """用 data 覆盖云端某账号的全部学习数据。"""
    _write_ns("cloud_", "uid", uid, data)


# ---------- 拆库迁移：旧版混合 kaogong.db → 纯题库 + users.db（一次性，幂等） ----------
USER_TABLES = ("users", "srs", "reviews", "notes", "favorites", "doubt_status", "settings",
               "exam_history", "cloud_accounts", "cloud_meta", "cloud_srs", "cloud_reviews",
               "cloud_notes", "cloud_favorites", "cloud_doubt_status", "cloud_exam_history")


def ensure_split():
    """首次以拆库版启动时自动迁移：把 kaogong.db 里的用户表搬到 users.db。
    单事务跨 ATTACH 库（SQLite 主日志保证原子），失败整体回滚；迁移后主库 VACUUM 收缩。
    不开 WAL——跨库原子性依赖回滚日志的 super-journal。"""
    if os.path.exists(USERS_DB_PATH):
        return  # 已拆分，幂等返回
    src = sqlite3.connect(DB_PATH, timeout=30)
    have = {r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    src.close()
    if "users" not in have:
        return  # 纯题库 + 全新用户 → ensure_tables 自建空用户库即可
    bak = DB_PATH + ".bak-" + datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    shutil.copy2(DB_PATH, bak)
    print(f"[split] 备份原库 → {bak}")
    dst = sqlite3.connect(USERS_DB_PATH, timeout=30)
    dst.isolation_level = None  # 手动事务
    dst.execute("ATTACH DATABASE '%s' AS old" % DB_PATH.replace("'", "''"))
    try:
        dst.execute("BEGIN")
        for t in USER_TABLES:
            row = dst.execute("SELECT sql FROM old.sqlite_master WHERE type='table' AND name=?",
                              (t,)).fetchone()
            if not row:
                continue
            dst.execute(row[0])  # 原样 DDL 建入 users.db
            cols = ",".join(r[1] for r in dst.execute(f"PRAGMA old.table_info({t})"))
            dst.execute(f"INSERT INTO main.{t}({cols}) SELECT {cols} FROM old.{t}")
            n = dst.execute("SELECT changes()").fetchone()[0]
            print(f"[split] {t}: {n} 行")
        ph = ",".join("?" * len(USER_TABLES))
        for (sql,) in dst.execute("SELECT sql FROM old.sqlite_master WHERE type='index' "
                                  f"AND sql IS NOT NULL AND tbl_name IN ({ph})", USER_TABLES):
            dst.execute(sql)
        for t in USER_TABLES:
            dst.execute(f"DROP TABLE old.{t}")
        dst.execute("COMMIT")
    except Exception as e:
        dst.execute("ROLLBACK")
        dst.close()
        print(f"[split] 迁移失败已回滚（原库与 users.db 均未破坏）: {e}")
        sys.exit(1)
    dst.execute("DETACH DATABASE old")
    dst.close()
    v = sqlite3.connect(DB_PATH, timeout=30)
    v.execute("VACUUM")  # 事务外收缩主库
    v.close()
    print("[split] 题库/用户库拆分完成：kaogong.db(纯题库) + users.db")


def _warm():
    """启动预热：把首页要用的统计和整份 qid 列表先读一遍，让 OS 页缓存兜住冷读。"""
    try:
        q_all("SELECT qid FROM qdb.questions")
        q_all("SELECT module, COUNT(*) n FROM qdb.questions GROUP BY module")
        # 第 11 条：预热材料组级联动缓存（否则重启后首个练习/详情请求要现算 ~22s）
        _explicit_mat_refs()
    except Exception as e:
        print("[WARN] 预热失败（不影响服务）:", e)


def ensure_tables():
    migrate_v2.ensure(db())   # v2：多用户隔离 / 错题本字段 / 超时标记（幂等；含缺表兜底）
    db().executescript("""
    CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY, name TEXT, created TEXT);
    CREATE TABLE IF NOT EXISTS notes(
        qid TEXT PRIMARY KEY, text TEXT, updated TEXT);
    CREATE TABLE IF NOT EXISTS favorites(
        qid TEXT PRIMARY KEY, added TEXT);
    CREATE TABLE IF NOT EXISTS doubt_status(
        qid TEXT PRIMARY KEY, status TEXT, note TEXT, updated TEXT);
    CREATE TABLE IF NOT EXISTS settings(
        key TEXT PRIMARY KEY, value TEXT);
    CREATE TABLE IF NOT EXISTS exam_history(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT, total INT, correct INT, score REAL, duration INT, ts TEXT);
    -- 第 11 条：作答尝试（作答即落库 + 待自评）。
    -- 统计口径：以 reviews/srs 为唯一正式来源；attempts 只记作答轨迹与待自评暂存，
    -- 自评(graded=1)时才由 _apply_grade 写 reviews/srs，故不与 reviews 双计。
    CREATE TABLE IF NOT EXISTS attempts(
        attempt_key TEXT NOT NULL,
        user_id TEXT NOT NULL,
        qid TEXT NOT NULL,
        qid_int INTEGER,
        choice TEXT,
        correct INTEGER,
        answer TEXT,
        timeout INTEGER DEFAULT 0,
        ts TEXT,
        graded INTEGER DEFAULT 0,
        grade INTEGER,
        UNIQUE(user_id, attempt_key));
    CREATE INDEX IF NOT EXISTS idx_attempts_pending ON attempts(user_id, graded);
    -- 排雷批2：模考交卷幂等键（同一 exam_key 只判分/写入一次，重复提交返回原结果）
    CREATE TABLE IF NOT EXISTS exam_submissions(
        exam_key TEXT NOT NULL,
        user_id TEXT NOT NULL,
        result TEXT NOT NULL,
        ts TEXT,
        PRIMARY KEY(user_id, exam_key));
    """)
    # 排雷批3：SRS 机制加固字段（幂等加列，已存在则忽略）
    # - reviews：保留用户原始 grade，另记 effective_grade；记录 srs_day / 是否推进 / 是否同日轨迹
    # - srs：记录最近一次真正推进的自然日与首评对错（同日同题不对称去重）
    for _ddl in (
        "ALTER TABLE reviews ADD COLUMN effective_grade INTEGER",
        "ALTER TABLE reviews ADD COLUMN srs_day TEXT",
        "ALTER TABLE reviews ADD COLUMN srs_applied INTEGER DEFAULT 1",
        "ALTER TABLE reviews ADD COLUMN day_dup INTEGER DEFAULT 0",
        "ALTER TABLE srs ADD COLUMN dup_day TEXT",
        "ALTER TABLE srs ADD COLUMN dup_day_correct INTEGER",
    ):
        try:
            db().execute(_ddl)
        except Exception:
            pass   # 列已存在（SQLite 无 IF NOT EXISTS COLUMN）
    db().commit()
    # 第二批四主题：账号级主题偏好（游客也存，本地无痕；跨设备凭账号同步）
    try:
        db().execute("ALTER TABLE users ADD COLUMN theme TEXT DEFAULT ''")
        db().commit()
    except Exception:
        pass
    if not q_one("SELECT value FROM settings WHERE key='daily_goal'"):
        db().execute("INSERT INTO settings(key,value) VALUES('daily_goal','20')")
    db().commit()
    # 游客(匿名)账号标记：anon=1 表示免注册账号，退出时一并清除数据
    try:
        db().execute("ALTER TABLE users ADD COLUMN anon INTEGER DEFAULT 0")
        db().commit()
    except Exception:
        pass
    # ---------- 云端账号体系（与本地纯昵称账号并存，互不影响） ----------
    db().executescript("""
    CREATE TABLE IF NOT EXISTS cloud_accounts(
        id TEXT PRIMARY KEY, username TEXT UNIQUE,
        pw_hash TEXT, token TEXT, created TEXT);
    CREATE TABLE IF NOT EXISTS cloud_meta(uid TEXT PRIMARY KEY, last_sync TEXT);
    CREATE TABLE IF NOT EXISTS cloud_srs(
        qid TEXT NOT NULL, uid TEXT NOT NULL,
        status TEXT DEFAULT 'new', ease REAL DEFAULT 2.5,
        interval INTEGER DEFAULT 0, repetitions INTEGER DEFAULT 0,
        lapses INTEGER DEFAULT 0, due TEXT, last_review TEXT,
        correct INTEGER DEFAULT 0, wrong INTEGER DEFAULT 0,
        wb_status TEXT DEFAULT 'active', wb_streak INTEGER DEFAULT 0,
        last_choice TEXT, PRIMARY KEY(qid, uid));
    CREATE TABLE IF NOT EXISTS cloud_reviews(
        id INTEGER PRIMARY KEY AUTOINCREMENT, qid TEXT, uid TEXT NOT NULL,
        grade INT, ts TEXT, interval_before INT, interval_after INT, ease REAL,
        timeout INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS cloud_notes(
        qid TEXT NOT NULL, uid TEXT NOT NULL, text TEXT, updated TEXT,
        PRIMARY KEY(qid, uid));
    CREATE TABLE IF NOT EXISTS cloud_favorites(
        qid TEXT NOT NULL, uid TEXT NOT NULL, added TEXT, PRIMARY KEY(qid, uid));
    CREATE TABLE IF NOT EXISTS cloud_doubt_status(
        qid TEXT NOT NULL, uid TEXT NOT NULL, status TEXT, note TEXT, updated TEXT,
        PRIMARY KEY(qid, uid));
    CREATE TABLE IF NOT EXISTS cloud_exam_history(
        id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT, total INT, correct INT,
        score REAL, duration INT, ts TEXT, uid TEXT);
    CREATE INDEX IF NOT EXISTS idx_cloud_srs ON cloud_srs(uid);
    CREATE INDEX IF NOT EXISTS idx_cloud_rev ON cloud_reviews(uid);
    """)

def get_setting(key, default=None):
    r = q_one("SELECT value FROM settings WHERE key=?", (key,))
    return r["value"] if r else default

def resolve_qid(qid_int):
    r = q_one("SELECT qid FROM qdb.questions WHERE id=?", (qid_int,))
    return r["qid"] if r else None

# 练习阶段对题干/材料做答案剧透清洗，避免直接泄露正确选项字母
_ANS_LEAK_PATTERNS = [
    # 负向断言(?!\s*项)：避免误伤题干设问，如"正确答案为D项的题目有多少道？"
    re.compile(r"正确答案[是为：: ]*[A-F](?!\s*项)"),
    re.compile(r"本题(的)?答案[是为：: ]*[A-F]"),
    re.compile(r"答案选[是为：: ]*[A-F]"),
    re.compile(r"应选[择：: ]*[A-F]"),
    re.compile(r"应当?选[择：: ]*[A-F]"),
    re.compile(r"因此?选[是为：: ]*[A-F]"),
    re.compile(r"故(而)?选[是为：: ]*[A-F]"),
]


def mask_answer_leak(text):
    """把题干/材料里直接点出正确选项的句式替换为占位，避免练习时剧透。
    仅作用于做题阶段(reveal=False)；作答后看解析(reveal=True)保留原文。"""
    if not text:
        return text
    for p in _ANS_LEAK_PATTERNS:
        text = p.sub("【答案已隐藏】", text)
    return text


# ---- 整块泄露剥离：材料里混入的「疑点/官方解析」备注会直接写出"答案X" ----
# Obsidian callout 块：'> [!warning] 标题' 及其后续连续的 '>' 行。
# 用通用 [!类型] 模式匹配（不枚举类型），未来出现任何新 callout 类型都能剥离；
# 只认『> [!xxx]』这一结构，绝不误删材料正文里普通的 '>' 引用句式。
_LEAK_CALLOUT = re.compile(
    r"^[ \t]*>[ \t]*\[![^\]\n]+\][^\n]*"
    r"(?:\n[ \t]*>[^\n]*)*",
    re.M)
# HTML 引用块
_LEAK_BLOCKQUOTE = re.compile(r"<blockquote\b[\s\S]*?</blockquote>", re.I)
# 行内强解析信号（用于兜底清理不带 callout 标记的裸解析段落）
_LEAK_LINE = re.compile(
    r"(官方解析|疑点|待人工复核|人工复核"
    r"|不影响\s*(正确)?答案|不影响结论|不影响本题"
    r"|与答案\s*[：:]?\s*[A-F]|答案\s*[：:]?\s*[A-F]\s*(无误|一致|不受影响)"
    r"|以\s*[A-F]\s*作答为准|解析笔误|应为笔误|结论\s*无误)")


def strip_leak_blocks(text):
    """剥离材料里混入的解析/疑点备注块（做题阶段调用）。
    这些块形如 '> [!warning] 疑点（官方解析可能有误…）' 并在正文中直接写明"答案B"，
    属于解析范畴，作答前展示等于剧透。看解析(reveal=True)时保留原文。"""
    if not text:
        return text
    s = _LEAK_BLOCKQUOTE.sub("", text)
    s = _LEAK_CALLOUT.sub("", s)          # 覆盖 190 条 callout 材料
    # 兜底：整行含强解析信号的（且不含图片标签）直接剔除，避免裸解析段落残留
    out = []
    for line in s.split("\n"):
        plain = re.sub(r"<[^>]+>", "", line)
        if plain.strip() and not re.search(r"<img|<p>|</p>", line, re.I) \
                and _LEAK_LINE.search(plain):
            continue
        out.append(line)
    s = "\n".join(out)
    s = re.sub(r"\n{3,}", "\n\n", s).strip()
    return s


def safe_material(text, mask=True):
    """做题阶段展示材料：先剥离泄露块，再打码残留句式。"""
    if not text:
        return text
    s = strip_leak_blocks(text)
    return mask_answer_leak(s) if mask else s


# 判定一条题是否该渲染「给定材料」框。
#
# 背景与证据（详见 docs/材料关联核查.md）：
# material_ref 的粒度是「原卷章节块」，不是「一篇材料」。除资料分析外，各模块的材料
# 关联全部是章节块级噪声，实测：
#   言语理解 2505 题 → 只挂在 174 个组上（每组 14~35 题），无一题独占材料；
#             组内混着片段阅读/逻辑填空/语句表达，材料正文与题干零重叠（片段命中 0%），
#             且题干本身已是完整语段，材料框纯属噪声。
#   判断推理 107 题 → 7 组，其中 101 题那组挂的是**空材料**且全是图形推理；
#             其余组多为类比推理单题，但有一组是"根据所给材料，回答下列问题"的排位题
#             （王莉/李明/丁勇分工），这类必须显示材料，否则无解。
#   常识判断 665 题 → 64 组，大组材料与题干无关（如"洪涝灾害"材料配"改革表彰"题干）。
#   数量关系 273 题 / 政治理论 141 题 → 同上，大量单题被挂上"汽车产销"等无关材料。
#   资料分析 3636 题 → 766 组，其中 570 组正好 5 题，组内主题高度一致
#             （公共图书馆/物流/棉花…），是唯一有效且必须显示的材料关联。
#
# 自动识别「材料是否相关」的启发式（疑问词、词汇重叠、题干长度、试卷题号连续）全部验证失败，
# 故改用「材料是否自带组头声明」这一结构特征 + 模块白名单：
#   - 资料分析：永远显示（离开材料无法作答，藏掉会让题直接废掉）
#   - 材料自带组头声明（"阅读下面的文章，回答下列五题" 这类）：显示。
#       实测言语理解 175 组里恰有 27 组 / 393 题属此列，组内题干中位数仅 131 字，
#       是真正的篇章阅读（一篇材料配 3-5 道小题）；这类若不显示材料，题直接做不了。
#   - 其余模块：不显示（材料均为章节块噪声；这些题型题干/选项本身完整自足）
# 四个入口（练习 /api/next、模考 mode=exam、详情 /api/question、看解析）统一走这里。
MAT_SHOW_MODULES = ("资料分析",)

# 组头声明：材料开头即声明"这篇材料配哪几道题"。只在正文前 250 字内匹配，
# 避免正文中途偶然出现"阅读下列"被误判。
_MAT_HEADER = re.compile(
    r"(?:阅读下面|阅读以下|阅读这|请阅读|阅读下列|根据所给材料|根据以下材料)"
    r"[^。\n]{0,40}?(?:回答|完成|做)")

# 题干里指代"材料正文"的词。注意**不能**包含"这段文字"——那是片段阅读的固定问法
# （"这段文字意在强调"），指的是题干自身那一段，与材料无关；早先把它算进来会把
# 2028406（极地问题）这类独立题误判成篇章题。
_MAT_POINTER = re.compile(
    r"(?:文中|这篇文章|本文|该文|上述文章|文章中|划线|横线|第[一二三四五六七八九十\d]+段|填入文中)")

# 短题干阈值：篇章阅读的小题多是"这篇文章意在说明：""填入横线部分最恰当的一句是："这类。
MAT_SHORT_STEM = 60

# 第 6 条护栏小改：言语「独立题护栏」题干阈值。
# 言语自带文段的独立题（逻辑填空/片段阅读等）题干往往 >150 字，题干里出现的
# "上面短文中的""这段文字"等指的是题干自身那一段，不是「给定材料」框。
# 典型误放：84833（题干 207 字，自带电脑软件文段，问"上面短文第一二段逻辑关系"），
# 材料框却挂了"直系亲属献血"文章——靠材料组头 + pointer「文中」误命中显示。
# 护栏：言语 && 题干 >150 字时，_MAT_POINTER 不再作为显示依据（组级联动/明确指代不受影响）。
YUYAN_INDEPENDENT_STEM = 150

# 第 6 条护栏小改：补回「无组头篇章题」。
# 88531–88538 这类短题干篇章题（"根据文意""这篇文章意在"）材料本身是完整篇章，
# 但材料开头没有"阅读下列…回答"组头声明（header=False），旧规则 4 整体不触发而被隐藏。
# 补法：材料含段落编号（①②③…）且题干是篇章内容型问法时，视为真篇章阅读显示。
_PARA_NUM = re.compile(r"[①②③④⑤⑥⑦⑧⑨⑩]")
_PARA_STEM = re.compile(
    r"文意|文章|本文|文中|主旨|论述|表述|推断|概括|理解|原因|作用|主要说明|意在|强调")
# 独立题固定问法：命中这些则即便有段落编号也不补（"这段文字"指题干自身，不是材料）。
_PARA_STEM_EXCL = re.compile(
    r"下列句子|填入画横线|依次填入|填入划线|成语使用|语病|歧义|语序|排序|比喻|衔接|"
    r"关联词|没有语病|这段文字意在|这段文字说明|这段文字强调|这段文字主要")

# 第 6 条回调：题干出现「明确材料指代」时，任何模块都不得隐藏材料——藏掉会让题直接做不了。
# 用户抽查 2022 上海 B 类综合分析 6 道真材料题（题干"结合材料/结合表中所给数据"）被误隐藏。
# 注意边界：
#   - "上表/下表" 需排除"说明书上表示"这类非表格用法（上表后跟"示"、下表前非分句起始时不当指代）；
#     这里用较保守的写法：上表(?!示)，下表要求前面是句读或串首。
#   - 仍不包含"这段文字"（片段阅读固定问法，指题干自身，不是材料）。
_MAT_EXPLICIT = re.compile(
    r"结合材料|结合表中|结合所给|结合上述|根据所给|根据材料|根据表中|根据下表|根据上表|"
    r"依据材料|依据表中|依据所给|表中(?:所给)?数据|材料所给数据|所给数据|"
    r"如下表|上表(?!示)|(?:^|[，。；：\s])下表")

# 组级联动：综合分析题常是「一篇材料配多题」，只有部分小题题干写"根据材料"。
# 同一 material_ref 组内只要有任一题命中明确指代，就认定该组为真材料组，整组显示，
# 否则 91099/91100/91101/91103 这类题干不重复写指代的小题仍会被误隐藏。
# 4 个错配样本所在组没有任何指代题，不受影响。惰性构建一次（题库只读）。
_EXPLICIT_MAT_REFS = None


def _explicit_mat_refs():
    global _EXPLICIT_MAT_REFS
    if _EXPLICIT_MAT_REFS is None:
        refs = set()
        try:
            for r in q_all("SELECT DISTINCT material_ref FROM qdb.questions "
                           "WHERE material_ref!='' AND material!=''"):
                refs.add(r["material_ref"])
            # 逐组判定：组内任一题题干含明确指代 → 收下该 ref
            flagged = set()
            for ref in refs:
                for q in q_all("SELECT stem FROM qdb.questions WHERE material_ref=? AND material!=''",
                               (ref,)):
                    if _MAT_EXPLICIT.search(re.sub(r"<[^>]+>", "", q["stem"] or "")):
                        flagged.add(ref); break
            _EXPLICIT_MAT_REFS = flagged
        except Exception:
            _EXPLICIT_MAT_REFS = set()
    return _EXPLICIT_MAT_REFS


def material_visible(module, stem=None, material=None, material_ref=None):
    """返回 True 表示该题应渲染「给定材料」框。四个入口共用，保证规则一致。

    规则：
      1. 资料分析 → 永远显示（不显示题就废了）
      2. 题干含明确材料指代（结合材料/根据所给/表中数据/下表/上表…），任何模块 → 显示
      3. 同 material_ref 组内出现明确指代题 → 该组为真材料组，整组显示
      4. 材料自带组头声明 且（题干指代材料 或 题干很短）→ 显示，这是真篇章阅读
      5. 其余 → 隐藏
    """
    mod = (module or "").strip()
    if not mod:
        return True                       # 模块缺失时保守显示，不制造"题做不了"
    if any(k in mod for k in MAT_SHOW_MODULES):
        return True
    plain_stem = re.sub(r"<[^>]+>", "", stem or "").strip()
    if _MAT_EXPLICIT.search(plain_stem):
        return True                       # 明确材料指代：任何模块都显示
    # 护栏：言语长题干独立题（自带文段）不继承组级联动——它们的 material_ref 只是
    # 章节块归属，同组别的题有指代不代表本题需要材料。84833 即此类。
    if (material_ref and material_ref in _explicit_mat_refs()
            and not ("言语" in mod and len(plain_stem) > YUYAN_INDEPENDENT_STEM)):
        return True                       # 组级联动：同组有指代题，本题一并显示
    yuyan = "言语" in mod
    if material:
        plain_mat = re.sub(r"<[^>]+>", "", material)[:250]
        if _MAT_HEADER.search(plain_mat):
            # 护栏：言语长题干独立题的"文中/上面短文"指题干自身，禁用 pointer 路径。
            pointer_ok = _MAT_POINTER.search(plain_stem) and not (
                yuyan and len(plain_stem) > YUYAN_INDEPENDENT_STEM)
            if pointer_ok or len(plain_stem) < MAT_SHORT_STEM:
                return True
        # 补B：无组头但材料有段落编号 + 篇章内容型题干 → 真篇章阅读（88531–88538 等）
        if not _MAT_HEADER.search(plain_mat) and _PARA_NUM.search(plain_mat):
            if (yuyan and len(plain_stem) < MAT_SHORT_STEM
                    and _PARA_STEM.search(plain_stem) and not _PARA_STEM_EXCL.search(plain_stem)):
                return True
    return False


def clean_card(row, reveal=False, uid=DEFAULT_UID, strict=False):
    """strict=True（第 11 条复习第一步 reveal=0）：连 ask_model / verified 等
    可能暗示答案的字段也一并剥离，只留题干与不含答案标记的选项。"""
    # 统一判定是否渲染材料框（见 material_visible 说明），四个入口共用。
    _show_mat = material_visible(row["module"], row["stem"], row["material"],
                                 row.get("material_ref") if hasattr(row, "get") else None)
    d = {
        "id": row["id"], "qid": row["qid"], "module": row["module"],
        "category": row["category"], "kadian": row["kadian"],
        "region": row["region"], "year": row["year"], "paper": row["paper"],
        "ask_model": "" if strict else row["ask_model"],
        # 做题阶段(reveal=False)才清洗题干剧透；看解析时还原原题题干
        "stem": mask_answer_leak(row["stem"]) if not reveal else row["stem"],
        "options": json.loads(row["options"] or "[]"),
        # 材料：无论做题还是看解析，都必须剥离混入的 callout 块（[!warning]/[!note]/[!tip] 等）。
        # 这些块是「疑点/解析备注」，其正文由 doubt 字段单独提供，不该出现在「给定材料」框里。
        # reveal 模式只做结构剥离、不做答案打码，保留真实材料内容。
        "material": (strip_leak_blocks(row["material"]) if reveal
                     else safe_material(row["material"])) if _show_mat else "",
        "material_ref": row.get("material_ref", ""),
        # 前端据此区分「本来没有材料」与「规则隐藏了材料」，两者都传空串 material。
        "material_hidden": 0 if _show_mat else 1,
    }
    if not reveal:
        for o in d["options"]:
            o["is_answer"] = False
    else:
        d.update({
            "answer": row["answer"], "reasoning": row["reasoning"],
            "fastest": row["fastest"], "pitfalls": row["pitfalls"],
            "mother": row["mother"], "analysis": row["analysis"],
            # doubt 里有时带 Obsidian callout 标记（'[!warning] 疑点（…）'），
            # 去掉标记只留正文，避免前端原样渲染出 '[!warning]' 字样。
            "doubt": re.sub(r"\[!\w+\]\s*", "", row["doubt"] or "").strip(),
            "related": row["related"],
        })
        eqid = row["qid"]
        nt = q_one("SELECT text,updated FROM notes WHERE qid=? AND user_id=?", (eqid, uid))
        d["note"] = nt["text"] if nt else ""
        d["note_updated"] = nt["updated"] if nt else ""
        d["fav"] = 1 if q_one("SELECT qid FROM favorites WHERE qid=? AND user_id=?", (eqid, uid)) else 0
        ds = q_one("SELECT status,note FROM doubt_status WHERE qid=? AND user_id=?", (eqid, uid))
        d["doubt_status"] = ds["status"] if ds else ""
        d["srs_wrong"] = (q_one("SELECT wrong FROM srs WHERE qid=? AND user_id=?", (eqid, uid)) or {}).get("wrong", 0)
    if strict:
        # 第 11 条复习第一步：连"已复核"标记都不下发，避免任何答案暗示。
        d["verified"] = None
    else:
        vr = q_one("SELECT * FROM qdb.review_verified WHERE qid=?", (row["qid"],))
        if vr:
            # 做题阶段仅给"已复核"标记，不剧透答案；作答后(reveal)才给完整核实详情
            d["verified"] = {"status": vr["status"]} if not reveal else {
                "status": vr["status"], "answer": vr["verified_answer"],
                "supplement": vr["supplement"], "source_name": vr["source_name"],
                "source_url": vr["source_url"], "reasoning": vr["reasoning"],
            }
        else:
            d["verified"] = None
    return d

def plain_text(html, n=None):
    """题干/材料去 HTML 标签，取纯文本（导出与搜索摘要用）。"""
    s = re.sub(r"<[^>]+>", " ", html or "")
    s = re.sub(r"&(nbsp|amp|lt|gt|quot);?", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s[:n] if n else s


def build_where(module, category, kadian, exact_kadian=False):
    cond, args = [], []
    if module:
        cond.append("q.module=?"); args.append(module)
    if category:
        cond.append("q.category=?"); args.append(category)
    if kadian:
        # 第 15 条：考点导航传入完整考点值，用精确匹配以与考点聚合的题数口径一致；
        # 其余入口（如搜索框模糊查考点）仍用 LIKE。
        if exact_kadian:
            cond.append("q.kadian=?"); args.append(kadian)
        else:
            cond.append("q.kadian LIKE ?"); args.append("%" + kadian + "%")
    return (" AND " + " AND ".join(cond)) if cond else "", args


# ============ 只读运营面板（/ops）============
# 设计约束：
# 1. 口令只从环境变量 OPS_TOKEN 取，不落库、不进代码库；未配置则整个面板不可用（默认关闭）。
# 2. 会话令牌只存在进程内存（重启即失效），与用户 token 体系完全隔离 —— 普通用户 token 进不来。
# 3. 全部接口只读：只做 SELECT，没有任何写库路径。
OPS_TOKEN = (os.environ.get("OPS_TOKEN") or "").strip()
_OPS_SESS = {}            # sid -> (expire_ts, ua_hash)
_OPS_TTL = 8 * 3600
_OPS_TRIES = {}           # ip -> [timestamps]，失败口令限流
_OPS_HIDE_ANON = os.environ.get("OPS_HIDE_ANON", "1") != "0"   # 默认不把游客算进活跃


def ops_enabled():
    """口令至少 16 位才启用 —— 短口令等同没口令，宁可面板不可用。"""
    return len(OPS_TOKEN) >= 16


def _ops_rate_ok(ip):
    """同一 IP 10 分钟内最多 8 次失败，防暴力猜口令。"""
    now_ts = time.time()
    lst = [t for t in _OPS_TRIES.get(ip, []) if now_ts - t < 600]
    _OPS_TRIES[ip] = lst
    return len(lst) < 8


def _ops_fail(ip):
    _OPS_TRIES.setdefault(ip, []).append(time.time())


def ops_issue():
    sid = secrets.token_urlsafe(32)
    _OPS_SESS[sid] = (time.time() + _OPS_TTL, None)
    if len(_OPS_SESS) > 32:      # 会话上限，防内存被刷
        for k in sorted(_OPS_SESS, key=lambda k: _OPS_SESS[k][0])[:len(_OPS_SESS) - 32]:
            _OPS_SESS.pop(k, None)
    return sid


def ops_check(sid):
    rec = _OPS_SESS.get(sid or "")
    if not rec:
        return False
    if rec[0] < time.time():
        _OPS_SESS.pop(sid, None)
        return False
    return True


def ops_drop(sid):
    _OPS_SESS.pop(sid or "", None)


def ops_overview(days=30):
    days = max(1, min(365, int(days)))
    anon_cond = " AND IFNULL(u.anon,0)=0" if _OPS_HIDE_ANON else ""
    t = today()
    c = db()
    one = lambda sql, a=(): (c.execute(sql, a).fetchone() or [0])[0]

    # --- 账号 ---
    total_users = one("SELECT COUNT(*) FROM users")
    real_users = one("SELECT COUNT(*) FROM users WHERE IFNULL(anon,0)=0")
    anon_users = total_users - real_users
    new_today = one("SELECT COUNT(*) FROM users WHERE date(created)=?", (t,))
    new_7 = one("SELECT COUNT(*) FROM users WHERE date(created)>=date(?,'-6 day')", (t,))

    # --- 活跃（有答题记录 = 真学过的证据）---
    def active_users(d0):
        return one(f"""SELECT COUNT(DISTINCT r.user_id) FROM reviews r JOIN users u ON u.id=r.user_id
                       WHERE date(r.ts)>=date(?,'-{d0} day'){anon_cond}""", (t,))
    act_today = one(f"""SELECT COUNT(DISTINCT r.user_id) FROM reviews r JOIN users u ON u.id=r.user_id
                        WHERE date(r.ts)=?{anon_cond}""", (t,))
    act_7, act_30 = active_users(6), active_users(29)

    # --- 答题量 ---
    ans_today = one("SELECT COUNT(*) FROM reviews WHERE date(ts)=?", (t,))
    ans_7 = one("SELECT COUNT(*) FROM reviews WHERE date(ts)>=date(?,'-6 day')", (t,))
    ans_all = one("SELECT COUNT(*) FROM reviews")

    # --- 日期轴先铺满（没数据的日期补 0），否则柱子会挤在一侧、刻度也对不上 ---
    d0 = (datetime.date.today() - datetime.timedelta(days=days - 1)).isoformat()
    axis = [(datetime.date.fromisoformat(d0) + datetime.timedelta(days=i)).isoformat()
            for i in range(days)]

    # --- 每日趋势 ---
    rows = {r["d"]: dict(r) for r in c.execute(f"""
        SELECT date(r.ts) d, COUNT(DISTINCT r.user_id) users, COUNT(*) answers,
               SUM(CASE WHEN r.grade>=3 THEN 1 ELSE 0 END) right_n
        FROM reviews r JOIN users u ON u.id=r.user_id
        WHERE date(r.ts)>=date(?,'-{days - 1} day'){anon_cond}
        GROUP BY d ORDER BY d""", (t,))}
    trend = [rows.get(d) or {"d": d, "users": 0, "answers": 0, "right_n": 0} for d in axis]

    # --- 新增账号趋势 ---
    rrows = {r["d"]: dict(r) for r in c.execute(f"""
        SELECT date(u.created) d, COUNT(*) n,
               SUM(CASE WHEN IFNULL(u.anon,0)=0 THEN 1 ELSE 0 END) real_n
        FROM users u WHERE date(u.created)>=date(?,'-{days - 1} day')
        GROUP BY d ORDER BY d""", (t,))}
    reg = [rrows.get(d) or {"d": d, "n": 0, "real_n": 0} for d in axis]

    # --- 用户粘性分布 ---
    stick = [dict(r) for r in c.execute(f"""
        SELECT CASE WHEN n>=100 THEN '100+ 题' WHEN n>=30 THEN '30-99 题'
                    WHEN n>=10 THEN '10-29 题' WHEN n>=1 THEN '1-9 题' ELSE '0 题' END b,
               COUNT(*) n FROM (
            SELECT u.id, COUNT(r.user_id) n FROM users u
            LEFT JOIN reviews r ON r.user_id=u.id WHERE 1=1{anon_cond} GROUP BY u.id)
        GROUP BY b""")]

    # --- 最近活跃账号（只显示昵称与量级，不含任何学习内容）---
    recent = [dict(r) for r in c.execute(f"""
        SELECT u.name, IFNULL(u.anon,0) anon, MAX(r.ts) last_ts, COUNT(*) answers
        FROM reviews r JOIN users u ON u.id=r.user_id
        WHERE date(r.ts)>=date(?,'-6 day'){anon_cond}
        GROUP BY u.id ORDER BY last_ts DESC LIMIT 12""", (t,))]

    return {
        "today": t,
        "accounts": {"total": total_users, "real": real_users, "anon": anon_users,
                     "new_today": new_today, "new_7": new_7},
        "active": {"today": act_today, "d7": act_7, "d30": act_30},
        "answers": {"today": ans_today, "d7": ans_7, "all": ans_all},
        "trend": trend, "reg": reg, "stick": stick, "recent": recent,
        "scope": "正式账号" if _OPS_HIDE_ANON else "含游客",
    }


# 完整性自检很贵：1.8GB 的 users.db 上 PRAGMA quick_check 实测要分钟级，
# 且 journal_mode=delete 下它会持共享锁把并发写全堵住（曾导致游客登录 database is locked）。
# 结论：这个操作不属于 HTTP 请求，也不该跟服务跑在同一个连接/线程里。
# 做法：接口只报告 state 文件；真正的检查由独立进程（运维脚本/低峰期 cron）写文件。
_INTEG_FILE = os.path.join(HERE, "kaogong-integrity.json")
_INTEG_CACHE = {"mtime": None, "data": None}


def _integrity_read():
    """读最近一次自检结果（独立进程写入的文件），带 mtime 缓存，绝不触发实际检查。"""
    try:
        st = os.stat(_INTEG_FILE)
    except Exception:
        return {"state": "未执行", "at": None, "took": None,
                "how": "由服务器定时任务或手动执行 check_integrity.py 生成"}
    if _INTEG_CACHE["mtime"] == st.st_mtime:
        return _INTEG_CACHE["data"]
    try:
        with open(_INTEG_FILE, encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:
        data = {"state": "读取失败: " + str(e)[:60], "at": None, "took": None}
    _INTEG_CACHE.update(mtime=st.st_mtime, data=data)
    return data


def ops_health():
    """题库与库文件健康度（只读，全部走计数与缓存，不做重活）。"""
    c = db()
    out = {"questions": q_one("SELECT COUNT(*) n FROM qdb.questions")["n"]}
    ig = _integrity_read()
    out["integrity"] = ig.get("state") or "未执行"
    out["integrity_at"] = ig.get("at")
    out["integrity_took"] = ig.get("took")
    try:
        out["users_db_mb"] = round(os.path.getsize(USERS_DB_PATH) / 1048576)
        out["qbank_mb"] = round(os.path.getsize(DB_PATH) / 1048576)
    except Exception:
        pass
    out["srs_rows"] = q_one("SELECT COUNT(*) n FROM srs")["n"]
    out["no_analysis"] = q_one("SELECT COUNT(*) n FROM qdb.questions WHERE IFNULL(analysis,'')=''")["n"]
    out["no_image_flag"] = q_one("SELECT COUNT(*) n FROM qdb.questions WHERE has_image=1")["n"]
    out["by_module"] = q_all("SELECT module m, COUNT(*) n FROM qdb.questions GROUP BY module ORDER BY n DESC")
    out["db_journal_mode"] = c.execute("PRAGMA journal_mode").fetchone()[0]
    out["ops_scope"] = "正式账号" if _OPS_HIDE_ANON else "含游客"
    return out


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    # gzip 压缩结果缓存（静态文件按 path+mtime 复用，避免每请求重复压缩）
    _GZ_CACHE = {}
    _GZ_TYPES = ("text/", "application/json", "application/javascript")

    def _send(self, code, body, ctype="application/json; charset=utf-8", extra=None, gz_key=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        elif isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        # gzip：文本类响应 + 客户端支持 + 超过阈值才压（304/HEAD/小响应自动跳过）；
        # 必须在 send_response（状态行）之后、end_headers 之前发头
        if (code == 200 and gz_key is not False and len(body) > 512
                and "gzip" in (self.headers.get("Accept-Encoding") or "").lower()
                and any(t in ctype for t in self._GZ_TYPES)):
            if gz_key:
                hit = self._GZ_CACHE.get(gz_key)
                if hit and hit[0] == gz_key[1]:
                    body = hit[1]
                else:
                    body = gzip.compress(body, 6)
                    if len(self._GZ_CACHE) > 64:
                        self._GZ_CACHE.clear()
                    self._GZ_CACHE[gz_key] = (gz_key[1], body)
            else:
                body = gzip.compress(body, 6)
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        # 跨域：云端服务器常与本机应用不同源（不同主机/端口），需放行 CORS
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        # 默认禁用缓存；但若 extra 已提供 Cache-Control（如静态资源/图片长缓存），
        # 则不再叠加 no-store，避免两个 Cache-Control 头互相冲突导致缓存失效。
        if not extra or "Cache-Control" not in extra:
            self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _file(self, path, cache=True, max_age=86400, revalidate=False):
        """发送磁盘文件；静态资源/图片默认长缓存(强缓存+ETag+304)，
        避免资料分析材料展开时几十张公式图反复向服务端拉取导致卡顿。
        revalidate=True → 只发 `no-cache`（仍带 ETag，未变更返回 304），
        用于 index.html / app.js / style.css，保证改版后浏览器立即拿到新文件。"""
        try:
            st = os.stat(path)
        except Exception:
            return self._send(404, {"error": "not found"})
        with open(path, "rb") as f:
            data = f.read()
        ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
        if ctype.startswith("text/"):
            ctype += "; charset=utf-8"
        extra = {}
        if cache:
            etag = f'"{st.st_size:x}-{int(st.st_mtime):x}"'
            extra["Cache-Control"] = "no-cache" if revalidate else f"public, max-age={max_age}"
            extra["Last-Modified"] = email.utils.formatdate(st.st_mtime, usegmt=True)
            extra["ETag"] = etag
            inm = self.headers.get("If-None-Match")
            ims = self.headers.get("If-Modified-Since")
            if inm and inm.strip('"') == etag.strip('"'):
                return self._send(304, b"", extra=extra)
            if ims and not inm:
                try:
                    its = email.utils.parsedate_to_datetime(ims)
                    if its.tzinfo is None:
                        its = its.replace(tzinfo=datetime.timezone.utc)
                    if st.st_mtime <= its.timestamp() + 1:
                        return self._send(304, b"", extra=extra)
                except Exception:
                    pass
        self._send(200, data, ctype, extra=extra, gz_key=(path, int(st.st_mtime)))

    def _header_token(self):
        """第 13 条：优先从 Authorization: Bearer <token> 读取；兼容旧 query/body 传法。"""
        v = (self.headers.get("Authorization") or "").strip()
        if v.lower().startswith("bearer "):
            return v[7:].strip()
        return ""

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(u.path)
        qs = urllib.parse.parse_qs(u.query)
        g = lambda k, d="": (qs.get(k) or [d])[0]
        # 第 13 条：URL 没带 token 时用 Authorization 头补上（下游 need_uid(g("token")) 无感）
        if not g("token"):
            ht = self._header_token()
            if ht:
                qs["token"] = [ht]

        if path == "/" or path == "/index.html":
            return self._file(os.path.join(STATIC, "index.html"), cache=True, revalidate=True)
        if path == "/ops" or path == "/ops/":
            # 未配置口令 → 404，连"这里有个后台"都不暴露
            if not ops_enabled():
                return self._send(404, {"error": "no route"})
            fp = os.path.join(OPS_DIR, "index.html")
            return self._file(fp, cache=False)
        if path.startswith("/ops/api/"):
            return self.ops_api(path[len("/ops/api/"):], g)

        if path == "/favicon.ico":
            # 第 13 条：favicon 加缓存头，避免每次刷新都回源
            return self._send(200, b"", "image/x-icon",
                              extra={"Cache-Control": "public, max-age=86400"})
        if path == "/sw.js":
            # Service Worker 必须从根路径发出，作用域才能覆盖整站；
            # 同时给 Service-Worker-Allowed 兜底，并禁止缓存以便随时更新策略。
            try:
                with open(os.path.join(STATIC, "sw.js"), "rb") as f:
                    data = f.read()
                # SW 版本号以 index.html 的 kg-app-ver 为唯一来源，避免三处手改漏一处
                data = data.replace(b"__APP_VER__", app_ver().encode())
            except Exception:
                return self._send(404, {"error": "not found"})
            return self._send(200, data, "application/javascript; charset=utf-8",
                              extra={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"})
        if path.startswith("/static/"):
            fp = os.path.normpath(os.path.join(STATIC, path[len("/static/"):]))
            if not fp.startswith(STATIC):
                return self._send(403, {"error": "forbidden"})
            # 页面脚本/样式：内容随 ?v= 版本串变化 → 强缓存 30 天，版本升级即换 URL 必回源，
            # 日常访问零协商 RTT（此前 no-cache 每次都多付一个往返）
            if fp.endswith(".js") or fp.endswith(".css"):
                return self._file(fp, cache=True, max_age=2592000)
            return self._file(fp, cache=True, max_age=600)
        if path.startswith("/90-图片/"):
            rel = path[len("/90-图片/"):]
            fp = os.path.normpath(os.path.join(IMG_ROOT, rel))
            if not fp.startswith(IMG_ROOT):
                return self._send(403, {"error": "forbidden"})
            if not os.path.exists(fp):  # 缺图兜底：返回"图片暂缺"占位 WebP，避免破图图标
                fp = os.path.join(IMG_ROOT, "__missing__.webp")
            return self._file(fp, cache=True, max_age=2592000)  # 图片内容不变，长缓存省回源
        if path.startswith("/api/"):
            borrow()   # 本请求独占一条连接（多线程不再共用，杜绝 database is locked）
            try:
                return self.api(path, g)
            except Unauthorized:
                return self._send(401, {"error": "未登录或登录已失效，请重新登录"})
            except Exception as e:
                import traceback; traceback.print_exc()
                return self._send(500, {"error": str(e)})
            finally:
                unborrow()
        return self._send(404, {"error": "no route"})

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(u.path)
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8"))
        except Exception:
            payload = {}
        # 第 13 条：token 读取优先级 body > query > Authorization 头。
        # 说明：WorkBuddy sharecode 网关会剥离自定义 Authorization 头，故须保留 query 兜底，
        # 否则线上站全部 401。本地直连/支持 header 的网关仍可只用 header。
        if not payload.get("token"):
            qt = (urllib.parse.parse_qs(u.query).get("token") or [""])[0]
            payload["token"] = qt or self._header_token()
        if path in ("/ops/api/login", "/ops/api/logout"):
            return self.ops_post(path, payload)

        routes = {
            "/api/grade": self.api_grade,
            "/api/answer": self.api_answer,
            "/api/theme": self.api_theme,
            "/api/note": self.api_note,
            "/api/fav": self.api_fav,
            "/api/goal": self.api_goal,
            "/api/doubt": self.api_doubt,
            "/api/exam/submit": self.api_exam_submit,
            "/api/users/rename": self.api_users_rename,
            "/api/users/delete": self.api_users_delete,
            # 账号：注册 / 登录 / 退出 / 改密码 / 老账号补设密码
            "/api/auth/register": self.api_auth_register,
            "/api/auth/login": self.api_auth_login,
            "/api/auth/logout": self.api_auth_logout,
            "/api/auth/guest": self.api_auth_guest,
            "/api/auth/upgrade": self.api_auth_upgrade,
            "/api/auth/password": self.api_auth_password,
            "/api/auth/claim": self.api_auth_claim,
        }
        fn = routes.get(path)
        if fn:
            borrow()   # 同上：注册/登录/游客等写操作各用各的连接
            try:
                return fn(payload)
            except Unauthorized:
                return self._send(401, {"error": "未登录或登录已失效，请重新登录"})
            except Exception as e:
                import traceback; traceback.print_exc()
                return self._send(500, {"error": str(e)})
            finally:
                unborrow()
        return self._send(404, {"error": "no route"})

    def do_OPTIONS(self):
        """CORS 预检：云端接口跨源调用时浏览器会先发 OPTIONS。"""
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        self.send_header("Content-Length", "0")
        self.end_headers()

    # ---------- GET API ----------
    # ---------- 只读运营面板 ----------
    def _ops_sid(self, g):
        sid = g("sid") or self.headers.get("X-Ops-Sid") or ""
        if not sid:
            ck = self.headers.get("Cookie") or ""
            for part in ck.split(";"):
                k, _, v = part.strip().partition("=")
                if k == "kg_ops":
                    sid = v
        return sid

    def _ops_guard(self, g):
        """返回 True 表示已鉴权；否则已自行响应 401/429，调用方直接 return。"""
        if not ops_enabled():
            self._send(404, {"error": "no route"})
            return False
        if not ops_check(self._ops_sid(g)):
            self._send(401, {"error": "需要运营口令"})
            return False
        return True

    def ops_post(self, path, p):
        ip = self.client_address[0]
        if not ops_enabled():
            return self._send(404, {"error": "no route"})
        if path == "/ops/api/logout":
            ops_drop(self._ops_sid(lambda k, d="": (p.get(k) or d)))
            return self._send(200, {"ok": True}, extra={
                "Set-Cookie": "kg_ops=; Path=/ops; Max-Age=0; HttpOnly; SameSite=Strict"})
        # 登录
        if not _ops_rate_ok(ip):
            return self._send(429, {"error": "尝试过于频繁，请 10 分钟后再试"})
        got = (p.get("token") or "").strip()
        if not got or not secrets.compare_digest(got, OPS_TOKEN):
            _ops_fail(ip)
            time.sleep(0.4)          # 拖慢暴力猜解
            return self._send(401, {"error": "口令不正确"})
        sid = ops_issue()
        return self._send(200, {"ok": True}, extra={
            "Set-Cookie": "kg_ops=%s; Path=/ops; Max-Age=%d; HttpOnly; SameSite=Strict" % (sid, _OPS_TTL)})

    def ops_api(self, name, g):
        if not self._ops_guard(g):
            return
        borrow()          # 只读也要独立连接：不与主站请求抢同一条连接
        try:
            if name == "overview":
                return self._send(200, ops_overview(_int(g("days"), 30)))
            if name == "health":
                return self._send(200, ops_health())
            if name == "session":
                return self._send(200, {"ok": True, "scope": "正式账号" if _OPS_HIDE_ANON else "含游客"})
            return self._send(404, {"error": "no such ops api"})
        except Exception as e:
            import traceback; traceback.print_exc()
            return self._send(500, {"error": str(e)})
        finally:
            unborrow()

    def api(self, path, g):
        if path == "/api/bootstrap":
            mods = q_all("SELECT module, COUNT(*) n FROM qdb.questions GROUP BY module ORDER BY n DESC")
            cats = q_all("SELECT module, category, COUNT(*) n FROM qdb.questions GROUP BY module,category ORDER BY n DESC")
            total = q_one("SELECT COUNT(*) n FROM qdb.questions")["n"]
            # 提速第1批：顺带带上登录态，前端 boot 不再单独请求 /api/auth/me，
            # 首屏少一次公网往返（WorkBuddy 代理下每次约 80~136ms）。
            # 用 auth_uid（不抛异常）而非 need_uid，未登录/失效统一返回 {"ok": False}。
            _uid = auth_uid(g("token"))
            _me = {"ok": False}
            if _uid:
                _u = q_one("SELECT id,name,username,anon,IFNULL(theme,'') theme FROM users WHERE id=?", (_uid,))
                if _u:
                    _me = {"ok": True, "user": dict(_u)}
            return self._send(200, {"total": total, "modules": mods, "categories": cats, "today": today(), "me": _me})

        if path == "/api/stats":
            t = today(); uid = need_uid(g("token"))
            learned = q_one("SELECT COUNT(*) n FROM srs WHERE user_id=? AND status!='new'", (uid,))["n"]
            total_q = q_total()
            due_new = max(0, total_q - learned)   # 没进度行的题都算新题，不必预铺行
            due_rev = q_one("SELECT COUNT(*) n FROM srs WHERE user_id=? AND status!='new' AND due<=?", (uid, t))["n"]
            # 批3：今日已练用统一「有效学习事件」口径（attempts 作答即计含未自评 + 有效 reviews，
            # 排除 day_dup 轨迹），按 (日期,qid) 去重；与 streak.today 完全一致。
            ev, evargs = study_events(uid)
            studied_today = q_one(f"SELECT COUNT(*) n FROM {ev} WHERE d=?", (*evargs, t))["n"]
            # 批3：侧栏错题数统一为「待重练」口径（active），与错题本 pending 一致。
            wrong_n = q_one("""SELECT COUNT(*) n FROM srs WHERE user_id=? AND wrong>0
                               AND IFNULL(wb_status,'active')='active'""", (uid,))["n"]
            fav_n = q_one("SELECT COUNT(*) n FROM favorites WHERE user_id=?", (uid,))["n"]
            by_mod = q_all("""SELECT q.module m, COUNT(*) total,
                              SUM(CASE WHEN s.qid IS NOT NULL AND s.status!='new' THEN 1 ELSE 0 END) learned
                              FROM qdb.questions q LEFT JOIN srs s ON s.qid=q.qid AND s.user_id=?
                              GROUP BY q.module""", (uid,))
            due_by_mod = q_all("""SELECT q.module m, COUNT(*) n FROM srs s JOIN qdb.questions q ON q.qid=s.qid
                                  WHERE s.user_id=? AND s.status!='new' AND s.due<=? GROUP BY q.module""", (uid, t))
            mastery = q_all("SELECT interval FROM srs WHERE user_id=? AND status!='new'", (uid,))
            buckets = {"学习中": 0, "初记": 0, "短期": 0, "长期": 0, "稳固": 0}
            for r in mastery:
                buckets[sm2.mastery_bucket(r["interval"])] += 1
            # 第 11 条：待自评作答数（作答即落库后未自评，需在练习/复习入口浮现）
            pending_n = q_one("SELECT COUNT(*) n FROM attempts WHERE user_id=? AND graded=0", (uid,))["n"]
            return self._send(200, {
                "new": due_new, "due_review": due_rev, "learned": learned,
                "studied_today": studied_today, "by_module": by_mod,
                "due_by_module": due_by_mod, "mastery": buckets,
                "wrong": wrong_n, "fav": fav_n,
                "total": total_q, "pending_attempts": pending_n,
            })

        if path == "/api/next":
            mode = g("mode", "mix")
            size = max(1, min(60, _int(g("size"), 10)))
            uid = need_uid(g("token"))
            cond, args = build_where(g("module"), g("category"), g("kadian"))
            ref = g("ref")
            # 跨次去重：exclude（近期已练过的 qid）只用于「新题」分支，
            # 绝不能用于复习/错题/收藏——那些队列里的题本来就是做过的，一排除就全空了。
            excl = g("exclude", "")
            excl_ids = [x for x in excl.split(",") if re.fullmatch(r"\d+", x.strip())][:500] if excl else []
            ea = args + excl_ids
            # 进度行按需生成：LEFT JOIN 让没有进度行的题也视为「新题」，
            # 不再依赖注册时预铺 2.7 万行空白记录（那是注册慢 + 写锁长的根源）
            J = "FROM qdb.questions q LEFT JOIN srs s ON s.qid=q.qid AND s.user_id=?"
            NEW = "(s.qid IS NULL OR s.status='new')"
            excl_clause = (f" AND q.qid NOT IN ({','.join('?' * len(excl_ids))})") if excl_ids else ""
            if mode == "ids":
                # 按指定 id 取题（临时标记题复盘），保持传入顺序
                ids = [int(x) for x in g("ids", "").split(",") if re.fullmatch(r"\d+", x.strip())][:200]
                if not ids:
                    rows = []
                else:
                    ph = ",".join("?" * len(ids))
                    rows = q_all(f"SELECT * FROM qdb.questions WHERE id IN ({ph})", ids)
                    order = {int(x): i for i, x in enumerate(ids)}
                    rows.sort(key=lambda r: order.get(r["id"], 9999))
            elif mode == "material":
                rows = q_all("SELECT * FROM qdb.questions WHERE material_ref=? ORDER BY id LIMIT ?", (ref, size))
            elif mode == "fav":
                rows = q_all(f"""SELECT q.* {J}
                                WHERE q.qid IN (SELECT qid FROM favorites WHERE user_id=?){cond}
                                ORDER BY RANDOM() LIMIT ?""", (uid, uid, *args, size))
            elif mode == "wrongredo":
                # 错题专项重练：只抽「待重练」的错题，随机打散
                rows = q_all(f"""SELECT q.* {J}
                                WHERE s.wrong>0 AND IFNULL(s.wb_status,'active')='active'{cond}
                                ORDER BY RANDOM() LIMIT ?""", (uid, *args, size))
            elif mode == "wrong":
                # 批3：待重练口径——排除已移出错题本的题（与 pending/active 一致）
                rows = q_all(f"""SELECT q.* {J}
                                WHERE s.wrong>0 AND IFNULL(s.wb_status,'active')='active'{cond}
                                ORDER BY s.wrong DESC, s.ease ASC LIMIT ?""",
                             (uid, *args, size))
            elif mode == "review":
                rows = q_all(f"""SELECT q.* {J}
                                WHERE s.status!='new' AND s.due<=?{cond}
                                ORDER BY s.due ASC, s.ease ASC LIMIT ?""", (uid, today(), *args, size))
            elif mode == "mix":
                # 重复练习题优先：答错 > 遗忘(lapses) > 到期复习（此池不受 exclude 限制，刚做错的也能立刻重练）；
                # 新题仅作补充，且排除近期已练过的，避免无意义重复。
                rows = q_all(f"""SELECT q.* {J}
                                WHERE 1=1{cond} AND (s.wrong>0 OR s.lapses>0 OR (s.status!='new' AND s.due<=?))
                                ORDER BY (CASE WHEN s.wrong>0 THEN 0 WHEN s.lapses>0 THEN 1 ELSE 2 END),
                                         s.due ASC, RANDOM() LIMIT ?""", (uid, today(), *args, size))
                if len(rows) < size:
                    fill = q_all(f"""SELECT q.* {J}
                                    WHERE 1=1{cond} AND {NEW}{excl_clause} ORDER BY RANDOM() LIMIT ?""",
                                 (uid, *ea, size - len(rows)))
                    rows += fill
            else:  # new / study / exam
                rows = q_all(f"""SELECT q.* {J}
                                WHERE {NEW}{cond}{excl_clause} ORDER BY RANDOM() LIMIT ?""", (uid, *ea, size))
            if rows:
                ensure_srs_rows(uid, [r["qid"] for r in rows])   # 抽到的题补齐进度行（一次事务）
            # 第 13 条：reveal=1 时一次返回整卷完整卡（模考组卷用），省去前端 N+1 逐题请求。
            full = g("reveal", "0") == "1"
            return self._send(200, {"mode": mode, "count": len(rows),
                                    "cards": [clean_card(r, reveal=full, uid=uid) for r in rows]})

        if path == "/api/question":
            uid = need_uid(g("token"))
            r = q_one("SELECT * FROM qdb.questions WHERE id=?", (_int(g("id"), 0),))
            if not r:
                return self._send(404, {"error": "no such question"})
            # 第 11 条：reveal=0（复习第一步回忆阶段）只给题干与无答案标记的选项，
            # 连 ask_model/verified 等线索也剥离；默认 reveal=1 完全兼容旧调用。
            reveal = g("reveal", "1") != "0"
            srs = q_one("SELECT * FROM srs WHERE qid=? AND user_id=?", (r["qid"], uid))
            if not srs:   # 按需生成：直接看某题也补一条空白进度，详情页/收藏才能正常标状态
                ensure_srs_rows(uid, [r["qid"]])
                srs = q_one("SELECT * FROM srs WHERE qid=? AND user_id=?", (r["qid"], uid))
            return self._send(200, {"card": clean_card(r, reveal=reveal, uid=uid,
                                                       strict=not reveal), "srs": srs})

        if path == "/api/attempts":
            # 第 11 条：待自评 attempt 列表（下次进入练习/复习时浮现，避免记录沉底）
            uid = need_uid(g("token"))
            pending_only = g("pending", "1") != "0"
            if pending_only:
                rows = q_all("""SELECT a.*, q.module, q.category, q.kadian, q.stem
                                FROM attempts a LEFT JOIN qdb.questions q ON q.qid=a.qid
                                WHERE a.user_id=? AND a.graded=0 ORDER BY a.ts""", (uid,))
            else:
                rows = q_all("""SELECT a.*, q.module, q.category, q.kadian, q.stem
                                FROM attempts a LEFT JOIN qdb.questions q ON q.qid=a.qid
                                WHERE a.user_id=? ORDER BY a.ts DESC LIMIT 200""", (uid,))
            out = []
            for r in rows:
                plain = re.sub(r"<[^>]+>", "", r["stem"] or "").strip()
                out.append({
                    "attempt_key": r["attempt_key"], "id": r["qid_int"], "qid": r["qid"],
                    "choice": r["choice"], "correct": r["correct"], "answer": r["answer"],
                    "timeout": r["timeout"], "ts": r["ts"], "graded": r["graded"], "grade": r["grade"],
                    "module": r["module"], "category": r["category"],
                    "kadian": r["kadian"], "stem": plain[:90],
                })
            return self._send(200, {"count": len(out), "items": out})

        if path == "/api/browse":
            page = max(1, _int(g("page"), 1)); size = max(1, min(100, _int(g("size"), 25)))
            uid = need_uid(g("token"))
            cond, args = build_where(g("module"), g("category"), g("kadian"), exact_kadian=True)
            region = g("region"); year = g("year"); kw = g("q")
            only = g("only")  # wrong | fav | mastered
            a2, b2 = list(args), list(args)
            if only == "wrong":
                cond += " AND s.wrong>0 AND IFNULL(s.wb_status,'active')='active'"
            elif only == "mastered":
                cond += " AND s.wrong>0 AND s.wb_status='cleared'"
            elif only == "fav":
                cond += " AND q.qid IN (SELECT qid FROM favorites WHERE user_id=?)"
                a2.append(uid); b2.append(uid)
            if region:
                cond += " AND q.region=?"; a2.append(region); b2.append(region)
            if year:
                cond += " AND q.year=?"; a2.append(year); b2.append(year)
            if kw:
                cond += " AND (q.stem LIKE ? OR q.kadian LIKE ?)"; a2 += ["%" + kw + "%"] * 2; b2 += ["%" + kw + "%"] * 2
            # LEFT JOIN：没进度行的题也列出（空白进度 = 新题），不再依赖预铺行
            total = q_one(f"""SELECT COUNT(*) n FROM qdb.questions q LEFT JOIN srs s ON s.qid=q.qid AND s.user_id=?
                              WHERE 1=1{cond}""", (uid, *b2))["n"]
            rows = q_all(f"""SELECT q.id,q.qid,q.module,q.category,q.kadian,q.region,q.year,q.answer,q.has_image,q.ask_model,
                            IFNULL(s.status,'new') status,s.due,s.interval,
                            IFNULL(s.correct,0) correct,IFNULL(s.wrong,0) wrong,
                            IFNULL(s.wb_status,'active') wb_status,
                            CASE WHEN f.qid IS NOT NULL THEN 1 ELSE 0 END fav
                            FROM qdb.questions q
                            LEFT JOIN srs s ON s.qid=q.qid AND s.user_id=?
                            LEFT JOIN favorites f ON f.qid=q.qid AND f.user_id=?
                            WHERE 1=1{cond}
                            ORDER BY q.module,q.category,q.year DESC LIMIT ? OFFSET ?""",
                         (uid, uid, *a2, size, (page - 1) * size))
            return self._send(200, {"total": total, "page": page, "size": size, "rows": rows})

        if path == "/api/kadian":
            cond, args = build_where(g("module"), g("category"), "")
            kw = (g("q") or "").strip()
            if kw:
                cond += " AND q.kadian LIKE ?"
                args = (*args, "%" + kw + "%")
            base = f"""FROM qdb.questions q WHERE 1=1{cond}"""
            total = q_one("SELECT COUNT(*) n FROM (SELECT q.kadian kd " + base +
                          " GROUP BY q.kadian)", tuple(args))["n"]
            page = max(1, _int(g("page"), 1)); size = max(1, min(100, _int(g("size"), 24)))
            rows = q_all(f"""SELECT q.kadian kd, q.module m, q.category c, COUNT(*) n,
                            MIN(q.mother) mother
                            {base} GROUP BY q.kadian ORDER BY n DESC LIMIT ? OFFSET ?""",
                         (*args, size, (page - 1) * size))
            return self._send(200, {"rows": rows, "total": total, "page": page, "size": size})

        if path == "/api/facets":
            return self._send(200, {
                "regions": [r["region"] for r in q_all("SELECT DISTINCT region FROM qdb.questions WHERE region!='' ORDER BY region")],
                "years": [r["year"] for r in q_all("SELECT DISTINCT year FROM qdb.questions WHERE year!='' ORDER BY year DESC")],
            })

        if path == "/api/favs":
            uid = need_uid(g("token"))
            ids = [r["qid"] for r in q_all("SELECT qid FROM favorites WHERE user_id=?", (uid,))]
            return self._send(200, {"ids": ids})

        if path == "/api/heatmap":
            days = max(30, min(365, _int(g("days"), 120)))
            uid = need_uid(g("token"))
            ev, evargs = study_events(uid)
            rows = q_all(f"""SELECT d, COUNT(*) n FROM {ev}
                            GROUP BY d ORDER BY d DESC LIMIT ?""", (*evargs, days))
            return self._send(200, {"days": [{"d": r["d"], "n": r["n"]} for r in reversed(rows)]})

        if path == "/api/streak":
            uid = need_uid(g("token"))
            ev, evargs = study_events(uid)
            dates = [r["d"] for r in q_all(f"SELECT DISTINCT d FROM {ev} ORDER BY d DESC", evargs)]
            dset = set(dates)
            cur = 0
            probe = datetime.date.today()
            # 今天没学也不断签：从昨天开始数
            if probe.isoformat() not in dset and dates:
                probe = probe - datetime.timedelta(days=1)
            while probe.isoformat() in dset:
                cur += 1
                probe -= datetime.timedelta(days=1)
            # best streak
            best = 0; run = 0; prev = None
            for d in sorted(dset):
                dt = datetime.date.fromisoformat(d)
                if prev and (dt - prev).days == 1:
                    run += 1
                else:
                    run = 1
                best = max(best, run); prev = dt
            # 排雷批1②：目标按 user_id 隔离；新键缺省时回退旧全局值，平滑迁移不丢老用户设置。
            _goal_raw = get_setting("daily_goal:" + uid)
            if _goal_raw is None:
                _goal_raw = get_setting("daily_goal", "20")
            try:
                goal = max(1, min(500, int(_goal_raw)))
            except (TypeError, ValueError):
                goal = 20
            # 批3：与 studied_today 用同一事件口径（作答即计、排除 day_dup 轨迹）。
            today_n = q_one(f"SELECT COUNT(*) n FROM {ev} WHERE d=?", (*evargs, today()))["n"]
            return self._send(200, {"current": cur, "best": best, "goal": goal, "today": today_n})

        if path == "/api/accuracy":
            uid = need_uid(g("token"))
            def agg(col):
                return q_all(f"""SELECT q.{col} k, COUNT(*) n, SUM(s.correct) c, SUM(s.wrong) w
                                FROM qdb.questions q JOIN srs s ON s.qid=q.qid AND s.user_id=?
                                WHERE s.status!='new' GROUP BY q.{col} HAVING n>=1 ORDER BY n DESC LIMIT 40""", (uid,))
            return self._send(200, {
                "module": agg("module"), "category": agg("category"),
                "region": agg("region"), "year": agg("year"),
            })

        if path == "/api/weak":
            uid = need_uid(g("token"))
            rows = q_all("""SELECT q.kadian kd, q.module m, q.category cat, COUNT(*) seen,
                            SUM(s.correct) c, SUM(s.wrong) w, SUM(s.lapses) lp, MIN(s.ease) ease
                            FROM qdb.questions q JOIN srs s ON s.qid=q.qid AND s.user_id=?
                            WHERE s.status!='new' GROUP BY q.kadian
                            HAVING seen>=1 AND (w>0 OR lp>0)
                            ORDER BY (CAST(w AS REAL)+lp)/seen DESC, ease ASC LIMIT 30""", (uid,))
            for r in rows:
                tot = (r["c"] or 0) + (r["w"] or 0)
                r["acc"] = round((r["c"] or 0) / tot * 100, 1) if tot else 0
            return self._send(200, {"rows": rows})

        if path == "/api/materials":
            # 第 14 条：支持模块/关键词筛选；纯图片材料组（无文字摘要）用考点兜底。
            size = max(1, min(100, _int(g("size"), 50)))
            module = (g("module") or "").strip()
            kw = (g("q") or "").strip()
            cond = " WHERE material_ref!=''"
            args = []
            if module:
                cond += " AND module=?"; args.append(module)
            grp = f"""SELECT material_ref ref, COUNT(*) n, MIN(id) rep
                      FROM qdb.questions{cond} GROUP BY material_ref HAVING n>=2"""
            where2 = " WHERE 1=1"; args2 = list(args)
            if kw:
                where2 += " AND (q.kadian LIKE ? OR IFNULL(q.material,'') LIKE ?)"
                args2 += ["%" + kw + "%", "%" + kw + "%"]
            rows = q_all(f"""SELECT g.ref, g.n, q.id rep_id, q.material, q.kadian, q.module
                             FROM ({grp}) g JOIN qdb.questions q ON q.id=g.rep{where2}
                             ORDER BY g.n DESC LIMIT ?""", (*args2, size))
            out = []
            for r in rows:
                # 先剥离疑点/解析块，避免材料组列表页剧透答案
                snippet = re.sub(r"<[^>]+>", " ", strip_leak_blocks(r["material"] or ""))
                snippet = re.sub(r"\s+", " ", snippet).strip()[:70]
                is_image_only = not snippet
                if is_image_only:
                    # 纯图片材料：用考点/模块做兜底摘要，不让卡片显示成空白或"…"
                    kd = re.sub(r"\s+", " ", (r["kadian"] or "").strip())
                    snippet = ("📷 图表材料 · " + (kd.split("/")[-1][:46] if kd else (r["module"] or "材料题")))
                out.append({"ref": r["ref"], "n": r["n"], "rep_id": r["rep_id"],
                            "snippet": snippet, "module": r["module"],
                            "image_only": 1 if is_image_only else 0})
            dropped = sum(1 for r in rows if r["kadian"] is None)
            return self._send(200, {"rows": out, "dropped": dropped})

        if path == "/api/doubts":
            page = max(1, _int(g("page"), 1)); size = max(1, min(50, _int(g("size"), 20)))
            only = g("only")  # pending
            # 复核状态按账号隔离：join 必须带 ds.user_id=当前uid。
            # 未登录时 uid 置为空串，空串永远不匹配任何 user_id，确保看不到他人复核记录。
            uid = auth_uid(g("token")) or ""
            cond = "q.doubt!=''"; args = [uid]
            if only == "pending":
                cond += " AND (ds.status IS NULL OR ds.status='')"
            total = q_one(f"""SELECT COUNT(*) n FROM qdb.questions q
                             LEFT JOIN doubt_status ds ON ds.qid=q.qid AND ds.user_id=?
                             WHERE {cond}""", args)["n"]
            rows = q_all(f"""SELECT q.id,q.qid,q.module,q.category,q.kadian,q.region,q.year,q.doubt,
                            ds.status ds_status, ds.note ds_note
                            FROM qdb.questions q
                            LEFT JOIN doubt_status ds ON ds.qid=q.qid AND ds.user_id=?
                            WHERE {cond} ORDER BY q.module,q.category LIMIT ? OFFSET ?""",
                         args + [size, (page - 1) * size])
            for r in rows:   # 去掉 callout 标记，避免前端渲染出 '[!warning]' 字样
                r["doubt"] = re.sub(r"\[!\w+\]\s*", "", (r.get("doubt") or "")).strip()
            return self._send(200, {"total": total, "page": page, "size": size, "rows": rows})

        if path == "/api/exam/history":
            uid = need_uid(g("token"))
            rows = q_all("SELECT * FROM exam_history WHERE user_id=? ORDER BY id DESC LIMIT 30", (uid,))
            return self._send(200, {"rows": rows})

        # ---------- 账号 ----------
        if path == "/api/users":
            # 仅返回「当前登录者自己」的信息；不再列出全部账号，避免泄露他人昵称
            uid = need_uid(g("token"))
            u = q_one("SELECT id,name,username,anon,created FROM users WHERE id=?", (uid,))
            return self._send(200, {"users": [u] if u else [], "me": u, "max": 0})
        if path == "/api/auth/me":
            uid = auth_uid(g("token"))
            if not uid:
                return self._send(200, {"ok": False})
            u = q_one("SELECT id,name,username,anon,IFNULL(theme,'') theme FROM users WHERE id=?", (uid,))
            return self._send(200, {"ok": True, "user": u})

        # ---------- 功能1：错题本统计 ----------
        if path == "/api/wrongbook/stats":
            # 批3：统一待重练口径。pending=active，mastered=cleared，total=pending+mastered。
            uid = need_uid(g("token"))
            pending = q_one("""SELECT COUNT(*) n FROM srs WHERE user_id=? AND wrong>0
                               AND IFNULL(wb_status,'active')='active'""", (uid,))["n"]
            mastered = q_one("""SELECT COUNT(*) n FROM srs WHERE user_id=? AND wrong>0
                                AND wb_status='cleared'""", (uid,))["n"]
            total = pending + mastered
            return self._send(200, {"total": total, "mastered": mastered, "pending": pending})

        # ---------- 功能4：题干关键词搜题 ----------
        if path == "/api/search":
            uid = need_uid(g("token"))
            kw = (g("q") or "").strip()
            size = max(1, min(60, _int(g("size"), 30)))
            if not kw:
                return self._send(200, {"total": 0, "rows": []})
            cond, args = build_where(g("module"), g("category"), "")
            region, year = g("region"), g("year")
            if region:
                cond += " AND q.region=?"; args.append(region)
            if year:
                cond += " AND q.year=?"; args.append(year)
            like, pre = "%" + kw + "%", kw + "%"
            total = q_one(f"""SELECT COUNT(*) n FROM qdb.questions q LEFT JOIN srs s ON s.qid=q.qid AND s.user_id=?
                              WHERE (q.stem LIKE ? OR q.kadian LIKE ?){cond}""",
                          (uid, like, like, *args))["n"]
            rows = q_all(f"""SELECT q.id,q.qid,q.module,q.category,q.kadian,q.region,q.year,q.stem,
                                    q.answer,q.ask_model,s.wrong,IFNULL(s.status,'new') status,
                                    (SELECT 1 FROM favorites f WHERE f.qid=q.qid AND f.user_id=?) fav
                             FROM qdb.questions q LEFT JOIN srs s ON s.qid=q.qid AND s.user_id=?
                             WHERE (q.stem LIKE ? OR q.kadian LIKE ?){cond}
                             ORDER BY (CASE WHEN q.stem LIKE ? THEN 0 ELSE 1 END), q.id LIMIT ?""",
                         (uid, uid, like, like, *args, pre, size))
            out = []
            for r in rows:
                d = {k: r[k] for k in ("id", "qid", "module", "category", "kadian",
                                       "region", "year", "answer", "wrong", "status", "fav")}
                d["snippet"] = plain_text(r["stem"], 20)      # 题干前 20 字摘要
                out.append(d)
            return self._send(200, {"total": total, "rows": out})

        # ---------- 功能5：Markdown 导出 ----------
        if path == "/api/export/wrongbook":
            uid = need_uid(g("token"))
            rows = q_all("""SELECT q.id,q.qid,q.module,q.category,q.kadian,q.stem,q.options,q.answer,
                                   q.analysis,q.reasoning,q.fastest,q.pitfalls,
                                   s.wrong,s.correct,s.last_choice,s.wb_status
                            FROM qdb.questions q JOIN srs s ON s.qid=q.qid AND s.user_id=?
                            WHERE s.wrong>0 ORDER BY q.module, s.wrong DESC, q.id""", (uid,))
            bymod = {}
            for r in rows:
                bymod.setdefault(r["module"] or "未分类", []).append(r)
            L = [f"# 错题本 · {today()}", "",
                 f"> 共 {len(rows)} 题 · 待重练 {sum(1 for r in rows if (r['wb_status'] or 'active') != 'cleared')} "
                 f"· 已掌握 {sum(1 for r in rows if r['wb_status'] == 'cleared')}", ""]
            for mod, items in bymod.items():
                L.append(f"## {mod}（{len(items)} 题）")
                for i, r in enumerate(items, 1):
                    L.append(f"\n### {i}. {plain_text(r['kadian'], 40) or '未命名考点'}")
                    L.append(f"- **题干**：{plain_text(r['stem'], 300)}")
                    try:
                        opts = json.loads(r["options"] or "[]")
                    except Exception:
                        opts = []
                    if opts:
                        L.append("- **选项**：" + " / ".join(
                            f"{o.get('key','')}. {plain_text(o.get('html') or o.get('label',''), 60)}" for o in opts))
                    L.append(f"- **你的答案**：{r['last_choice'] or '—'}")
                    L.append(f"- **正确答案**：{r['answer'] or '—'}")
                    L.append(f"- **错误次数**：{r['wrong'] or 0}　**答对次数**：{r['correct'] or 0}")
                    L.append(f"- **状态**：{'✅ 已掌握（已移出待重练）' if r['wb_status']=='cleared' else '🔁 待重练'}")
                    if r["analysis"]:
                        L.append(f"- **官方解析**：{plain_text(r['analysis'], 500)}")
                    elif r["reasoning"]:
                        L.append(f"- **推理链**：{plain_text(r['reasoning'], 500)}")
                    if r["pitfalls"]:
                        L.append(f"- **易错点**：{plain_text(r['pitfalls'], 300)}")
                    L.append(f"- [查看详情](#/detail?id={r['id']})")
            return self._send(200, {"filename": f"错题本_{today().replace('-','')}.md",
                                    "count": len(rows), "text": "\n".join(L) + "\n"})

        if path == "/api/export/notes":
            uid = need_uid(g("token"))
            rows = q_all("""SELECT q.id,q.qid,q.module,q.kadian,q.stem,n.text,n.updated
                            FROM notes n JOIN qdb.questions q ON q.qid=n.qid
                            WHERE n.user_id=? AND TRIM(IFNULL(n.text,''))!=''
                            ORDER BY q.module, n.updated DESC""", (uid,))
            bymod = {}
            for r in rows:
                bymod.setdefault(r["module"] or "未分类", []).append(r)
            L = [f"# 我的笔记 · {today()}", "", f"> 共 {len(rows)} 条笔记", ""]
            for mod, items in bymod.items():
                L.append(f"## {mod}（{len(items)} 条）")
                for i, r in enumerate(items, 1):
                    L.append(f"\n### {i}. {plain_text(r['kadian'], 40) or '未命名考点'}")
                    L.append(f"- **题干摘要**：{plain_text(r['stem'], 80)}")
                    L.append(f"- **更新时间**：{r['updated'] or '—'}")
                    L.append(f"\n{r['text']}\n")
            return self._send(200, {"filename": f"我的笔记_{today().replace('-','')}.md",
                                    "count": len(rows), "text": "\n".join(L) + "\n"})

        return self._send(404, {"error": "no api"})

    # ---------- POST API ----------
    def _apply_grade(self, eqid, grade, uid=DEFAULT_UID, timeout=0, choice=None,
                     actual_correct=None, srs_day=None):
        """排雷批3：一次评分写入。调用方须持 _LOCK 事务。

        约束：actual_correct 必须是服务端判分的 0/1（未作答题不得调用，禁止用 grade 推断对错）。
        grade 是用户原始自评档位，原样写入 reviews.grade；effective_grade 按规则换算后
        驱动 sm2.grade_state——sm2.py 的 ease 公式/初值/下限/初始间隔/倍率一律不改。

        有效 grade：错→1（强制回落）；对且自评<3→3；其余用原 grade。
        同日同题不对称去重（UTC+8 自然日）：
          首次评分 → 正常推进；
          后续答对 → 只记轨迹，不推进 interval / 不累加 correct / 不加错题连对；
          首对后错 → 覆盖（回落、reps 归零、错题本 active 连对清零、wrong+1）；
          首错后再错 → 只记轨迹，不重复 lapse、不累加 wrong。
        interval 上限 365 天，封顶后同步重算 due。返回 dict 含 srs_applied/day_dup。
        """
        if actual_correct not in (0, 1):
            raise ValueError("actual_correct must be 0/1 (server-scored only)")
        grade = int(grade)
        day = srs_day or srs_day_now()

        # 有效 grade（只影响间隔计算，sm2.py 不动）
        if actual_correct == 0:
            eff = 1
        elif grade < 3:
            eff = 3
        else:
            eff = grade

        st = q_one("SELECT * FROM srs WHERE qid=? AND user_id=?", (eqid, uid))
        if not st:
            return None
        before = st["interval"]
        correct = actual_correct

        # 同日去重：dup_day 记录当天首评日期，dup_day_correct 记首评对错
        dup_same_day = (st["dup_day"] == day)
        first_correct = st["dup_day_correct"]
        if not dup_same_day:
            srs_applied = 1                       # 当日首次评分 → 正常推进
        elif correct == 1:
            srs_applied = 0                       # 后续答对 → 只记轨迹
        elif first_correct == 1:
            srs_applied = 1                       # 首对后错 → 覆盖推进（回落）
        else:
            srs_applied = 0                       # 首错后重复错 → 只记轨迹
        day_dup = 1 if dup_same_day else 0

        if srs_applied:
            new = sm2.grade_state(st, eff)        # 用有效 grade 驱动，sm2.py 不变
            if new["interval"] > 365:             # 365 封顶 + 同步重算 due
                new["interval"] = 365
                new["due"] = srs_due_cap()
            wrong_now = (st["wrong"] or 0) + (0 if correct else 1)
            streak = st["wb_streak"] or 0
            wb = st["wb_status"] or "active"
            if wrong_now > 0:                     # 只有错过题的题才在错题本里
                if correct:
                    streak += 1
                    if streak >= 2:
                        wb = "cleared"            # 两个不同自然日连续答对 → 移出
                else:
                    streak = 0
                    wb = "active"                 # 答错 → 回待重练（即便自评"熟悉"）
            db().execute("""UPDATE srs SET status=?,ease=?,interval=?,repetitions=?,lapses=?,due=?,
                            last_review=?, correct=correct+?, wrong=wrong+?, wb_status=?, wb_streak=?,
                            last_choice=COALESCE(?,last_choice), dup_day=?, dup_day_correct=?
                            WHERE qid=? AND user_id=?""",
                         (new["status"], new["ease"], new["interval"], new["repetitions"], new["lapses"],
                          new["due"], now(), correct, 0 if correct else 1, wb, streak, choice,
                          day, correct, eqid, uid))
            interval_after, ease_after = new["interval"], new["ease"]
        else:
            # 只记轨迹：srs 主表状态/计数/dup_day 一律不动
            new = {"status": st["status"], "ease": st["ease"], "interval": st["interval"],
                   "repetitions": st["repetitions"], "lapses": st["lapses"], "due": st["due"]}
            interval_after, ease_after = st["interval"], st["ease"]

        # reviews 轨迹：原始 grade + effective_grade + srs_day + srs_applied + day_dup
        db().execute("""INSERT INTO reviews(qid,user_id,grade,effective_grade,ts,interval_before,
                        interval_after,ease,timeout,srs_day,srs_applied,day_dup)
                        VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                     (eqid, uid, grade, eff, now(), before, interval_after, ease_after,
                      1 if timeout else 0, day, srs_applied, day_dup))
        new.update({"srs_applied": srs_applied, "day_dup": day_dup,
                    "effective_grade": eff, "srs_day": day, "correct": correct})
        return new

    def api_theme(self, p):
        """第二批四主题：把主题偏好存到当前账号（跨设备同步）。"""
        uid = need_uid(p.get("token"))
        t = (p.get("theme") or "").strip()
        if t not in ("A", "B", "C", "D", "auto"):
            return self._send(400, {"error": "invalid theme"})
        with _LOCK:
            db().execute("UPDATE users SET theme=? WHERE id=?", (t, uid))
            db().commit()
        return self._send(200, {"ok": True, "theme": t})

    def api_answer(self, p):
        """第 11 条：作答即落库。服务端判分写 attempts（待自评），首次锁定 choice/correct。

        入参 id / choice / attempt_key(UUID) / timeout。同 (user_id, attempt_key) 重复提交
        幂等：choice/correct 不被覆盖（看解析后改选无效），返回首次结果。
        本接口只写 attempts，不碰 srs/reviews/错题本（那些留给自评 api_grade）。"""
        akey = (p.get("attempt_key") or "").strip()
        if not _UUID_RE.match(akey):
            return self._send(400, {"error": "invalid attempt_key"})
        try:
            qid_int = int(p.get("id"))
        except Exception:
            return self._send(400, {"error": "id required"})
        uid = need_uid(p.get("token"))
        eqid = resolve_qid(qid_int)
        if not eqid:
            return self._send(404, {"error": "no such question"})
        choice = (p.get("choice") or "").strip()[:4].upper()
        timeout = 1 if p.get("timeout") else 0
        # 服务端判分：以题库标准答案比对，不信任前端传来的对错
        row = q_one("SELECT answer FROM qdb.questions WHERE qid=?", (eqid,))
        answer = (row["answer"] or "").strip().upper() if row else ""
        correct = 1 if (choice and choice == answer) else 0
        with _LOCK:
            exist = q_one("SELECT * FROM attempts WHERE user_id=? AND attempt_key=?", (uid, akey))
            if exist:
                # 幂等 + 锁定：首次提交后 choice/correct 不再改（看解析后改选无效）
                return self._send(200, {"ok": True, "attempt_key": akey, "eqid": eqid,
                                        "correct": exist["correct"], "choice": exist["choice"],
                                        "duplicate": True})
            db().execute("""INSERT INTO attempts
                (attempt_key,user_id,qid,qid_int,choice,correct,answer,timeout,ts,graded,grade)
                VALUES(?,?,?,?,?,?,?,?,?,0,NULL)""",
                (akey, uid, eqid, qid_int, choice or None, correct, answer or None, timeout, now()))
            db().commit()
        return self._send(200, {"ok": True, "attempt_key": akey, "eqid": eqid,
                                "correct": correct, "choice": choice, "duplicate": False})

    def api_grade(self, p):
        """第 11 条：自评。带 attempt_key 时校验归属/qid/档位，且幂等（间隔只算一次）。"""
        try:
            qid_int = int(p.get("id")); grade = int(p.get("grade"))
        except Exception:
            return self._send(400, {"error": "id/grade required"})
        if grade not in VALID_GRADES:
            return self._send(400, {"error": "invalid grade", "valid": list(VALID_GRADES)})
        uid = need_uid(p.get("token"))
        akey = (p.get("attempt_key") or "").strip()
        # 排雷批2：无 attempt_key 的自评一律拒绝——否则前端可跳过作答直接 POST grade=5
        # 刷 SRS/错题本。正常作答路径（doGrade/待自评补评/超时）都带 attempt_key；
        # 模考走 /api/exam/submit 服务端判分，不经过此接口。
        if not akey:
            return self._send(400, {"error": "自评必须提供 attempt_key（请先作答）"})
        timeout = 1 if p.get("timeout") else 0
        choice = (p.get("choice") or "").strip()[:4].upper() or None
        actual_correct = None
        eqid = resolve_qid(qid_int)
        if not eqid:
            return self._send(404, {"error": "no such question"})
        # 带 attempt_key → 校验 attempt 归属 + qid 一致 + 幂等
        attempt = None
        if akey:
            if not _UUID_RE.match(akey):
                return self._send(400, {"error": "invalid attempt_key"})
            attempt = q_one("SELECT * FROM attempts WHERE user_id=? AND attempt_key=?", (uid, akey))
            if not attempt:
                return self._send(400, {"error": "attempt not found or not owned"})
            if attempt["qid"] != eqid:
                return self._send(400, {"error": "attempt qid mismatch"})
            if attempt["graded"]:
                # 已自评：直接返回既有 SRS 状态，不重复计算间隔（连点自评幂等）
                st0 = q_one("SELECT * FROM srs WHERE qid=? AND user_id=?", (eqid, uid))
                return self._send(200, {"ok": True, "eqid": eqid, "duplicate": True,
                                        "srs_applied": 0, "day_dup": 0, **(st0 or {})})
            # 用 attempt 首次锁定的 choice/timeout/服务端判分，忽略前端重传（防改选/伪造）
            choice = attempt["choice"] or None
            timeout = attempt["timeout"] or 0
            actual_correct = attempt["correct"]
            # 批3：srs_day 取 attempt 作答日期（UTC+8）；跨日补评仍归作答当日。
            # attempt.ts 由 now() 写入，本机时区即 UTC+8，前 10 位为 YYYY-MM-DD。
            srs_day = (attempt["ts"] or "")[:10] or srs_day_now()
        st = q_one("SELECT * FROM srs WHERE qid=? AND user_id=?", (eqid, uid))
        if not st:   # 按需生成：极端情况下（旧缓存页面、外部写入）也能正常评分
            ensure_srs_rows(uid, [eqid])
            st = q_one("SELECT * FROM srs WHERE qid=? AND user_id=?", (eqid, uid))
        with _LOCK:
            new = self._apply_grade(eqid, grade, uid, timeout, choice, actual_correct, srs_day)
            if attempt:
                db().execute("UPDATE attempts SET graded=1, grade=? WHERE user_id=? AND attempt_key=?",
                             (grade, uid, akey))
            db().commit()
        return self._send(200, {"ok": True, "eqid": eqid,
                                "duplicate": False, **(new or {})})

    def api_note(self, p):
        eqid = resolve_qid(int(p.get("id", 0)))
        if not eqid:
            return self._send(404, {"error": "no question"})
        uid = need_uid(p.get("token"))
        text = (p.get("text") or "").strip()
        # 排雷批2：笔记长度上限 2000 字符，超长 400 不落库
        if len(text) > 2000:
            return self._send(400, {"error": "笔记最多 2000 字"})
        with _LOCK:
            if text:
                db().execute("INSERT OR REPLACE INTO notes(qid,user_id,text,updated) VALUES(?,?,?,?)",
                             (eqid, uid, text, now()))
            else:
                db().execute("DELETE FROM notes WHERE qid=? AND user_id=?", (eqid, uid))
            db().commit()
        return self._send(200, {"ok": True, "text": text})

    def api_fav(self, p):
        eqid = resolve_qid(int(p.get("id", 0)))
        if not eqid:
            return self._send(404, {"error": "no question"})
        uid = need_uid(p.get("token"))
        on = bool(p.get("on"))
        ensure_srs_rows(uid, [eqid])   # 没进度行就补一条，保证后续评分/错题本可用
        with _LOCK:
            if on:
                db().execute("INSERT OR IGNORE INTO favorites(qid,user_id,added) VALUES(?,?,?)", (eqid, uid, now()))
            else:
                db().execute("DELETE FROM favorites WHERE qid=? AND user_id=?", (eqid, uid))
            db().commit()
        return self._send(200, {"ok": True, "on": on})

    def api_goal(self, p):
        # 排雷批1②：按 user_id 隔离 + 验 token + 值域校验。
        # 旧实现把所有用户目标存进全局 settings['daily_goal']，游客之间互相覆盖。
        uid = need_uid(p.get("token"))   # 未登录 → 401（上层统一转）
        raw = p.get("value")
        # 值域校验：只接受 1~500 的整数（含纯数字字符串），非法值明确 400 不静默 clamp。
        try:
            if isinstance(raw, bool):
                raise ValueError
            v = int(raw)
            if str(v) != str(raw).strip() and not isinstance(raw, int):
                raise ValueError   # 拒绝 "20abc" / "20.5" 等宽松转换
        except (TypeError, ValueError):
            return self._send(400, {"error": "目标必须是 1~500 的整数"})
        if v < 1 or v > 500:
            return self._send(400, {"error": "目标必须在 1~500 之间"})
        with _LOCK:
            db().execute("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)",
                         ("daily_goal:" + uid, str(v)))
            db().commit()
        return self._send(200, {"ok": True, "goal": v})

    def api_doubt(self, p):
        eqid = resolve_qid(int(p.get("id", 0)))
        if not eqid:
            return self._send(404, {"error": "no question"})
        uid = need_uid(p.get("token"))
        status = (p.get("status") or "").strip()
        note = (p.get("note") or "").strip()
        with _LOCK:
            if status or note:
                db().execute("INSERT OR REPLACE INTO doubt_status(qid,user_id,status,note,updated) VALUES(?,?,?,?,?)",
                             (eqid, uid, status, note, now()))
            else:
                db().execute("DELETE FROM doubt_status WHERE qid=? AND user_id=?", (eqid, uid))
            db().commit()
        return self._send(200, {"ok": True, "status": status})

    def api_exam_submit(self, p):
        # 排雷批2：信任边界——服务端按题库答案判分 + 卷级幂等 + 输入校验。
        # 前端只提交每题 choice（A/B/C/D），correct/得分/SRS/错题本全由服务端算，
        # 伪造 correct 字段一律忽略。
        uid = need_uid(p.get("token"))

        # --- 输入校验：exam_key 幂等键（UUID）---
        ekey = (p.get("exam_key") or "").strip()
        if not ekey or not _UUID_RE.match(ekey):
            return self._send(400, {"error": "invalid exam_key"})

        # --- 输入校验：items 必须是数组，条数 1~200，题量一致 ---
        items = p.get("items")
        if not isinstance(items, list) or not (1 <= len(items) <= 200):
            return self._send(400, {"error": "items 必须是 1~200 条的数组"})
        try:
            title = (p.get("title") or "模拟考试").strip()[:40]
            duration = int(p.get("duration") or 0)
        except (TypeError, ValueError):
            return self._send(400, {"error": "invalid duration"})
        if duration < 0 or duration > 86400:
            return self._send(400, {"error": "duration 超出范围"})

        # --- 幂等检查：同 exam_key 已交过 → 直接返回原结果，不重复判分/写库 ---
        prior = q_one("SELECT result FROM exam_submissions WHERE user_id=? AND exam_key=?", (uid, ekey))
        if prior:
            try:
                result = json.loads(prior["result"])
            except Exception:
                result = {}
            return self._send(200, {**result, "duplicate": True})

        # --- 逐题解析 + choice 合法值校验 + id 存在性 + 去重 ---
        parsed = []   # (eqid, choice_or_None, answer, timeout)
        seen = set()
        for it in items:
            if not isinstance(it, dict):
                return self._send(400, {"error": "item 格式非法"})
            try:
                id_int = int(it.get("id", 0) or 0)
            except (TypeError, ValueError):
                return self._send(400, {"error": "item id 非法"})
            eqid = resolve_qid(id_int)
            if not eqid:
                return self._send(404, {"error": "题目不存在"})
            if eqid in seen:
                return self._send(400, {"error": "交卷题目重复"})
            seen.add(eqid)
            # 服务端按题库答案判分：读 answer（A/B/C/D）
            row = q_one("SELECT answer FROM qdb.questions WHERE id=?", (id_int,))
            answer = (row["answer"] or "").strip().upper() if row else ""
            raw_choice = it.get("choice")
            # 未作答：choice 缺省/空 → 记 None；显式 answered=False 也视为未作答
            answered = (it.get("answered") is not False and it.get("answered") != 0
                        and raw_choice not in (None, ""))
            choice = None
            if answered:
                if not isinstance(raw_choice, str):
                    return self._send(400, {"error": "choice 非法"})
                choice = raw_choice.strip().upper()
                if choice not in ("A", "B", "C", "D"):
                    return self._send(400, {"error": "choice 必须是 A/B/C/D"})
            # 伪造的 it['correct'] 完全忽略；正确与否只按 choice==answer
            correct_calc = 1 if (answered and answer and choice == answer) else 0
            parsed.append((eqid, choice, answered, correct_calc, 1 if it.get("timeout") else 0))

        total = len(parsed)
        correct = sum(1 for (e, ch, an, c, to) in parsed if c)
        # 只给真正作答的题补 SRS 行，未作答的不碰 SRS/错题本
        ensure_srs_rows(uid, [e for e, ch, an, c, to in parsed if an])

        # 批3：模考以交卷日期为 srs_day（UTC+8）；与练习共用同一套同日同题规则。
        exam_day = srs_day_now()
        applied_n = 0; dup_n = 0; reset_n = 0
        with _LOCK:
            for eqid, choice, answered, correct_calc, timeout in parsed:
                if not answered:
                    continue
                # grade 只决定 SRS 间隔；对错由服务端判分结果 correct_calc 决定（actual_correct）。
                # 自评档位：对→4、错→1；实际 effective grade 由 _apply_grade 按批3规则换算。
                r = self._apply_grade(eqid, 4 if correct_calc else 1, uid, timeout, choice,
                                      correct_calc, exam_day)
                if r:
                    applied_n += 1 if r["srs_applied"] else 0
                    if r["day_dup"]:
                        dup_n += 1
                        if r["srs_applied"] and r["correct"] == 0:
                            reset_n += 1          # 首对后错覆盖：本次重置了复习
            score = round(correct / total * 100, 1) if total else 0
            db().execute("""INSERT INTO exam_history(title,total,correct,score,duration,ts,user_id)
                            VALUES(?,?,?,?,?,?,?)""", (title, total, correct, score, duration, now(), uid))
            result = {"ok": True, "total": total, "correct": correct, "score": score,
                      "answered": sum(1 for e, ch, an, c, to in parsed if an),
                      "blank": sum(1 for e, ch, an, c, to in parsed if not an),
                      "srs_applied": applied_n, "day_dup": dup_n, "srs_reset": reset_n}
            # 幂等落库：与判分/历史写入同一事务，保证一致
            db().execute("INSERT INTO exam_submissions(exam_key,user_id,result,ts) VALUES(?,?,?,?)",
                         (ekey, uid, json.dumps(result, ensure_ascii=False), now()))
            db().commit()
        return self._send(200, result)


    # ---------- 账号：注册 / 登录 / 退出 / 密码 ----------
    def _new_uid(self):
        """生成新账号 id（不限制账号数量）。"""
        return "u" + secrets.token_hex(8)

    def _issue(self, uid):
        """签发新 token 并返回账号公开信息。"""
        tok = new_token()
        try:
            db().execute("UPDATE users SET token=? WHERE id=?", (tok, uid))
            db().commit()
        except Exception:
            db().rollback()
            raise
        r = q_one("SELECT id,name,username,anon FROM users WHERE id=?", (uid,))
        return {"ok": True, "token": tok, "user": {"id": r["id"], "name": r["name"], "username": r["username"], "anon": bool(r["anon"])}}

    def api_auth_register(self, p):
        username = (p.get("username") or "").strip()
        name = (p.get("name") or username).strip()[:12]
        pw = p.get("password") or ""
        if len(username) < 2 or len(username) > 20:
            return self._send(400, {"error": "用户名需 2-20 个字符"})
        if not re.fullmatch(r"[\w一-龥\-]+", username):
            return self._send(400, {"error": "用户名仅支持中文、字母、数字、下划线、连字符"})
        if len(pw) < 6:
            return self._send(400, {"error": "密码至少 6 位"})
        if q_one("SELECT 1 FROM users WHERE username=?", (username,)):
            return self._send(400, {"error": "该用户名已被注册，换一个试试"})
        uid = self._new_uid()
        with _LOCK:
            try:
                db().execute("INSERT INTO users(id,name,username,pw_hash,token,created) VALUES(?,?,?,?,?,?)",
                             (uid, name or username, username, pw_hash(pw), "", now()))
                db().commit()
            except Exception:
                db().rollback()     # 失败整体回滚，不留半截账号
                raise
        return self._send(200, self._issue(uid))

    def api_auth_login(self, p):
        username = (p.get("username") or "").strip()
        pw = p.get("password") or ""
        r = q_one("SELECT * FROM users WHERE username=?", (username,))
        if not r:
            return self._send(401, {"error": "用户名或密码错误"})
        if not r["pw_hash"]:
            # 老账号尚未设置密码：提示前端进入「补设密码」流程
            return self._send(200, {"ok": False, "need_password": True, "username": username})
        if not pw_verify(pw, r["pw_hash"]):
            return self._send(401, {"error": "用户名或密码错误"})
        return self._send(200, self._issue(r["id"]))

    def api_auth_logout(self, p):
        tok = (p.get("token") or "").strip()
        if tok:
            with _LOCK:
                u = q_one("SELECT id,anon FROM users WHERE token=?", (tok,))
                if u and u["anon"]:
                    # 游客账号：退出即彻底清除，不留痕迹
                    for t in ("srs", "reviews", "notes", "favorites", "doubt_status", "exam_history"):
                        db().execute(f"DELETE FROM {t} WHERE user_id=?", (u["id"],))
                    db().execute("DELETE FROM users WHERE id=?", (u["id"],))
                else:
                    db().execute("UPDATE users SET token='' WHERE token=?", (tok,))
                db().commit()
        return self._send(200, {"ok": True})

    def api_auth_guest(self, p):
        """游客模式（匿名）：免注册，自动生成仅本浏览器可见的云端身份。
        数据落服务端但与该 token 绑定；换浏览器/清缓存即新身份，彼此隔离。"""
        uid = self._new_uid()
        suffix = ''.join(secrets.choice("0123456789") for _ in range(4))
        username = "游客" + suffix
        while q_one("SELECT 1 FROM users WHERE username=?", (username,)):
            suffix = ''.join(secrets.choice("0123456789") for _ in range(4))
            username = "游客" + suffix
        with _LOCK:
            try:
                db().execute("INSERT INTO users(id,name,username,pw_hash,token,created,anon) VALUES(?,?,?,?,?,?,1)",
                             (uid, username, username, None, "", now()))
                db().commit()
            except Exception:
                db().rollback()
                raise
        return self._send(200, self._issue(uid))

    def api_auth_upgrade(self, p):
        """游客账号升级为正式账号：设定用户名 + 密码，解除匿名。"""
        uid = need_uid(p.get("token"))
        r = q_one("SELECT * FROM users WHERE id=?", (uid,))
        if not r["anon"]:
            return self._send(400, {"error": "该账号已是正式账号"})
        username = (p.get("username") or "").strip()
        pw = p.get("password") or ""
        if len(username) < 2 or len(username) > 20:
            return self._send(400, {"error": "用户名需 2-20 个字符"})
        if not re.fullmatch(r"[\w一-龥\-]+", username):
            return self._send(400, {"error": "用户名仅支持中文、字母、数字、下划线、连字符"})
        if len(pw) < 6:
            return self._send(400, {"error": "密码至少 6 位"})
        if q_one("SELECT 1 FROM users WHERE username=?", (username,)):
            return self._send(400, {"error": "该用户名已被占用，换一个试试"})
        with _LOCK:
            db().execute("UPDATE users SET username=?, name=?, pw_hash=?, anon=0 WHERE id=?",
                         (username, username, pw_hash(pw), uid))
            db().commit()
        return self._send(200, self._issue(uid))

    def api_auth_password(self, p):
        """修改密码（需已登录）；也用于老账号首次补设密码。"""
        uid = auth_uid(p.get("token"))
        old = p.get("old_password")
        newpw = p.get("password") or ""
        if len(newpw) < 6:
            return self._send(400, {"error": "新密码至少 6 位"})
        if not uid:
            # 未登录 → 走老账号补设：凭用户名 + 该账号当前无密码
            username = (p.get("username") or "").strip()
            r = q_one("SELECT * FROM users WHERE username=?", (username,))
            if not r or r["pw_hash"]:
                return self._send(401, {"error": "请重新登录后再修改密码"})
            uid = r["id"]
        else:
            r = q_one("SELECT * FROM users WHERE id=?", (uid,))
            if r["pw_hash"] and not pw_verify(old or "", r["pw_hash"]):
                return self._send(400, {"error": "原密码不正确"})
        with _LOCK:
            db().execute("UPDATE users SET pw_hash=? WHERE id=?", (pw_hash(newpw), uid))
            db().commit()
        return self._send(200, self._issue(uid))

    def api_auth_claim(self, p):
        """老账号首次补设密码：仅当该账号尚无密码时可用（一次性）。"""
        username = (p.get("username") or "").strip()
        pw = p.get("password") or ""
        legacy_id = (p.get("legacy_id") or "").strip()
        if len(pw) < 6:
            return self._send(400, {"error": "密码至少 6 位"})
        r = q_one("SELECT * FROM users WHERE username=?", (username,))
        if not r:
            return self._send(400, {"error": "账号不存在"})
        if r["pw_hash"]:
            return self._send(400, {"error": "该账号已设置密码，请直接登录"})
        # 必须携带本机此前保存的账号标识，避免陌生人抢注他人老账号
        if legacy_id and legacy_id != r["id"]:
            return self._send(400, {"error": "账号标识不匹配"})
        with _LOCK:
            db().execute("UPDATE users SET pw_hash=? WHERE id=?", (pw_hash(pw), r["id"]))
            db().commit()
        return self._send(200, self._issue(r["id"]))

    def api_users_rename(self, p):
        uid = need_uid(p.get("token"))
        name = (p.get("name") or "").strip()[:12]
        if not name:
            return self._send(400, {"error": "昵称不能为空"})
        with _LOCK:
            db().execute("UPDATE users SET name=? WHERE id=?", (name, uid))
            db().commit()
        return self._send(200, {"ok": True, "name": name})

    def api_users_delete(self, p):
        """删除当前登录账号及其全部学习数据（需再次输入密码确认）。"""
        uid = need_uid(p.get("token"))
        r = q_one("SELECT * FROM users WHERE id=?", (uid,))
        if not pw_verify(p.get("password") or "", r["pw_hash"] or ""):
            return self._send(400, {"error": "密码不正确，删除已取消"})
        with _LOCK:
            for t in ("srs", "reviews", "notes", "favorites", "doubt_status", "exam_history"):
                db().execute(f"DELETE FROM {t} WHERE user_id=?", (uid,))
            db().execute("DELETE FROM users WHERE id=?", (uid,))
            db().commit()
        return self._send(200, {"ok": True})


def main():
    if not os.path.exists(DB_PATH):
        print("[ERR] 数据库不存在，请先运行: python parse.py")
        sys.exit(1)
    ensure_split()
    borrow()   # 启动期整段复用一个连接：建表迁移 → 题库校验
    try:
        ensure_tables()
        q_one("SELECT COUNT(*) n FROM qdb.questions")   # 兜底：ATTACH 缺文件会静默建空库
        _warm()      # 预热题库 → OS 页缓存（新账号播种、出题查询首次都更快）
    except Exception as e:
        print(f"[ERR] 题库 kaogong.db 不可读: {e}")
        sys.exit(1)
    finally:
        unborrow()
    print(f"[INFO] vault  = {VAULT_ROOT}")
    print(f"[INFO] images = {IMG_ROOT}  exists={os.path.isdir(IMG_ROOT)}")
    print(f"[INFO] 打开浏览器访问:  http://127.0.0.1:{PORT}")
    srv = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n[INFO] 已停止")


if __name__ == "__main__":
    main()
