# 任务结果统一与框架级恢复方案

> **归档**：本文件为历史记录，内容已冻结，不再随代码更新；现行规则与最新文档见 [docs/README.md](../README.md)。

> 目标：把“任务结果上报、失败重启重进、证据截图保存”三项能力收敛到应用框架层，
> 任务只表达业务意图与结果，不再各自实现重启与异常兜底；同时保证非成功场景都有
> 现场证据，便于后续持续完善规则。

## 1. 背景与调研结论

### 1.1 统一返回值现状

框架已有结果模型（`coinpilot/runtime/recovery.py`）：

```python
class TaskOutcome(str, Enum):
    DONE = "done"
    FAILED = "failed"
    INTERRUPTED = "interrupted"
    UNAVAILABLE = "unavailable"
```

但任务契约 `coinpilot/tasks/base.py` 中 `run(ctx) -> None` 没有返回值，框架只能按以下
规则推断结果：

| 任务行为 | 框架判定 | 是否触发恢复 |
|---|---|---|
| `start()` 返回 `False` | `UNAVAILABLE`，直接返回 | 否 |
| `run()` 正常返回（含内部失败后放弃） | `DONE` | 否 |
| `run()` 抛出 `Exception` | `FAILED` → 恢复阶梯 | 是 |
| Watchdog 超时（`RecoveryRequested`） | 同上 | 是 |

快手任务当前分三类：

- 靠抛异常报失败（2 个）：`claim_chest.py`（`RuntimeError`）、`gold_challenge.py`
  （`GoldChallengeStageError`）。
- 失败后打日志并 `return None`，被框架当成 `DONE`（其余 12 个）：`watch_short_drama`、
  `watch_novel`、`meal_subsidy`、`walk_coin`、`continuous_signin`、`search_coin`、
  `watch_ad_video`、`watch_continuous_ad`、`watch_hot_drama`、`checkin_phone`、
  `watch_video` 等。
- `start()` 返回 `False` 被当作不可用：入口找不到、点击后页面未识别等瞬态失败都归为
  `UNAVAILABLE`，不重试、不恢复。

`is_done()` 仅用于断点续跑前的只读探测，不参与本次执行结果判定；目前没有任何任务实现
可选的 `recover(ctx, reason)` 钩子。

### 1.2 重试/重启机制现状

框架层已统一实现恢复阶梯（`runtime/recovery.py` 的 `TaskExecutor`），所有执行路径都会
启用（`execution.py` / `plan.py`，默认 `max_recoveries=3`）：

1. `task.recover(ctx, reason)` 任务自愈钩子（当前无人实现）
2. 第 1 次恢复：`nav.ensure(home)`
3. 第 2 次恢复：`session.restart()` → `nav.restart()`
4. 第 3 次恢复：`session.deactivate()`（force-stop）+ `ensure_home()`
5. 每次失败前采事故现场；超过次数返回 `FAILED`，后续任务继续

但触发前提是抛异常或 Watchdog 超时（进度超时默认 600s，且只在任务调用
`task_progress()` 时刷新）。任务内部又各自实现了重启/恢复，重复且分散：

| 任务 | 自建逻辑 |
|---|---|
| `watch_video.py` | 挂件不渲染时循环 `nav.restart(VIDEO_FEED)` |
| `watch_ad.py` | 直播广告退不出时 `nav.restart(TASK_CENTER)`；`start()` 内按上限重试 |
| `search_coin.py` | 回不了任务中心时 `nav.restart(TASK_CENTER)` |
| `checkin_phone.py` | `_ensure_checkin` 回退/重进失败各重启一次；下载子任务自己 `device.launch` |
| `watch_short_drama.py` / `watch_novel.py` 等 | 各自的弹窗/广告关闭与重进逻辑 |

这违背“公共重启/恢复逻辑放在基类或框架层”的约定。

### 1.3 证据截图现状

**采集能力已统一在框架**：`runtime/incident.py` 的 `IncidentRecorder` 是唯一出口，一次
采集生成独立目录，包含：

- `screen_{suffix}.png` 截图
- `ui_{suffix}.xml` UI dump
- `log_tail.txt` 日志尾部 200 行
- `incident.json`：时间、设备、应用、任务、item_id、原因、suffix、当前包名/Activity、
  窗口尺寸及 `extra`
- 失败项单独写入 `screenshot_error` / `dump_error` 等字段，不阻断主流程
- 按 `keep_days` 自动清理

在 `execution.py` 统一创建并注入 `ctx.incident`，配置来自 `[recovery]`。

**触发点为“框架统一 + 局部手工”混合**：

| 触发场景 | 位置 | 归属 |
|---|---|---|
| 任务异常 / `RecoveryRequested` | `recovery.py` `_capture`，恢复前 `before`、恢复后 `after` | 框架统一 |
| `start()` 返回 False | `recovery.py` 采一次 `before` | 框架统一 |
| 任务开始/结束采样 | `capture_on_start_end`，默认关闭 | 框架统一（可配置） |
| 事故内容增强（识别模块/分数/信号/overlay） | `recovery.py` | 框架统一 |
| 任务中心弹窗关不掉（清理超时/连续超限/策略全失败） | `apps/kuaishou/overlays/task_center_popups.py` | 应用层识别 + 调用框架 recorder（`nav.incident` 注入） |
| 河马福利中心弹窗同样处理 | `apps/hema/overlays/welfare_popups.py` | 同上 |
| 河马看剧任务异常结束 | `apps/hema/tasks/watch_drama.py` | 任务内直接调 `ctx.incident.capture`，位置偏低，应下沉 |

快手任务层目前没有自建截图/落盘逻辑。主要缺口：

1. **静默失败没有任何证据**：12 个任务失败后 `return None`，框架判定 DONE，不采现场。
2. **未知弹窗不会触发采集**：弹窗识别规则未命中时 `detect` 返回 `None`，不认为有弹窗，
   不会调用 `_capture_unresolved`。只有“已识别但关不掉”的弹窗才有截图。
3. **触发高度绑定异常**：任务改用 `BLOCKED` 返回后，必须在框架边界增加采集。
4. **证据路径只保留最后一份**：`TaskRunResult.incident` 仅最后一次路径；断点状态只记
   单条；作业 step 事件无 incident 字段；单次执行最多采 6 次。
5. **业务上下文不足**：`extra` 只有模块识别结果，缺少当前子任务、页面状态、连续失败
   次数、弹窗文案等补规则所需信息。

## 2. 方案目标

1. 任务用统一的结构化结果表达成功、不可用、上限、阻塞、失败。
2. 非成功结果由框架统一决定是否重启应用、回起点、清除弹窗、重新进入并重试。
3. 证据采集、存储、清理、路径回传全部由框架统一；任务不直接截图/落盘。
4. 非成功场景（含未知弹窗、页面无法识别）都能留下完整证据，供后续补规则。

## 3. 任务结果契约（tasks/base.py）

新增结构化状态（向后兼容，存量任务 `return None` 暂视为 `DONE`，逐步迁移）：

```python
class TaskStatus(str, Enum):
    DONE = "done"                # 正常完成/达到业务结束条件
    UNAVAILABLE = "unavailable"  # 今日已完成/入口本就不存在
    LIMIT = "limit"              # 调试上限
    BLOCKED = "blocked"          # 卡住/页面异常/未识别 → 触发重启重进
    FAILED = "failed"            # 业务性终态失败，可配置是否重试
```

```python
@dataclass
class TaskResult:
    status: TaskStatus = TaskStatus.DONE
    reason: str = ""
    evidence: dict = field(default_factory=dict)  # 业务上下文，写入 incident.json
```

约定：

- `run()` 可返回 `TaskStatus` / `TaskResult`，缺省 `None` 视为 `DONE`。
- 也可抛专用异常：`TaskBlockedError(reason, evidence=...)`、
  `TaskFailedError(reason, evidence=...)`、`TaskUnavailableError`。
- 任务内部遇到“回不到页面 / 连续无法识别 / 弹窗关不掉 / 入口点不进”时，只负责**声明
  `BLOCKED` + 原因 + 上下文**，不再自己 `restart`。
- `start()` 返回 `False` 的语义收敛：任务显式声明的“不存在/今日已完成”为
  `UNAVAILABLE`；其余瞬态启动失败按 `BLOCKED` 处理（或由 `TaskSpec` 配置
  `start_failure_policy`）。
- 保留任务内细粒度业务上限（如 `max_failures`、轮次上限），但它们只用于决定“本轮
  是否放弃”；确认无法继续时应返回 `BLOCKED/FAILED` 而非静默 `DONE`。

## 4. 框架恢复流程（runtime/recovery.py）

`TaskExecutor.execute` 扩展结果分支：

1. 收到 `BLOCKED` / 可恢复异常 / Watchdog 超时：
   - 采证 `before`（含原因、状态、尝试次数、任务参数、当前子任务、识别模块与 signals）
   - 执行恢复阶梯，调整顺序以“先重启清脏页面”为默认：
     - 任务 `recover()` 钩子（可选，若任务声明自愈）
     - 重启应用：`nav.restart(home)`（内部走 `restart_app` + `_navigate`，
       自动经过 `dismiss_blocking` 与起点页弹窗清理）
     - `session.deactivate()` + `session.ensure_home()`（force-stop 后重进）
     - `nav.ensure(home)`
   - 重新执行任务：`start()` → `run()`
   - 采证 `after`（记录所使用的恢复步骤、是否成功）
2. `UNAVAILABLE`：明确区分“业务上不适用/今日已完成”，不重试；是否采证由策略控制。
3. `FAILED`：默认终态、不重试；可由 `TaskSpec.recover_on_failure` / `max_recoveries`
   配置允许有限重试。
4. 超过恢复次数：返回 `FAILED`，保留最后证据路径，后续任务继续。
5. `TaskSpec` 增加策略字段（或复用 `[recovery]` 全局配置）：
   - `max_recoveries`
   - `restart_first`（默认 true）
   - `recover_on_failure`（默认 false）
   - `capture_policy`：`on_blocked`（默认）/ `always` / `never`
6. 恢复后若任务 `finish()` 失败仅告警忽略；`UNAVAILABLE` 后确保回起点页由框架负责。

### 幂等与副作用保护

重启重跑会再次执行 `start()`，以下动作需防重复副作用：

- `gold_challenge` 报名/打卡/领奖、`checkin_phone` 子任务点击、`search_coin` 搜索。
- 要求任务在重试间保留阶段标记（实例字段或断点状态），或声明不可重复动作后直接返回
  `DONE/FAILED`；框架按 `TaskSpec` 的恢复策略控制重试次数。当前 `gold_challenge` 注释
  写“不重试”，但异常后仍会被框架重试最多 3 次，需要显式化。

## 5. 证据截图统一方案

### 5.1 原则

- **采集、存储、命名、清理、路径回传**全部由框架 `IncidentRecorder` 与 `TaskExecutor`
  负责。
- **任务层禁止直接截图/落盘**：任务只通过 `TaskResult.reason/evidence` 传给框架，由
  框架在任务边界统一采证。
- **应用层仅保留“识别后主动选择采集”的特例**（如弹窗守护无法关闭）：识别规则属于
  应用，但必须使用注入的 `nav.incident`，采证动作与存储仍归框架。

### 5.2 触发点

| 场景 | 采证时机 | 说明 |
|---|---|---|
| `BLOCKED` / 可恢复异常 / Watchdog 超时 | 恢复前 `before` + 恢复后 `after` | 合并业务上下文：status、reason、recoveries、task params、子任务/弹窗文案、模块 signals |
| `start()` 瞬态失败（按 `BLOCKED`） | `before` | 保留现有语义 |
| `UNAVAILABLE` / 终态 `FAILED` | 按 `capture_policy` 可选 `before` | 用于入口异常/业务终态复盘 |
| 弹窗已识别但无法关闭 | 保留 `_capture_unresolved` | `extra` 带 popup_key/source/strategy |
| 弹窗/页面无法识别（新异常） | 由任务返回 `BLOCKED` 触发 `before` | 补齐“新增弹窗无证据”的关键路径 |
| 调试采样 | `capture_on_start_end` / 按任务 `capture_policy=always` | 默认仅在非成功时采 |

### 5.3 数据约定

- `incident.json` 增加字段并保持 schema 版本化：`task_key`、`status/outcome`、`attempt`、
  `recoveries`、`phase(before/after)`、`item_id`、业务 `evidence`。
- `TaskRunResult` 保留本次执行全部证据路径：新增 `incidents: list[str]`，保留 `incident`
  作为最后一条的兼容字段。
- 断点状态（`runtime/checkpoint.py`）与作业 step 事件（`runtime/job_output.py`）记录
  `incidents` 列表，便于后续按任务/原因筛选复盘。
- 单次执行采集上限保持现有 6 次，防止异常循环刷盘；`max_recoveries=3` 时每轮
  `before/after` 在上限内。
- 所有采集均逐项 try/except，采集失败只记录错误字段，不改变任务结果与恢复流程。

### 5.4 任务与模块职责

- 任务：返回 `BLOCKED/FAILED/UNAVAILABLE` + `reason` + `evidence`（例如当前子任务名、
  连续失败次数、弹窗文案、识别的 Activity）；不调用截图/写文件/重启。
- 框架：按结果触发采证、恢复、重进与重试；维护证据目录和路径回传。
- 应用 overlay：仅对自身规则可识别的弹窗在关闭失败时调用注入的 `nav.incident`。
- 河马 `watch_drama.py` 的任务内直接采集改为返回 `BLOCKED` + `evidence`，由执行器统一采证。

## 6. 实施步骤

1. **契约与框架**
   - `tasks/base.py`：新增 `TaskStatus`、`TaskResult` 及异常类型；`run()` 兼容返回类型。
   - `runtime/recovery.py`：扩展结果分支、恢复阶梯（默认先重启清弹窗）、恢复策略、
     `BLOCKED` 采证 before/after、`incidents` 列表。
   - `runtime/incident.py`：schema 扩展字段；可接收多份业务 evidence。
   - `runtime/checkpoint.py`、`runtime/job_output.py`：记录 `incidents`。
   - `tasks/spec.py` / `apps/*/tasks/registry.py`：增加恢复策略字段与默认值。
2. **迁移任务**
   - 先迁移已抛异常的 `claim_chest`、`gold_challenge`，验证幂等与恢复（补阶段标记 /
     声明不重试策略）。
   - 其余任务把“失败放弃 `return`”改为返回 `BLOCKED/FAILED/UNAVAILABLE`，删除任务内
     `nav.restart` / `device.launch` 重启代码。
   - 下沉河马 `watch_drama.py` 的任务内采证。
3. **Watchdog 与长循环**
   - 在 `checkin_phone` 广告/视频等长轮询内补 `task_progress` 调用，避免 `progress_timeout`
     误判。
4. **测试**
   - `tests/test_runtime_recovery.py` 增加：`BLOCKED` 触发 before/after 采证、
     `evidence` 合并进 `incident.json`、多 incident 路径回传、`UNAVAILABLE/FAILED` 采集
     策略、恢复阶梯顺序。
   - 保留/补充弹窗无法关闭采证测试（`test_task_center_popups.py`）。
5. **验收**
   - 人为制造未知弹窗/页面 → 任务报 `BLOCKED` → `debug/incidents/` 出现完整证据目录
     → 重启重进后恢复，或达到上限标记 `FAILED` 并保留证据路径。
   - 常规任务全流程回归，确认任务层无重启与截图落盘代码。

## 7. 实施状态

- 结果契约：`tasks/base.py` 已新增 `TaskStatus` / `TaskResult` / `TaskBlockedError` /
  `TaskFailedError` / `TaskUnavailableError`，`run()` 返回值兼容 `None`。
- 框架恢复：`runtime/recovery.py` 已支持 `BLOCKED` 恢复、`restart_first`（默认先重启）、
  `TaskSpec` 恢复/采证策略、证据列表回传；`TaskOutcome` 增加 `limit`。
- 证据：`IncidentRecorder` 支持 `phase` / `status` / `attempt` / `recoveries` /
  `task_key` / `evidence` 字段；`checkpoint` 与作业事件记录 `incidents` 列表；
  河马看剧任务异常改为抛 `TaskBlockedError`，由执行器统一采证。
- 任务迁移：快手 14 个任务已把静默失败改为 `BLOCKED` / `FAILED` / `UNAVAILABLE` /
  `LIMIT` 结果，移除任务内 `nav.restart` 与 `device.launch`；`gold-challenge` 声明
  `max_recoveries=0` 防止不可逆动作重复执行；`checkin_phone` 长循环补充
  `task_progress` 刷新。
- 测试：全量 `892 passed`。
