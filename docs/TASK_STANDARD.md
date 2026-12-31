# 任务开发标准

参考实现：`coinpilot/apps/kuaishou/tasks/continuous_signin.py`。
后续所有任务按本文件检查、补齐；迁移状态见文末清单。

## 1. 职责边界

一次任务只做三件事，其它交给框架/模块：

1. **入口定位**：按 `spec.py` 的标题规则找任务行，拿结构化 `TaskEntry`；
2. **状态与动作决策**：按同行右侧按钮/描述分类状态、选择动作，不把状态判断
   揉进查找循环；
3. **动作执行与结果声明**：点击/观看/确认，返回 `TaskResult` 或抛
   `TaskError`。重启应用、打截图、写证据、打印结果都由框架统一处理。

禁止在任务里自建重启/重试恢复循环（任务内只保留业务重试，如最多点击 N
次、广告数上限）。

## 2. 生命周期契约

> 完整结果语义、原因码与逐任务完成条件见
> [TASK_RESULT_STANDARD.md](TASK_RESULT_STANDARD.md)。

| 方法 | 约定 |
| --- | --- |
| `can_start(ctx)` | 只读检查。返回 `True/False`；也可返回 `TaskResult` 直接给出结果（检查已完成 → D、无待办 → L）。`False` 默认归一为 U（`unavailable.cannot_enter`）。当前屏找不到入口但可能在屏幕外时返回 `True`，交给 `start()` 查找。 |
| `start(ctx)` | 进入任务页并确认可见后返回 `True`。<br>导航/页面瞬态失败 → 返回 `False`（瞬态 B，恢复耗尽 F）；<br>已确认今日已完成 → 返回 `TaskResult.done(..., code="done.already_done")`（也可在 `run()` 判定）；<br>回顶+逐屏查找后入口不存在 → 抛 `TaskUnavailableError("未找到任务入口", {...})`；<br>入口行完整但动作未定义（如新按钮文案） → 抛 `TaskFailedError(...)`。 |
| `run(ctx)` | 必须有明确返回值，不允许静默 `return`/隐式 `None`。返回 `TaskResult` 或抛 `TaskError`。 |
| `is_done(ctx)` | 断点续跑只读探测：`True` → D（`done.already_done`，不进入 `run`）；`False/None` → 继续执行。 |
| `finish(ctx)` | 默认回起点页；任务专属收尾（关弹窗等）用 try/finally 调 `super().finish(ctx)`。 |

## 3. 结果语义

最终归一结果只有 **D / L / U / F**；B（`blocked`）是瞬态，只触发恢复，恢复耗尽 → **F**。

| 场景 | 结果 | 归一 |
| --- | --- | --- |
| 完成条件达成（本次或检查确认已达成） | `TaskResult.done(..., code="done.completed"/"done.already_done")`；`is_done=True`；`can_start/start` 返回 D | **D** |
| 正常结束但未达完成条件 | `TaskResult.limited(..., code="limit.incomplete/cap/fallback")` | **L** |
| 确定性无入口/无法进入/不具备资格 | `TaskUnavailableError` / `TaskResult.unavailable(... code="unavailable.entry_missing/cannot_enter/ineligible")` | **U** |
| 瞬态卡住/校验超时/可恢复异常 | `TaskResult.blocked(...)` / `TaskBlockedError` / `start` 返回 `False` | 瞬态 **B** → 恢复重试；成功按后续结果，耗尽 → **F**（`failed.recovery_exhausted`） |
| 确定性失败（未定义动作/规则失配/结果未确认/缺依赖） | `TaskResult.failed(... code="failed.*")` / `TaskFailedError` | **F** |
| 用户中断 | `KeyboardInterrupt` | **F**（`failed.interrupted`），跳过收尾 |

要点：

- **今日已完成一律归 D**（`done.already_done`）：无论是 `run()` 读到完成态、`is_done=True`、`can_start/start` 检查发现已完成，还是断点已完成跳过；
- **没有完成条件的任务正常结束只能归 L**（如 `watch-video`、`watch-ad` 未满 X/Y、`watch-continuous-ad`）；
- **不要把确定性失败包装成 `start()` 返回 `False`**：`False` 代表瞬态，会触发恢复；
- **不要用 `return None` 表示失败**：`normalize_task_result(None)` 视为 DONE；
- `reason` 是给人看的文案；稳定判断用 `code`（落库 `reason_code`）；
- `evidence` 至少带 `title`、`description`、`button`、`state` 等定位字段，方便从事故现场补规则；
- 步骤结果保留 `reason` / `reason_code` / `evidence` / `recoveries`；`steps[].outcome` 只写 `done/limit/unavailable/failed`。

## 4. 入口识别与状态分类

### 4.1 入口身份

- 任务行身份由 `spec.py` 的标题规则决定（主标题正则/精确标题，兜底标题需
  配对同行按钮）；**按钮文案只用于状态/动作维度，不加入入口身份规则**，
  否则按钮换文案会变成“找不到入口”而不是“动作未定义”。
- 同样的标题在弹出层/过渡态出现时，行不完整（缺右侧按钮 bounds）。
- 统一使用 `TaskEntry` 传递：`title`、`title_bounds`、`description`、
  `button_text`、`button_bounds`、`button_clickable`。
- 单行任务（任务中心只有一行入口）统一用
  `coinpilot/apps/kuaishou/tasks/base.py` 的 `require_task_entry()`：
  导航失败返回 `None`（瞬态），查找不到抛 `TaskUnavailableError`。

### 4.2 行状态模型

| 状态 | 条件 | 处理 |
| --- | --- | --- |
| `pending` | 明确待签到/待领取（既有按钮/文案白名单） | 执行对应动作 |
| `pending_<variant>` | 明确的另一种待处理动作（如 `pending_video`：按钮「去看视频」） | 分派到该动作处理函数 |
| `done` | 完成信号（如按钮「查看日历」/描述 `已签到X/Y天`） | 返回不可用/已完成，不点击 |
| `unsupported` | 行完整（标题 + 配对按钮）但按钮不在任何白名单 | 终态 `FAILED` + 证据，不点击 |
| `unknown` | 行不完整（按钮未配对）或过渡态 | 重抓快照有限次；仍不明确按瞬态处理，不能当已完成或终态失败 |
| `empty` | 当前屏无候选行 | 继续滚动查找或跳转 |

汇总优先级：明确待处理 → 执行型变体 → `unsupported` → 全部候选均为 `done`
才算完成 → 存在 `unknown` 返回 `unknown` → `empty`。

### 4.3 动作分派

- 按钮 → 动作使用**显式白名单/映射表**，禁止 `startswith("去")` 这类宽泛匹配；
- 描述文案不稳定，只做辅助解析（如 `看视频2分钟` 解析时长），不做身份判定；
- 点击目标：直接完成类点标题左侧 `title_click_bounds`；按钮驱动类点右侧
  `button_bounds`；完成所有按钮后再点标题的流程（如看视频后变 `立即签到`）
  要显式处理并记录真机依据。

## 5. 执行与日志

- 长循环/等待/观看每轮调用 `task_progress(ctx, ...)`，避免 watchdog 误判；
- 所有等待有超时与安全上限；倒计时类逻辑处理停滞、重播、挂件消失、回归
  （详见 `continuous_signin._run_watch_video`）；
- 进入、点击、状态变化、校验成功/失败都要有中文日志，包含标题和按钮文案；
- 避免重复副作用：已确认完成/已领取的入口不重复点击，防止打开日历页或重复
  领奖；不可逆动作（报名/领奖）在 `TaskSpec` 声明 `max_recoveries=0` 或拆成
  幂等步骤；
- 页面导航、弹窗关闭、重启都走 `Navigator` / overlay / `modules/*View`，
  任务不直接调 `device.launch` / `nav.restart`。

## 6. 测试清单

新增/改造任务至少覆盖：

1. 行解析：每个状态（含 `pending_<variant>`、`done`、`unsupported`、
   不完整行 `unknown`、标题兜底）各一条；
2. `start`：
   - 入口缺失 → `TaskUnavailableError("未找到任务入口")`；
   - 导航/页面未进入 → 返回 `False`（瞬态）；
   - 完整行未定义按钮 → `TaskFailedError`，不点击；
3. `run`：成功 → `DONE`；今日已完成 → `UNAVAILABLE`；瞬态未确认 →
   `BLOCKED`；未定义动作 → `FAILED`；
4. 按钮动作（如看视频）单独覆盖：点击目标、倒计时/停滞/重播、完成后二次
   领取、超时；
5. 框架集成（可复用 `tests/test_runtime_recovery.py` 的假对象）：
   `TaskFailedError` 从 `start` 抛出时 `recoveries=0` 且只采一份证据；
   `TaskUnavailableError` 记录原因不恢复。

## 7. 逐任务完善清单

状态说明：✅ 已按标准完成；🚧 已迁移入口/结果语义，仍需逐项复核动作分类；
⬜ 待迁移。

### 快手极速版

| 任务 | 状态 | 说明 / 待办 |
| --- | --- | --- |
| `continuous-signin` | ✅ | 标准参考实现（状态分类、未定义按钮终态失败、看视频两步领取、真机验证） |
| `checkin-phone` | 🚧 | 第一批：入口缺失改 `TaskUnavailableError`；后续复核 H5 子任务未定义按钮状态 |
| `meal-subsidy` | 🚧 | 第一批：入口缺失改 `TaskUnavailableError`；后续复核时段按钮新文案 |
| `walk-coin` | 🚧 | 第一批：入口缺失改 `TaskUnavailableError`；后续复核领取按钮文案 |
| `search-coin` | 🚧 | 第一批：入口缺失/已完成按钮改 `TaskUnavailableError`；后续复核搜索页异常状态 |
| `watch-novel` | 🚧 | 第一批：入口缺失改 `TaskUnavailableError`；结束条件改为按频道福利卡片服务端阅读进度（`已看N分钟`/`再看N分钟`）只补剩余分钟并领取阶段奖励；后续复核真机卡片领取后的文案变化 |
| `watch-ad` | 🚧 | 第二批：入口缺失改 `TaskUnavailableError`；`can_start` 只确认任务中心，入口由 `start()` 回顶逐屏查找（`AD_ENTRY_SCROLLS`）；后续复核入口消失/已完成区分与按钮状态 |
| `watch-ad-video` | 🚧 | 第二批：入口缺失改 `TaskUnavailableError`；`can_start` 只确认任务中心，入口由 `start()` 回顶逐屏查找（`AD_VIDEO_ENTRY_SCROLLS`）；后续复核入口按钮文案 |
| `watch-continuous-ad` | 🚧 | 第二批：入口缺失改 `TaskUnavailableError`；`can_start` 只确认任务中心，入口由 `start()` 回顶逐屏查找（`CONTINUOUS_AD_ENTRY_SCROLLS`）；后续复核页面形态切换 |
| `watch-short-drama` | 🚧 | 第二批：入口缺失改 `TaskUnavailableError`；任务中心入口改为 `start()` 回顶逐屏查找（`entry_scrolls`），`can_start` 不再因当前屏看不到行而跳过；后续复核“离开任务中心未识别控件”的瞬态处理 |
| `watch-hot-drama` | 🚧 | 第二批：入口缺失/今日已完成改 `TaskUnavailableError`；后续复核入口奖励视频流程 |
| `open-xifan` | ✅ | 任务中心「打开喜番看剧1分钟」→「去看剧」跳转喜番短剧，读取外部倒计时结束后拉回快手；读不到倒计时兜底 90 秒；完成后任务行改名「看喜番短剧赚金币」按钮「已完成」；真机验证倒计时与完成态 |
| `watch-video` | 🚧 | 第三批：连续无产出且挂件全程缺失返回 `BLOCKED`，不再误判 `DONE`；`run` 统一返回 `TaskResult` |
| `claim-chest` | 🚧 | 第三批：`run` 清除裸 `return`，无宝箱返回 `DONE`、回不了任务中心返回 `BLOCKED`，带轮次证据 |
| `gold-challenge` | 🚧 | 第三批：`GoldChallengeStageError` 改为 `TaskFailedError`；入口缺失 `TaskUnavailableError`；入口按钮未定义/多行歧义终态失败；`run` 返回 `UNAVAILABLE/DONE` |
| `lucky-draw` | 🚧 | 新增：朋友消息搜索助力 + 活动页私信分享 + 抽奖；页面解析/状态机单测覆盖，待真机全流程验收 |

### 河马剧场

| 任务 | 状态 | 说明 / 待办 |
| --- | --- | --- |
| `daily-signin` | ✅ | 入口来自声明式 `TASK_TITLE_RULES`；`run` 全路径返回 `TaskResult`/抛 `TaskError`（成功 DONE `done.completed`、已签到 DONE `done.already_done`、入口确认不存在 `TaskUnavailableError(code="unavailable.entry_missing")`、未确认/浮层缺失/尝试耗尽 BLOCKED、浮层按钮无法识别 FAILED `failed.unsupported`），证据含 title/description/button/state 与扫描报告；`capture_policy="on_blocked"`（仅 blocked/failed 采证）。待真机验收（OCR 依赖、已签到/入口消失路径） |
| `split-coin` | ✅ | 已打卡 DONE `done.already_done`；入口不存在 `TaskUnavailableError(code="unavailable.entry_missing")`；活动页按钮无法识别 FAILED `failed.rule_mismatch`；证据含 title/description/button/state、activity 与扫描报告；`capture_policy="on_blocked"` |
| `watch-drama` | ✅ | 调试上限 `TaskResult.limited(..., code="limit.cap")`；满环无可领 `TaskResult.done("看剧任务已完成")`；无完成信号退出按 LIMIT 兜底；`welfare_ring` 缺失抛 `TaskFailedError(..., code="failed.env")`；异常证据补齐 title/description/button/state；声明 `max_recoveries=0`（任务内恢复主导，避免框架叠加重启）。待真机验收（恢复预算、满环语义真机依据） |
| `surprise-signin` | ✅ | 福利中心顶部「惊喜签到额外领」行来自声明式 `TASK_TITLE_RULES`；点击「去领取」后仅用快速控件树 dump（约 0.7s）识别浮层并在 3 秒自动进广告前关闭「取消」/匿名 X，不点追加视频；已领取（卡片消失/按钮变化）返回 `done("今日已领取", code="done.already_done")`，保留自动广告放弃返回兜底；证据含 title/description/button/state 与浮层轮次；`capture_policy="on_blocked"`。真机已验已领取态，待领取全流程待次日复验 |
| `coin-balance` | ✅ | 成功 DONE `done.completed`（证据保留 `coins`/`source` 硬契约）；证据补齐 title/description/button/state；无法进入/识别失败/未找到按 BLOCKED 由框架恢复 |

**河马 H5 特殊约定**（后续河马任务按此实现，不要把河马的 H5 页面按快手
原生列表假设重写）：

- 福利中心是 `WelfareActivity` 里的 H5/WebView：进入后 H5 文本约 1.5~2.5s
  才进入无障碍树；滚动 2~3 屏后 H5 节点会整体消失，因此定位统一走
  `WelfareTaskLocator`（`wait_ready` 等渲染、回顶锚点、小步扫描、OCR 兜底、
  截图差确认到底、扫描报告）。
- 同一任务必须区分「确认不存在」与「无法确认」：扫描到底且
  `unreadable_pages == 0` 才能判 UNAVAILABLE；存在不可读屏（H5 节点缺失且
  未安装 `rapidocr_onnxruntime`）必须按 BLOCKED（`unconfirmed`）处理。
- 入口身份只从 `spec.TASK_TITLE_RULES` 声明（`task_matching.py` 编译，
  NFKC + casefold + 去空白归一化）；按钮文案仅用于 pending/done 状态与动作
  选择，不参与身份判定。
- 点击必须经过安全区/宝箱遮挡判定与点击前微调（`safe_click_bounds` /
  `adjust_to_safe`），不要直接点原始 bounds。

### 推进方式

1. 每个任务先补“状态分类 + 失败语义”测试，再改任务实现；
2. 单任务改动完成后跑该任务全部测试 + 全量 `unittest discover`；
3. 真机变更（新按钮/新页面文案）同步更新本文档清单和任务 docstring；
4. 按上表顺序每次迁移 1~2 个任务，避免一次性改动过多导致回归难定位。
