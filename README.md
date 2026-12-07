<div align="center">

<img src="docs/logo.webp" alt="考公脑库 Logo" width="140">

# 考公脑库

**把 27,506 道行测真题，变成一台听话的记忆机器。**
不是题库浏览器，是间隔重复引擎——学过的题，会在你刚好要忘的那一刻回来找你。

[![在线体验](https://img.shields.io/badge/🚀_在线体验_·_仅供演示-2EA043?style=for-the-badge)](https://a2de5e308362285fb.app.workbuddy.host/?sharecode=L6KYSY4M23)
[![备用地址](https://img.shields.io/badge/🔗_备用地址_·_trycloudflare-orange?style=for-the-badge)](https://guild-contribution-morning-toolbar.trycloudflare.com/)

![Python](https://img.shields.io/badge/Python-3.8+-3776AB?logo=python&logoColor=white)
![依赖](https://img.shields.io/badge/依赖-零第三方库-brightgreen)
![存储](https://img.shields.io/badge/存储-SQLite%20单文件-blue)
![前端](https://img.shields.io/badge/前端-原生%20JS%20SPA-orange)
![许可](https://img.shields.io/badge/许可-仅供个人学习-lightgrey)
![版本](https://img.shields.io/badge/版本-v1.3.2-2EA043)

📚 题库与蒸馏方法来自开源项目 [ERRRC/xingcezhenti](https://github.com/ERRRC/xingcezhenti)（515 卷 / 58,890 题行），本项目在其基础上**逐题去重为 27,506 道**，并做结构化深度标注与 SM-2 复习排程

为什么「58,890 → 27,506」？[逐题核查结论看这里](#素材来源与致谢)

</div>

## ⚠️ 关于演示站

本项目有一个线上演示站，**仅供演示，不建议长期使用**：

- 它跑在 WorkBuddy 沙箱上，**服务器资源有限，无法支撑多人同时在线**；人多时页面会明显卡顿，甚至打不开；
- 演示数据随时可能被清空或重置，**不适合存放正式学习进度**；
- 也就是说：你可以点进去看看效果，但别把它当自己的学习环境。

> 🔑 **关于访问码（sharecode）**：本演示站链接带有 `?sharecode=L6KYSY4M23`，这是 WorkBuddy 在线应用的分享访问码。请**务必带完整链接访问**——如果只复制域名根路径 `https://a2de5e308362285fb.app.workbuddy.host/`（不带分享码），会被引擎网关拦截并返回 403。首次用带码链接打开后，浏览器会记住访问凭证，之后同一浏览器内再访问就正常了。分享给别人时，记得把整条带 `?sharecode=...` 的链接一起复制过去。

**🔗 备用地址（trycloudflare 临时隧道）**：`https://guild-contribution-morning-toolbar.trycloudflare.com/`

- 这条地址不经过 WorkBuddy 网关，**不需要 sharecode**，打开即是同一份脑库服务；
- 它是把沙箱里 `localhost:3000` 通过 `cloudflared` 隧道暴露到公网得到的，和上面的 `app.workbuddy.host` 指向**同一个本地服务**，页面内容逐字节一致；
- ⚠️ **临时地址**：域名随机、进程停止或沙箱休眠即失效，重启会换新域名，仅作备用/演示，别当长期入口。
- 想自己搭一条？见[把沙盒服务接到 trycloudflare 隧道](#把沙盒服务接到-trycloudflare-隧道备用通道)。

**想要一个属于自己的稳定实例？三步，不用装任何东西：**

1. 复制仓库地址 `https://gitee.com/jangviktor/GongkaoNaoku`；
2. 打开 [WorkBuddy](https://www.workbuddy.ai)，新建会话，把地址发给 AI 助手，让它帮你部署成在线应用；
3. 等几分钟，你会拿到一个**只属于你的在线应用地址**，自己用或分享给同学都行。

> 部署全过程与踩坑记录见下文[部署到 WorkBuddy 在线应用](#部署到-workbuddy-在线应用无需本机安装)。

## 更新日志

> 最新：**v1.3.2** — 修复复习队列/错题本「统计有题、点进去空」； — 修复页面停在「加载中…」/ 空白（接口失败异常被吞）、修复健康检查锁库、新增只读运营面板（`/ops`）、修复注册/游客登录偶发 `database is locked`、修复评分后解析看不到、纸感 UI 重做。
> 完整版本说明见 [CHANGELOG.md](CHANGELOG.md) ｜ [Releases](https://gitee.com/jangviktor/GongkaoNaoku/releases)

## 目录

- [更新日志](#更新日志)
- [关于演示站](#关于演示站)
- [为什么不是直接刷题](#为什么不是直接刷题)
- [快速开始](#快速开始)
- [应用一览](#应用一览)
- [功能地图](#功能地图)
- [每道题都带什么](#每道题都带什么)
- [记忆引擎：SM-2 怎么运作](#记忆引擎sm-2-怎么运作)
- [多账号与隐私](#多账号与隐私)
- [部署到 WorkBuddy 在线应用](#部署到-workbuddy-在线应用无需本机安装)
  - [把沙盒服务接到 trycloudflare 隧道（备用通道）](#把沙盒服务接到-trycloudflare-隧道备用通道)
- [部署到 Cloudflare Workers](#部署到-cloudflare-workers全球加速免运维)
- [项目结构](#项目结构)
- [运营面板（只读）](#运营面板只读)
- [配置](#配置)
- [常见问题](#常见问题)
- [免责声明](#免责声明)

---

## 为什么不是直接刷题

行测真题的难点从来不是"没做过"，而是**做过的第 8 天就忘了**。本应用的核心不是题库，而是那套排程：

- 每道题有独立的记忆状态（间隔、难度系数、复习次数、上次结果）
- 到点才推给你，不到点绝不打扰
- **答错或忘记的题会自动缩短间隔**，反复出现直到稳住
- 你只需做一件事：答完自评"我记住了多少"

题库只是载体，真正的产品是**复习的那条时间线**。

## 快速开始

> 🚀 **不想安装？** [先打开线上版体验一下](https://a2de5e308362285fb.app.workbuddy.host/?sharecode=L6KYSY4M23)——注册账号或点「游客模式」，10 秒开刷。觉得好用再回来自建，数据完全本地。

```bash
git clone https://gitee.com/jangviktor/GongkaoNaoku.git   # Gitee（国内速度推荐）
cd GongkaoNaoku
python3 assemble_db.py   # 合并分卷题库，生成 kaogong.db（约 10 秒）
python3 server.py        # 启动
```

或者

```bash
git clone https://github.com/jangviktor-web/GongkaoNaoku.git   # GitHub
cd GongkaoNaoku
python3 assemble_db.py   # 合并分卷题库，生成 kaogong.db（约 10 秒）
python3 server.py        # 启动
```

浏览器打开 <http://127.0.0.1:8300>。

> **Windows 用户**：直接双击 `启动考公系统.bat`，浏览器会自动打开。关掉那个黑色窗口即停止服务。
> **Linux / macOS**：`bash start.sh`。

首次打开会让你选择：**注册账号**（换设备也能接着学）或 **游客模式**（点一下直接用，不填任何信息）。

<details>
<summary><b>题库从哪来？</b></summary>

**已经随仓库提供。** 数据库以 30MB 分卷（`kaogong.db.part-00` … ）随仓库提交（平台单文件上限所限），配图（`90-图片/`）直接入库。克隆后运行一次 `python3 assemble_db.py`（Windows 双击 `合并题库.bat`）即可合并出 `kaogong.db` 纯题库；**用户库 `users.db` 无需手动创建**——首次启动服务时自动生成，你的账号、做题记录、收藏、笔记全在里面。

题库收录自公开渠道整理的「考公真题整理」原始 Vault（`kaogongzhentizhengliu-main`），涵盖 **506 份试卷、2008–2026 年、31 个省区市**的行测真题——详细构成见下方 [题库构成](#题库构成) 与 [题库来源明细](#题库来源明细)。

仅当你**想从原始 Vault 更新内容**时才需要 `parse.py`：

```bash
export KAOGONG_VAULT=/path/to/kaogongzhentizhengliu-main
python3 parse.py
```

配图另跑一次 `python3 img2webp.py`（可中断重跑，已转换的会自动跳过）。
</details>

## 应用一览

> 以下为实际运行截图（暗色主题，演示账号数据，WebP 格式，共 17 张）。

| | |
| :---: | :---: |
| **总览面板** — 今日任务、六模块进度、掌握度分布 | **登录 / 注册 — 支持免注册游客模式** |
| ![总览面板](docs/screenshots/02-dashboard.webp) | ![登录注册](docs/screenshots/01-login.webp) |
| **练习答题 — 逐题作答，正确/错误即时高亮** | **复习到期 — SM-2 记忆引擎推送的当日队列** |
| ![练习答题](docs/screenshots/04-study-question.webp) | ![复习到期](docs/screenshots/05-review.webp) |
| **真题浏览 — 地区 / 年份 / 关键字全量筛选** | **考点导航 — 跨省份同类考法横向对比** |
| ![真题浏览](docs/screenshots/06-browse.webp) | ![考点导航](docs/screenshots/07-kadian.webp) |
| **错题本 — 答错自动收集，稳定后自然淡出** | **我的收藏 — 重点易错题集中练** |
| ![错题本](docs/screenshots/08-wrongbook.webp) | ![我的收藏](docs/screenshots/09-favorites.webp) |
| **模拟考试 — 限时整卷配置** | **模考进行中 — 倒计时 + 题号跳转 + 即时判分** |
| ![模拟考试](docs/screenshots/10-exam-config.webp) | ![模考进行中](docs/screenshots/11-exam-running.webp) |
| **材料组题 — 资料分析按同段材料成组（1,578 组）** | **疑点复核 — 官方解析存疑题逐条核验** |
| ![材料组题](docs/screenshots/12-materials.webp) | ![疑点复核](docs/screenshots/13-doubts.webp) |
| **数据统计 — 打卡 / 热力图 / 正确率 / 薄弱考点** | **题目详情 — 审题路径 · 最快解法 · 易错坑** |
| ![数据统计](docs/screenshots/14-stats.webp) | ![题目详情](docs/screenshots/16-detail.webp) |
| **设置 — 账号 / 每日目标 / 数据管理** | **亮色主题 — 暗色 / 亮色 / 跟随系统 三态** |
| ![设置](docs/screenshots/15-settings.webp) | ![亮色主题](docs/screenshots/17-dashboard-light.webp) |

<details>
<summary><b>更多界面：练习范围配置（模块 / 大类 / 考点关键字）</b></summary>

<p align="center">
  <img src="docs/screenshots/03-study-config.webp" alt="练习范围配置" width="720">
</p>
</details>

## 功能地图

| 模块 | 做什么 |
| :--- | :--- |
| **总览面板** | 今日待复习 / 未学新题 / 已练 / 错题数 / 收藏数，各模块进度条，掌握度分布（学习中·初记·短期·长期·稳固） |
| **开始练习** | 按模块 / 大类 / 考点筛选出新题，逐题作答 → 看深度标注 → 自评记忆强度 |
| **复习到期** | 记忆引擎推送的当日复习队列。先回忆，再核对，再自评 |
| **错题本** | 自动收集所有答错的题，支持「只练错题」集中攻克，稳定后自然淡出 |
| **我的收藏** | 手动标记的重点 / 易错题，支持「只练收藏」 |
| **模拟考试** | 选模块 / 题量 / 时长，限时整卷作答。顶部倒计时、题号自由跳转，交卷即时判分并计入记忆曲线 |
| **材料组题** | 资料分析按同一段材料成组出题（1,578 组），贴近真实考场节奏 |
| **疑点复核** | 汇总所有标注「官方解析可能有误」的题，逐条复核并标记 |
| **数据统计** | 连续打卡天数、每日目标环、近半年热力图、各模块正确率、薄弱考点排行 |
| **真题浏览** | 六模块全量筛选：地区 / 年份 / 关键字 / 复习状态 / 下次复习日 |
| **考点导航** | 按考点横向对比不同省份的同类考法，一键「练同类题」 |

**外观**：主题三态循环（暗色 / 亮色 / 跟随系统）、字号 14–19px 可调、专注模式隐藏侧栏居中窄列。

### 题库构成

**506 份试卷 · 2008–2026 年 · 31 个省区市 + 国考 + 选调 · 27,506 道题**（其中 2016–2026 年近十一年的题占 27,458 道，是绝对主力）。

六大模块：

| 模块 | 题量 | 占比 |
| :--- | --: | --: |
| 判断推理 | 7,749 | 28.2% |
| 言语理解与表达 | 6,957 | 25.3% |
| 常识判断 | 4,844 | 17.6% |
| 资料分析 | 3,649 | 13.3% |
| 数量关系 | 3,223 | 11.7% |
| 政治理论 | 1,084 | 3.9% |
| **合计** | **27,506** | **100%** |

### 题库来源明细

每道题都带 `地区 / 年份 / 试卷名` 元数据，可在应用内「真题浏览」按任意组合筛选。以下是题库的真实构成（按题量排序）：

**按考试类型**

| 类型 | 题量 | 说明 |
| :--- | --: | :--- |
| 各省省考 | 21,861 | 31 个省区市公务员录用考试《行测》真题（含联考卷） |
| 国考 | 2,179 | 国家公务员录用考试（副省级 / 地市级） |
| 选调生 | 2,109 | 各省选调应届优秀高校毕业生到基层工作考试 |
| 市考 | 1,353 | 深圳市考 962 + 广州市考 391 |
| 政法干警 / 西藏 | 4 | 政法干警招录 3 + 西藏 1 |

> 其中「多省同日联考」卷 2,564 题（如 2016 年 423 联考浙江 A 卷），按地区计入对应省份，不重复计数。

**按地区（Top 18，其余 18 个地区合计 4,591 题，见下方完整列表）**

| 地区 | 题量 | 地区 | 题量 |
| :--- | --: | :--- | --: |
| 江苏 | 2,467 | 山东 | 1,002 |
| 国考 | 2,179 | 深圳市考 | 962 |
| 选调 | 2,109 | 吉林 | 946 |
| 上海 | 2,090 | 新疆 | 884 |
| 四川 | 1,690 | 湖北 | 842 |
| 广东 | 1,486 | 云南 | 813 |
| 浙江 | 1,231 | 江西 | 712 |
| 天津 | 1,173 | 黑龙江 | 656 |
| 北京 | 1,082 | 内蒙古 | 591 |

<details>
<summary><b>完整地区列表（31 个省区市 + 专项）</b></summary>

| 地区 | 题量 | 地区 | 题量 | 地区 | 题量 |
| :--- | --: | :--- | --: | :--- | --: |
| 江苏 | 2,467 | 山东 | 1,002 | 辽宁 | 449 |
| 国考 | 2,179 | 深圳市考 | 962 | 广州市考 | 391 |
| 选调 | 2,109 | 吉林 | 946 | 陕西 | 378 |
| 上海 | 2,090 | 新疆 | 884 | 福建 | 349 |
| 四川 | 1,690 | 湖北 | 842 | 重庆 | 298 |
| 广东 | 1,486 | 云南 | 813 | 甘肃 | 296 |
| 浙江 | 1,231 | 江西 | 712 | 河北 | 263 |
| 天津 | 1,173 | 黑龙江 | 656 | 广西 | 255 |
| 北京 | 1,082 | 内蒙古 | 591 | 安徽 | 252 |
| 河南 | 534 | 青海 | 474 | 山西 | 192 |
| 宁夏 | 175 | 海南 | 103 | 湖南 | 101 |
| 贵州 | 77 | 政法干警 | 3 | 西藏 | 1 |

</details>

**按年份**

| 年份段 | 题量 | 备注 |
| :--- | --: | :--- |
| 2026 | 1,335 | 最新（网友回忆版） |
| 2020–2025 | 12,831 | 近六年，每年 2,000+ 题 |
| 2016–2019 | 13,292 | 近年主力，每年 2,700–3,800 题 |
| 2008–2015 | 48 | 早期零星经典题 |

**试卷命名示例**（共 506 份，每道题都可溯源到具体试卷）：

> - 2025年国家公务员录用考试《行测》题（副省级）
> - 2024年江苏公务员录用考试《行测》题（A类）
> - 2016年423联考《行测》题（浙江A卷）
> - 2024年甘肃公务员录用考试《行测》题（网友回忆版）

真题以各考试当年**考生回忆版**为基础整理（这也是全国公考题库的通行做法），个别年份早期题量较少属正常现象。

## 每道题都带什么

不是只有题干和答案。解析由程序从原始题库逐题抽取，每道题包含：

`问法模型` · `推理链` · `⚡最快解法` · `⚠易错点` · `🧩母题抽象` · `给定材料` · `官方解析` · `❓疑点待复核` · `📝个人笔记` · `⭐收藏`

## 记忆引擎：SM-2 怎么运作

作答后按真实记忆强度自评四档，系统据此重算这道题的**下次出现时间**：

| 自评 | 含义 | 引擎行为 |
| :--- | :--- | :--- |
| **忘记** | 完全没印象 | 今天重来，退回学习期 |
| **困难** | 想起来了但很吃力 | 间隔缩短，难度系数下调 |
| **一般** | 正常记住 | 标准间隔增长（1 → 6 → ×难度系数…） |
| **熟悉** | 轻松秒答 | 间隔拉长，难度系数上调 |

**键盘流**：作答时 `A/B/C/D` 选选项，`空格` 看标注；自评 `1/2/3/4` 对应 忘记/困难/一般/熟悉。

## 多账号与隐私

服务端按账号隔离数据，一套部署可多人使用，互不可见。

| 身份 | 说明 |
| :--- | :--- |
| **注册账号** | 用户名 + 密码登录（PBKDF2-HMAC-SHA256 加盐哈希），凭账号在任何设备续上进度 |
| **游客模式** | 免注册进入，自动获得一个云端匿名身份；**换浏览器或清缓存即为全新身份**。设置页可随时升级为正式账号，数据不丢；退出即销毁，不留残留 |

题量与进度都存放在服务端 SQLite，浏览器只保存一枚登录令牌。

## 项目结构

```
GongkaoNaoku/
├─ server.py              Web 服务 + JSON API + 图片服务（标准库实现）
├─ sm2.py                 SM-2 间隔重复算法
├─ parse.py               题库 Vault → SQLite 导入器（产出纯题库，不碰用户数据）
├─ img2webp.py            原题库图片 → WebP 自包含副本
├─ migrate_v2/v3.py       数据库结构迁移（含用户库缺表兜底）
├─ assemble_db.py         分卷题库合并器（kaogong.db.part-* → kaogong.db）
├─ start.sh               Linux / macOS 启动脚本
├─ 启动考公系统.bat         Windows 一键启动
├─ 重新导入题库.bat         题库更新后增量导入
└─ static/                 前端 SPA
   ├─ index.html
   ├─ app.js
   ├─ style.css
   └─ sw.js               缓存自愈 Service Worker
```

运行期生成（**不入版本库**）：`users.db`（用户库：账号/做题记录/收藏/笔记，首次启动自动生成）、`kaogong.db.bak-*`（拆分迁移前的自动备份）、`__pycache__/`、`*.log`。

## 运营面板（只读）

给站长看的一张数据看板，**只读、只聚合、不碰任何用户学习内容**。

**开启方式**（不设口令时整个面板连"存在"都不暴露，直接 404）：

```bash
OPS_TOKEN="改成你自己的至少16位随机串" python3 server.py
# 然后访问 http://127.0.0.1:8300/ops
```

生成口令：`python3 -c "import secrets;print(secrets.token_urlsafe(24))"`

### 看什么

| 区块 | 内容 |
| :--- | :--- |
| 指标卡 | 今日活跃 / 今日答题 / 正式账号数 / 今日新增，各带 7 天、30 天对照 |
| 答题活跃度 | 按天柱状，悬停看当日人数；区间可选 7 / 30 / 90 天 |
| 新增账号 | 按天柱状，悬停区分正式与游客 |
| 用户做题量分布 | 100+ / 30-99 / 10-29 / 1-9 / 0 题五档人数与占比 |
| 最近活跃账号 | 近 7 天有答题的账号，只显示昵称、类型、最近答题时间、累计题量 |
| 题库与存储健康 | 题量、完整性自检、进度行数、缺解析题数、库文件大小、日志模式、模块分布 |

### 安全设计

| 措施 | 说明 |
| :--- | :--- |
| 口令不进代码 | 只从 `OPS_TOKEN` 环境变量读；少于 16 位视为未配置 |
| 会话与用户体系隔离 | 面板会话只存进程内存（8 小时过期、上限 32 个），**普通用户 token 无效** |
| 暴力猜解防护 | 同 IP 10 分钟内 8 次失败即锁；每次失败额外延迟 0.4 秒；常数时间比对 |
| Cookie | `HttpOnly` + `SameSite=Strict` + `Path=/ops` |
| 接口只读 | 全部接口只有 `SELECT`，**没有任何写库路径** |
| 页面不被收录 | `<meta name="robots" content="noindex,nofollow">` |

> 面板重启即失效（会话在内存里），部署更新后需要重新输入口令，属预期行为。

## 配置

全部走环境变量，默认值开箱即用：

| 变量 | 默认 | 用途 |
| :--- | :--- | :--- |
| `PORT` / `KAOGONG_PORT` | `8300` | 服务监听端口 |
| `KAOGONG_VAULT` | `../kaogongzhentizhengliu-main` | 原始题库 Vault 路径 |
| `KAOGONG_FRESH` | 未设置 | 设为 `1` 完全重建数据库（**清空学习进度**） |
| `OPS_TOKEN` | 未设置 | 运营面板访问口令，**至少 16 位**才生效；不设则 `/ops` 整站 404 |
| `OPS_HIDE_ANON` | `1` | 运营面板默认只统计正式账号；设 `0` 则把游客也算进来 |

题库更新后重跑 `python3 parse.py` 即可增量导入：进度以题号（`qid`）为准自动保留，只有新增的题会以「未学」进入计划。

## 常见问题

**换浏览器后进度不见了？**
注册账号后用用户名登录即可续上。游客模式的身份绑定在浏览器本地，换设备即为新身份——这是设计如此，不是丢数据。

**能不能多人共用？**
可以。各自注册账号，学习进度、笔记、收藏完全隔离，互相看不到对方的存在。
前提是**你自己部署的实例**——本项目那个公开演示站因服务器资源有限，人一多就会卡，见[关于演示站](#关于演示站)。

**占多大地方？**
代码不到 200KB。题库数据库（约 148MB，30MB×5 分卷）与配图（199MB）随仓库提供，**`git clone` 全部到手**，克隆后跑一次 `python3 assemble_db.py` 合并数据库即可，无需自备题库。你的学习数据另存于 `users.db`，首次启动自动生成、初始不到 1MB。

**需要联网吗？**
完全不需要。零第三方依赖、零 CDN、零外部字体，断网照常用。

**上游题库 58,890 题，为什么这里只有 27,506 题？**
上游的 58,890 是「题目行数」——联考同一道题会以几十个省卷的名义重复收录（平均每题 2.32 套卷，最多一道被 778 套卷收录）；按题去重后上游只有 25,382 道不同的题，本项目覆盖其中 25,271 道（**99.56%**），另有 158 道上游没有的更早年真题。不是漏题，是把「卷 × 题」去重成了「题」，更适合刷题与复习。逐题核查数据见 [题量差异说明](#素材来源与致谢)。

## 部署到 WorkBuddy 在线应用（无需本机安装）

本项目除了在本地跑，还可以一键部署为 **WorkBuddy 在线应用**：部署后获得一个独立公开网址，同学、研友浏览器打开即用——**不必人人装 Python、不必各自拷题库**，所有学习数据存服务端按账号隔离。

> 💚 本项目自己就跑着一个这样的线上实例——[点此体验](https://a2de5e308362285fb.app.workbuddy.host/?sharecode=L6KYSY4M23)，你部署完成后的效果就是它这样。
>
> ⚠️ 但请注意：**这个演示站仅供演示，不建议长期使用**。它和其他在线应用一样跑在 WorkBuddy 沙箱上，
> 服务器资源有限，**多人同时使用会造成明显卡顿**；演示数据也可能被随时重置。
> 因此不建议把它当作正式学习环境，也不建议大范围分享——**你需要的是自己部署一份**，
> 资源独享、数据自有，部署过程就是下面这几步，全程「说人话」即可。

以下步骤为本项目**实际部署过程**的完整还原，全程只需要对 WorkBuddy 的 AI 助手「说人话」。

### 部署步骤

**① 准备**
打开 [WorkBuddy](https://www.workbuddy.ai)，新建一个 AI 会话（项目）。沙箱工作区自带 Python 3.11 和 git，无需配置环境。

**② 把代码放进工作区**

对助手说：

> 帮我克隆这个仓库到工作区：`git clone https://gitee.com/jangviktor/GongkaoNaoku.git /workspace/kaogong-webapp`

也可以把仓库打包成 zip 直接上传（仓库含 200MB 题库数据，克隆/上传需几分钟，耐心等它跑完）。

**③ 合并题库**

> 运行 `python3 assemble_db.py`，把分卷合并成 kaogong.db

约 10 秒完成，出现「27,506 题」的提示即成功。

**④ 本地试运行**

> 运行 `python3 server.py`，然后预览页面

WorkBuddy 内置浏览器预览，可以先自己刷几题确认一切正常。

**⑤ 发布为在线应用**

> 把 /workspace/kaogong-webapp 发布为应用，启动命令用 `PORT=$PORT python3 server.py`

发布动作会弹出一次确认，确认后你会得到一个形如 `https://xxxx.app.workbuddy.host` 的**公开访问链接**。

**⑥ 分享使用**

把链接发给任何人：打开即见登录页，**注册自己的账号**（换设备也能接着学）或点「游客模式」直接开刷。每个账号的学习进度、错题本、笔记相互隔离，互不可见。

**⑦ 日常更新**

题库或代码有更新时，在工作区 `git pull` 拉最新版，再执行一次发布即可覆盖线上版本（链接不变）。

### 本地自托管 vs WorkBuddy 在线部署

| | 本地自托管 | WorkBuddy 在线部署 |
| :--- | :--- | :--- |
| 适合谁 | 只有自己用 | 想分享给同学/群友一起用 |
| 安装 | 需 Python 3.8+ | 零安装，浏览器即用 |
| 数据位置 | 题库 `kaogong.db`（只读）+ 用户库 `users.db` | 服务端 SQLite，换设备登录不丢 |
| 访问 | `http://127.0.0.1:8300` | 公网 URL，手机也能开 |
| 备份 | 拷走 `users.db` 单文件即可 | 让助手定期备份数据库即可 |

> 💡 **数据安全提示**：题库（`kaogong.db`，只读不改）与学习数据（`users.db`）自 v1.1 起分库存放——**备份只需复制 `users.db` 一个文件**，更新题库也不会碰到你的进度。
>
> ⚠️ 题库版权归原作者，部署后的站点**仅限个人与小范围学习交流**，请勿公开传播真题内容。

### 把沙盒服务接到 trycloudflare 隧道（备用通道）

`trycloudflare.com` 是 Cloudflare 提供的**免费临时隧道**：不用账号、不用域名，一条命令就能把沙箱/本机里跑的服务暴露成一个随机公网地址。本项目演示站的备用入口就是这么来的。

> 🔗 本次生成的备用地址：`https://guild-contribution-morning-toolbar.trycloudflare.com/`
>
> 它的网关是 Cloudflare（`server: cloudflare`、`cf-ray` 走海外节点），与主地址 `app.workbuddy.host`（CloudStudio 网关、国内 IP + sharecode 鉴权）是**两条独立通道**，但都指向沙箱里同一个 `localhost:3000` 服务。

#### 什么时候用

| 场景 | 用哪条 |
| :--- | :--- |
| 日常稳定访问、分享给别人 | 主地址 `app.workbuddy.host`（固定域名 + sharecode） |
| 主地址网关异常、想验证服务本身活着 | trycloudflare 备用地址 |
| 本地/沙箱临时调试，想让外网访问一下 | trycloudflare 隧道 |
| 长期正式对外 | [Cloudflare Workers 方案](#部署到-cloudflare-workers全球加速免运维)，临时隧道不适合 |

#### 操作步骤

**① 本地把服务跑起来**（隧道只是转发，源站必须先活着）：

```bash
cd /workspace/kaogong-webapp
PORT=3000 python3 server.py        # 监听 3000，隧道就指向它
curl -I http://localhost:3000/     # 先确认本地 200
```

**② 安装 cloudflared**（Debian / Ubuntu）：

```bash
curl -L --output cloudflared.deb \
  https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64.deb
sudo dpkg -i cloudflared.deb
cloudflared --version              # 验证
```

> 🇨🇳 国内直连 GitHub 慢的话，在下载链接前套一层代理，例如 `https://gh.monlor.com/https://github.com/cloudflare/cloudflared/releases/...`。

**③ 启动隧道**：

```bash
cloudflared tunnel --no-autoupdate --url http://localhost:3000
```

日志里出现这一行即为公网地址：

```
┌──────────────────────────────────────────────────────────────┐
│  Your quick Tunnel has been created! Visit it at:            │
│  https://guild-contribution-morning-toolbar.trycloudflare.com    │
└──────────────────────────────────────────────────────────────┘
```

**④ 验证**（首页和静态资源都应 200）：

```bash
curl -s -o /dev/null -w "%{http_code}\n" https://<你的域名>.trycloudflare.com/
curl -s -o /dev/null -w "%{http_code}\n" https://<你的域名>.trycloudflare.com/static/style.css
```

#### 关键限制（务必看清）

- **临时性**：这是无账号 Quick Tunnel，官方明确**不保证可用性**；`cloudflared` 进程一停、沙箱一休眠，地址立刻失效，重启会分配一个**全新的随机域名**（本次是 `went-educational-cardiff-allow`，下次不再是它）。
- **依赖源站**：隧道和主地址共用同一个 `localhost:3000`；本地服务停了，两条入口**同时挂**。
- **随沙箱生灭**：它转发的是沙箱内的端口，沙箱休眠/回收后地址就不通了——所以它只适合"当下演示"，不是部署。
- **不要用于生产**：无 SLA、域名不可控、走海外节点。要固定域名 + 长期稳定，请用 [Cloudflare Workers 方案](#部署到-cloudflare-workers全球加速免运维) 或自建命名隧道（Named Tunnel）。

> 💡 一句话：**主地址和 trycloudflare 入口谁更稳？入口层主地址更稳（固定域名、国内网关），trycloudflare 是临时海外隧道；但两者都跟沙盒里的本地服务同生共死**。真正不依赖沙盒的只有云端部署。

### 素材来源与致谢

本项目的**题库原题与蒸馏方法**来自开源项目 **[ERRRC/xingcezhenti](https://github.com/ERRRC/xingcezhenti)**（718 ⭐ / 104 fork）——「2016–2026 年中国公务员考试国考＋省考全部行测真题」：**515 套卷 / 58,890 题 / 39,463 张图片**，图片全部本地化（断网也能看），每题标注原始 `qid` 可回溯。该项目中的 `蒸馏方法参考.md`（RIA-TV++ 拆书方法论、字段设计、十二条踩坑经验、prompt 的六个坑、产出评估方法）是本应用每题「审题路径 / 最快解法 / 易错坑 / 拿分口诀 / 母题」等深度标注的**方法来源**。

| | 上游：ERRRC/xingcezhenti | 本项目：考公脑库 |
| :--- | :--- | :--- |
| 定位 | 原始真题副本（Markdown + 本地图片） | 可自托管的间隔重复学习系统 |
| 题量 | 58,890 题 / 515 卷 | **27,506 题 / 506 卷**（筛选去重后） |
| 每题内容 | 题干、选项、答案、官方解析 | ＋ 审题路径、最快解法、易错坑、拿分口诀、母题归纳 |
| 使用方式 | Obsidian / VS Code 打开阅读 | 浏览器 Web 应用，SM-2 自动排程复习 |
| 依赖 | 无 | 零第三方依赖，克隆即用 |

<details>
<summary><b>📌 为什么上游 58,890 题，这里只有 27,506 题？（逐题核查报告，打消"漏题"疑虑）</b></summary>

<br>

**一句话结论：不是漏了题，是两种计数口径。** 上游的 58,890 是「题目行数」——一道题出现在几套卷里就计几次；本项目的 27,506 是「去重后的题目数」。我们把上游仓库全部 2,956 份试卷、58,890 行题目逐题解析，与本地 27,506 题逐条比对（题干 + 配图 + 选项 + 材料四重指纹），账目如下：

| 核查口径 | 上游 xingcezhenti | 本项目 考公脑库 |
| :--- | --: | --: |
| 标称题量（题目行，含跨卷重复收录） | 58,890 | 27,506 |
| **按题目去重后（不同题的道数）** | **25,382** | **25,429** |
| 两边都有的同一道题 | — | 25,271 |
| **上游有、本项目缺** | — | **111 道（占上游 0.44%）** |
| 本项目有、上游没有 | — | 158 道（2008–2015 更早年真题等） |
| **对上游唯一题的覆盖率** | — | **99.56%** |

**58,890 的"水分"有多大？** 公考真题大量来自多省同日联考——同一套题会以几十个省份的名义各自成卷、反复收录：

- 平均每道题被 **2.32 套卷**收录；
- 被 5 套以上卷子收录的 2,870 道题，单独贡献了 28,135 行——**占 58,890 的近一半**；
- 最极端的一道通用问法题，被 **778 套卷**收录。

真实例子：2019 年 420 联考的同一道片段阅读题，在上游以 20 多个省份卷的名义各计一次；本项目只保留 1 道，并保留可溯源的试卷信息。

**那 111 道缺口是什么？** 高度集中在天津（83）、河北（15）、广东（13）三地，且每道在上游都只被 1 套卷收录，属边缘题——资料分析 **100% 全覆盖**，判断推理、数量关系各缺 1 道，不影响任何模块的练习完整度。

**两种口径，各有各的用途：**

| | 上游（按卷收录） | 本项目（按题去重） |
| :--- | :--- | :--- |
| 题量 | 58,890 行 | 27,506 道 |
| 适合 | 在 Obsidian 里逐卷翻阅原卷、整卷模拟 | 不重复地刷题 + SM-2 间隔复习 |
| 同一道联考题 | 出现 20+ 次（每省卷一次） | 只出现 1 次，标记全部出处 |

> 验算：25,271（共有）+ 111（缺）= 25,382（上游唯一题）✓；25,271 + 158（本项目独有）= 25,429（本项目唯一题）✓。另外本地 27,506 行中有约 2,077 行是「题干文字相同、但配图或材料不同」的组题行（图形推理、资料分析的固有形态，不是重复），完全重复仅 5 行，已可忽略。
>
> 📄 完整核查过程、明细清单与验算见 [`docs/题库差距核查报告.md`](docs/题库差距核查报告.md)。

</details>

<p align="center">🙏 <b>特别致谢 <a href="https://github.com/ERRRC/xingcezhenti">ERRRC</a> 及该项目的所有贡献者</b><br>正是这份真题齐全、图片本地化、结构规整的开放题库，才有了本应用 27,506 张可复习的深度卡片。</p>

## 部署到 Cloudflare Workers（全球加速、免运维）

除了本地运行和 WorkBuddy 在线应用，本项目还可以部署到 **Cloudflare Workers + D1**：一套跑在 Cloudflare 全球边缘节点上的方案，无需自己的服务器，免费额度足够个人和小范围学习使用，访问速度比沙箱托管的演示站更快更稳。

> ⚠️ **这是一条进阶路线**。本节是把本项目真实迁移到 Cloudflare 的完整过程还原，包含所有踩过的坑和解决办法。仓库的 `cloudflare/` 目录已备好全部适配代码，你可以直接用；如果要从零改造，按下面的步骤走即可。

### 它是怎么运作的

原生 `server.py` 是同步 `sqlite3` 风格、跑在本机上的。Cloudflare 的 Python Worker 跑在 Pyodide（浏览器里的 Python）上，数据库是 D1（基于 SQLite 的云端数据库），两者不能直接对接。适配层解决了这个差异：

| 组件 | 作用 |
| :--- | :--- |
| `worker.py` | Worker 入口，把 HTTP 请求转给 `server.py` 的业务方法，复用 1691 行业务逻辑几乎不改 |
| `d1shim.py` | 用 Pyodide 的 `run_sync`（JSPI）把 D1 的异步 API 同步化，让同步 `sqlite3` 代码透明运行 |
| `compat.py` | 补上 Pyodide 缺失的 `hashlib.pbkdf2_hmac`（密码哈希），用 JS Web Crypto 实现 |
| `assets.py` | 把前端静态资源内嵌成 Python 常量——Worker **不会**打包 `.css/.js`，只能这样带进去 |
| `gen_assets.py` | 从 `static/` 重新生成 `assets.py`（改了前端就要重跑） |

> 两个 SQLite 库（`kaogong.db` + `users.db`）要**合并成一个 D1 库**：D1 不支持 `ATTACH` 跨库查询，SQL 里的 `qdb.` 前缀由 shim 自动去掉。

### 部署步骤

**① 准备账号与凭证**

- 注册 [Cloudflare](https://dash.cloudflare.com) 账号（免费即可）。
- 创建一个 **API Token**：My Profile → API Tokens → Create Token，用「Edit Cloudflare Workers」模板，额外加上 D1 的编辑权限。把 token 记好。
- 找到你的 **Account ID**（Dashboard 右侧栏能看到）。

> 🔐 安全提醒：token 只在命令里用环境变量传入，**不要写进任何文件**，泄露了立刻去后台吊销重建。

**② 创建 D1 数据库并建表**

```bash
export CLOUDFLARE_API_TOKEN='<你的token>'
export CLOUDFLARE_ACCOUNT_ID='<你的Account ID>'

npx wrangler d1 create kaogong        # 记下返回的 database_id
```

把 `cloudflare/wrangler.toml` 里的 `database_id` 换成上一步的 ID。然后建表：

```bash
npx wrangler d1 execute kaogong --remote --file=cloudflare/schema.sql
```

**③ 迁移题库数据（最大的一步）**

题库 27,506 道、约 140MB，D1 对**单条 SQL 语句**有长度限制（多行拼一条 `INSERT` 会报 `statement too long`），所以要用「每行一条 INSERT」的分批文件并发导入：

```bash
python3 cloudflare/gen_d1_migration.py          # 生成分批 SQL 到 d1_out/
# 逐个导入（可并发，10 个一批）
npx wrangler d1 execute kaogong --remote --file=d1_out/data_questions_000.sql
# ... 其余文件同理
```

> ⚠️ **免费额度警告**：D1 免费版每天有写入行数上限。一次性导入十几万行会**用光当天额度**，导致当天注册/登录写不进数据——**UTC 午夜（北京时间早 8 点）自动恢复**。导入是**一次性**的，之后正常答题用量远达不到上限。

**④ 部署 Worker**

```bash
cd cloudflare
npx wrangler deploy
```

成功后会给出公网链接，形如 `https://kaogong-naoku.<你的子域>.workers.dev`，打开即可用。

**⑤ 自定义域名（可选但推荐）**

`workers.dev` 这个官方域名在部分地区访问不稳定。在 Worker 详情页 → Settings → Domains & Routes 绑一个自己的域名，访问更快更稳。

### 踩坑记录（从零改造必读）

这些是实际迁移时逐个定位并解决的问题，按现象查即可：

| 现象 | 根因 | 解决 |
| :--- | :--- | :--- |
| 上传包 150MB 启动失败 | Python Worker 把目录里所有 `.py/.sql` 都当模块打包 | 迁移数据文件移到部署目录外 |
| 打开只有裸 HTML，CSS/JS 404 | Worker 不打包普通资源文件 | 用 `gen_assets.py` 内嵌成 `assets.py` |
| POST 接口 500 | 这个 SDK 里 `request.body()` 不是方法 | 用 `await request.bytes()` |
| 写操作不生效 | D1 写要用 `.run()`，读用 `.all()` | 兼容层按 SQL 类型分流 |
| 带 `?token=` 的接口全 401 | 传给 Handler 的路径丢了 query string | 传完整 path（含 query） |
| 登录永远「用户名或密码错误」、前端报 `Unexpected token '<'` | Pyodide 缺 `hashlib.pbkdf2_hmac`，登录时 Worker 崩溃返回 HTML 错误页 | `compat.py` 用 Web Crypto 补上 |
| 登录仍报 1101 | Cloudflare Web Crypto 的 PBKDF2 **单次迭代上限 10 万**，本项目用 20 万；纯 Python 循环 20 万次超 CPU 限额 | 迭代次数统一降到 **99999**（见下） |

> 📌 **密码哈希迭代次数**：因为上面的 10 万上限，`cloudflare/server.py` 里生成的哈希用 **99999** 次迭代，`pw_verify` 也会把老哈希的迭代数钳制到 99999。这意味着**用旧版（20 万次）哈希注册的账号需要重置一次密码哈希**才能登录；学习数据不受影响。新部署没有这个问题。

### 本地开发调试

```bash
# 用本地 D1 跑，需先给本地库导入数据
npx wrangler d1 execute kaogong --local --file=cloudflare/schema.sql
npx wrangler d1 execute kaogong --local --file=<数据文件>
uv run pywrangler dev --port 8900
```

> 🐛 本地调试有个坑：测试完要把 `wrangler cli.js dev` **父进程**杀干净，否则 `workerd` 子进程会被反复拉起、占用端口，导致你以为代码没生效。

### Cloudflare 方案 vs 其他方案

| | 本地自托管 | WorkBuddy 在线部署 | Cloudflare Workers |
| :--- | :--- | :--- | :--- |
| 适合谁 | 只有自己用 | 快速分享演示 | 长期正式使用 |
| 安装 | Python 3.8+ | 零安装 | 零安装 |
| 数据位置 | 本机 SQLite | 沙箱服务端 SQLite | Cloudflare D1（全球边缘） |
| 访问速度 | 本机 | 沙箱，多人共用会卡 | 全球加速，稳定 |
| 成本 | 免费 | 免费 | 免费额度足够个人用 |
| 维护 | 自己维护 | 无需维护 | 无需维护 |
| 复杂度 | 低 | 极低 | 较高（一次性迁移） |

> 💡 三者的数据**相互独立**：本地的 `users.db`、WorkBuddy 沙箱的数据、Cloudflare D1 是三套，学习进度不会自动同步。选一个长期用即可。

## 题库数据从哪来（已随仓库提供）

`kaogong.db` 纯题库（约 148MB，30MB 分卷随仓库提交）和 `90-图片/`（199MB）已经随仓库提供，**克隆即可用，里面已含 27,506 道题**；你的学习数据存于 `users.db`，首次启动服务时自动生成。

题库收录自公开渠道整理的「考公真题整理」Vault——**506 份试卷、2008–2026 年、31 个省区市 + 国考 + 选调 + 联考**的行测真题，试卷以各考试当年考生回忆版为基础整理。详细构成与完整地区/年份分布见上文 [题库来源明细](#题库来源明细)。

```bash
git clone https://gitee.com/jangviktor/GongkaoNaoku.git    # 或 GitHub: https://github.com/jangviktor-web/GongkaoNaoku.git
cd GongkaoNaoku
python3 assemble_db.py   # 合并分卷题库 → kaogong.db
python3 server.py
```

仅当你**想从原始题库更新内容**时才需要 `parse.py`：设置 `KAOGONG_VAULT` 指向原题库 Vault 后运行，产出纯题库——学习进度存于 `users.db`，与题库更新完全无关。

## 免责声明

- 题库原题与蒸馏方法来自 [ERRRC/xingcezhenti](https://github.com/ERRRC/xingcezhenti)，在此致谢；真题版权归原作者与原题库平台所有。
- 本系统只做「学习 / 练习 / 复习」，不改动原始题库笔记。
- 真题、选项、材料、配图版权归原作者及原题库平台，**仅供个人学习使用**。
- 解析由程序批量抽取，个别题（尤其纯图形选项）标注以原库为准；发现疑点会在题内「疑点待复核」区提示。

---

<div align="center">

**如果这份题库帮你记住了一道曾经做错的题，欢迎点一个 ⭐**

[![RepoStars](https://repostars.dev/api/embed?repo=jangviktor-web%2FGongkaoNaoku&theme=grape)](https://repostars.dev/?repos=jangviktor-web%2FGongkaoNaoku&theme=grape)

**考公脑库** · 把每一道做过的题，都变成稳稳记住的题

</div>
