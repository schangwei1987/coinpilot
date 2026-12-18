# 河马对齐快手机制：分步实施计划

> 来源：`cc8ebec`（快手统一任务中心入口解析）与 `30fb584`（框架统一任务结果语义 +
> 恢复/采证）对比调查。当前仅记录计划，未修改代码。
>
> **P0 基线（2026-12-18）**：目标测试
> `tests.test_hema_welfare_locator tests.test_hema_signin tests.test_hema_watch_drama
> tests.test_runtime_recovery tests.test_task_entries` 共 207 项全部通过；全量
> `unittest discover -s tests` 共 914 项全部通过（74s）。

## P0 设计决策记录（已确认）

- **决策 A（入口对象）**：采用方案 1，给通用
  `coinpilot/tasks/entry.py` 的 `TaskEntry` 增加可选字段
  `source`（a11y/ocr）、`row_bounds`；新增 `WelfareTaskRow.to_task_entry()`
  转换函数，统一写入 `ctx.task_entry`（fake ctx 无该属性时跳过）。
  快手现有构造与测试不受影响。按钮文案**不参与身份判定**：与快手不同，
  河马规则不使用 `button_patterns` 约束身份，按钮仅用于
  `TaskQuery.matches` 的动作/状态维度。
- **决策 B（恢复归属）**：采用方案 3A 止血。`watch-drama` 声明
  `max_recoveries=0`，框架在 BLOCKED 时仍采证一次后终态 FAILED，不再追加
  恢复；任务内 `max_app_restarts/max_app_jumps/max_ad_backs` 保持不变。
  已知保留行为：`_restart_app` 在重启失败时仍返回 `True`（交给主循环重新
  识别页面），3B 迭代时再评估是否改为结构化失败。3B 仅作为后续迭代。
- **决策 C（已签到语义）**：`start()` 只负责进入福利中心；已签到、入口
  确认不存在等终态一律在 `run()` 内表达（`TaskResult.unavailable` 或抛
  `TaskUnavailableError`），保证框架调用 `finish()` 关闭浮层并回起点页。
  因默认 `capture_policy="on_blocked"` 对 UNAVAILABLE 不采证，为保留扫描
  报告证据，`daily-signin` 声明 `capture_policy="always"`。
- **决策 D（不可读屏归属）**：扫描到底但 `unreadable_pages > 0`（H5 节点
  缺失且无 OCR）不能作为「入口确认不存在」的依据，一律按 BLOCKED
  （`unconfirmed`）处理并记入证据；只有 `reached_bottom` 且
  `unreadable_pages == 0` 才允许判 UNAVAILABLE。

## 背景与差距摘要

快手机制：

- **入口查找**：`spec.py` 的 `TASK_TITLE_RULES` 声明任务行身份规则 →
  `task_matching.py` 编译执行（NFKC/casefold/去空白归一化）→
  `TaskCenter.find_task_row/find_task_rows` 统一查找（清弹窗、回顶、逐屏
  无惯性拖拽、标题居中、多行歧义拒绝）→ 通用 `TaskEntry` 写入
  `ctx.task_entry` → `require_task_entry()` 统一缺失语义（导航失败
  `None` 瞬态；找不到抛 `TaskUnavailableError`）。
- **结果统一处理**：`TaskStatus`（`DONE/UNAVAILABLE/LIMIT/BLOCKED/FAILED`）
  与 `TaskResult`/`TaskError` 子类；`TaskExecutor` 按结果做采证/恢复；
  `TaskSpec` 可声明 `max_recoveries/restart_first/recover_on_failure/
  capture_policy/start_failure_policy`；`normalize_task_result(None)`
  视为 DONE（因此静默 `return` 等于成功）。

河马现状差距：

1. `daily_signin` 全部退出路径静默 `return`（`None` → DONE），失败也会
   被报成功；入口缺失/已签到/扫描未到底全部合并成一条日志，无证据、无
   `TaskUnavailableError`。
2. `watch_drama` 仅 `_record_anomaly` 抛 `TaskBlockedError`；调试上限等
   返回 `None`（应为 `LIMIT`）；`start()` 缺 `welfare_ring` 返回 `False`
   触发框架重启；任务内仍有 `_restart_app`/重启与跳应用恢复循环，与框架
   恢复叠加形成双重恢复。
3. 河马入口规则散落在 `modules/welfare.py`（`SIGNIN_QUERY` /
   `SIGNIN_ROW_QUERY` / `DRAMA_CLAIM_QUERY`），`TaskQuery` 仅前缀/包含 +
   按钮精确，无归一化/兜底/歧义拒绝，入口身份与按钮文案耦合；本地
   `WelfareTaskRow` 未接入通用 `TaskEntry`/`ctx.task_entry`。
4. 河马 `TaskSpec`/`TaskDeclaration` 未声明任何恢复/采证策略。
5. `docs/TASK_STANDARD.md` §7 中河马两项仍为 ⬜。

河马需保留的独有能力：`WelfareTaskLocator` 的 H5 渲染等待、OCR 兜底、
截图差分判到底、扫描报告（可读/不可读屏）、安全点击区与点击前微调。

---

## 实施总览

| 阶段 | 主题 | 依赖 | 主要产出 | 风险 |
| --- | --- | --- | --- | --- |
| P0 | 基线与约束确认 | — | 测试基线、行为快照、设计决策记录 | 低 |
| P1 | 河马任务入口统一抽象 | P0 | 声明式标题规则、统一 `TaskEntry` 适配、统一入口查找/缺失语义 | 中 |
| P2 | `daily-signin` 结果语义迁移 | P1 | 全部路径返回结构化结果、入口三态区分、证据补齐 | 高 |
| P3 | `watch-drama` 结果语义与恢复职责划分 | P1、P2 经验 | 退出路径结构化、调试上限 `LIMIT`、消除双重恢复 | 高 |
| P4 | 策略声明与框架配置 | P2、P3 | 河马 `TaskSpec`/声明策略、配置项与文档同步 | 低 |
| P5 | 测试矩阵与真机验收 | P1–P4 | 单测/集成/真机验收清单全部通过 | 中 |
| P6 | 文档收尾与回归防线 | P5 | `TASK_STANDARD.md` 清单更新、回归用例固化 | 低 |

---

## P0 基线与约束确认

### 目标

动代码前锁定现状行为，避免迁移把「约定行为」和「缺陷行为」一起改掉。

### 工作项

1. 记录基线测试结果：
   - 运行 `python -m unittest tests.test_hema_welfare_locator
     tests.test_hema_signin tests.test_hema_watch_drama
     tests.test_runtime_recovery tests.test_task_entries`；
   - 运行全量 `unittest discover`，记录通过/跳过/失败数。
2. 梳理河马现有行为断言（迁移时必然要调整的测试）：
   - `tests/test_hema_signin.py`：`test_already_signed_does_not_click`、
     `test_missing_modal_retries_then_stops`、
     `test_confirm_without_done_stops_after_attempts`、
     `test_start_fails_when_ensure_and_enter_fail` 等；
   - `tests/test_hema_welfare_locator.py`：
     `test_semantic_query_matches_dynamic_reward_and_button_variants`、
     `test_prefix_query_ignores_day_count`、
     `test_daily_signin_scrolls_to_bottom_when_entry_absent` 等；
   - `tests/test_hema_watch_drama.py`：`test_too_many_jumps_ends_with_incident`、
     `test_missing_triggers_restart`、`test_missing_restart_budget_ends`、
     `test_max_episodes`、`test_full_ring_claim_failure_ends_normally` 等。
3. 明确两个设计决策（需确认，见 P3）：
   - **决策 A**：河马是否引入通用 `TaskEntry`（复用
     `coinpilot/tasks/entry.py`）还是保留 `WelfareTaskRow` 仅做字段扩展；
   - **决策 B**：`watch-drama` 的恢复由框架主导还是保留任务内恢复但禁止
     框架二次恢复。

### 验收

- 基线测试结果存档；
- 决策 A/B 有明确结论并写入设计记录（可为 `docs/` 下文档）。

---

## P1 河马任务入口统一抽象

### 目标

对齐快手 `cc8ebec` 的核心：**声明式身份规则 + 通用入口对象 + 统一查找门面
+ 统一缺失语义**，同时保留河马 OCR/等待渲染/安全点击/扫描报告优势。

### 工作项

#### P1.1 声明式标题规则

- 在 `coinpilot/apps/hema/spec.py` 新增按任务键汇总的规则表（如
  `TASK_TITLE_RULES`），把目前散落的入口身份定义收敛进来：
  - `daily-signin`：对应 `welfare.py` 的 `SIGNIN_QUERY` /
    `SIGNIN_ROW_QUERY`；
  - `watch-drama`：对应 `welfare.py` 的 `DRAMA_CLAIM_QUERY`。
- 规则字段建议与快手保持同构：`titles`、`patterns`、
  `fallback_pattern`、`fallback_requires_button`、`button_patterns`、
  `description_patterns`。
- 新增河马版规则编译（可参考
  `coinpilot/apps/kuaishou/task_matching.py`）：
  - 归一化增加 NFKC + casefold + 去空白（保留现有 `_compact` 兼容 OCR
    空格）；
  - 编译期未知字段校验；
  - **身份只由标题规则决定**，按钮文案迁出到状态/动作维度（解决
    `SIGNIN_QUERY` 必须带「去签到」与 `SIGNIN_ROW_QUERY` 并存的根因）。

#### P1.2 统一入口对象

- 方案 1（推荐）：扩展通用 `coinpilot/tasks/entry.py` 的 `TaskEntry` 或增加
  河马适配字段，由 `WelfareTaskRow` 转换输出，统一写 `ctx.task_entry`；
- 方案 2：保留 `WelfareTaskRow`，补充
  `task_key/display_name/title_click_bounds/button_clickable` 并把 `key`
  语义改成任务键；
- 无论哪种方案，都必须保留 `source`（a11y/ocr）与 `row_bounds` 等河马
  定位信息，供证据记录使用。

#### P1.3 统一查找门面与缺失语义

- 在 `WelfareView`（`coinpilot/apps/hema/modules/welfare.py`）或
  `welfare_locator.py` 提供按任务键查找的统一入口（类似快手
  `TaskCenter.find_task_row`）：
  - 只读模式（不滚动）供 `is_done`/`can_start`；
  - 查找模式（`wait_ready` → 回顶 → 小步扫描 → OCR 兜底 → 扫描报告）供
    `start()`；
  - 同屏命中多行时按快手做法拒绝并告警，而不是取第一行；
  - 命中后保留安全点击微调（`safe_click_bounds`/`adjust_to_safe`）。
- 新增河马版 `require_task_entry` 等价函数（可放在
  `hema/tasks/base.py` 或 `modules/welfare.py`）：
  - 导航/进入福利中心失败 → 返回 `None`（瞬态 BLOCKED）；
  - 扫描确认到底仍无入口 → 抛 `TaskUnavailableError("未找到任务入口",
    {...})`；
  - 扫描未到底/页面离开 → 返回 `None`（瞬态）或明确结果，**不得**伪装成
    已完成。

#### P1.4 清理两套签到状态口径

- 收敛 `welfare.py` 的 `signin_state_with_locator` 与 `signin_state`：
  - 保留严格版语义（未看到行不能凭「日常任务」标题判 done）；
  - 旧函数保留兼容或标记废弃，避免调用方继续使用宽松判定。

### 测试

- `test_hema_welfare_locator.py` 新增：NFKC/大小写/全半角归一化、兜底
  规则、多行歧义、按钮文案变化不导致入口消失；
- 既有 `rows_from_nodes`/OCR/安全区/扫描报告测试必须保持通过。

### 验收

- 所有河马任务入口身份只从 `spec.TASK_TITLE_RULES` 取；
- 两处入口查找不再各自拼 `TaskQuery`；
- 新增/修改测试全绿。

---

## P2 `daily-signin` 结果语义迁移

### 目标

对齐 `docs/TASK_STANDARD.md` §2–§3，消除「失败静默返回 `None` 被记为
DONE」。

### 工作项

1. **拆分 `_locate_entry` 返回值**（当前五种情况均返回 `None`）：
   - `pending`（找到按钮）；
   - `done`（行存在但按钮已变，或扫到底确认整行消失）；
   - `not_found`（扫到底仍无该行）；
   - `unconfirmed`（未扫到底 / 离开福利中心 / OCR 不可读无法核对）；
   - 分别记录 `report.pages/readable_pages/unreadable_pages` 作为证据。
2. **`start()` 语义**：
   - `find_view`/`ensure`/`enter` 失败 → `return False`（瞬态 BLOCKED，
     可恢复）；
   - 确认入口不存在 → 抛 `TaskUnavailableError("未找到任务入口", {...})`；
   - 已签到场景建议 `start()` 返回 `True` 由 `run()` 返回
     `TaskResult.unavailable("今日已签到", ...)`，或在 `start()` 直接抛
     `TaskUnavailableError("今日已签到")`（需统一选择并测试）。
3. **`run()` 全路径返回 `TaskResult`**：
   - 签到成功 → `TaskResult.done("今日签到成功", title=..., button=...)`；
   - 已签到/入口不存在 → `TaskResult.unavailable(...)`；
   - 浮层未出现/状态异常/尝试次数耗尽/过程中离开页面无法恢复 →
     `TaskResult.blocked(...)` + 证据；
   - 不存在的 UI 分支（如浮层完整但按钮无法识别）→
     `TaskResult.failed(...)`（按标准 §3 区分确定性失配）。
4. **证据字段**：统一带 `title/description/button/state`（标准 §3 要求），
   沿用 `_locate_entry` 扫描报告数据。
5. **`is_done()`**：保持只读当前屏；与 `run()` 使用同一状态枚举，避免两套
   口径漂移。

### 测试

- 更新 `test_hema_signin.py`：原有「静默停止」测试改为断言对应
  `TaskResult.status` 和证据；
- 新增结果语义测试：成功 DONE、已签到 UNAVAILABLE、入口缺失
  `TaskUnavailableError`、浮层未出现 BLOCKED、尝试耗尽 BLOCKED；
- 框架集成测试（参考 `tests/test_runtime_recovery.py`）：
  `TaskUnavailableError` 记录原因不恢复；`BLOCKED` 采证并恢复。

### 验收

- `daily_signin.run` 每个退出分支都显式返回 `TaskResult` 或抛
  `TaskError`；
- 无静默 `return`/隐式 `None`；
- 入口三态不再合并成一条日志。

---

## P3 `watch-drama` 结果语义与恢复职责划分

### 目标

1. 退出路径结构化；
2. 消除「任务内重启 + 框架重启」双重恢复；
3. 保留广告/跳应用/满环领取等业务经验。

### 工作项

1. **结果语义结构化**：
   - `_caps_reached()` 命中 → `TaskResult.limited("达到调试上限",
     episodes=..., minutes=...)`（当前返回 `None` → DONE）；
   - 满环领取完「没有可领取」→ `TaskResult.done("看剧任务已完成",
     claim_steps=...)` 或 `unavailable("今日已领完")`（需按产品语义二选一
     并记录真机依据）；
   - 正常外部终止路径带证据返回 `DONE/BLOCKED`；
   - `_record_anomaly` 继续保持 `TaskBlockedError` + 完整 `data`。
2. **`start()` 确定性失败语义**：
   - `welfare_ring` 控件缺失属于控件装配/版本失配，建议抛
     `TaskFailedError`（FAILED，不重启恢复）或声明
     `start_failure_policy`；
   - 未能进入看剧页属于瞬态 → `return False` 保持。
3. **恢复职责决策（P0 决策 B）**，二选一：
   - **方案 3A（推荐，快速止血）**：保留任务内恢复逻辑不动，在
     `hema/tasks/registry.py` 为 `watch-drama` 声明 `max_recoveries=0`
     （或极小预算如 1），避免框架在任务内 5 次重启耗尽后再追加 3 次重启
     与重复采证；
   - **方案 3B（彻底对齐标准）**：把 `_restart_app`、离页/跳应用/广告恢复
     逐步收敛为框架恢复或任务 `recover()` 钩子；任务内只保留业务级重试
     （如广告按返回次数、领取步数上限）；同步更新
     `max_app_restarts/max_app_jumps` 等参数说明。
   - 两种方案都必须满足：同一失败只产生一个明确的恢复预算来源。
4. **证据规范**：`_record_anomaly` 证据已较完整，建议补充
   `title/description/button/state` 等标准字段，与快手 evidence 结构对齐。

### 测试

- 更新 `test_hema_watch_drama.py`：
  - `test_max_episodes` 等断言 `TaskResult.status is TaskStatus.LIMIT`；
  - `test_full_ring_claim_failure_ends_normally` 断言 DONE/UNAVAILABLE +
    证据；
  - 缺 `welfare_ring` 的 `start` 断言 `TaskFailedError`；
  - 现有内部恢复测试按 3A/3B 决策更新；
- 框架集成：`TaskBlockedError` 触发恢复、`TaskFailedError` 不恢复且只采
  一份证据（对齐 `tests/test_runtime_recovery.py` 已有模式）。

### 验收

- `watch_drama.run` 无静默返回；
- 调试上限输出为 LIMIT；
- 恢复不再叠加，单次失败的重启次数与配置一致。

---

## P4 策略声明与框架配置

### 工作项

1. 河马 `coinpilot/apps/hema/tasks/registry.py` 与
   `tasks/declarations.py` 补充策略字段（按任务风险逐项声明，不搞一刀切）：
   - `daily-signin`：`resume_policy="checkpoint"`（已有）；评估
     `capture_policy`、`max_recoveries`（签到是半不可逆动作，重复点击有
     打开日历风险，建议明确限制）；
   - `watch-drama`：按 P3 决策声明
     `max_recoveries`、`restart_first`、`capture_policy`（可保留
     `on_blocked`）。
2. 配置同步：检查 `configs/daily.toml` 与 `[recovery]` 全局项是否需要
   新增/调整；
3. 确认 `execution.py`/`orchestrator.py` 已把 `profile.tasks` 的 spec 正确
   传入执行器（30fb584 已做：`specs=specs` / `specs=[entry.spec ...]`），
   河马无需额外接线，只需声明生效。

### 验收

- 每个河马任务都能从 `TaskSpec` 读出明确的恢复/采证策略；
- 与 `docs/TASK_STANDARD.md` 原则一致。

---

## P5 测试矩阵与真机验收

### 自动化测试矩阵

| 层级 | 用例 | 位置 |
| --- | --- | --- |
| 规则/入口 | 归一化、精确/正则/兜底、按钮解耦、多行歧义、OCR 来源、扫描报告 | `test_hema_welfare_locator.py` 新增 |
| 任务结果 | `daily_signin` DONE/UNAVAILABLE/BLOCKED/FAILED 全路径 | `test_hema_signin.py` 改造 + 新增 |
| 任务结果 | `watch_drama` LIMIT/DONE/BLOCKED/FAILED 全路径、证据字段 | `test_hema_watch_drama.py` 改造 + 新增 |
| 框架集成 | `TaskUnavailableError` 不恢复；`TaskBlockedError` 恢复 + 采证；`TaskFailedError` 只采一份；`LIMIT` 正确记录 | `test_runtime_recovery.py` 扩展 |
| 调度/状态 | 断点续跑 `is_done` 只读、状态记录含 `reason/evidence` | `test_runtime_checkpoint.py` |
| 回归 | 全量 `unittest discover` | 全部 |

### 真机验收清单（建议在设备 43.250 上执行，先唤醒解锁）

- `daily-signin`：
  1. 待签到正常完成；
  2. 已签到入口消失/按钮变化 → 不重复点击、输出 UNAVAILABLE；
  3. H5 节点缺失（OCR 兜底）能定位；
  4. 签到浮层不出现/确认失败 → BLOCKED + 采证，不误报 DONE。
- `watch-drama`：
  1. 正常看剧若干集后调试上限 → LIMIT；
  2. 满环领取流程（有可领/无可领）；
  3. 广告弹出按返回恢复；
  4. 跳转外部应用拉回；
  5. 金币控件缺失 → FAILED/BLOCKED 语义符合设计，重启次数符合策略；
  6. 异常耗尽后的证据文件可读、含 title/button/state。

### 验收

- 自动化全绿；
- 真机清单逐项通过并有日志/事故现场记录。

---

## P6 文档收尾与回归防线

### 工作项

1. 更新 `docs/TASK_STANDARD.md` §7 清单：
   - `daily-signin`、`watch-drama` 从 ⬜ 迁移到 🚧/✅ 并写明剩余待办；
2. 同步任务 docstring：
   - `coinpilot/apps/hema/tasks/daily_signin.py` 头部「结束条件」说明补
     结果语义；
   - `coinpilot/apps/hema/tasks/watch_drama.py` 头部说明补恢复职责归属；
3. 更新 `README.md` 任务入口/结果相关说明（如有描述变化）；
4. 在 `TASK_STANDARD.md` 或 `docs/TASK_RECOVERY_PLAN.md` 记录河马 H5 特殊
   约定（OCR、扫描报告、安全点击）作为标准补充，避免后续任务按快手假设
   重写。

### 验收

- 文档与实现一致；
- 新任务可按标准清单直接复制河马入口/结果模板。

---

## 推进顺序与回滚策略

- **推荐节奏**：P1 → P2 → 验证合并 → P3（先 3A 止血可独立上线，3B 单独
  迭代）→ P4 → P5/P6。
- **每阶段独立可发布**：每个阶段只动对应模块 + 测试，完成后跑该任务全部
  测试 + 全量 `unittest discover`（遵循 `TASK_STANDARD.md` §推进方式）。
- **回滚点**：
  - P1 仅改入口层，可独立回滚且不影响结果语义；
  - P2 与 P3 改动行为语义，回滚前需确认状态记录/观测端（observer/
    checkpoint）对 `UNAVAILABLE/LIMIT` 的展示兼容；
  - P4 策略声明可通过配置/代码快速下降恢复次数。
- **风险提示**：
  - P2 会改变既有 `test_hema_signin` 断言，属于预期行为变化，需在评审中
    显式确认；
  - P3 决策 B 影响真机恢复行为，建议先在单台设备灰度验证；
  - OCR 兜底在真机缺失 `rapidocr_onnxruntime` 时静默关闭
    （`welfare_locator.py:320-328`），真机部署需确认依赖是否安装。

---

## 实施进展（2026-12-18）

- **P0 ✅**：基线测试 207/207（全量 914/914）通过；决策 A/B/C/D 见文首。
- **P1 ✅**：
  - `spec.TASK_TITLE_RULES` 声明 `daily-signin` / `watch-drama-reward`；
    新增 `coinpilot/apps/hema/task_matching.py`（NFKC/casefold/去空白归一化、
    未知字段与正则非法校验、`matches_title/matches_button/matches_description`）。
  - 通用 `TaskEntry` 增加可选 `source` / `row_bounds`；
    `WelfareTaskRow.to_task_entry()` 统一转换；`welfare.find_task_entry` /
    `locate_task_entry`（`EntryLookup`：found/not_found/unconfirmed/left）
    与 `hema/tasks/base.py` 的 `require_task_entry` 统一缺失语义。
  - `WelfareTaskLocator.find` / `welfare.find_task_row` 同屏多行改为告警
    并拒绝选择；`WelfareScanReport` 增加 `saw_task_list`。
  - `signin_state` 收敛为严格口径（不再仅凭「日常任务」标题判 done）；
    `signin_row_state` 按钮状态按规则判定。
- **P2 ✅**：`daily_signin.run()` 全路径返回 `TaskResult` 或抛
  `TaskUnavailableError`；`_locate_entry` 返回 `SigninLookup`
  （pending/done/not_found/unconfirmed/left）；证据统一含
  title/description/button/state + 扫描报告；`capture_policy="always"`。
- **P3 ✅（3A）**：`watch_drama.run()` 调试上限返回 `TaskResult.limited`；
  满环无可领返回 `TaskResult.done("看剧任务已完成")`（沿用原「今日已完成」
  产品语义，真机依据待 P5 复核）；`welfare_ring` 缺失 `start()` 抛
  `TaskFailedError`；异常证据补标准字段；`TaskSpec` 声明
  `max_recoveries=0`。3B（恢复全面迁入框架）未实施，留作后续迭代；
  `_restart_app` 重启失败仍返回 True 的行为按 3A 保留。
- **P4 ✅**：`hema/tasks/registry.py` 声明 `daily-signin.capture_policy="always"`、
  `watch-drama.max_recoveries=0`；`TaskDeclaration` 仅作表单/目录元数据、
  不承载执行策略，故未加字段；`configs/daily.toml` 的 `[recovery]` 无需
  改动；已核对 `runner.py` 与 `checkpoint.py` 均把 `spec` 传给执行器。
- **P5 自动化 ✅ / 真机 ⏳**：新增规则归一化/按钮解耦/多行歧义/TaskEntry/
  EntryLookup/require_task_entry 测试、`daily_signin` 全结果路径测试、
  `watch_drama` LIMIT/DONE/FAILED 与证据字段测试、框架集成测试
  （`test_runtime_recovery.py`）。全量 `unittest discover -s tests`：
  935 项通过。真机清单待设备 43.250 执行。
- **P6 ✅**：`TASK_STANDARD.md` §7 河马两项改为 🚧 并补充 H5 特殊约定；
  两个任务 docstring 与 README 同步更新。
