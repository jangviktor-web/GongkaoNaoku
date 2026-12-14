#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""排雷批3 · 一次性运维脚本：定点修复 srs.interval>365 的存量脏数据。

用法（ervice 停止后执行）:
    python3 ops/fix_batch3.py --dry-run     # 只报告，不改库
    python3 ops/fix_batch3.py --apply       # 执行修复
    python3 ops/fix_batch3.py --verify      # 仅验证

规则：只改 interval>365 的行：interval=365；
due = 今天+365（UTC+8），但若原 due 已到期(<=今天)则保持原 due；NULL 也置今天+365。
不动 ease/repetitions/lapses/correct/wrong/wb_status，不清理 reviews。
安全回滚（切勿直接覆盖现库，先另存备份后的新数据）：
    cp users.db users.db.after-batch3-$(date +%Y%m%d-%H%M%S)   # 先保住新数据
    # 停服 -> cp users.db.bak.before-batch3-20261214-234109 users.db -> 重启
"""
import sqlite3, datetime, os, sys, argparse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DB = os.path.join(ROOT, "users.db")
CST = datetime.timezone(datetime.timedelta(hours=8))

def main():
    ap = argparse.ArgumentParser(description="默认 dry-run，仅 --apply 写库")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--dry-run", action="store_true", help="只报告不改库（默认）")
    g.add_argument("--apply", action="store_true", help="执行修复写库")
    g.add_argument("--verify", action="store_true", help="仅验证")
    args = ap.parse_args()
    # 默认必须是 dry-run：未显式给任何模式时，落到 dry-run，绝不写库。
    if not (args.dry_run or args.apply or args.verify):
        args.dry_run = True

    today = datetime.datetime.now(CST).date().isoformat()
    cap_due = (datetime.datetime.now(CST).date() + datetime.timedelta(days=365)).isoformat()
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row

    if args.dry_run or args.apply:
        rows = list(c.execute("SELECT qid,user_id,interval,due FROM srs WHERE interval>365"))
        print(f"[基准] today={today}  cap_due={cap_due}")
        print(f"[dry-run] interval>365 行数={len(rows)} 用户数={len(set(r['user_id'] for r in rows))} "
              f"max={max((r['interval'] for r in rows), default=0)}")
        if args.dry_run:
            c.close(); return

    if args.apply:
        n = c.execute("SELECT COUNT(*) FROM srs WHERE interval>365").fetchone()[0]
        cur = c.execute("""UPDATE srs
                           SET interval=365,
                               due=CASE WHEN due IS NOT NULL AND due<=? THEN due
                                        ELSE ? END
                         WHERE interval>365""", (today, cap_due))
        c.commit()
        print(f"[apply] 实际修改行数={cur.rowcount}（预期 {n}）")

    # verify：全库 max<=365 + 对照
    mx = c.execute("SELECT MAX(interval) FROM srs").fetchone()[0]
    over = c.execute("SELECT COUNT(*) FROM srs WHERE interval>365").fetchone()[0]
    cap_rows = c.execute("SELECT COUNT(*) FROM srs WHERE interval=365").fetchone()[0]
    print(f"[verify] MAX(interval)={mx}  interval>365 行数={over}  interval=365 行数={cap_rows}")
    if mx is not None and mx > 365:
        print("[FAIL] 仍存在 interval>365"); c.close(); sys.exit(1)
    print("[OK] 全库 max(interval)<=365，修复校验通过")
    c.close()

if __name__ == "__main__":
    main()
