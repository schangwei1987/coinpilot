# 应用与任务开发标准

> 文件名沿用历史命名 `TASK_STANDARD.md`（外部链接保持稳定）；内容已扩展为
> 「应用接入 + 任务开发」两部分。

参考实现：`coinpilot/apps/kuaishou/tasks/continuous_signin.py`。
本文件是新增应用、新增任务与协同开发的统一标准：

- 新增应用（APP）接入见 §8；
- 新增/改造任务按 §1–§7 实现，按 §9 完成接入清单；
- 评审、发布与文档同步见 §10；
- 结果语义见 [TASK_RESULT_STANDARD.md](TASK_RESULT_STANDARD.md)，任务声明与目录见
  [TASK_CATALOG.md](TASK_CATALOG.md)，模块/控件/页面门面契约见
  [MODULE_ARCHITECTURE.md](../architecture/MODULE_ARCHITECTURE.md)，分层见
  [ARCHITECTURE.md](../architecture/ARCHITECTURE.md) §18。

后续所有任务按本文件检查、补齐；迁移状态见文末 §7 清单。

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
| `open-app-8s` | 🚧 | 标题规则 `^打开.+8秒必得金币$` 匹配多行（xx 为京东/美团/千问等）；`start()` 回顶逐屏找第一条 pending 行 → 点按钮（标题兜底）跳外部 APP → 停留 9~10 秒 → `bring_app_back` 回任务中心重扫；全部处理完 `done.completed`、只找到已完成行 `done.already_done`、无入口 `unavailable.entry_missing`、未定义按钮 `failed.unsupported`、未跳转/拉回失败 `blocked`、轮次上限 `limit.cap`；单测 `tests/test_open_app_8s.py`，待真机验证按钮文案与跳转行为 |
| `watch-video` | 🚧 | 第三批：连续无产出且挂件全程缺失返回 `BLOCKED`，不再误判 `DONE`；`run` 统一返回 `TaskResult` |
| `claim-chest` | 🚧 | 第三批：`run` 清除裸 `return`，无宝箱返回 `DONE`、回不了任务中心返回 `BLOCKED`，带轮次证据 |
| `gold-challenge` | 🚧 | 第三批：`GoldChallengeStageError` 改为 `TaskFailedError`；入口缺失 `TaskUnavailableError`；入口按钮未定义/多行歧义终态失败；`run` 返回 `UNAVAILABLE/DONE` |
| `coin-balance` | ✅ | 内部只读任务：停在任务中心读「我的金币」/左上角「金币: N」写入 `evidence.coins`，不点击；不在任务中心或未找到余额返回 BLOCKED；成功 DONE `done.completed`；`resume_policy="always"`、`max_recoveries=0` |
| `coin-split` | ✅ | 入口完整匹配「投币瓜分百亿金币」（避开横幅）；入口「明天再来」/描述「打卡成功」→ DONE `done.already_done`；签到与投币浮层坐标一律来自实时 OCR（缺 `rapidocr_onnxruntime` 抛 `failed.env`）；投币只点一次，结果未确认 `failed.side_effect_unconfirmed` 绝不重投；`max_recoveries=0`；真机 43.1 实测，单测 `tests/test_coin_split.py` |
| `watch-live` | 🚧 | 入口精确标题进直播间，读挂件 `pendant_task_status` 倒计时到「已完成」→ `done("今日已完成", code="done.already_done")`；调试时长 `limit.cap`；挂件缺失/读数停滞按 `blocked`；后续把任务内重进（`recovery_attempts`）收敛到框架恢复 |
| `watch-live-90s` | 🚧 | 入口精确标题「看直播90秒」+ 按钮「看精彩直播领金币」进直播间；每 5 秒读挂件倒计时，剩余 ≤5 秒再等 3 秒判本轮完成（读到过倒计时后控件消失同样按完成）；按返回键关「退出直播间」确认框退出，默认最多 3 轮；行已完成 `done.already_done`、入口消失 `done.completed`、未定义按钮 `failed.unsupported`、轮次上限 `limit.cap`、全部超时 `limit.fallback`、回任务中心/进出直播间失败 `blocked`；单测 `tests/test_watch_live_90s.py`，待真机验证退出确认框与多轮刷新 |
| `lucky-draw` | 🚧 | 新增：朋友消息搜索助力 + 活动页私信分享 + 抽奖；页面解析/状态机单测覆盖，待真机全流程验收 |

### 河马剧场

| 任务 | 状态 | 说明 / 待办 |
| --- | --- | --- |
| `daily-signin` | ✅ | 入口来自声明式 `TASK_TITLE_RULES`；`run` 全路径返回 `TaskResult`/抛 `TaskError`（成功 DONE `done.completed`、已签到 DONE `done.already_done`、入口确认不存在 `TaskUnavailableError(code="unavailable.entry_missing")`、未确认/浮层缺失/尝试耗尽 BLOCKED、浮层按钮无法识别 FAILED `failed.unsupported`），证据含 title/description/button/state 与扫描报告；`capture_policy="on_blocked"`（仅 blocked/failed 采证）。待真机验收（OCR 依赖、已签到/入口消失路径） |
| `split-coin` | ✅ | 已打卡 DONE `done.already_done`；入口不存在 `TaskUnavailableError(code="unavailable.entry_missing")`；活动页按钮无法识别 FAILED `failed.rule_mismatch`；证据含 title/description/button/state、activity 与扫描报告；`capture_policy="on_blocked"` |
| `watch-drama` | ✅ | 调试上限 `TaskResult.limited(..., code="limit.cap")`；满环无可领 `TaskResult.done("看剧任务已完成")`；无完成信号退出按 LIMIT 兜底；`welfare_ring` 缺失抛 `TaskFailedError(..., code="failed.env")`；异常证据补齐 title/description/button/state；声明 `max_recoveries=0`（任务内恢复主导，避免框架叠加重启）。待真机验收（恢复预算、满环语义真机依据） |
| `surprise-signin` | ✅ | 福利中心顶部「惊喜签到额外领」行来自声明式 `TASK_TITLE_RULES`；点击「去领取」后仅用快速控件树 dump（约 0.7s）识别浮层并在 3 秒自动进广告前关闭「取消」/匿名 X，不点追加视频；已领取（卡片消失/按钮变化）返回 `done("今日已领取", code="done.already_done")`，保留自动广告放弃返回兜底；证据含 title/description/button/state 与浮层轮次；`capture_policy="on_blocked"`。真机已验已领取态，待领取全流程待次日复验 |
| `flip-card` | ✅ | 入口来自 `TASK_TITLE_RULES["flip-card"]`（兼容旧标题「翻卡领金币」）；已翻完/冷却（含扫描中看到冷却文案 `done_hints`）`done("今日已翻卡", code="done.already_done")`；本次已翻出 ≥1 位后入口消失 `done.completed`（`entry_gone_after_flips`）；翻满 4 位不再盲点 continue；入口确认不存在（一位未翻）`TaskUnavailableError(code="unavailable.entry_missing")`；入口按钮未定义 `failed.unsupported`；未翻出/达上限 `limit.incomplete`/`limit.cap`；广告只点关闭白名单、固定等 32 秒后「跳过→残忍离开」，同一关闭控件连点无变化 2 次升级换下一个关闭方式（含 Octopus 插屏「继续播放视频内容」）；真机 2026-12-29 实测 + 2027-01-01 服务器日志复盘，单测 `tests/test_hema_flip_card.py`，详见 [HEMA_FLIP_CARD.md](../apps/hema/HEMA_FLIP_CARD.md) |
| `daily-cash` | ✅ | 组合任务（对齐快手 `checkin-phone`）：福利中心「每天打卡白拿现金」+「去领取」→ `WebActivity` H5 活动页「今日打卡任务 X/Y」→ 子任务「每日签到」+「去签到」→ 关闭「今日打卡已完成」浮层（只点「取消」/右上角 X，5 秒不处理自动进激励广告，被带进广告则跳过→残忍离开）→ 进度 1/1 `done.completed`；入口按钮完成类文案（打卡后变「明日再来」）`done.already_done`；无入口 `unavailable.entry_missing`（账号/版本无此任务时也走这里）；入口/子任务按钮未定义 `failed.unsupported`；活动页打开但无法识别 `failed.rule_mismatch`；子任务循环 `max_attempts`/`max_rounds`（`limit.cap`），后续子任务默认走「点一下完成」分支；真机 2027-01-02 0.202 实测（201 3.18.0 无此任务 → U），单测 `tests/test_hema_daily_cash.py`，详见 [HEMA_DAILY_CASH.md](../apps/hema/HEMA_DAILY_CASH.md) |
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

### 抖音极速版

| 任务 | 状态 | 说明 / 待办 |
| --- | --- | --- |
| `signin` | ✅ | 首个任务（P0 骨架）。起点页：赚钱任务面板第一屏（`home_module = EARN`）——首页底部「赚钱」浮标（失败再点右上「红包」控件）→ 全屏「赚钱任务」面板「限时任务」首行「新人签到领金币」+「去签到」；面板是自绘 View（标题/按钮/金额不进无障碍树，只有任务描述进），行定位一律走 OCR（`rows_from_ocr`：标题 + 同行右侧按钮 + 下方描述）；点击即到账，`max_recoveries=0`、只点一次，未确认 `failed.side_effect_unconfirmed` 绝不重投；签到后按钮从「去签到」变「去查看」判 `done.already_done`；读不到按钮或行不完整 `blocked`（不当作已完成）；缺 OCR 依赖 `failed.env`；未定义按钮 `failed.unsupported`；扫到底无此行 `unavailable.entry_missing`；证据含 title/description/button/state/row_bounds。43.1 / 201（1080×2340，41.7.0）与 202（PCT-AL10，Android 10，1080×2310）2027-01-01 实测（201 真机跑通 `done.already_done`），2027-01-02 复测 202 红包控件镜像到左上、改底部浮标为主入口，单测 `tests/test_douyin_signin.py` |
| `reserve` | ✅ | 「预约领金币 / 领金币」两天循环：面板行三态（`预约领金币`+`去预约` / `领金币`+`去领取` / `明日0点领金币`+`已预约`），行描述在无障碍树里（`今日预约，明日领金币` / `已预约，24点前可领取` / `已预约，HH:MM:SS后可领取`），`已预约` 允许只靠描述判定（201 实测按钮被浮标遮挡）；点按钮进入 H5 页「天天预约领金币」（`BulletContainerActivity`，`ModuleId.RESERVE`，按钮在 content-desc，预约成功弹窗只在 OCR）；预约：`立即预约领取`→弹窗`恭喜预约成功`→点`不用提醒我也能来`；领取：默认 `看视频10秒领`（`claim_mode="video"`，金币收益最大化；`direct` 降级）→弹窗`金币领取成功`→点`继续预约明日金币`直接完成明日预约（201 实测）→`不用提醒我也能来`→回面板复核行状态；`max_recoveries=0`、领奖/预约未确认 `failed.side_effect_unconfirmed` 绝不重投；领奖成功但未续约 `blocked`（下次补约）；缺 OCR `failed.env`；无入口 `unavailable.entry_missing`；2027-01-01 201/202 实测预约与直接领奖+续约全链路（视频领取路径待 2027-01-02 复验），单测 `tests/test_douyin_reserve.py`，方案与验证记录见 [DOUYIN_RESERVE.md](../apps/douyin/DOUYIN_RESERVE.md) |
| `watch-ad` | ✅ | 「看广告赚金币」（20 分钟一次）：面板行待观看=标题`看广告赚金币`+按钮`去观看`+两行描述`看20秒指定视频任务，单日最高可赚 20000金币`；冷却中=按钮`MM:SS`倒计时+描述`20分钟看一次广告，最高20000金币`（按钮读不到时按描述判 done）。点「去观看」进入激励广告页（视频 `ExcitingVideoActivity` / 直播形式 `LivePlayActivity`，`ModuleId.AD`，均已在 `LANDING_ACTIVITY_HINTS`）：播放中无「跳过」，直播形式倒计时结束后点无障碍「关闭」；标题规则 `^看广告赚金.*$` 容忍 OCR 把「币」读成「市」；广告结束右上角出现奖励胶囊`领取成功 ×`/`已领取 ×`（OCR，限顶部 30% 右半屏）→点胶囊右端 ×→挽留弹窗「再看一个视频额外获得 +N金币」按收益最大化处理（N > `retention_threshold` 默认 500 且未达 `max_rounds` 默认 4 条时点`领取奖励`再看一条，否则点`坚持退出`；金额读不到按`坚持退出`；中途弹`继续观看/继续互动`点它继续看）→回面板，可能弹「恭喜累计获得奖励」独立窗口弹窗（201 实测），点其小方 ImageView 关闭 X（兜底按标题行几何推算）→回面板复核行进入倒计时→`done.completed`；冷却中/已完成 `done.already_done`；已看广告但复核仍为`去观看`/无法确认 `failed.side_effect_unconfirmed` 绝不重投（`max_recoveries=0`）；等广告超时/点关闭后未弹挽留也未回面板/点退出后未回面板/回面板失败 `blocked`；缺 OCR `failed.env`；无入口 `unavailable.entry_missing`；2027-01-01 201/202 实测广告结束、关闭、挽留弹窗、奖励弹窗与冷却行态，单测 `tests/test_douyin_watch_ad.py`，验证记录见 [DOUYIN_WATCH_AD.md](../apps/douyin/DOUYIN_WATCH_AD.md) |
| `watch-video` | 🚧 | 起点是**首页信息流**（`ModuleId.HOME`，不走 `home_module = EARN`）：右上角金币控件（外层可点击容器 rid 混淆、内层进度环 rid 真名 `:id/progress`，实测 202 `[840,328][1080,568]`/`[876,364][1044,532]`）环内数字是「今日看视频已赚金币」**累计值**（不是倒计时，数字不进无障碍树只能环内中间 80% 区域 OCR；字幕会叠在环上，纯数字过滤 + 取面积最大行）。每 `sample_interval`（默认 5s，实测新视频每 5s +40 金币、封顶后不变、个别视频全程不涨）读一次：Δ < `epsilon`（默认 1）连续 `stall_samples`（默认 2）次 → 该视频无产出上滑；控件消失（广告/直播/详情页）立即上滑；单视频 `max_watch_per_video`（默认 45s）安全阀。每 `claim_every_videos`（默认 5）个视频点右上控件打开赚钱任务面板，看第一屏卡片「连续看视频30天赚44元」（标题规则 `^连续看视频\d+天赚.*$`；按钮→状态 `watch_row_state`：`立即领取`=pending_claim / `去看视频`=pending_watch / 完成类=done / 读不到=unknown / 其它=unsupported）：pending_claim 点按钮 → OCR 弹窗「恭喜获得看视频奖励」+「开心收下」（不点「看广告再赚N」）→ 退回首页**重开面板**复核按钮变「去看视频」（实测关弹窗后按钮不立刻刷新）→ 本次记 claimed；pending_watch 只记证据不点击；连续 `claim_max_empty`（默认 3）次无可领后本次不再检查。**没有完成态**：`max_videos`/`max_minutes`（默认 30 分钟）→ `limit.cap`、连续 `max_dead_videos`（默认 8）个视频无产出 → `limit.incomplete`；点「立即领取」后弹窗和行状态都未确认到账 → `failed.side_effect_unconfirmed`（`max_recoveries=1`，绝不重投）；缺 OCR `failed.env`；回首页失败/控件持续缺失/面板打不开/上滑后回不到信息流 → `blocked`；`resume_policy="always"`；2027-01-02 202 真机标定（领取弹窗 +592 金币、按钮变「去看视频」、余额 6925→7517），单测 `tests/test_douyin_watch_video.py` |
| `coin-balance` | ✅ | 内部只读任务：停在赚钱任务面板第一屏读顶部「金币收益 >」下方的大号数字写入 `evidence.coins`（面板自绘、余额只能 OCR：标题下方最近且与标题同列的纯数字行；`BALANCE_TOP_Y_RATIO` 限顶部 35% 区域，任务行里的阶段奖励金币不会误读），不点击、不领取，**绝不读取「现金收益」**（右半屏不同列 + 带小数点的金额都排除）；连续两次读到同一个数才采信，读满 3 次仍不一致采纳最后一次；成功 DONE `done.completed`（证据 `coins`/`source` + title/description/button/state）；离开面板/回面板失败/未找到余额 `blocked`；缺 OCR `failed.env`；`resume_policy="always"`、`max_recoveries=0`；单测 `tests/test_douyin_coin_balance.py` |

**抖音自绘面板特殊约定**：

- 首页 / 面板 / 签到浮层同在 `SplashActivity`，模块判定靠覆盖层特征
  （全屏可点击 `root_view` 或 `距N月N日签到结束还剩N天` 描述），不能靠
  Activity；首页判定必须先排除覆盖层（面板打开时底部导航与顶部 tab 仍在
  无障碍树里）；202 底部导航 tab 无文案，首页判定用底部导航几何
  （`bottom_tab_bounds`）或底部「赚钱」浮标兜底（202 实测右上红包控件会镜像到
  左上，不参与判定）。
- 面板文案（标题 / 按钮 / 金额）只在截图里，`content-desc` 仅有任务描述；
  找不到 `rapidocr_onnxruntime` 按 `failed.env`，不得把「读不到」当「无入口」。
- 「天天预约领金币」页是 `BulletContainerActivity`（H5，仍在抖音包内，
  已在 `LANDING_ACTIVITY_HINTS`）：模块识别用 activity 提示 + 页面
  content-desc（`领钱进度` / `立即预约领取` / `直接领`），不需要 OCR；
  关键按钮在 content-desc 里但都不可点击（点击走坐标），「恭喜预约成功」
  弹窗与追加广告弹窗只在 OCR 里。
- 激励广告页是 `ExcitingVideoActivity`（仍在抖音包内，已在
  `LANDING_ACTIVITY_HINTS`，`ModuleId.AD`）：播放中右上角是「N秒后可领
  奖励」没有「跳过」；广告结束右上角奖励胶囊`领取成功 ×`/`已领取 ×`只在
  OCR 里（限顶部 30% 右半屏）；挽留弹窗只点`坚持退出`（不点`领取奖励`）；
  回面板可能弹「恭喜累计获得奖励」独立窗口弹窗（无障碍树只有弹窗窗口，
  面板描述看不到），用弹窗里的小方 ImageView 关闭 X。
- 面板任务行按钮配对容差 `ROW_BUTTON_Y_BAND_RATIO=0.03`：「看广告赚金币」
  是两行描述，按钮中心比标题中心低约 58~60px（单行描述的行约 30px）。
- **起点页是赚钱任务面板第一屏**（`home_module = EARN`，所有任务的起点和
  终点）：`EarnView.is_start_page()` / `ensure()` 回到面板并回顶
  （`scroll_to_top` 的锚点：201 用首屏倒计时描述 `距N月N日签到结束还剩N天`，
  202 实测没有该描述，用 OCR 标题「赚钱任务」；画面不再变化也按到顶）；
  首页（`HOME`）是普通模块，`HomeModule.leave_step` 点底部「赚钱」浮标（失败
  再点右上红包控件）打开面板；面板内滚动用 `EarnView.scroll_down/scroll_to_top`。
- 面板页 OCR 识别关键字 `EARN_PANEL_OCR_KEYWORDS = ("赚钱任务", "金币收益",
  "现金收益")`：`EarnView.is_visible` 在无障碍覆盖层取不到时用它兜底；
  `is_start_page` 只走无障碍（导航循环每轮调用，不做 OCR）。
- 浮标 rid 是混淆短名（`kfi` / `kgd`），只用几何区域（底部 35%~65% × 90%~100%）
  取无文案可点击节点，取不到时按几何中心兜底。

### 推进方式

1. 每个任务先补“状态分类 + 失败语义”测试，再改任务实现；
2. 单任务改动完成后跑该任务全部测试 + 全量 `unittest discover`；
3. 真机变更（新按钮/新页面文案）同步更新本文档清单和任务 docstring；
4. 按上表顺序每次迁移 1~2 个任务，避免一次性改动过多导致回归难定位。

## 8. 新增应用接入规范

> **阅读门槛**：本节只在接入一个全新 App 时读；在已有应用里新增/改造任务
> 请直接从 §9 开始。

### 8.1 目录骨架

```text
coinpilot/apps/<key>/
├── __init__.py        懒导出应用档案（__getattr__ 返回 PROFILE）
├── profile.py         AppProfile 装配（本应用的注册入口）
├── spec.py            常量命名空间：包名 / Activity / rid / 文案锚点 / 阈值 / TASK_TITLE_RULES
├── vision.py          视觉识别（颜色阈值、模板/几何匹配）
├── cli.py             add_arguments(parser) 与 TASK_PARAM_CLI
├── task_matching.py   编译 spec.TASK_TITLE_RULES（薄封装，参照快手/河马）
├── assets/            模板图、字模等静态资源（可无）
├── modules/
│   ├── ids.py         ModuleId(str, Enum)
│   ├── *.py           各页面 BaseModule 实现与页面门面（*View）
│   └── __init__.py    build_modules() / build_views(device, nav, overlays)
├── overlays/
│   ├── __init__.py    OverlayRegistry(device)
│   ├── detection.py   detect_overlays(screen) -> set[str]
│   └── *.py           各叠加控件（BaseOverlay 子类）
└── tasks/
    ├── base.py        应用级公共逻辑（入口查找 / 证据 / can_start_from_home）
    ├── registry.py    TASK_SPECS
    ├── declarations.py TASK_DECLARATIONS
    └── <task>.py      每个任务一个文件
```

### 8.2 必须同步修改的注册点与散点

| 位置 | 改什么 | 说明 |
| --- | --- | --- |
| `coinpilot/apps/registry.py` | `APP_PROFILES` 增加一行 | 唯一应用注册表；`DEFAULT_APP_KEY` 不改 |
| `coinpilot/control/store.py` | `DEFAULT_COINS_PER_YUAN`、`INTERNAL_TASK_KEYS` | 汇率兜底（`profile.coins_per_yuan` 优先）；内部只读任务键（如 `coin-balance`） |
| `web/plan.js` / `web/style.css` | 应用配色 | 颜色只定义在 `style.css` 的 `--app-<key>` / `--app-<key>-soft` 变量里；`plan.js` 的 `APP_COLOR_CLASS` 是唯一的 key → 修饰类映射（收益统计、运行记录日志、计划篮共用）。新应用在变量和映射里各补一行，未登记的应用用中性色 |
| `configs/all_tasks.toml`（及 `daily.toml`/`smoke.toml`） | 增加应用任务段 | `[[tasks]]` 写 `app = "<key>"` |
| `tests/test_task_catalog.py` | 应用集合与任务数断言 | 已从注册表派生；新增应用/任务**不需要**改这些断言，改本文 §7 表即可（守卫测试比对 §7 与注册表） |
| `tests/test_apps.py` | 注册/会话装配断言 | 新应用至少覆盖 key/别名解析与模块归属 |
| `README.md` / 本文 §7 | 应用说明与任务清单 | 文档同步 |

以下内容由注册表/声明自动生效，**无需手工登记**：`--list-apps`、`--list-tasks`、`--app` 解析、`--device-apps` 与设备管理安装状态（`apps/inventory.py`）、计划配置 `app = "<key>"`、Web 任务目录/表单（`build_catalog()`）、收益统计汇率（`profile.coins_per_yuan`）。

### 8.3 AppProfile 字段口径

| 字段 | 必填 | 约定 |
| --- | --- | --- |
| `key` / `label` / `package` | 是 | key 小写稳定键（CLI、配置、目录摘要引用，发布后不改）；label 中文名；package 包名（启动/前台/版本采集） |
| `aliases` | 建议 | 简称与中文名（大小写不敏感） |
| `spec` / `vision` | 是 / 可无 | 本应用常量与视觉模块 |
| `build_modules` / `build_overlays` / `build_views` / `detect_overlays` | 是 | 缺一 `AppSession` 直接抛 `ValueError` |
| `home_module` | 是 | 起点页模块；`build_views` 必须提供同 key 页面门面，否则 `Navigator` 抛 `ValueError` |
| `unknown_module` | 默认 `"other"` | 识别不到任何模块时的回落 |
| `transitional_modules` | 默认 `("other", "activity_page")` | 首页转场中识别到这些模块时 Navigator 等待而不是按返回 |
| `home_activity_hint` | 默认 `"HomeActivity"` | 首页 Activity 名片段，用于首页转场判断与入口弹窗清理 |
| `visual_skip_activity_hints` | 可无 | 这些 Activity 上不跑起点页视觉识别（广告页、活动页等） |
| `webview_accessibility` | 可无 | H5/WebView 页面必须 `True`（启动前确保 DOM 可 dump） |
| `coins_per_yuan` | 可无 | 金币→人民币汇率（正整数）；`None` 表示不参与收益统计 |
| `cli_arguments` / `cli_task_params` / `cli_interaction_params` / `cli_interaction_disable_dest` | 可无 | 见 §8.7 |

`AppProfile.__post_init__` 会校验：`coins_per_yuan` 必须是正整数；有 `cli_task_params` 必须有 `cli_arguments`；映射里的任务键必须存在、参数名必须是该任务构造参数；有互动参数必须有禁用选项。

### 8.4 模块与页面门面

契约正文见 [MODULE_ARCHITECTURE.md](../architecture/MODULE_ARCHITECTURE.md)（`detect` 只读、
`leave_step` 一步退出、页面门面 `*View`）。新应用只需确认下表——前两行是
`AppSession` / `Navigator` 强制校验的，后三行是最容易漏的差异：

| 点 | 约定 |
| --- | --- |
| 必需工厂 | `build_modules` / `build_overlays` / `build_views` / `detect_overlays`，缺一 `AppSession` 抛 `ValueError` |
| `home_module` 门面 | `build_views` 必须提供同 key 门面（就是 `ctx.center`），至少 `ensure()` 与 `scroll_to_top()`；起点页建议提供 `is_start_page()`；否则 `Navigator` 抛 `ValueError` |
| `detect` / `leave_step` | `detect` 只读、只用本应用 `spec` 常量，多模块命中按 `(score, priority)` 取最高，未命中回落 `unknown_module`；按返回会退出应用或无效的页面（任务中心、直播、广告视频流、首页）必须覆写 `leave_step` |
| 职责 | 页面级动作（查找任务行、点击、滚动、跳转）放门面；任务不直接 `device.launch` / `nav.restart`，也不写重启恢复循环 |

### 8.5 叠加控件

控件契约见 [MODULE_ARCHITECTURE.md](../architecture/MODULE_ARCHITECTURE.md)。新应用提供
`OverlayRegistry(device)`，Navigator 实际依赖的钩子如下：

| 钩子 | 约定 |
| --- | --- |
| `__getitem__(key)` | 按 `BaseOverlay.key` 取控件（`nav.overlay("countdown")`） |
| `dismiss_blocking(screen)` | 每轮导航前调用；返回 `True` 表示已关闭、应重抓快照 |
| `home_popups` | 起点页入口弹窗守卫：`detect(screen, visual=...)`，`visual=True` 允许截图识别 |
| `clear_home_popups(screen=..., incident=...)` | 清空并返回是否已无阻塞弹窗；旧命名 `task_center_popups` / `clear_task_center_popups` 仅兼容快手，新应用用通用命名 |

- `detect_overlays(screen) -> set[str]` 纯只读、只用本应用常量；复用已有键名
  （`countdown` / `progress_ring` / `close_button` / `reward_modal` 等），新键在注释写语义。
- 关闭策略：优先明确关闭控件；返回键可能直接退出页面时禁用；关闭后校验是否消失。

### 8.6 入口身份规则（TASK_TITLE_RULES）

- 在 `spec.py` 声明 `TASK_TITLE_RULES: {task_key: rule}`；字段：`titles`（精确标题）、`patterns`（标题正则，对归一化文本 `re.fullmatch`）、`fallback_pattern` / `fallback_requires_button`（兜底标题及必须配到同行按钮）、`button_patterns` / `description_patterns`（可选的行内容约束）。
- 归一化：NFKC + casefold + 去空白（`task_matching.normalize_match_text`）。
- 未知字段在导入时抛 `ValueError`；规则必须至少有 `titles`/`patterns` 或 `fallback_pattern`。
- 身份只由标题规则决定；按钮文案只用于状态与动作（§4.1）。
- 新应用照搬 `task_matching.py` 的编译/求值薄封装，规则本身全部写在 `spec.py`。

### 8.7 命令行参数

- `cli.py` 提供 `add_arguments(parser)` 与 `TASK_PARAM_CLI: {task_key: {构造参数名: argparse dest}}`。
- dest 带应用前缀（如 `hema_signin_attempts`），避免与其它应用/公共参数冲突。
- 校验（`AppProfile` 与 `build_parser()` 启动时执行）：映射引用的任务必须已注册、参数名必须是该任务构造参数、dest 必须是真实存在的 argparse 选项。
- 未映射的构造参数只能写在 `--config` 的 `[tasks.params]`；`--list-tasks` 会标为「仅配置」。
- 建议每个任务都在 `TASK_PARAM_CLI` 有键（可为空 dict）：`tests/test_cli.py` 对快手断言 `set(TASK_PARAM_CLI) == set(TASK_SPECS)`。
- 互动参数用 `cli_interaction_params` + `cli_interaction_disable_dest`（如 `--no-interact` 清零概率）。

### 8.8 新应用验收清单

- [ ] `python main.py --list-apps` 出现新应用（key / label / package）
- [ ] `python main.py --app <key> --list-tasks` 列出全部任务与参数
- [ ] `python -m unittest discover -s tests` 全绿
- [ ] 真机 `python main.py --app <key> --open-only` 能停在 `home_module`
- [ ] 真机 `python main.py --app <key> --inspect` / `--dump-ui <dir>` 页面识别正确
- [ ] `python main.py --device-apps` 显示安装状态与版本
- [ ] 每个任务真机至少跑通一次 `--tasks <task-key>`，结果与证据字段齐全
- [ ] README、本文 §7、CHANGELOG 已更新

## 9. 新增任务接入清单

### 9.1 接入步骤

1. 任务类：`coinpilot/apps/<key>/tasks/<name>.py`，继承 `BaseTask`（看视频类可继承应用 `VideoTaskBase`）；构造函数参数即配置参数，并存为同名属性。职责见 §1。
2. 注册 `TaskSpec`：`tasks/registry.py` 的 `TASK_SPECS` 增加一行（key、label、factory、aliases、resume_policy，以及按需的策略字段见 §9.4）。
3. 注册 `TaskDeclaration`：`tasks/declarations.py` 的 `TASK_DECLARATIONS` 增加一项（key/label/description/resume_policy/estimate_minutes/revision/params）。
4. 入口身份：`spec.py` 的 `TASK_TITLE_RULES` 增加该任务规则（§8.6）。
5. 命令行参数：需要 `--tasks` 模式调参时，在 `cli.py` 增加 `TASK_PARAM_CLI` 映射与 `add_arguments` 选项（§8.7）；快手必须补键。
6. 示例配置：`configs/all_tasks.toml` 增加 `[[tasks]]` 段（写全默认值）。
7. 测试：`tests/test_<task>.py` 按 §6；在本文 §7 对应应用的表里加一行（守卫测试会校验 §7 与注册表一致，漏加即失败）。
8. 文档：本文 §7 清单加行、README 增加任务章节、`python scripts/changelog.py add "..."` 追加 CHANGELOG。

### 9.2 命名与兼容规则

- 任务键 kebab-case，是作业文件、计划快照、控制面记录的外部引用，**发布后不可改名**；需要新叫法只能追加 `aliases`（别名也会进目录摘要，只增不改）。
- `label` 与界面标题一致，同时作为 `--tasks` 的可识别名称。
- 参数名是外部引用，不改名、不改变含义；行为/默认值/参数含义变化时 `revision += 1`，只改说明文字不增。
- 声明改动会改变 `build_catalog()["version"]`，见 §10.2。

### 9.3 声明与参数

字段定义、校验规则与完整性约束见 [TASK_CATALOG.md](TASK_CATALOG.md) §2–§4。
新增任务时最常踩的三条：

- 声明参数集合必须与构造函数签名完全一致，且每个参数存为同名实例属性
  （`tests/test_task_catalog.py` 会构造任务逐项比对默认值）；
- 修改行为、参数默认值或参数含义时 `revision += 1`；
- `auto_retry` 当前一律 `false`；声明与注册必须在同一 PR 完成，否则目录测试失败。

### 9.4 策略字段怎么选

| 字段 | 取值 | 何时用 |
| --- | --- | --- |
| `resume_policy` | `auto`（默认）/ `checkpoint` / `always` | `checkpoint`：断点续跑且 `is_done` 能只读确认今日已完成；`always`：每次必跑（看剧、余额读取） |
| `max_recoveries` | int / `None` | `None` 沿用 `[recovery].max_recoveries`；不可逆动作（报名/投币/领奖/领取）设 `0`，任务内部自带重启预算（如 `watch-drama`）也设 `0` |
| `restart_first` | bool，默认 `True` | 恢复时先重启应用 |
| `recover_on_failure` | bool，默认 `False` | 确定性失败不恢复 |
| `capture_policy` | `on_blocked`（默认）/ `always` / `never` | 证据随结果持久化的任务保持 `on_blocked`（仅 blocked/failed 采证） |
| `start_failure_policy` | `blocked`（默认）/ `unavailable` | `start()` 返回 `False` 的归一方向；只有「无法进入即不具备资格」才设 `unavailable` |

### 9.5 新任务验收清单

- [ ] `python -m unittest tests.test_<task>` 与全量 `python -m unittest discover -s tests` 通过
- [ ] `python main.py --app <key> --list-tasks` 能看到新任务与参数（命令行 / 仅配置）
- [ ] `python main.py --config configs/all_tasks.toml --dry-run` 通过参数校验
- [ ] 真机 `python main.py --app <key> --tasks <task-key>` 至少覆盖：完成、今日已完成、无入口（能构造的场景）
- [ ] `result.json` / 事故包中 `reason_code` 与 `evidence` 的 title/description/button/state 齐全

## 10. 协同开发与发布规则

### 10.1 PR 与评审

- 一个 PR 只做一件事：新增应用 / 新增任务 / 修复某任务的规则或流程。改动公共层（`coinpilot/tasks/`、`coinpilot/runtime/`、`navigator.py`、`recognizer.py`、`apps/base.py`、`apps/session.py`）单独提 PR，并跑全量测试。
- 应用隔离：`apps/<key>/` 不 import 其它应用的模块/常量；公共层不写应用分支（`if app.key == ...`）。
- 复用优先：公共交互/入口查找放应用 `tasks/base.py` 或 `modules/*View`，不要在多个任务里复制粘贴。
- 修改 `tasks/base.py` 等共用逻辑时，同应用下依赖它的任务全部跑测试。
- PR 描述贴 §8.8 / §9.5 勾选清单 + 真机验证记录（设备、分辨率、App 版本、日期）。

### 10.2 目录摘要与代理兼容

摘要计算与变更规则见 [TASK_CATALOG.md](TASK_CATALOG.md) §5–§6。发布时只需记住：

- 声明、别名、参数默认值/范围/说明、`revision` 任一变化都会改变
  `build_catalog()["version"]`；设备代理上报的 `catalog_version` 不一致时
  `compat.agent_compatible()` 判为不兼容，该代理的设备不派发作业；
- 因此合并任务声明改动后必须同步升级/重启设备代理，发布说明中注明兼容窗口；
- 只改文档不改声明，不会改变摘要。

### 10.3 测试与命令

- 全量：`python -m unittest discover -s tests`
- 单任务：`python -m unittest tests.test_<task>`
- 配置预检（不连设备）：`python main.py --config configs/all_tasks.toml --dry-run`
- 真机冒烟：`python main.py --config configs/smoke.toml`

### 10.4 文档与 CHANGELOG

- 新增/变更真机行为时同步更新：任务 docstring、本文 §7 表、README 对应任务章节；声明结构有变化时更新 `docs/standards/TASK_CATALOG.md`。
- 用户可见的能力新增/改进用 `python scripts/changelog.py add "..."` 追加到 `CHANGELOG.md`（面向使用者，不写内部重构/测试细节）。
