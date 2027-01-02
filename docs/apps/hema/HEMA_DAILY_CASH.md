# 河马剧场「每天打卡白拿现金」任务（daily-cash）

> 实测日期：2027-01-02
> 设备：`192.168.0.202:5555`（PCT-AL10，Android 10，1080×2310，河马 3.17.0）
> 对照：`192.168.0.201:5555`（JER-AN20，1080×2340，河马 3.18.0，该账号福利中心没有此行）
> 入口：福利中心 →「每天打卡白拿现金」行 →「去领取」→ H5 活动页打卡

---

## 1. 范围

`daily-cash` 做：

- 在福利中心（`WelfareActivity`，河马起点页）找到「每天打卡白拿现金」行；
- 按钮为「去领取」时点击进入 `WebActivity` H5 打卡活动页；
- 完成今日打卡子任务（当前只有「每日签到」：点「去签到」）；
- 打卡成功浮层「今日打卡已完成」只点「取消」或右上角 X（不处理 5 秒后
  自动进入激励广告）；
- 福利中心行按钮已是完成类文案（打卡后变「明日再来」）→ 正常结束，不重复点击。

明确不做：

- 不点浮层里的「看视频最高再领 N积分」、不点「再看一个视频即可获得
  双倍金币」浮层的「领取」；
- 不点「更换好礼」「规则」、不领其它奖励、不进入外部应用。

---

## 2. 页面结构（2027-01-02 0.202 实测）

### 2.1 福利中心任务行

| 状态 | 标题 | 描述 | 按钮 |
|---|---|---|---|
| 待打卡 | `每天打卡白拿现金` | `再打卡29天拿走12元现金` | `去领取`（clickable） |
| 已打卡（重新进入福利中心后） | `每天打卡白拿现金` | `再打卡28天拿走12元现金` | `明日再来` |

- 行下方还有 3 个红包进度卡：`12元 / 40元 / 66元`（阶段奖励）。
- 标题规则只匹配前缀 `每天打卡白拿现金`；描述里的天数/金额是动态的。
- 2027-01-02 0.201（3.18.0）实测该账号福利中心没有这一行（任务不存在 →
  `unavailable.entry_missing`）。

### 2.2 H5 活动页（`WebActivity`）

待打卡页（`今日打卡任务 0/1`）：

```
完成30天打卡任务 白拿好礼
现金12元            已坚持1天            挑战进度3.33%距离拿奖还差29天
                                                   [12元 现金奖励] 更换好礼
今日打卡任务 0/1
  每日签到                 去签到
  点击按钮签到
阶段1
  1  2  3 ... 30
```

打卡后（`今日打卡任务 1/1`）：

- 子任务行变为 `每日签到` / `已完成今日签到` / `已完成`；
- 弹出「今日打卡已完成」浮层：

| 元素 | 文案 / 节点 | 说明 |
|---|---|---|
| 标题 | `今日打卡已完成` | 成功锚点 |
| 描述 | `再打卡28天可带走商品` | |
| 内容 | `累计打卡天数` / 当天累计天数 | |
| 按钮（陷阱） | `看视频最高再领1419积分`（clickable） | **绝不点击** |
| 倒计时 | `5s自动领积分 \| 取消` | 不处理 5 秒后自动进入激励广告 |
| 取消 | `取消`（clickable，bounds `[633,1596][717,1659]`） | 只点它 |
| 关闭 X | 匿名可点击 Image，bounds `[894,525][966,597]` | 兜底关闭 |

被自动带进激励广告（穿山甲 `TTRewardVideoActivity`）时：

- 顶部 `跳过`（可能是 `完成任务后获得奖励 | 跳过`）→ 挽留弹窗
  `再玩一会 / 奖励马上到手` + `继续试玩` / `残忍离开` → 只点「残忍离开」；
- 回活动页后可能再弹「再看一个视频即可获得 双倍 金币」浮层
  （`2s自动领金币 | 取消`），只点「取消」。

无障碍树说明：活动页是 H5/WebView，**所有文本节点 `clickable=false`**，
子任务按钮按 bounds 中心点击（`去签到` 中心 `(912, 861)`）。

---

## 3. 状态判定

**福利中心行**（`welfare.daily_cash_row_state`）

| 观察 | 状态 |
|---|---|
| 行按钮命中 `去领取 / 去打卡` | pending |
| 行按钮命中 `已打卡 / 已领取 / 已完成 / 明日再来 / 明天再来 / 明日可领` | done |
| 行按钮不在任何白名单 | unsupported（`failed.unsupported`，不点击） |

**活动页**（`welfare.daily_cash_page_state`）

| 观察 | 状态 |
|---|---|
| 不在 `WebActivity` 或缺页面锚点（`今日打卡任务` / `完成30天打卡任务`） | unknown |
| 进度 `今日打卡任务 X/Y` 且 X ≥ Y | done |
| 存在待完成子任务（按钮命中 `去签到 / 去打卡 / 去完成 / 去观看 / 去看看 / 去领取`） | pending |
| 有子任务行但按钮不在白名单 | unsupported（`failed.unsupported`） |
| 有页面锚点但进度/子任务还没渲染出来 | unknown（等待超时 → `failed.rule_mismatch`） |

子任务行解析（`welfare.daily_cash_subtasks`）：子任务区位于进度行与日历
「阶段N」之间；右侧半屏文案节点是按钮，同一行左侧最上方文案是标题，
标题下方左对齐文案是提示（如「点击按钮签到」）。

---

## 4. 任务流程（对齐快手 `checkin-phone`）

1. 福利中心定位入口（`WelfareTaskLocator`，定位/点击期间切 `adb_dump_mode`）；
2. 行 pending → 点「去领取」→ 等 `WebActivity` 活动页（`page_timeout`）；
3. 子任务循环（`_run_subtasks`）：
   - 进度满 → 关浮层 → `done.completed`；
   - 取待完成子任务，按标题分流 `_run_pending`（当前只有「每日签到」走
     默认分支：点按钮 → 等该行变已完成或进度满 → 关浮层）；
   - 后续新增看视频/看广告/下载等跳转子任务时，按标题关键字加 handler；
     只是点一下完成的继续走默认分支；
   - 子任务 `max_attempts` 次未完成 → `blocked`；`max_rounds` 调试上限 → `limit.cap`；
4. 浮层关闭（`_close_modals`）：短轮询（`poll_interval=0.3s`）→ 只点
   「取消」/ 匿名 X；若已被带进广告 → `_escape_ad`（跳过 → 残忍离开等
   放弃类控件，复用 `modules/ad.py`），返回后继续关双倍浮层；
5. 收尾：关残留浮层 → 按返回回福利中心 → `super().finish()`。

---

## 5. 结果语义

| 场景 | 结果 / code |
|---|---|
| 子任务完成、进度 1/1 | `done.completed`（「今日打卡已完成」） |
| 行按钮已是完成类（如「明日再来」）/ 活动页已 1/1 | `done.already_done`（「今日已打卡」） |
| 扫描到底无该行（含账号/版本没有此任务） | `unavailable.entry_missing` |
| 入口按钮不在白名单 | `failed.unsupported` |
| 子任务按钮不在白名单 | `failed.unsupported` |
| 活动页打开但识别不到进度/子任务 | `failed.rule_mismatch` |
| 进不去/离开福利中心、活动页未出现、子任务多次未完成、无法关浮层/退出广告 | `blocked`（框架恢复） |
| 调试上限 `max_rounds` | `limit.cap` |

---

## 6. 实现位置

| 层 | 文件 |
|---|---|
| 任务 | `coinpilot/apps/hema/tasks/daily_cash.py`（`DailyCashTask`） |
| 任务共用逻辑 | `coinpilot/apps/hema/tasks/base.py`（`adb_dump_mode`、证据、`can_start_from_home`、`welfare_view`） |
| 页面模块 | `coinpilot/apps/hema/modules/welfare.py`（行状态、活动页解析、子任务行、浮层判断） |
| 任务注册 | `coinpilot/apps/hema/tasks/registry.py`（键 `daily-cash`，别名 `daily_cash` / `每天打卡` 等） |
| 参数声明 / CLI | `coinpilot/apps/hema/tasks/declarations.py`、`coinpilot/apps/hema/cli.py` |
| 常量 / 标题规则 | `coinpilot/apps/hema/spec.py`（`DAILY_CASH_*`、`TASK_TITLE_RULES["daily-cash"]`） |
| 配置 | `configs/all_tasks.toml`、`configs/daily.toml`（`hema-daily-cash`） |
| 单测 | `tests/test_hema_daily_cash.py`（38 条） |

---

## 7. 运行与参数

```bash
# 只跑每天打卡白拿现金
python main.py -s 192.168.0.202:5555 --app hema --tasks daily-cash

# 每日任务合集
python main.py -s 192.168.0.202:5555 --config configs/daily.toml --only-apps hema
```

| 参数 | 默认 | 说明 |
|---|---|---|
| `enter_timeout` | 8s | 进入福利中心的等待 |
| `page_timeout` | 8s | 点击「去领取」后等待活动页 |
| `action_timeout` | 6s | 点击打卡子任务后等待该行变成已完成 |
| `close_timeout` | 2s | 点「取消」/X 后等待浮层消失 |
| `poll_interval` | 0.3s | 活动页/浮层/子任务状态轮询间隔（浮层自动进广告需尽快点取消） |
| `max_attempts` | 2 | 单个子任务最多尝试次数 |
| `max_rounds` | 0 | 调试：最多子任务轮次（0 = 不限） |
| `max_scrolls` | 30 | 查找入口时最多回顶/扫描滑动次数 |
| `scroll_interval` | 0.8s | 扫描每次滑动后的等待 |

---

## 8. 真机验证记录（2027-01-02）

- **202（3.17.0，1080×2310）**：手工采证完整流程——点「去领取」→ `WebActivity`
  活动页「今日打卡任务 0/1」→ 点「去签到」→ 进度 1/1、行变「已完成」、
  弹「今日打卡已完成」浮层；未点「取消」5 秒后自动进穿山甲激励视频
  （跳过 → 残忍离开）并弹出「双倍金币」浮层（取消）；返回福利中心后行按钮
  变「明日再来」。
- **202 任务实跑**：`--tasks daily-cash` → 找到「每天打卡白拿现金」行按钮
  「明日再来」→ `done.already_done`（「今日已打卡」）。
- **201（3.18.0，1080×2340）**：福利中心列表无此行（该账号/版本没有该任务）→
  扫描 6 屏到底 → `unavailable.entry_missing`。
- 待次日复验：202 上从 `pending` 到 `done.completed` 的整条任务实跑
  （代码路径已由单测覆盖；手工步骤已实测通过）。
