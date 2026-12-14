# 排雷批3 · SRS 机制加固（有条件批准版）

实施依据：用户对批3方案的有条件批准（未列出部分按原方案执行）。
版本：`20261213g → 20261214a`。分支 master，基线 commit `c764a388`。

## 硬约束（已守）

- **未改 `sm2.py`**：ease 公式/初值 2.5/下限 1.3、初始间隔 1/6、档位倍率 1.2/1.0/1.3、`mastery_bucket` 阈值一律不动。`git diff` 确认 sm2.py 无改动。
- **未改题库口径**：未触碰 `kaogong.db` 的题目/答案/解析；只按题库 `answer` 服务端判分。
- **未删用户学习数据**：存量修复只 UPDATE `srs.interval/due` 两列，不动 reviews/ease/reps/lapses/correct/wrong/wb_status。
- **未提交 .db / 用户数据**：`users.db` 已在 .gitignore；修复前已备份 `users.db.bak.before-batch3-20261214-234109`。

## 改动清单

| 文件 | 改动 |
|---|---|
| `server.py` | ①`ensure_tables` 幂等加列：reviews(`effective_grade/srs_day/srs_applied/day_dup`)、srs(`dup_day/dup_day_correct`)；②新增 `srs_day_now/srs_due_cap/VALID_REVIEW/study_events`（UTC+8 自然日 + 统一学习事件口径）；③重写 `_apply_grade`：有效 grade、同日同题不对称规则、365 封顶重算 due、返回 srs_applied/day_dup；④`api_grade` 传 srs_day=attempt 作答日期；⑤`api_exam_submit` 传交卷日期并汇总 srs_applied/day_dup/srs_reset；⑥streak/studied_today/heatmap 统一事件口径；⑦侧栏 wrong、wrongbook stats、mode=wrong 统一 pending/active 口径 |
| `static/app.js` | doGrade/超时/待自评补评/模考结果按 srs_applied/day_dup 提示（"今日已计入 SRS"/"本次答错已重置复习"），不误报；错题本文案改"两个不同自然日连续答对后移出" |
| `static/index.html` | 版本号 `20261213g → 20261214a`（含 css/js `?v=`） |
| `ops/fix_batch3.py` | 存量修复一次性脚本（dry-run/apply/verify + 回滚说明） |
| `ops/test_batch3.py` | 批3验收脚本（用后即删测试账号） |
| `docs/排雷批3_存量修复_dryrun.md` | 备份与 dry-run 报告 |
| `docs/排雷批3_SRS机制加固.md` | 本文档 |

## 机制规则（实现口径）

**有效 grade**（只驱动间隔，sm2.py 不动）：
- 实际答错 → 有效 grade=1（强制回落、reps 归零、review 态 lapses+1）；
- 实际答对且自评 grade<3 → 有效 grade=3；
- 其余用原 grade。
- `reviews.grade` 保留用户原始输入，`effective_grade` 记换算值；`srs_day/srs_applied/day_dup` 全程留痕。

**同日同题不对称**（UTC+8 自然日，按 attempt 作答日/模考交卷日归日）：
- 首次评分正常推进；
- 后续答对只记轨迹，不推进 interval、不累加 correct、不加错题连对；
- 首对后错 → 覆盖（回落、lapses+1、reps 归零、错题本 active、连对清零、wrong+1）；
- 首错后再错 → 只记轨迹，不重复 lapse、不累加 wrong。
- 用 `with _LOCK` 事务串行化写入，防并发同时推进。

**interval 封顶**：新间隔 >365 天则置 365，due 同步重算为 UTC+8 今天+365（原 due 已到期保持到期）。

**统计口径**：`day_dup=1`/`srs_applied=0` 的轨迹不进 streak/studied_today/heatmap/正确率；attempts 作答即计（含未自评）；按 (用户,日期,qid) 去重。错题数统一 pending(active)/mastered(cleared)/total=pending+mastered。

## 验收结果（本地 HTTP + 公网 HTTPS 双通道）

综合脚本 `ops/test_batch3.py`：**29/29 通过**。逐项：

| 验收场景 | 结果 |
|---|---|
| 成熟题答错+自评熟悉 → 回落 reps=0/interval=0、lapses+1、effective=1、原始 grade=5 保留 | ✓ |
| 答对+自评忘了(grade=1) → effective=3、原始 grade=1 保留 | ✓ |
| 答对+grade=4 → effective=4（其余用原 grade） | ✓ |
| 同日先错后对 → 第二次 day_dup=1 不推进、interval 不变、连对不增 | ✓ |
| 同日先对后错 → 第二次覆盖 applied=1、reps 归零、interval 回落、lapses+1、错题本 active、连对清零、wrong+1 | ✓ |
| 同日重复答错 → 第二次不推进，lapses/wrong 只 +1 | ✓ |
| 待自评跨日补评 → srs_day=作答日(昨天)、dup_day=昨天 | ✓ |
| interval 封顶 → interval=365、due=今天+365 | ✓ |
| wrongbook total=pending+mastered、pending 用 active 口径；移出后 pending→0/mastered→1 | ✓ |
| studied_today == streak.today（同口径） | ✓ |
| 练习与模考同日冲突 → 模考 day_dup=1 不重复推进 | ✓ |
| 并发 5 次同题 → 仅 1 次推进 SRS，interval 未重复放大 | ✓ |
| 1 有效事件 + 3 条 day_dup 轨迹 → streak/studied_today/heatmap 均为 1（轨迹不进聚合） | ✓ |
| 未登录 grade → 401 | ✓ |

**存量修复**（ops/fix_batch3.py）：dry-run 36 行/18 用户/max=2,270,500；apply 实际改 36 行；verify 全库 `MAX(interval)=365`、`interval>365` 行数=0。回滚见 dryrun 文档。

**线上证据**：公网分享地址（域名与 sharecode 见项目 README，此处不记分享码）已切到 `20261214a`，bootstrap/app.js 正常；公网完整流程（注册→作答→grade）返回 `srs_applied=1, day_dup=0, srs_day=2026-12-14`；答错+grade=4 → effective=1、interval=0（强制回落）。

## 批5 记录（本批不修）

- 未登录直达 `#/exam` 会出现 401 TypeError。按用户指示本批只保留清单记录，不修。

## commit 前清单（待确认）

**本批应提交**：`server.py`、`static/app.js`、`static/index.html`、`ops/fix_batch3.py`、`ops/test_batch3.py`、`docs/排雷批3_存量修复_dryrun.md`、`docs/排雷批3_SRS机制加固.md`。

**不提交（遗留未跟踪/未提交，非本批产物）**：`migrate_v2.py`、`.gitignore`、`kaogong.db`（题库 LFS）、`check_integrity.py`、`clean_srs_bloat.py`、`kaogong-integrity.json`、`docs/logo.webp`、`docs/题库质量检查报告.md`、题库清单 csv、`package-lock.json`。这些保持现状，不并入批3 commit。

**确认无**：sm2.py 改动、SRS 参数改动、`.db`/用户数据入库。
