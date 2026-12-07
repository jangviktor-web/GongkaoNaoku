-- 考公脑库 D1 合并库 schema（由 gen_d1_migration.py 生成）

CREATE TABLE questions(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        qid TEXT UNIQUE,
        module TEXT, category TEXT, kadian TEXT,
        region TEXT, year TEXT, paper TEXT,
        ask_model TEXT, reasoning TEXT, fastest TEXT, pitfalls TEXT, mother TEXT,
        stem TEXT, options TEXT, answer TEXT, analysis TEXT, material TEXT,
        material_ref TEXT, doubt TEXT, related TEXT, img_refs TEXT, has_image INT,
        path TEXT
    , freq INT DEFAULT 1, qtype TEXT DEFAULT 'single', source TEXT DEFAULT '蒸馏库', n_paper INT DEFAULT 1);
CREATE INDEX ix_mod ON questions(module,category);
CREATE INDEX ix_kd ON questions(kadian);
CREATE INDEX ix_freq ON questions(freq);
CREATE INDEX ix_qtype ON questions(qtype);

CREATE TABLE review_verified (
        qid TEXT PRIMARY KEY,
        official_answer TEXT,
        verified_answer TEXT,
        status TEXT,
        reasoning TEXT,
        supplement TEXT,
        source_url TEXT,
        source_name TEXT,
        verified_at TEXT
    );

CREATE TABLE materials(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        mid TEXT UNIQUE, title TEXT, body TEXT, path TEXT
    );

CREATE TABLE appearances(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        qid TEXT, fp TEXT, paper TEXT, region TEXT, year TEXT,
        module TEXT, category TEXT, seq INT, path TEXT);
CREATE INDEX ix_app_qid ON appearances(qid);
CREATE INDEX ix_app_fp  ON appearances(fp);

CREATE TABLE users(
        id TEXT PRIMARY KEY,
        name TEXT,
        created TEXT
    , username TEXT, pw_hash TEXT, token TEXT, anon INTEGER DEFAULT 0);
CREATE UNIQUE INDEX idx_users_username ON users(username);

CREATE TABLE "srs"(
            qid TEXT NOT NULL,
            user_id TEXT NOT NULL DEFAULT 'u1',
            status TEXT DEFAULT 'new',
            ease REAL DEFAULT 2.5,
            interval INTEGER DEFAULT 0,
            repetitions INTEGER DEFAULT 0,
            lapses INTEGER DEFAULT 0,
            due TEXT,
            last_review TEXT,
            correct INTEGER DEFAULT 0,
            wrong INTEGER DEFAULT 0,
            wb_status TEXT DEFAULT 'active',
            wb_streak INTEGER DEFAULT 0, last_choice TEXT,
            PRIMARY KEY(qid, user_id)
        );
CREATE INDEX idx_srs_user ON srs(user_id);

CREATE TABLE "reviews"(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            qid TEXT, user_id TEXT NOT NULL DEFAULT 'u1',
            grade INT, ts TEXT,
            interval_before INT, interval_after INT, ease REAL,
            timeout INTEGER DEFAULT 0
        );
CREATE INDEX idx_rev_user ON reviews(user_id);

CREATE TABLE "notes"(qid TEXT NOT NULL, user_id TEXT NOT NULL DEFAULT 'u1', text TEXT, updated TEXT, PRIMARY KEY(qid,user_id));

CREATE TABLE "favorites"(qid TEXT NOT NULL, user_id TEXT NOT NULL DEFAULT 'u1', added TEXT, PRIMARY KEY(qid,user_id));

CREATE TABLE "doubt_status"(qid TEXT NOT NULL, user_id TEXT NOT NULL DEFAULT 'u1', status TEXT, note TEXT, updated TEXT, PRIMARY KEY(qid,user_id));

CREATE TABLE settings(
        key TEXT PRIMARY KEY, value TEXT);

CREATE TABLE exam_history(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT, total INT, correct INT, score REAL, duration INT, ts TEXT, user_id TEXT NOT NULL DEFAULT 'u1');
CREATE INDEX idx_exam_user ON exam_history(user_id);

CREATE TABLE cloud_accounts(
        id TEXT PRIMARY KEY, username TEXT UNIQUE,
        pw_hash TEXT, token TEXT, created TEXT);

CREATE TABLE cloud_meta(uid TEXT PRIMARY KEY, last_sync TEXT);

CREATE TABLE cloud_srs(
        qid TEXT NOT NULL, uid TEXT NOT NULL,
        status TEXT DEFAULT 'new', ease REAL DEFAULT 2.5,
        interval INTEGER DEFAULT 0, repetitions INTEGER DEFAULT 0,
        lapses INTEGER DEFAULT 0, due TEXT, last_review TEXT,
        correct INTEGER DEFAULT 0, wrong INTEGER DEFAULT 0,
        wb_status TEXT DEFAULT 'active', wb_streak INTEGER DEFAULT 0,
        last_choice TEXT, PRIMARY KEY(qid, uid));
CREATE INDEX idx_cloud_srs ON cloud_srs(uid);

CREATE TABLE cloud_reviews(
        id INTEGER PRIMARY KEY AUTOINCREMENT, qid TEXT, uid TEXT NOT NULL,
        grade INT, ts TEXT, interval_before INT, interval_after INT, ease REAL,
        timeout INTEGER DEFAULT 0);
CREATE INDEX idx_cloud_rev ON cloud_reviews(uid);

CREATE TABLE cloud_notes(
        qid TEXT NOT NULL, uid TEXT NOT NULL, text TEXT, updated TEXT,
        PRIMARY KEY(qid, uid));

CREATE TABLE cloud_favorites(
        qid TEXT NOT NULL, uid TEXT NOT NULL, added TEXT, PRIMARY KEY(qid, uid));

CREATE TABLE cloud_doubt_status(
        qid TEXT NOT NULL, uid TEXT NOT NULL, status TEXT, note TEXT, updated TEXT,
        PRIMARY KEY(qid, uid));

CREATE TABLE cloud_exam_history(
        id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT, total INT, correct INT,
        score REAL, duration INT, ts TEXT, uid TEXT);
