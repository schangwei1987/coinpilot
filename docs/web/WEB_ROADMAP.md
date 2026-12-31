# Web 控制台核心业务完善方案（优先级版）

> 调查基线：`APP_VERSION 0.12.0`，schema v6，2026-12-17。
> 本文只做调查与方案，不含代码改动。模块现状见
> [WEB_MODULES.md](WEB_MODULES.md)，接口与部署见
> [WEB_CONSOLE_USAGE.md](WEB_CONSOLE_USAGE.md)。

## 0. 结论摘要

1. **跑通核心业务最短路径**是先补三件事：设备重命名（全链路显示）、
   运行列表显示"设备名 + 任务名"、修掉作业列表只取最旧 N 条的查询缺陷。
   这三项不改数据模型，1~2 天可完成，直接决定控制台"看得懂"。
2. **"每个设备的任务执行状态"是本次设计的重点**，它需要一张新的按
   `设备 × 任务 × 自然日` 落库的状态表。现在这个信息只存在于两个地方：
   作业结果的 `steps`（可解析但没落库）和代理本机的断点文件（控制面
   完全看不到）。不落库就做不出"今日 2/4 次""昨天哪些没跑"。
3. **"可重复执行 / 执行 1 次 / 执行 4 次"不是任务分类**，而是执行策略；
   它和现有的断点策略（`resume_policy`）是两套正交概念，混在一起会
   直接破坏续跑语义。分类（展示分组）另算。
4. **任务树 + 添加任务**建议做成"左侧任务树 + 右侧表单 + 计划篮"：
   从树上把任务加入篮子里，篮子即多步骤计划，一次提交。服务端已经支持
   多任务 plan，只差前端编排和树形目录。
5. **"待处理"目前为空是正常的**：它只收 `status = unknown` 的作业，
   只有结果文件缺失/损坏、租约到期失联、代理报告 `attempt_exists` 时才会
   产生。你的真机目前都正常结束，所以没有数据。这个页面的问题不是没数据，
   而是文案没解释清楚、且空状态让人以为功能坏了。
6. 调查中发现 3 个**必须先修的既有缺陷**（见 §6），其中一个会让作业
   列表在数据量上来后"看不到最新作业"。

---

## 1. 你问的四个问题

### 1.1 "可能有副作用"是什么意思

作业详情里步骤结果的 `may_have_side_effects` 字段按 `entered` 与
`outcome` 推导（[coinpilot/runtime/observer.py](../../coinpilot/runtime/observer.py)）：

```python
"may_have_side_effects": may_have_side_effects(outcome, entered)
# entered 且 outcome 属于 done/limit/blocked/failed/interrupted 时为 true
```

含义：**这一步真正进入了 `run()`**，所以它可能已经在手机上完成了领取、
签到、看广告等动作。`unavailable`（今日已完成/入口不存在）、`skipped`
以及 `start()` 失败（`entered=false`）不再标为“可能有副作用”。

为什么重要：金币、签到这类动作有每日次数限制。一个“失败/卡住”的步骤
很可能已经领过奖励，重跑会白跑甚至触发风控。所以系统对 `unknown` 结果
不自动重试，必须人工核对（[JOB_FILE.md](../architecture/JOB_FILE.md) §3 也有说明）。

页面现在只在 `blocked`/`failed`/`interrupted` 时显示“可能已产生副作用”，
并带 tooltip「已进入任务执行，可能已在手机完成领取/签到；重跑前请先核对」；
`done`/`limit` 显示“已执行”并展示 `reason` / `evidence`（如 `rounds=3`）。

### 1.2 "待处理"是什么，为什么没有数据

"待处理" = `status = unknown`（结果未知）的作业。只有三种产生路径：

| 路径 | 触发条件 | 代码 |
| --- | --- | --- |
| 结果文件不可用 | 进程结束但没有 `result.json`、文件损坏、`status` 非法 | [agent/jobs.py:533](../../coinpilot/agent/jobs.py#L533) |
| 租约到期失联 | 代理已接受/已投递后超时未回报 | [store.py:1371](../../coinpilot/control/store.py#L1371) |
| 投递状态不确定 | 代理回 `attempt_exists` 或未知错误 | [dispatcher.py:305](../../coinpilot/control/dispatcher.py#L305) |

它的特殊性在于：**会封锁设备派发**（写 `devices.blocked_by_job_id`），
直到人工在详情里三选一（标记完成 / 确认未执行重新排队 / 放弃）。

所以现在为空 = 你的链路健康。问题在设计表达：

- 页面没有说明"什么情况会出现在这里"，空状态只写"没有待处理作业"；
- 它不包含失败作业、不包含跳过的定时触发，用户容易以为"待处理"应该
  装所有需要关注的东西；
- 建议改名为**「结果未知」**，空状态写清判定条件和处理后果，并在
  运行列表的筛选器里保留同义项。

如果希望"待处理"变成真正的工作台，建议把三类东西合并展示（P2）：
结果未知作业、连续失败 ≥2 次的设备任务、今日定时被跳过的记录。

### 1.3 "运行"要显示的主要信息（当前缺什么）

现在 [web/app.js:1085](../../web/app.js#L1085) 的作业行只显示
`job.device_id`、作业号前 12 位、时间、错误摘要。服务端
[job_summary](../../coinpilot/control/web_server.py#L109) 也没有任务名和设备名。

需要补：

| 字段 | 来源 | 说明 |
| --- | --- | --- |
| `device_name` | `devices.name` | 与 `device_id` 一起下发，UI 显示"名称（编号后 6 位）" |
| `title` | 由 `plan_snapshot` 生成 | 如「快手极速版 · 金币大挑战」「每日日常 · 3 步」 |
| `task_summary` | 由 `plan_snapshot` 生成 | 单任务给任务名，多任务给 `步骤1 → 步骤2 → …` |
| `source_label` | `source` + `schedule_id`/`template_id` | 「手动」「定时·每日日常」「重试」 |
| `duration` | `started_at`/`finished_at` | 已结束显示耗时，运行中显示已运行时长 |

实现建议：作业创建时把 `title` 落成列（migration 7），列表直接读列，
不要在列表接口里反复解析快照。模板来源的作业可以用模板名 + 修订号，
定时来源用规则名，手动来源用第一个任务的 `app.label · task.label`。

### 1.4 设备自动刷新改为默认关闭

现状：`setInterval(poll, 1000)`（[app.js:2825](../../web/app.js#L2825)），
每 1 秒刷新作业；在设备页还会刷设备、每 2 秒抓一次截图。

建议：

- 顶部栏加一个开关「自动刷新：关 / 5 秒 / 15 秒」，默认**关**，
  状态存 `localStorage`（跨会话记忆）；
- 关闭时：进入页面拉一次、点「刷新」拉一次、操作成功后局部更新；
- 待处理角标在关闭自动刷新时不再实时，改为切页/手动刷新时更新——
  这个取舍要写进文案（角标旁加"未自动更新"提示或干脆隐藏角标）；
- 屏幕面板的 2 秒截图刷新**保留**，因为那是用户主动打开的面板；
- 实时屏幕（NDJSON）不受影响；
- 升级横幅的自动刷新逻辑保留，但只在"自动刷新=关"且页面空闲时也生效。

顺带必须修：`/api/devices` 每次调用会
`list_jobs(limit=5000)` 全表扫一遍算活动/排队（[web_server.py:806](../../coinpilot/control/web_server.py#L806)），
1 秒一次时是明显浪费。改成 SQL 聚合（`GROUP BY device_id, status`）
后，即使打开自动刷新也不心疼。

---

## 2. 目标形态

### 2.1 信息架构

```
顶部栏：品牌 | 连接状态 | 自动刷新开关 | 用户 | 退出
左导航（桌面）/ 底部导航（移动）：
  设备 · 任务 · 运行 · 结果未知 · 计划 · 报表 · 系统
```

- **任务**页改为两栏：左侧任务树，右侧任务详情表单 + 计划篮；
- **报表**是新增页面（P1），承载"每天计划完成得怎么样"；
- **结果未知**是「待处理」改名，语义收窄；
- 设备详情从卡片内联展开改为可点开的面板（P2），承载该设备的
  今日任务状态。

### 2.2 任务页布局

```
┌───────────── 任务 ─────────────────────────────────────────┐
│ 左侧 260px 树                 │ 右侧表单区                   │
│ ▾ 快手极速版 (14)             │ 金币大挑战                   │
│   ▾ 日常 (9)                  │ 进入金币大挑战…               │
│     · 看广告得金币   2/5      │ [参数表单]                   │
│     · 看视频任务     ✓        │ [加入计划]                   │
│   ▾ 活动 (3)                  │ ── 计划篮（2 步）──           │
│     · 金币大挑战     —        │ 1. 看广告得金币  ×           │
│   ▾ 游戏化 (2)                │ 2. 签到          ×           │
│ ▾ 河马剧场 (2)                │ 轮数 [1] 间隔 [5] 秒         │
│                               │ [提交到 3 台设备 ▾]          │
└─────────────────────────────────────────────────────────────┘
```

- 树节点显示该任务在当前所选设备上的**今日状态徽标**（`2/5`、`✓`、
  `失败`、`—`），数据来自 §3.3 的状态表；
- 设备选择放在表单区顶部（计划篮提交时可多选设备或选设备组）；
- 移动端：树折叠为顶部下拉/抽屉，表单单列。

---

## 3. 核心模型设计（重点）

### 3.1 三个正交概念，不要合并

| 概念 | 回答的问题 | 现有字段 | 建议 |
| --- | --- | --- | --- |
| 分类 `category` | 在树里放哪一组 | 无 | 新增，纯展示，默认「其他」 |
| 执行策略 `run_policy` | 一天能跑几次 | 无（参数里有 `max_rounds` 等，但语义是"单次跑几轮"） | 新增 `once` / `repeat` / `daily_quota(n)` |
| 断点策略 `resume_policy` | 当天重复进入时跳不跳过 | 已有 `auto`/`checkpoint`/`always` | 不动 |

为什么必须分开：`resume_policy = auto` 的含义是"用 `is_done` 探测
服务端状态，已完成就跳过"（[checkpoint.py:308](../../coinpilot/runtime/checkpoint.py#L308)）。
而"每天跑 4 次"的任务（比如看广告、宝箱）恰恰需要**重复进入**，
探测会一直返回"未完成"或"已完成"都不对。把它们塞进同一个字段，
会让断点语义变形。

### 3.2 执行策略怎么落地

推荐两层：

1. **任务声明给默认值**（代码侧，`TaskDeclaration` 增字段）：
   - `category`：如「日常」「活动」「游戏化」；
   - `run_policy`：`once` / `repeat` / `daily_quota`；
   - `daily_limit`：整数，`daily_quota` 时生效（如宝箱 4 次）。
2. **提交时可按设备覆盖**（控制面表 `task_policies`，P2）：
   `(device_id, app, task_key) → daily_limit`，用于"这台机器只跑 2 次"。

执行位置建议放在**控制面**而不是任务内部：

- 定时触发时检查配额：已达上限 → 写一条 `skipped / quota_reached`
  的触发记录，不建作业（复用现有 `_trigger_occurrence` 的跳过分支）；
- 手动提交时只**提示**不拦截（可勾选"仍然提交"），避免用户被卡住；
- 派发层不做拦截，保持"队列里的作业一定执行"的现有契约。

配额计数来自 §3.3 的状态表，按自然日统计 `ok_count`。

### 3.3 设备任务执行状态表（本方案核心）

现状：一次作业的 `result.json` 里有 `steps[]`，每步带
`app/task/item_id/outcome/attempted/reason/error`；控制面把它整包存进
`jobs.result` 和 `attempts.result`，**没有拆开落库**。代理本机的断点
文件（`state_root/<设备>/<方案>/<日期>.json`）控制面完全读不到。

结果就是：想知道"这台手机今天签到做了没"，只能翻作业详情人工看。

建议新增两张表（migration 7）：

```sql
-- 每次执行尝试的步骤明细，一次作业多步时产生多行
CREATE TABLE attempt_steps (
    attempt_id TEXT NOT NULL REFERENCES attempts(id) ON DELETE CASCADE,
    job_id     TEXT NOT NULL,
    device_id  TEXT NOT NULL,
    app        TEXT NOT NULL,
    task       TEXT NOT NULL,
    item_id    TEXT NOT NULL DEFAULT '',
    round_no   INTEGER,
    outcome    TEXT NOT NULL,          -- done/failed/skipped/unavailable/interrupted/limit
    attempted  INTEGER NOT NULL,
    may_have_side_effects INTEGER NOT NULL,
    reason     TEXT NOT NULL DEFAULT '',
    error      TEXT NOT NULL DEFAULT '',
    finished_at TEXT NOT NULL,
    PRIMARY KEY (attempt_id, app, task, item_id, COALESCE(round_no, -1))
);

-- 按设备 × 任务 × 自然日聚合，供树徽标、配额、报表直接读
CREATE TABLE device_task_status (
    device_id TEXT NOT NULL,
    day       TEXT NOT NULL,           -- 按控制面时区/重置小时切日
    app       TEXT NOT NULL,
    task      TEXT NOT NULL,
    last_outcome TEXT NOT NULL,
    last_job_id  TEXT,
    last_finished_at TEXT,
    ok_count   INTEGER NOT NULL DEFAULT 0,
    fail_count INTEGER NOT NULL DEFAULT 0,
    skip_count INTEGER NOT NULL DEFAULT 0,
    attempt_count INTEGER NOT NULL DEFAULT 0,
    source     TEXT NOT NULL DEFAULT 'manual',
    updated_at TEXT NOT NULL,
    PRIMARY KEY (device_id, day, app, task)
);
```

写入点：`ControlStore.finish_attempt` / `expire_attempt` 的事务里，
解析 `result.steps` 批量插入（`attempt_steps`）并 upsert 聚合表。
`unknown` 结果没有 steps，只更新 `last_outcome='unknown'` 和
`attempt_count`。

几个必须明确的口径：

- **跳过也算状态**：`skipped`（断点已完成）和 `unavailable`（开始条件
  不满足）要区分，否则用户以为"没跑"是失败；
- **未知结果要能区分**：`unknown` 单独记，不并入 `failed`；
- **自然日边界**：控制面按 `--day-timezone`（默认 `Asia/Shanghai`）+
  `--day-reset-hour`（默认 0）切日，和计划的 `day_reset_hour` 保持同一
  口径；不要用 UTC，否则 0~8 点的执行会算到前一天；
- **一次作业多步**：`ok_count` 按步骤计，不是按作业计；
- **保留清理**：`attempt_steps` 随 attempts 一起清（外键级联 +
  现有 retention 逻辑），`device_task_status` 保留 90 天即可。

有了这张表，以下功能都变成简单查询：

- 任务树徽标「今日 2/4」；
- 设备卡「今日完成 7/12」；
- 配额判断；
- 日报「昨天哪些任务没跑」；
- 运行列表按任务筛选。

### 3.4 计划执行日报

现状：`schedule_occurrences` 只记录触发时刻的 `queued / skipped`，
**不记录作业最终结果**；`job_id` 在表里但接口和 UI 都没 join
（[web/app.js:1861](../../web/app.js#L1861) 只显示 device_id 和"已生成作业"）。

建议分两步：

**P1（查询层，不改表）**
- `/api/schedules/{id}/occurrences` 返回时 join jobs，补
  `job_status`、`job_error`、`finished_at`、`device_name`；
- 新增 `GET /api/reports/daily?date=YYYY-MM-DD&device_id=`：
  按设备返回每项任务的 `ok/fail/skip/unknown` 与配额，数据来自
  `device_task_status`；再按定时规则返回"应触发次数 / 实际触发 /
  跳过原因分布 / 作业成功率"。

**P2（口径完整）**
- 给 `schedule_occurrences` 加 `job_status` 冗余列，在作业终态时回填，
  报表查询不用 join 大表；
- 定义"计划完成"的口径并在 UI 写明：
  - 触发成功率 = 非 skipped 次数 / 应触发次数；
  - 任务完成率 = `ok_count` / 当日计划内任务数；
  - 结果未知单列，不计入失败。

**报表页（P1）**：一个日期选择 + 设备筛选，主体是"设备 × 任务"矩阵，
单元格用颜色表示 `✓ / 次数 / 失败 / 未知 / 未跑`；下方是定时规则列表，
每条显示当日触发与成功率。这一页就是你要的"每天设定的计划完成得如何"。

---

## 4. 优先级方案

> 工作量按单人估算；P0 合计约 2~3 人日，P1 约 5~7 人日，
> P2 约 5~6 人日，P3 约 3~4 人日。
>
> **实施状态（2026-12-17）**：P0-1 / P0-2 / P0-3 已完成
> （migration 7、设备重命名、作业 title/device_name、倒序 + 游标分页、
> `/api/devices` 聚合）；P2-2 已完成（模板/设备组/定时删除、模板复制、
> 设备软删除与恢复），P2-3 已完成主要项（定时 resume、手动提交 priority、
> 计划快照展示、设备型号/Android 版本、用户管理、系统页立即备份），
> P1 起未开始。

### P0 —— 不修就跑不通核心业务

#### P0-1 设备重命名并全链路显示 ✅

- 新增 `POST /api/devices/{id}/name`（body `{name}`，长度 ≤ 100，
  需登录 + CSRF，写 `device_renamed` 事件）；
- `ControlStore` 增 `set_device_name`；
- 确认自动上报不会覆盖：现有逻辑是
  `name = device["name"] or reported_name`（[store.py:697](../../coinpilot/control/store.py#L697)），
  手工名优先，符合预期；但"清空名字"要显式允许回落；
- 设备卡片名字改为可点击编辑（铅笔图标），不再单独占一个按钮；
- 全链路补 `device_name`：`/api/jobs`、`/api/jobs/{id}`、
  `/api/schedules/{id}/occurrences`、待确认设备列表、模板提交目标
  （已有）、定时目标（已有）、系统页。

验收：改名后设备页、运行列表、作业详情、定时触发记录、报表都显示新名字；
代理重新上报清单不覆盖。

#### P0-2 运行列表显示任务名与设备名 ✅

- 作业表加 `title` 列（migration），创建作业时生成：
  - 模板 → `模板名`；
  - 定时 → `规则名`；
  - 手动单任务 → `app.label · task.label`；
  - 手动多任务 → `步骤1 → 步骤2`（截断到 40 字）。
- `_job_summary` 增加 `title`、`device_name`、`task_count`；
- 列表行改为两行布局：第一行 `badge 状态 | 任务标题 | 设备名`，
  第二行 `作业号 | 来源 | 时间 | 耗时`；
- 详情页"基本信息"补 `title`、`device_name`、`source_label`。

验收：运行列表一眼能看出"哪台手机在跑哪个任务"，不需要点进详情。

#### P0-3 修作业列表"只取最旧 N 条" ✅

这是既有缺陷，不修会让上面两项在数据量上来后失效：

- `ControlStore.list_jobs` 是 `ORDER BY created_at ASC ... LIMIT ?`
  （[store.py:972](../../coinpilot/control/store.py#L972)），返回的是**最旧**
  的 N 条；`_api_jobs` 拿到后再倒序展示（[web_server.py:938](../../coinpilot/control/web_server.py#L938)）。
  作业超过 `limit` 后，最新作业反而看不到。
- 同一接口先 `limit` 再按 `status` 过滤（Python 侧），
  筛选"失败"时可能返回 0 条，即使有大量失败。
- `/api/devices` 用 `list_jobs(limit=5000)` 算活动作业，超过 5000 条后
  活动作业会被漏掉（[web_server.py:806](../../coinpilot/control/web_server.py#L806)）。

修法：
- `list_jobs` 改为 `ORDER BY created_at DESC, id DESC LIMIT ?`，并把
  `status` 过滤下推到 SQL（支持逗号分隔多状态）；
- 新增游标分页：`before_created_at` + `before_id`（keyset），接口返回
  `next_cursor`；前端"加载更多"；
- `/api/devices` 改成聚合查询：
  `SELECT device_id, status, COUNT(*) FROM jobs WHERE status IN (...)
  GROUP BY device_id, status`；
- 注意有测试依赖 `list_jobs()` 的升序返回
  （`tests/test_control_store.py:65`、`tests/test_scheduling.py:92`），
  改签名时同步调整或新增 `order` 参数默认保持旧行为。

验收：造 1000 条作业，最新一条在列表首行；筛选失败能看到全部失败作业；
1000 条作业时 `/api/devices` 响应时间不随作业数线性增长。

### P1 —— 核心业务闭环（执行状态 + 日报）

#### P1-1 步骤落库与设备任务状态（§3.3）

- migration 7 建 `attempt_steps`、`device_task_status`；
- `finish_attempt` / `expire_attempt` 解析 `result.steps` 写入；
- 新增 `GET /api/devices/{id}/task-status?day=`、
  `GET /api/task-status?day=&app=`；
- 设备卡增加「今日」区块：完成 / 失败 / 未跑 计数，点开看任务明细；
- 任务树叶子显示今日状态徽标。

验收：跑一次多步骤计划后，设备卡与任务树立即反映每步结果；
未知结果单独显示且不并入失败；跨日自动清零。

#### P1-2 执行策略（分类 + 次数）

- `TaskDeclaration` 增 `category`、`run_policy`、`daily_limit`；
- 目录接口下发新字段，前端树按 `category` 分组；
- 定时触发前查配额，超限写 `skipped / quota_reached`；
- 手动提交超限时提示，允许强制提交；
- 模板步骤可覆盖 `run_policy`（`definition.plan.tasks[].run_policy`），
  计划加载器需要接受该键（目前 `_ITEM_KEYS` 会拒绝未知键）。

> **重要兼容性**：任务目录的 `version` 是声明 `to_dict()` 的 SHA-256
> （[catalog.py:72](../../coinpilot/tasks/catalog.py#L72)），而
> `agent_compatible` 要求代理上报的版本**完全相等**
> （[compat.py:22](../../coinpilot/control/compat.py#L22)），派发循环会跳过
> 不兼容代理（[dispatcher.py:125](../../coinpilot/control/dispatcher.py#L125)）。
> 加字段 = 换目录版本 = 所有代理停止接单。必须与控制面**同时升级**，
> 并在升级说明里写清楚。建议顺带把摘要拆成"执行摘要"（key/revision/
> 参数）和"展示摘要"（label/category），避免以后改文案也触发停机。

#### P1-3 计划执行日报（§3.4）

- occurrences 接口 join 作业结果；
- `/api/reports/daily`；
- 新增「报表」页：日期选择、设备矩阵、定时规则当日成功率；
- 计划页"触发记录"改为显示作业最终状态，可点进作业详情。

验收：给定一天，能看到每条规则应触发几次、实际生成几个作业、
各自结果如何、跳过原因是什么；设备矩阵能回答"昨天哪台手机哪个任务没跑"。

#### P1-4 自动刷新开关（§1.4）

- 顶部栏开关 + `localStorage` 记忆；
- 关闭时不跑 `poll`，保留页面进入/手动刷新/操作后局部更新；
- `/api/devices` 改聚合查询（与 P0-3 同批）。

### P2 —— 任务树与增删改查完善

#### P2-1 任务树 + 计划篮

- 左侧树：应用 → 分类 → 任务，可折叠，显示今日状态与预计耗时；
- 右侧表单：现有声明驱动表单不变；
- 「加入计划」把当前参数快照加入篮子；篮子可调顺序、删步骤、
  设轮数与间隔；
- 「提交」支持多设备/设备组（服务端已支持 `device_ids`/`group_id`，
  前端目前只单选）；
- 移动端树折叠。

> "添加任务"如果指的是**新增一个程序里没有的任务**，那做不到纯前端完成：
> 任务实现、声明、测试都在代码里。UI 能提供的"添加"是"加入计划"。
> 如果确实需要自定义任务，正确做法是插件化任务注册（单独立项）。

#### P2-2 删除与重命名 ✅

| 对象 | 现状 | 建议 |
| --- | --- | --- |
| 模板 | 无删除 | `POST /api/templates/{id}/delete`；被定时引用时拒绝或提示 |
| 设备组 | 无删除 | `POST /api/groups/{id}/delete`；`ON DELETE CASCADE` 已就绪 |
| 定时规则 | 无删除 | `POST /api/schedules/{id}/delete`；历史触发记录保留 |
| 设备 | 无删除/改名 | 改名见 P0-1；删除建议**软删除**（`archived_at`），因为 jobs 外键引用，硬删会破坏历史 |
| 模板复制 | 无 | `POST /api/templates/{id}/copy`，一步生成新模板 |

统一用 `POST .../delete` 而不是 `DELETE` 方法：现有路由只有 GET/POST，
加 DELETE 需要改分发、CSRF 和前端封装，收益不大。所有删除写事件、
二次确认、并显示引用关系（"被 2 条定时规则使用"）。

#### P2-3 其余 CRUD / 接口补齐（主要项已完成）

- 定时规则编辑器补 `resume`（继续断点 / 忽略已完成），
  数据库和接口已支持，只缺 UI；
- 手动提交补 `priority`（服务端已支持）；
- 作业详情展示 `plan_snapshot`（实际提交的参数，排查"为什么跑这个参数"）；
- 设备卡展示 `model`、`android_version`（已下发未使用）；
- 用户管理页：列表、新建、重置密码、踢下线（`store` 已有
  `create_user`/`set_user_password`/`delete_session`，只缺接口和页面）；
- 系统页加"立即备份"（`backup_database` 已有），恢复仍走 CLI；
- 附件列表接口 `/api/attempts/{id}/attachments` 已被实现但前端未用，
  可用来做"只看附件"视图；
- 作业详情日志加级别/关键字过滤、自动滚动开关。

### P3 —— UI 图标化与图表

#### P3-1 图标规范

- 图标用**内联 SVG sprite**（`<svg><symbol>` 放 `index.html`，
  页面里 `<use href="#icon-edit">`），不引外网 CDN，符合现有 CSP
  （`script-src 'self'`，内联 SVG 不是脚本，不受限）；
- 统一 18px、`stroke="currentColor"`、`fill="none"`，跟随主题色；
- 图标按钮必须有 `aria-label` 和 `title`；移动端点击区 ≥ 44px；
- 高频/低风险操作只给图标，低频/危险操作图标 + 文字。

建议替换对照：

| 位置 | 现在 | 改为 |
| --- | --- | --- |
| 设备卡地址行 | 独立「修改地址」按钮 | 地址后铅笔图标 `#icon-edit` |
| 设备卡 | 「重新连接」按钮 | 插头/刷新图标 `#icon-plug` |
| 设备卡 | 「暂停/恢复派发」 | 暂停 `#icon-pause` / 播放 `#icon-play` |
| 设备卡 | 「查看屏幕」 | 手机图标 `#icon-phone` |
| 页面头 | 「刷新」 | 环形箭头 `#icon-refresh`（带旋转动画表示加载中） |
| 模板/组/规则列表 | 「编辑」按钮 | 铅笔图标 |
| 模板列表 | 「提交」 | 发送图标 `#icon-send` |
| 列表项 | 无删除 | 垃圾桶 `#icon-trash`（红色，二次确认） |
| 计划篮 | 文字「移除」 | `×` |
| 导航 | 纯文字 | 图标 + 文字（移动端只图标） |
| 作业详情 | 「返回列表」 | 左箭头 + 文字 |

#### P3-2 图表（用 SVG 手绘，不引图表库）

- 设备卡「近 7 天完成度」：7 个小方块或迷你柱状（`ok_count`）；
- 报表页设备矩阵：热力格（0 次灰、1~n 次绿阶、失败红、未知黄）；
- 定时规则当日：环形或堆叠条（成功/失败/跳过/未知占比）；
- 注意：颜色不要只靠色相区分，同时用形状/数字/图标，保证色弱可读；
- 所有图表加 `<title>` 和表格形式的数据回退。

---

## 5. 实施批次建议

| 批次 | 内容 | 产出 |
| --- | --- | --- |
| 第 1 批（P0） | 设备改名 + 全链路 device_name、作业 title、列表查询修复、`/api/devices` 聚合 | 控制台"看得懂" |
| 第 2 批（P1） | migration 7 + 步骤落库 + 状态表 + 任务树徽标 + 自动刷新开关 | 每台设备的任务状态可见 |
| 第 3 批（P1） | 日报接口 + 报表页 + 触发记录 join 作业 | "每天计划完成得如何" |
| 第 4 批（P1/P2） | 分类 + 执行策略 + 配额（注意目录版本联动升级） | 次数可控 |
| 第 5 批（P2） | 任务树 + 计划篮 + 多设备提交 | 提交效率 |
| 第 6 批（P2） | 删除/复制/用户管理/备份/详情补全 | CRUD 完整 |
| 第 7 批（P3） | 图标化 + 图表 | 观感 |

每批都要补测试：接口级用 `tests/test_web_server.py` 的客户端夹具，
状态表逻辑用 `tests/test_control_store.py` 的模式，迁移用
`tests/test_control_store.py:55` 的 schema 断言（注意 schema 版本号会变）。

---

## 6. 调查中发现的其他问题

1. **`list_jobs` 升序 + limit**（§P0-3）——影响运行列表、设备页统计。
2. **状态筛选在 limit 之后**——筛选结果可能为空。
3. **目录版本敏感**（§P1-2）——加任何声明字段都会让所有代理"不兼容"
   并停止接单；需要把升级流程写成固定步骤。
4. **模板更新无条件递增 revision**（[store.py:868](../../coinpilot/control/store.py#L868)）——
   只改名字也 +1，会让"修订号"失去"定义变化"的含义；建议只在
   `definition` 变化时递增。
5. **`unknown` 会封锁设备**，但设备卡只显示"结果未知封锁"，没有
   直达处理入口；建议徽标可点击跳到该作业。
6. **`attempt_steps` 之前无落库**，导致 retention 清理后无法回溯
   "那天到底哪些任务完成了"——这也说明状态表需要独立保留周期。
7. **`schedule_occurrences` 与作业结果脱节**（§3.4）。
8. **`pending_devices` 只显示地址**，用户不知道是哪台手机；
   建议代理上报时带上 `model`（协议已有 inventory 字段）。
9. **前端无 `aria-label`**，图标化后必须补，否则可访问性下降。
10. **`app.js` 单文件 2800 行**：P2 的任务树会显著增加复杂度，
    建议在第 5 批前先把 `web/` 拆成 `api.js`、`state.js`、
    `views/*.js`（用原生 ES module，无需构建，`index.html` 加
    `type="module"` 即可，CSP 不变）。

---

## 7. 明确不做

- 不引入前端构建链（Vite/TS）：当前 CSP、无构建托管、改完刷新即生效
  是刻意选择，收益不足以覆盖部署复杂度；
- 不做自定义任务（用户写脚本）：需要沙箱、权限、声明校验一整套，
  超出控制台范围；
- 不把断点状态从代理搬到控制面：断点是执行侧概念，控制面只做
  "结果状态"的镜像；
- 不在 P0 阶段改数据库结构（除作业 `title` 列），保证回滚简单。
