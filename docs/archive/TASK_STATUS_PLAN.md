# 任务统计页方案

> **归档**：本文件为历史记录，内容已冻结，不再随代码更新；现行规则与最新文档见 [docs/README.md](../README.md)。

> 状态：已按方案实施（2026-12-18）。调查基线：`APP_VERSION 0.12.0`，schema v8
> 迁移至 v9。模块现状见 [WEB_MODULES.md](../web/WEB_MODULES.md)，
> 相关路线图见 [WEB_ROADMAP.md](../web/WEB_ROADMAP.md) §3.3。
>
> 实施落点：`db.py` migration 9（`task_records` / `coin_snapshots`）；
> `store.py` 结果拆分落库与查询；`income.py` 余额快照作业、内置模板与默认停用规则；
> 双应用内部任务 `coin-balance`；`web_server.py` 统计/记录/收益接口；
> `web/index.html`、`web/app.js`、`web/style.css` 统计页。

## 1. 目标

在 Web 控制台新增「统计」页（侧栏「工作」分组），单页承载任务状态、设备统计与收益，
用于按自然日记录和查看：

1. **任务状态矩阵**：行为任务（按 APP 分组）、列为设备，单元格为设备当天执行
   该任务的综合状态；设备多时支持横向滚动，任务多时支持纵向滚动。
2. **单元格详情**：点击单元格，右侧展示该设备该任务在**所选日期**的全部记录，
   按时间倒序；包含统计区、任务详情区，并支持重新提交任务。
3. **设备统计**：与任务矩阵同一个表，表头下方两行汇总：
   - `成功/有效/执行`：如 `17/17/17`；
   - `成功率`：100% 绿色，其余红色，无有效任务显示 `—`。
4. **收益**：整体收益放在页面最上方（含各 APP 汇总）；矩阵中每个 APP 有单独一行
   展示各设备的收益金额（人民币，不显示金币数），便于横向对比。

整体流程：每次任务执行（多任务作业按步骤拆成单任务记录）把元数据写入数据表，
页面统计表和详情均从数据表实时推导，不维护第二套状态。

## 2. 与现有实现的对齐

| 能力 | 现有基础 | 本方案做法 |
| --- | --- | --- |
| 任务级结果 | `result.json` 的 `steps[]` 已含 `app/task/item_id/round_no/outcome/reason/error/evidence/recoveries` 等字段 | 控制面 `finish_attempt` 把 `steps` 拆开写入 `task_records` |
| 任务起止时间 | 代理已随结果上传 `run-events.jsonl`（含 `step_started/step_finished` 和 `ts`，见 `dispatcher.py`） | 按 `app/task/item_id/round_no` 顺序匹配事件时间；缺失时回退作业/尝试时间 |
| 日期边界 | 控制面已有 `coinpilot/control/tz.py` | 新增 `--day-timezone`（默认 `Asia/Shanghai`）与 `--day-reset-hour`（默认 `0`） |
| 任务行与名称 | `/api/catalog` 按应用声明生成 | 矩阵行直接来自任务目录，按应用分组；写入记录时保存 `task_name` 快照 |
| 重新提交 | `POST /api/jobs` 已支持单设备单任务提交 | 详情面板复用该接口 |
| 金币余额 | 现有任务与结果中没有余额字段 | 新增内部 `coin-balance` 任务、快照表与采集触发 |

[WEB_ROADMAP.md](../web/WEB_ROADMAP.md) §3.3 曾规划 `attempt_steps` 与
`device_task_status`。本方案首版**只建原始记录表 `task_records`**，不建预聚合
表：页面按天查询，配合索引在 SQLite 上足够；以后数据量增大再考虑汇总缓存，
避免双写一致性负担。

## 3. 页面布局

新增侧栏导航「统计」（「工作」分组），移动端放入「更多」或底部 tab。单页展示，
不使用标签页，所有内容共享顶部日期选择器。

```text
[日期 2026-12-18 ◀ ▶ 今天]  [刷新]

┌ 整体收益  ¥68.43  最后统计 2026-12-18 12:33:58   快手极速版 ¥37.43  河马剧场 ¥31.00 ┐
└────────────────────────────────────────────────────────────────────────┘

┌ 任务矩阵（行=任务按 APP 分组，列=设备）─────────┐ ┌ 任务详情（选中单元格）────────────┐
│ 设备          │ 客厅主机 卧室手机 书房备机 …    │ │ 客厅主机                           │
│ 成功/有效/执行│ 17/17/17 15/16/17 9/9/12 …     │ │ 看广告得金币   ● 完成  [重提图标] │
│ 成功率        │ 100%     93.8%    100%   …     │ │ 记录 3  完成 1  失败 1  无效 1    │
│ 快手极速版(14)│ ¥12.85   ¥9.63    ¥4.18  …     │ │ ───────────────────────────────── │
│ 看视频        │  ■       ■       ■      …     │ │ ● 完成 12:20 10分37秒  job-…  ↗ │
│ 看广告        │  ■       ■       ■      …     │ │   完成 3 轮广告领取               │
│ 看短剧        │  ■       □       □      …     │ │   定时·每日日常  attempt-2        │
│ 河马剧场(3)   │ ¥12.00   ¥8.00    ¥4.00  …     │ │                                    │
│ 今日签到      │  ■       ■       □      …     │ │                                    │
└──────────────────────────────────────────────────┘ └──────────────────────────────────┘
```

- **行是任务（按 APP 分组），列是设备**：设备多时矩阵横向滚动，任务多时纵向滚动；
  只有第一行（设备表头）和第一列（任务/汇总/APP 标签列）固定不动（sticky），
  其余单元格随滚动移动。
- 表头下方两行汇总：`成功/有效/执行`（成功/有效/执行数量）与 `成功率`
  （100% 绿色，其余红色，无有效任务显示 `—`）；口径说明收进信息图标 tooltip。
- 每个 APP 分组首行为 APP 收益行：左侧显示 APP 名称与任务数，各设备列显示该 APP
  的收益人民币金额（如 `¥12.85`）；无快照显示 `—`，数据过期用琥珀色圆点标记。
  不显示金币数，统一换算为人民币便于横向对比。
- 整体收益卡片位于页面最上方：当日整体收益（每设备每 APP 最新快照折算后求和）、
  各 APP 汇总，以及**最后统计时间**（当日所有快照中最新的 `captured_at`，
  精确到秒，格式 `YYYY-MM-DD HH:MM:SS`）。
- 单元格使用**小色块**表达综合状态（14px 圆角方块，弱化符号与文字），配合 `title`
  与图例区分：
  - 完成：`--green` 实心；
  - 失败：`--red` 实心；
  - 无效：`--invalid-fill` 灰色实心（兜底状态）；
  - 未执行：空心描边（`--line`）。
- 选中单元格用 `--accent-soft` 背景 + 外圈强调，不抢其他单元格的视觉。
- 点击左侧矩阵单元格，右侧详情同步切换；右侧固定宽度约 372px，桌面端 sticky，
  窄屏（≤1120px）自动上下堆叠。
- 右侧详情包含：设备/任务标题、状态、重新提交图标按钮、四项统计（记录/完成/失败/
  无效）、所选日期记录列表（时间倒序，卡片式：结果、时间、耗时、作业号、原因/错误、
  来源、尝试、证据）；作业号可点击跳到「运行」页作业详情。
- 界面以图标为主（刷新、重新提交、标签页、状态图例、提示信息），只保留必要文案；
  口径说明收进信息图标 tooltip，不写大段解释文字。

## 4. 状态与统计口径（已确认）

### 4.1 单元格综合状态

按顺序判定：

| 综合状态 | 判定条件 |
| --- | --- |
| 未执行 | 该设备 × 任务 × 自然日**没有任何记录** |
| 完成 | 存在至少一条 `outcome = done` |
| 失败 | 无 `done`，且存在 `failed` / `blocked` / `interrupted` / `unknown` 记录 |
| 无效 | 兜底：有记录但既非完成也非失败（通常为 `skipped` / `unavailable` / `limit`） |

说明：

- 「无效」就是兜底状态，不区分 `unavailable` 的「今日已完成」与「入口不存在」，
  统一落入无效；详情里通过 `reason` 区分。
- `outcome` 直接沿用 [JOB_FILE.md](../architecture/JOB_FILE.md) §3 与
  [TASK_STANDARD.md](../standards/TASK_STANDARD.md) §3 的小写取值，不新增第二套状态名。
- 一天内同一任务执行多次（多轮/重复提交）会产生多条记录，综合状态按上述规则
  聚合：只要有一次 `done` 就是完成；没有完成但有过失败就是失败；其余为无效。

### 4.2 设备统计

| 指标 | 定义 |
| --- | --- |
| 执行任务数 | 该设备当天有记录的**任务单元格数**（完成 + 失败 + 无效，按任务去重） |
| 有效任务数 | 完成 + 失败（排除无效） |
| 成功任务数 | 综合状态为「完成」的单元格数 |
| 成功率 | 成功任务数 / 有效任务数；100% 绿色，其余红色；有效任务数为 0 显示 `—` |

界面在矩阵表头下方合并为两行：`成功/有效/执行`（如 `17/17/17`）与 `成功率`。

### 4.3 自然日边界

- 默认 `Asia/Shanghai` 的 `00:00–24:00`，由 `--day-timezone` 与
  `--day-reset-hour` 配置。
- 记录写入时保存本地日期 `day`，按任务 `started_at` 归属；跨零点的任务归入
  开始那天。页面日期选择器切换 `day`。

## 5. 数据模型（schema migration 9）

### 5.1 `task_records`

```sql
CREATE TABLE task_records (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id             TEXT NOT NULL,            -- 设备标识
    app                   TEXT NOT NULL,            -- 应用键：kuaishou / hema
    task                  TEXT NOT NULL,            -- 任务键
    task_name             TEXT NOT NULL DEFAULT '', -- 写入时任务名称快照
    job_id                TEXT NOT NULL,            -- 作业号
    attempt_id            TEXT NOT NULL,            -- 执行尝试
    item_id               TEXT NOT NULL DEFAULT '', -- 计划中的任务 id
    round_no              INTEGER,                  -- 计划轮次；单任务为 NULL
    outcome               TEXT NOT NULL,            -- done/failed/skipped/unavailable/interrupted/limit/blocked/unknown
    entered               INTEGER NOT NULL DEFAULT 0,
    may_have_side_effects INTEGER NOT NULL DEFAULT 0,
    reason                TEXT NOT NULL DEFAULT '', -- 业务结果原因
    error                 TEXT NOT NULL DEFAULT '', -- 异常/框架错误
    evidence              TEXT NOT NULL DEFAULT '{}', -- JSON，沿用 result.json 证据
    recoveries            INTEGER NOT NULL DEFAULT 0,
    source                TEXT NOT NULL DEFAULT 'manual', -- manual/schedule/retry
    started_at            TEXT NOT NULL,
    finished_at           TEXT NOT NULL,
    day                   TEXT NOT NULL,            -- 本地自然日 YYYY-MM-DD
    created_at            TEXT NOT NULL
);

CREATE INDEX idx_task_records_day ON task_records(day, device_id, app, task);
CREATE INDEX idx_task_records_cell
    ON task_records(device_id, app, task, finished_at DESC);
CREATE INDEX idx_task_records_job ON task_records(job_id);
CREATE UNIQUE INDEX idx_task_records_unique
    ON task_records(attempt_id, app, task, item_id, COALESCE(round_no, -1));
```

- 不对 `attempts` 设级联外键：任务状态历史独立保留，`job_id` 仅用于跳转详情。
- 保留期独立配置 `--task-record-retention-days`，默认 180 天，由
  `RetentionManager` 清理。

### 5.2 `coin_snapshots`

```sql
CREATE TABLE coin_snapshots (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id       TEXT NOT NULL,
    app             TEXT NOT NULL,
    coins           INTEGER NOT NULL,             -- 账户金币余额快照
    coins_per_yuan  INTEGER NOT NULL,             -- 快照时汇率（金币/元）
    amount_yuan     TEXT NOT NULL,                -- 十进制字符串，避免浮点误差
    captured_at     TEXT NOT NULL,                -- 统计时间
    day             TEXT NOT NULL,
    job_id          TEXT,
    attempt_id      TEXT,
    source          TEXT NOT NULL DEFAULT 'auto', -- auto / manual
    created_at      TEXT NOT NULL
);

CREATE INDEX idx_coin_snapshots_day
    ON coin_snapshots(day, device_id, app, captured_at DESC);
```

- 保留期与 `task_records` 一致，默认 180 天。
- 汇率来自应用档案 `AppProfile.coins_per_yuan`：快手 `10000`，河马 `33000`；
  写入快照时固化汇率，历史金额不随配置变化。`AppProfile` 不进入任务目录摘要，
  修改它不影响代理兼容性。

## 6. 写入路径

### 6.1 任务记录

在 `ControlStore.finish_attempt`（及 `expire_attempt` 进入 `unknown` 时）的事务中：

1. 读取代理结果包装中的 `result.result.steps[]`，每条 step 写入一条
   `task_records`，实现「多任务作业拆分为单任务记录」。
2. `started_at/finished_at` 从结果携带的 `events` 中按
   `app/task/item_id/round_no` 顺序匹配 `step_started/step_finished` 的 `ts`；
   匹配不到回退为尝试/作业时间。
3. 唯一索引 + `INSERT OR IGNORE` 保证重复回报幂等。
4. **运行中逐条写入**：`record_attempt_progress` 收到 `step_finished` 事件时
   立即写入对应 `task_records`（同一唯一索引幂等），页面无需等整批作业结束
   才更新；`finish_attempt` 保留为兜底，旧代理不上报进度时仍在结束时补写。
   结果文件缺失时回退读取 `events` 表已上报的步骤事件。
5. **结果未知（`unknown`）**：没有 `steps` 时，按作业计划快照中的任务合成
   `outcome = "unknown"` 的记录（`reason/error` 取作业错误），让矩阵显示为失败类
   状态而不是未执行。若已有步骤事件，已完成步骤按事件结果写入、已开始未结束
   记 `unknown`/中断，**从未开始的任务不写入记录**（保持「未执行」），避免取消
   或失败时整批任务同色。
6. `task_name` 从任务目录解析，找不到时回退 `steps[].name`。
7. 提供一次性历史回填命令/任务，从已有 `jobs/attempts.result` 的 `steps` 补写
   `task_records`，便于直接查看历史日期。

### 6.2 金币快照

- 每个 APP 新增内部任务 `coin-balance`（声明 label「读取金币余额」，不在矩阵和
  任务记录中展示）：
  - 快手：从起点页/收益页读取当前金币余额；
  - 河马：从福利中心读取当前金币余额；
  - 成功时返回 `TaskResult.done(reason, evidence={"coins": N})`，入口不存在
    `unavailable`，页面异常 `blocked`。读取锚点需真机 `--dump-ui` 标定。
- 采集触发（全部由 Web 定时规则或手动触发，控制面不再内置周期调度，也不再在
  普通作业结束后自动补采）：
  - **定时规则**：启动时幂等补建普通模板「余额快照」（`resume.enabled=false`，
    只含 `coin-balance`；可像普通模板一样编辑/复制/删除，编辑保存保留
    `resume`/`state_key` 等非表单字段）和一条**默认停用**的内置定时规则
    「余额快照」（cron `50 * * * *`、`Asia/Shanghai`、优先级 -1、忙时跳过；
    目标随机放一台现有设备，没有设备时为空，由用户在「计划 → 定时」中配置目标
    和启用）。内置规则**不可删除**（只能编辑/停用），网页删除项置灰；其余模板
    与规则均为普通对象。规则仍只支持单台设备或设备组，不提供“全部设备”类型。
    `coin-balance` 同时出现在任务列表和模板步骤选择中，便于新增 APP 后维护模板。
  - **手动触发**：统计页收益区（整体收益卡片）的图标按钮调用
    `POST /api/income/collect`，复用「余额快照」模板的计划快照（与定时规则同一
    份计划，行为一致），为指定或全部未归档、未暂停、空闲且无待执行快照的设备
    投递一次采集作业；接口同时返回被跳过的设备及原因（`archived` /
    `dispatch_paused` / `pending_balance` / `device_busy` 等）。手动采集的作业
    来源记为 `manual`。
- `finish_attempt` 遇到 `coin-balance` 且 `outcome = done`、`evidence.coins` 为
  整数时写入 `coin_snapshots`，人民币按 `coins / coins_per_yuan` 用 `Decimal`
  计算并保留合适小数位。

### 6.3 收益口径（已确认）

- 收益区展示的是**账户余额快照**按汇率折算的人民币，不是当日新增金币。
- 每个设备每个 APP 取所选日期内最新一条快照显示人民币金额和统计时间（精确到秒）；
  无快照时显示 `—`；数据过期时标注“数据过期”。
- **整体收益（每日汇总）**：所选日期内每台设备每个 APP 最新一条快照折算人民币
  后求和，旁边展示最后统计时间（当日最新快照时间，精确到秒）。多台设备若登录同一
  账号会导致余额重复计算，使用前提按一设备一账号。

## 7. 接口

| 接口 | 作用 |
| --- | --- |
| `GET /api/task-status?day=YYYY-MM-DD` | 日期、应用/任务行定义、设备列、单元格综合状态、设备统计汇总 |
| `GET /api/task-records?day=&device_id=&app=&task=` | 该设备该任务**所选日期**的记录，按 `finished_at DESC` |
| `GET /api/income?day=YYYY-MM-DD` | 按设备 × APP 的最新快照（金币、人民币、统计时间）与整体每日汇总 |
| `POST /api/income/collect` | 统计页「采集余额」手动触发一次采集，返回作业与被跳过设备及原因 |
| `POST /api/jobs`（复用） | 详情面板重新提交单任务作业 |

`/api/task-status` 响应示意：

```json
{
  "day": "2026-12-18",
  "timezone": "Asia/Shanghai",
  "apps": [
    {
      "key": "kuaishou",
      "label": "快手极速版",
      "tasks": [{"key": "watch-video", "label": "看视频任务"}]
    }
  ],
  "devices": [
    {
      "id": "...",
      "name": "phone-a",
      "stats": {"executed": 10, "valid": 8, "success": 6, "success_rate": 0.75},
      "cells": {
        "kuaishou:watch-ad": {
          "state": "done",
          "record_count": 2,
          "last_outcome": "done",
          "last_finished_at": "..."
        }
      }
    }
  ]
}
```

查询接口只读；写接口沿用登录、CSRF 与事件审计约定。

## 8. 前端实现要点

- 新增 `view = "stats"`（侧栏「统计」），沿用 `web/app.js` 的 `state`、渲染 key、
  `sessionStorage` 记忆与 `isEditingMain()` 约定，避免轮询覆盖展开的详情或输入框。
- 单页布局不使用标签页：顶部整体收益卡片（整体 + 各 APP 汇总），下方左右结构
  （左侧矩阵 + 右侧详情）。
- 左侧矩阵使用真实 `<table>`，外层容器 `overflow:auto`；只有第一行（设备表头）
  与第一列（任务/汇总/APP 标签列）sticky；表头下方两行汇总（`成功/有效/执行`、
  `成功率`）；每个 APP 分组首行为 APP 收益行（左侧 APP 名称与任务数，各设备列显示
  人民币金额，不显示金币数）。
- 单元格为小色块 `<button>`，带 `aria-label`、`title`，点击只局部刷新右侧详情；
  右侧详情桌面端 sticky，窄屏上下堆叠。
- 详情面板：
  - 标题、状态、重新提交图标按钮（环形箭头 + 播放三角）；二次确认后调用
    `POST /api/jobs`，参数优先复制该任务最近一次作业计划快照中的参数，取不到时使用
    任务默认参数；设备被结果未知封锁或已归档时禁用并提示原因。
  - 四项统计（记录/完成/失败/无效）与所选日期记录卡片：结果、时间、耗时、作业号
    （跳转运行详情）、原因/错误、来源、尝试、证据摘要。
- 收益：汇率与格式化由后端返回，前端不硬编码；矩阵 APP 行显示两位小数人民币，
  无快照显示 `—`，数据过期用琥珀色圆点标记。
- 图标优先：刷新、重新提交、提示信息用内联 SVG；口径说明收进 tooltip，
  不堆叠说明性文案。
- 刷新：进入页面、手动刷新、提交成功后刷新；统计页刷新（含页面重载与轮询）
  始终以当天自然日为准，跨零点自动切到新的一天；只有手动切换前一天/后一天时才
  查看历史日期。全局轮询只在当前页可见时触发，使用数据 key 避免无变化重绘。

## 9. 实施批次与兼容性

| 批次 | 内容 |
| --- | --- |
| 1 | migration 9、`finish_attempt/expire_attempt` 拆分落库、历史回填、状态/记录接口、单元测试 |
| 2 | 统计页前端：矩阵、汇总行、APP 收益行、整体收益、单元格详情、重新提交 |
| 3 | `coin-balance` 内部任务（双 APP 锚点标定）、采集触发、收益接口与收益区、每日汇总 |

- 批次 1、2 不改代理协议，可独立上线并用历史结果回填。
- 批次 3 新增任务会改变任务目录摘要，按现有兼容规则控制面与所有代理需同版本升级。
- 测试覆盖：步骤落库与幂等、`unknown` 合成、跨日时区边界、综合状态推导、
  统计口径、收益汇率计算、接口鉴权与 CSRF、前端人工冒烟。
