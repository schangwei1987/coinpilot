# 任务结果语义与返回值统一标准

> 状态：已定稿（2026-12-27）。适用所有任务（快手/河马），框架层已按本文件实现。

## 1. 最终归一结果（只有 4 个）

| 状态 | 含义 | 典型场景 |
| --- | --- | --- |
| **D** `done` | 完成条件已达成，**不论是不是本次达成** | 本次执行达成；`is_done=True`；`can_start/start/run` 检查确认今日已完成；断点已 done |
| **L** `limit` | 正常结束、无异常，但未达完成条件 | 配置/调试上限；无产出/无进度停止；兜底结束；**无完成条件的任务永远只能是 L** |
| **U** `unavailable` | 确定性无入口 / 无法进入 / 不具备参与资格 | 未找到任务入口、不在任务中心无法进入、不符合活动规则 |
| **F** `failed` | 确认失败、无法完成、恢复耗尽 | 规则失配、未定义按钮、不可重复动作结果未确认、环境缺依赖、用户中断、恢复耗尽 |

- **B `blocked` 是瞬态**：只用于触发框架恢复，不写入最终结果。恢复成功按后续执行结果（可能是 D / L / U / F）；恢复耗尽 → **F**（`failed.recovery_exhausted`，证据带 `cause_code`）。
- **`skipped` 取消**：断点已 done → D、断点 limit → L、重试耗尽 → F；不再作为步骤结果输出（仅兼容历史数据）。
- **用户中断**：最终记 F（`failed.interrupted`，reason「用户中断」），取消宽限内仍跳过收尾导航。
- `result.json` 的 `steps[].outcome` 只写 `done / limit / unavailable / failed`。

## 2. 原因码（`code` / `reason_code`）

`TaskResult.code` / `TaskError.code` 默认由状态推导；`code.split(".")[0] == status.value`。
落库：`result.json` 步骤字段 `reason_code`；控制面 `task_records.reason_code`（migration 12）。

| 前缀 | 原因码 |
| --- | --- |
| `done.*` | `done.completed`（本次达成）、`done.already_done`（检查已完成/断点已完成） |
| `limit.*` | `limit.incomplete`（未达完成条件：无产出停止、无可操作项、未领满等）、`limit.cap`（配置/调试上限）、`limit.fallback`（读不到进度按兜底结束） |
| `unavailable.*` | `unavailable.entry_missing`（无入口）、`unavailable.cannot_enter`（无法进入/开始条件不满足）、`unavailable.ineligible`（不符合参与资格）、`unavailable.generic` |
| `failed.*` | `failed.unsupported`（未定义按钮/动作）、`failed.rule_mismatch`（规则失配/多入口歧义）、`failed.side_effect_unconfirmed`（不可重复动作结果未确认）、`failed.env`（缺依赖）、`failed.recovery_exhausted`（瞬态恢复耗尽）、`failed.interrupted`（用户中断）、`failed.missing_result` / `failed.unknown`（结果文件缺失合成）、`failed.generic` |

## 3. 生命周期方法与返回约定

| 方法 | 约定 |
| --- | --- |
| `can_start(ctx)` | 只读检查。返回 `True/False`；也可返回 `TaskResult` 直接给出结果（已完成 → D、无待办 → L、无入口 → U）。`False` 默认归一为 U（`unavailable.cannot_enter`）。 |
| `start(ctx)` | 进入任务页。返回 `True` 进入 `run`；`False` 表示瞬态失败 → B（恢复耗尽 F）；可返回 `TaskResult`（已完成 → D 等）不进入 `run`；可抛 `TaskUnavailableError`（U）/ `TaskFailedError`（F）/ `TaskBlockedError`（B）。 |
| `run(ctx)` | 主体循环。返回 `TaskResult`（或 `TaskStatus`/`None→D`），也可抛 `TaskError`。瞬态返回 `TaskResult.blocked`；恢复耗尽统一归 F。 |
| `is_done(ctx)` | 断点续跑只读探测，三态：`True` → **D**（`done.already_done`，不进入 `start/run`，`entered=False`、无副作用标记）；`False/None` → 继续执行，后续按规则给出状态。仅 `resume_policy=auto` 调用。 |
| `finish(ctx)` | 收尾回起点页；可选重写。 |
| `recover(ctx, reason)` | 可选任务级自愈钩子；快手任务均未实现，走框架恢复阶梯。 |

- `L` **可重检**：断点状态为 `limit` 时下次执行会重新尝试（如 `checkin-phone` 下载体验子任务后续完成可转 D），不再把 L 当作已完成跳过。断点 `round_complete` 只把 D 视为终态完成。

## 4. 证据（evidence）约定

- 公共结构：`entry{title,description,button,state}`、`progress{done,total}`、`counters{rounds,videos,pages,books,episodes,dramas,watched_seconds,reentries,failures,dead_streak,idle,...}`。
- 业务字段保留顶层并被下游消费：`coin-balance` 的 `coins`/`source`（[store.py](../../coinpilot/control/store.py) 收益快照硬契约）、`coin-split` 的 `signed/signup_next/already_signed_up/skip_reason/target_amount/balance/submit_unconfirmed` 等。
- 恢复耗尽时结果证据追加 `cause_code`（原始瞬态 code）；采证现场保留原始证据。

## 5. 逐任务完成条件与归一

| 任务 | 完成条件 | D | L | U | F |
| --- | --- | --- | --- | --- | --- |
| `watch-video` | 无 | — | 连续无产出达上限；配置上限 | 无视频流/首页无法进入 | 恢复耗尽 |
| `watch-ad` | 任务行 X/Y 满 | X/Y 满（`is_done`/结束前核对） | 奖励低于阈值；广告组结束；入口消失；配置上限 | 入口缺失 | 恢复耗尽 |
| `watch-ad-video` | 进度 done≥total | 已达到总数 | 连续无进度；配置上限 | 入口缺失 | 恢复耗尽 |
| `watch-continuous-ad` | 无 | —（永不产生 D） | 今日任务已结束；没有下一条广告；配置/单次上限 | 入口缺失 | 恢复耗尽 |
| `watch-short-drama` | 红包变「查看收益」 | 查看收益；入口已完成 | 配置上限 | 入口缺失 | 恢复耗尽 |
| `watch-hot-drama` | 进度 X/Y 满 | 进度满；入口已满/行完成提示 | 配置上限 | 入口缺失 | 恢复耗尽 |
| `watch-live` | 直播挂件已完成 | 挂件已完成；任务行已完成 | 观看时长上限 | 入口缺失 | 恢复耗尽 |
| `watch-live-90s` | 本轮倒计时结束（剩余 ≤阈值 + 额外等待） | 挂件已完成；任务行已完成；入口消失 | 达到轮次上限（`limit.cap`）；全部轮次倒计时超时（`limit.fallback`） | 入口缺失 | 按钮未定义；行状态无法确认/进出直播间/回任务中心失败 + 恢复耗尽 |
| `checkin-phone` | 今日打卡 X/Y 满 | 进度满；入口页已完成 | 仅剩已跳过的下载体验；配置上限 | 入口缺失；不在任务中心 | 恢复耗尽 |
| `gold-challenge` | 当前环节/领奖/每日任务完成 | 入口 complete；环节已完成/暂无待领；领奖完成；每日打卡/今日任务完成 | — | 入口缺失；不符合参与规则 | 规则失配/未定义按钮/歧义/结果未确认/重复尝试/未进视频页/弹窗遮挡/恢复耗尽 |
| `lucky-draw` | 至少完成一次抽奖（获奖） | 本次抽奖成功；当日 `drawn>0` | 已助力/分享但无抽奖机会（等待好友助力） | 未找到聊天卡片/活动入口 | 配置无效；活动页状态无法识别；抽奖结果未确认 |
| `coin-split` | 今日签到完成（`signup_next=True` 含下期报名） | 签到+报名完成/已报名；`signup_next=False` 且签到完成/已打卡 | `signup_next=True` 但投币被跳过（档位不符/余额不足/浮层未弹/关闭） | 入口缺失 | 报名结果未确认；未确认是否已报名；缺 OCR；档位无；未定位立即投币；选中未确认 |
| `watch-novel` | 已读 ≥ 目标并领奖 | 今日阅读已完成 | 读不到进度按兜底结束；配置上限 | 入口缺失 | 恢复耗尽 |
| `search-coin` | 当日搜索次数完成 | 搜索任务已完成（含入口已完成） | 配置上限 | 入口缺失 | 恢复耗尽 |
| `claim-chest` | 当日领满 20 个宝箱 | 弹窗读到第N个且 N≥20；或持久化当日最大 N≥20；无弹窗且页面显示领满 | 未确认满 20（N<20 或无记录）；领取结束 | 不在任务中心/无法进入 | 领取/视频奖励未确认 + 恢复耗尽 |
| `meal-subsidy` | 早饭/午饭/晚饭/夜宵四时段全部已领 | 四时段状态全部 done | 无按钮但存在未领/未到时段；配置上限 | 入口缺失；不在任务中心 | 恢复耗尽 |
| `walk-coin` | 今日里程碑奖励全部领完 | 无领取按钮且无「再走/未达到」提示 | 仍有未达标/未领里程碑；配置上限 | 入口缺失；不在任务中心 | 恢复耗尽 |
| `continuous-signin` | 今日签到完成（含看视频） | 签到完成；看视频完成；今日已签到 | — | 入口缺失 | 按钮未定义；看视频按钮不可点击 |
| `open-xifan` | 看剧完成且行确认完成 | 看剧完成+确认；今日已完成 | — | 入口缺失 | 按钮未定义 |
| `open-app-8s` | 全部「打开xx8秒必得金币」任务行处理完 | 再次扫描无待执行行；只找到已完成行 | 达到 `max_rounds` 且仍有待执行行（`limit.cap`） | 入口缺失 | 按钮未定义；行状态无法确认/未跳转/拉回失败 + 恢复耗尽 |
| `coin-balance` | 读到余额 | 已读取余额 | — | 不在任务中心 | 未找到余额/进不去 + 恢复耗尽 |

### 特例说明

- **`claim-chest` 计数来源**：领取成功弹窗 `开宝箱奖励已到账` 解析 `今天共有(\d+)个宝箱可开启` 与 `content-desc` 的 `第N个`（红点/打开宝箱对应的当前序号）。按自然日持久化当日最大 N（`TaskContext.day_state`，路径 `state/day-state/<设备>/<应用>/<日期>.json`）。「明天领金币」汇总弹窗只代表今日不再有可领宝箱，不提供计数，不能单独作为 D 依据。
- **`meal-subsidy` / `walk-coin`**：无待办时按页面文案区分“已完成（D）”与“仍有未达/未领项（L）”。
- **`watch-continuous-ad`**：无完成目标，移除 `is_done` 的 X/Y 判断，所有正常结束均为 L。

## 6. 统计与展示

- Web 统计分类：`done` → 完成；`failed`/历史 `blocked`/`interrupted`/`unknown` → 失败；`limit`/`unavailable` → 无效类。
- 标签：`limit` =「部分完成」（语义仍是正常结束但未达完成条件），`unavailable` =「不可用」，`failed` =「失败」。
- 副作用标记：`may_have_side_effects = entered && outcome in (done, limit, blocked, failed, interrupted)`；`done.already_done` 因 `entered=False` 不标记。

## 7. 待做

- 新增任务返回值契约静态测试（AST 校验 `run()` 注解、`TaskResult` 原因码前缀、禁止裸 return）。
- 河马任务（hema）返回值已按本文件对齐（2026-12-29：已签到/已打卡/已领取统一归 DONE `done.already_done`；补齐 `unavailable.entry_missing`、`limit.cap`、`failed.env`、`failed.unsupported`、`failed.rule_mismatch` 等原因码与 `coin-balance` 标准证据字段）。
