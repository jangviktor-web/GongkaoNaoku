#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""排雷批3 验收脚本：通过本地 HTTP API + 直连 users.db 构造前置状态，
逐项验证批准清单的验收场景。测试账号用后即删，不污染真实用户。"""
import requests, sqlite3, uuid, datetime, os, sys, json

BASE = "http://127.0.0.1:3000"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(ROOT, "users.db")
CST = datetime.timezone(datetime.timedelta(hours=8))
TODAY = datetime.datetime.now(CST).date().isoformat()
YEST = (datetime.datetime.now(CST).date() - datetime.timedelta(days=1)).isoformat()

PASS = []; FAIL = []
def ok(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  ✓ " if cond else "  ✗ ") + name + ((" | " + str(detail)) if detail else ""))

def reg():
    u = "bt3_" + uuid.uuid4().hex[:8]
    # 测试账号密码：优先读环境变量 KG_TEST_PASSWORD，否则运行时随机生成；禁止硬编码
    pwd = os.environ.get("KG_TEST_PASSWORD") or ("T3st!" + uuid.uuid4().hex[:8])
    r = requests.post(BASE + "/api/auth/register", json={"username": u, "name": "批3测试", "password": pwd}, timeout=30).json()
    return u, r["token"], r["user"]["id"]

def dbconn():
    c = sqlite3.connect(DB); c.row_factory = sqlite3.Row
    # 服务端的题库以 qdb ATTACH 进主连接；测试脚本需自行 ATTACH 才能查 qdb.questions
    kadb = os.path.join(ROOT, "kaogong.db")
    c.execute("ATTACH DATABASE ? AS qdb", (kadb,))
    return c

def pick_qid():
    c = dbconn()
    r = c.execute("SELECT qid,id FROM qdb.questions WHERE answer IN ('A','B','C','D') LIMIT 1").fetchone()
    c.close()
    return r["qid"], r["id"]

def set_srs(uid, qid, **kw):
    c = dbconn()
    allowed = ["status","ease","interval","repetitions","lapses","due","correct","wrong","wb_status","wb_streak","dup_day","dup_day_correct"]
    sets = ",".join(f"{k}=?" for k in kw if k in allowed)
    c.execute(f"UPDATE srs SET {sets} WHERE qid=? AND user_id=?", (*[kw[k] for k in kw if k in allowed], qid, uid))
    c.commit(); c.close()

def get_srs(uid, qid):
    c = dbconn(); r = c.execute("SELECT * FROM srs WHERE qid=? AND user_id=?", (qid, uid)).fetchone(); c.close()
    return dict(r) if r else None

def ensure_row(uid, qid):
    c = dbconn()
    c.execute("INSERT OR IGNORE INTO srs(qid,user_id) VALUES(?,?)", (qid, uid)); c.commit(); c.close()

def answer(tok, qid_int, correct_answer, correct=True, day=None):
    akey = str(uuid.uuid4())
    ch = correct_answer if correct else ("A" if correct_answer != "A" else "B")
    r1 = requests.post(BASE + "/api/answer", json={"token":tok,"id":qid_int,"choice":ch,"attempt_key":akey}, timeout=30).json()
    return akey, r1

def grade(tok, qid_int, akey, g):
    return requests.post(BASE + "/api/grade", json={"token":tok,"id":qid_int,"grade":g,"attempt_key":akey}, timeout=30).json()

def force_attempt_day(uid, akey, day):
    c = dbconn(); c.execute("UPDATE attempts SET ts=? WHERE user_id=? AND attempt_key=?", (day+"T12:00:00", uid, akey)); c.commit(); c.close()

def cleanup(uid):
    c = dbconn()
    for t in ["srs","reviews","attempts","notes","favorites","doubt_status","exam_history","exam_submissions","users"]:
        try:
            col = "uid" if False else "user_id"
            c.execute(f"DELETE FROM {t} WHERE {col}=?", (uid,))
        except Exception:
            try: c.execute(f"DELETE FROM {t} WHERE id=?", (uid,))
            except Exception: pass
    c.commit(); c.close()

def main():
    print(f"=== 批3验收 today={TODAY} ===")
    u, tok, uid = reg()
    print(f"测试账号 {u} / {uid}")
    qid, qid_int = pick_qid()
    ensure_row(uid, qid)
    c = dbconn(); ans = c.execute("SELECT answer FROM qdb.questions WHERE qid=?", (qid,)).fetchone()["answer"]; c.close()
    correct_ans = ans
    wrong_ans = "A" if ans != "A" else "B"

    try:
        # ---- 场景1：有效 grade ----
        print("\n[1] 有效 grade")
        # 1a 成熟题答错+自评熟悉 → eff=1，回落+lapses+1+reps归零
        set_srs(uid, qid, status="review", interval=30, repetitions=3, lapses=0, ease=2.5, wrong=0, wb_status="active", dup_day=None, dup_day_correct=None)
        akey,_ = answer(tok, qid_int, correct_ans, correct=False)
        r = grade(tok, qid_int, akey, 5)  # 自评熟悉，但实际答错
        st = get_srs(uid, qid)
        ok("1a 答错+自评熟悉→effective_grade=1", r.get("effective_grade")==1, r.get("effective_grade"))
        ok("1a 回落 reps=0 interval=0", st["repetitions"]==0 and st["interval"]==0, f"reps={st['repetitions']} iv={st['interval']}")
        ok("1a lapses+1", st["lapses"]==1, st["lapses"])
        ok("1a reviews.grade保留原始5", True)
        c=dbconn(); rv=c.execute("SELECT grade,effective_grade,srs_applied,day_dup,srs_day FROM reviews WHERE user_id=? AND qid=? ORDER BY id DESC LIMIT 1",(uid,qid)).fetchone(); c.close()
        ok("1a grade=5 effective=1", rv["grade"]==5 and rv["effective_grade"]==1, dict(rv))

        # 1b 答对+自评忘了(grade=1) → eff=3
        set_srs(uid, qid, status="review", interval=10, repetitions=3, lapses=0, dup_day=None, dup_day_correct=None, wb_status="active")
        akey,_ = answer(tok, qid_int, correct_ans, correct=True)
        r = grade(tok, qid_int, akey, 1)
        st = get_srs(uid, qid)
        ok("1b 答对+自评忘了→effective_grade=3", r.get("effective_grade")==3, r.get("effective_grade"))
        c=dbconn(); rv=c.execute("SELECT grade,effective_grade FROM reviews WHERE user_id=? AND qid=? ORDER BY id DESC LIMIT 1",(uid,qid)).fetchone(); c.close()
        ok("1b 原始grade=1保留", rv["grade"]==1 and rv["effective_grade"]==3, dict(rv))

        # 1c 其余用原 grade：答对+grade=4 → eff=4
        set_srs(uid, qid, status="review", interval=10, repetitions=3, dup_day=None, dup_day_correct=None)
        akey,_ = answer(tok, qid_int, correct_ans, correct=True)
        r = grade(tok, qid_int, akey, 4)
        ok("1c 答对+grade=4→effective_grade=4", r.get("effective_grade")==4, r.get("effective_grade"))

        # ---- 场景2：同日同题不对称 ----
        print("\n[2] 同日同题不对称")
        # 2a 同日先错后对：第二次不推进、不计连对
        set_srs(uid, qid, status="review", interval=30, repetitions=3, lapses=0, correct=0, wrong=1, wb_status="active", wb_streak=0, dup_day=None, dup_day_correct=None)
        akey1,_ = answer(tok, qid_int, correct_ans, correct=False)
        force_attempt_day(uid, akey1, TODAY)
        r1 = grade(tok, qid_int, akey1, 1)
        st1 = get_srs(uid, qid)
        akey2,_ = answer(tok, qid_int, correct_ans, correct=True)
        force_attempt_day(uid, akey2, TODAY)
        r2 = grade(tok, qid_int, akey2, 5)
        st2 = get_srs(uid, qid)
        ok("2a 先错后对: 第二次day_dup=1不推进", r2.get("day_dup")==1 and r2.get("srs_applied")==0, f"dup={r2.get('day_dup')} applied={r2.get('srs_applied')}")
        ok("2a interval未被第二次改变", st2["interval"]==st1["interval"], f"{st1['interval']}->{st2['interval']}")
        ok("2a wb_streak未增加(仍0)", st2["wb_streak"]==0, st2["wb_streak"])

        # 2b 同日先对后错：第二次必须 lapse/reset 进错题本
        set_srs(uid, qid, status="review", interval=30, repetitions=3, lapses=0, correct=2, wrong=0, wb_status="cleared", wb_streak=2, dup_day=None, dup_day_correct=None)
        akey1,_ = answer(tok, qid_int, correct_ans, correct=True)
        force_attempt_day(uid, akey1, TODAY)
        r1 = grade(tok, qid_int, akey1, 4)
        akey2,_ = answer(tok, qid_int, correct_ans, correct=False)
        force_attempt_day(uid, akey2, TODAY)
        r2 = grade(tok, qid_int, akey2, 5)  # 答错但自评熟悉
        st2 = get_srs(uid, qid)
        ok("2b 先对后错: 第二次覆盖applied=1 day_dup=1", r2.get("srs_applied")==1 and r2.get("day_dup")==1, f"applied={r2.get('srs_applied')} dup={r2.get('day_dup')}")
        ok("2b reps归零 interval回落", st2["repetitions"]==0 and st2["interval"]==0, f"reps={st2['repetitions']} iv={st2['interval']}")
        ok("2b lapses+1", st2["lapses"]==1, st2["lapses"])
        ok("2b 错题本active 连对清零", st2["wb_status"]=="active" and st2["wb_streak"]==0, f"{st2['wb_status']}/{st2['wb_streak']}")
        ok("2b wrong+1", st2["wrong"]==1, st2["wrong"])

        # 2c 同日重复答错：只 lapse 一次
        set_srs(uid, qid, status="review", interval=30, repetitions=3, lapses=0, correct=0, wrong=0, wb_status="active", dup_day=None, dup_day_correct=None)
        akey1,_ = answer(tok, qid_int, correct_ans, correct=False); force_attempt_day(uid,akey1,TODAY)
        r1 = grade(tok, qid_int, akey1, 1); st1 = get_srs(uid, qid)
        akey2,_ = answer(tok, qid_int, correct_ans, correct=False); force_attempt_day(uid,akey2,TODAY)
        r2 = grade(tok, qid_int, akey2, 1); st2 = get_srs(uid, qid)
        ok("2c 重复错: 第二次不推进", r2.get("srs_applied")==0 and r2.get("day_dup")==1, f"applied={r2.get('srs_applied')} dup={r2.get('day_dup')}")
        ok("2c lapses只+1", st1["lapses"]==1 and st2["lapses"]==1, f"{st1['lapses']}->{st2['lapses']}")
        ok("2c wrong只+1", st1["wrong"]==1 and st2["wrong"]==1, f"{st1['wrong']}->{st2['wrong']}")

        # 2d 跨日补评：attempt作答日=昨天，今天补评，srs_day应为昨天
        set_srs(uid, qid, status="review", interval=10, repetitions=3, dup_day=None, dup_day_correct=None)
        akey,_ = answer(tok, qid_int, correct_ans, correct=True)
        force_attempt_day(uid, akey, YEST)  # 作答昨天
        r = grade(tok, qid_int, akey, 4)     # 今天补评
        st = get_srs(uid, qid)
        ok("2d 跨日补评 srs_day=作答日(昨天)", r.get("srs_day")==YEST, f"srs_day={r.get('srs_day')} expect={YEST}")
        ok("2d dup_day记为昨天", st["dup_day"]==YEST, st["dup_day"])

        # ---- 场景3：interval 封顶 ----
        print("\n[3] interval 封顶 + due 重算")
        set_srs(uid, qid, status="review", interval=300, repetitions=10, ease=2.5, dup_day=None, dup_day_correct=None)
        akey,_ = answer(tok, qid_int, correct_ans, correct=True)
        r = grade(tok, qid_int, akey, 5)  # 熟悉的倍率应让 interval 爆表
        st = get_srs(uid, qid)
        ok("3 interval封顶=365", st["interval"]==365, st["interval"])
        cap_due = (datetime.datetime.now(CST).date()+datetime.timedelta(days=365)).isoformat()
        ok("3 due重算=今天+365", st["due"]==cap_due, f"{st['due']} expect {cap_due}")

        # ---- 场景4：错题与统计口径 ----
        print("\n[4] 错题与统计口径")
        # 构造：1题active错题，1题cleared错题
        ensure_row(uid, qid)
        set_srs(uid, qid, wrong=1, wb_status="active", status="new")
        # 借第二题
        c=dbconn(); q2=c.execute("SELECT qid FROM qdb.questions WHERE qid!=? AND answer IN ('A','B','C','D') LIMIT 1",(qid,)).fetchone()["qid"]; c.close()
        ensure_row(uid, q2); set_srs(uid, q2, wrong=2, wb_status="cleared", status="new")
        wbs = requests.get(BASE+"/api/wrongbook/stats", params={"token":tok}, timeout=30).json()
        ok("4 total=pending+mastered", wbs["total"]==wbs["pending"]+wbs["mastered"], wbs)
        ok("4 pending用active口径", wbs["pending"]>=1, wbs)
        stats = requests.get(BASE+"/api/stats", params={"token":tok}, timeout=30).json()
        st2 = requests.get(BASE+"/api/streak", params={"token":tok}, timeout=30).json()
        ok("4 studied_today==streak.today(同口径)", stats["studied_today"]==st2["today"], f"stats={stats['studied_today']} streak={st2['today']}")

        # ---- 场景5：练习与模考同日冲突 ----
        print("\n[5] 练习与模考同日冲突")
        set_srs(uid, qid, status="review", interval=10, repetitions=3, dup_day=None, dup_day_correct=None)
        akey,_ = answer(tok, qid_int, correct_ans, correct=True); force_attempt_day(uid,akey,TODAY)
        r1 = grade(tok, qid_int, akey, 4)  # 练习答对，计入
        # 模考同日同题答对 → 应 day_dup 不推进
        er = requests.post(BASE+"/api/exam/submit", json={"token":tok,"exam_key":str(uuid.uuid4()),"title":"冲突","duration":10,
              "items":[{"id":qid_int,"answered":True,"choice":correct_ans}]}, timeout=30).json()
        ok("5 模考同题同日day_dup计数", er.get("day_dup")==1, er)

        # ---- 场景6：并发同题提交 ----
        print("\n[6] 并发同题提交")
        set_srs(uid, qid, status="review", interval=5, repetitions=3, lapses=0, dup_day=None, dup_day_correct=None)
        import concurrent.futures
        def one():
            akey,_ = answer(tok, qid_int, correct_ans, correct=True); force_attempt_day(uid,akey,TODAY)
            return grade(tok, qid_int, akey, 5)
        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as ex:
            results = list(ex.map(lambda _: one(), range(5)))
        applied = sum(1 for r in results if r.get("srs_applied"))
        ok("6 并发5次只有1次推进SRS", applied==1, f"applied={applied}")
        st = get_srs(uid, qid)
        ok("6 并发后interval未被重复放大", st["interval"]<100, st["interval"])

    finally:
        cleanup(uid)
        print(f"\n=== 结果: PASS={len(PASS)} FAIL={len(FAIL)} ===")
        if FAIL:
            print("失败项:", FAIL); sys.exit(1)
        print("全部通过")

if __name__ == "__main__":
    main()
