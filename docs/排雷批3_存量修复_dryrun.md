# 排雷批3 · 存量 interval>365 修复 dry-run 报告

生成时间：2026-12-14 23:41 (UTC+8)

## 备份（回滚依据）

- 修复前已备份：`users.db.bak.before-batch3-20261214-234109`（4.0M，与 users.db 同目录）
- **安全回滚方式（切勿直接覆盖现库）**：
  1. 先另存当前库，保住备份之后的新学习数据：`cp users.db users.db.after-batch3-$(date +%Y%m%d-%H%M%S)`
  2. 停止服务 → `cp users.db.bak.before-batch3-20261214-234109 users.db` → 重启服务
  3. 如需要，可从第 1 步的另存库找回备份后新增的数据。
- 本次修复只 UPDATE `srs.interval` / `srs.due` 两列，不动 ease/repetitions/lapses/correct/wrong/wb_status，不删 reviews。

## dry-run 统计（未修改，仅查询）

- 修复基准日（UTC+8）：`2026-12-14`；封顶 due：`2027-12-14`（今天+365）
- `interval > 365` 行数：**36**
- 涉及用户数：**18**
- 最大 interval：**2,270,500 天**（单条匿名样本，due 原为 8243-04-13；具体 qid/用户 ID 已脱敏不在文档留存）
- 区间分布：
  | 区间 | 行数 |
  |---|---|
  | 366–730 | 6 |
  | 731–1095 | 5 |
  | 1096–3650 | 12 |
  | >3650 | 13 |
- due 状态：NULL 0 行；已到期(<=今天) 0 行；今天<due<=+365 0 行；due>+365 36 行（全部压到 2027-12-14）

## 修复规则

```sql
UPDATE srs
   SET interval = 365,
       due = CASE WHEN due IS NOT NULL AND due <= '2026-12-14' THEN due   -- 已到期保持到期
                  WHEN due IS NULL THEN '2027-12-14'
                  ELSE MIN(due, '2027-12-14') END
 WHERE interval > 365;
```

预期：实际修改 36 行；修复后 `MAX(interval) = 365`。
