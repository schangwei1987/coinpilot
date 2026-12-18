# 河马剧场「平分金币」任务（split-coin）

> 实测日期：2026-12-18  
> 设备：`192.168.43.1:5555`，1080×2340  
> 应用：河马剧场 `com.dz.hmjc`  
> 入口：福利中心 →「平分金币」行 →「去打卡」→ H5 活动页打卡

---

## 1. 范围

`split-coin` 只做：

- 在福利中心（`WelfareActivity`，河马起点页）找到「平分金币 N亿」行；
- 按钮为「去打卡」时点击进入 `WebActivity` H5 活动页，点击居中打卡按钮；
- 出现「已完成今日打卡」浮层即视为成功，点右上角匿名 X 关闭；
- 福利中心行按钮已是「已打卡」，或活动页已显示「明天再来」→ 正常结束，
  不记异常；
- 今日已打卡后返回福利中心，该行不会立即刷新（仍可能显示旧「去打卡」），
  再次执行会进入活动页识别「明天再来」并返回 `unavailable`。

明确不做：

- 不点浮层里的「看视频最高再领 N 金币」；
- 不点活动页底部「开启活动提醒」、不点「规则」；
- 不领取其它任务奖励、不进入广告或外部应用。

---

## 2. 页面结构（43.1 实测）

### 2.1 福利中心任务行

| 状态 | 标题 | 描述 | 按钮 |
|---|---|---|---|
| 待打卡 | `平分金币 66亿` | `再打卡5天可获平分资格` | `去打卡`（clickable） |
| 已打卡（重新进入福利中心后刷新） | `平分金币 66亿` | `再打卡4天可获平分资格` | `已打卡`（clickable） |

- 标题金额（`66亿`）为动态奖池，规则只匹配前缀 `平分金币`。
- 待打卡时任务行位于列表中段；打卡完成后会出现在列表底部（已完成区）。
- 离屏 H5 节点在 adb dump 中 bounds 为 `[0,0][0,0]`，滚入视口后才有真实 bounds。

### 2.2 H5 活动页（`WebActivity`）

待打卡页：

```
连续打卡7天
平分66亿金币
12.23准时开奖
[  空白红色胶囊按钮  ]   ← clickable TextView，bounds [246,1428][834,1596]
再连续打卡5天，获得平分资格
本轮已有51.5万人打卡，可平分10金币
12.16 第一天 / 12.17 第二天 / 12.18 第三天 / ...
开启活动提醒              ← 底部 clickable View，不点击
```

- 待打卡按钮的 `text` 为空（截图上也是空白），不能靠文案识别；按几何定位：
  clickable `TextView`、宽度 ≥ 45% 屏宽、高度 ≥ 3% 屏高、中心 y 在 40%~80%
  屏高；文案非空时只接受「立即打卡 / 去打卡 / 打卡」。
- 显式排除「看视频最高再领」「开启活动提醒」「明天再来」「返回」「规则」。

点击打卡后弹出浮层：

| 内容 | 说明 |
|---|---|
| `已完成今日打卡` | 成功锚点 |
| `已有51.5万人打卡，预计可平分10金币` | 活动进度 |
| 右上角匿名 `Image`，bounds `[894,744][966,816]` | 关闭 X（与签到浮层同几何） |
| `看视频最高再领 2664 金币` | **绝不点击** |

打卡成功后背景按钮变为 `明天再来`，描述变为 `再连续打卡4天，获得平分资格`；
重新进入活动页也是 `明天再来` 状态。

---

## 3. 状态判定

**福利中心行**（`welfare.split_coin_row_state`）

| 观察 | 状态 |
|---|---|
| 行按钮命中 `^去打卡$` | pending |
| 行存在但按钮不是「去打卡」（如「已打卡」） | done |
| 当前屏没看到行 | unknown，由任务扫描全列表 |

**活动页**（`welfare.split_coin_page_state`）

| 观察 | 状态 |
|---|---|
| 不在 `WebActivity` 或缺少页面锚点（`连续打卡7天` / `准时开奖`） | unknown |
| 可见 `明天再来` | done |
| 命中居中大号打卡按钮 | pending |
| 出现 `已完成今日打卡` | 成功浮层（`split_coin_modal_open`） |

---

## 4. 实现位置

| 层 | 文件 |
|---|---|
| 任务 | `coinpilot/apps/hema/tasks/split_coin.py`（`SplitCoinTask`） |
| 任务共用逻辑 | `coinpilot/apps/hema/tasks/base.py`（证据、`can_start_from_home`、`welfare_view`） |
| 页面模块 / 门面 | `coinpilot/apps/hema/modules/welfare.py`（活动页识别、按钮定位、浮层判断、通用 `find_modal_close`） |
| 统一定位器 | `coinpilot/apps/hema/modules/welfare_locator.py`（`is_at_bottom` 只看可见节点） |
| 任务注册 | `coinpilot/apps/hema/tasks/registry.py`（键 `split-coin`，别名 `pingfen` / `平分金币` 等） |
| 参数声明 / CLI | `coinpilot/apps/hema/tasks/declarations.py`、`coinpilot/apps/hema/cli.py` |
| 常量 / 标题规则 | `coinpilot/apps/hema/spec.py`（`SPLIT_COIN_*`、`TASK_TITLE_RULES["split-coin"]`） |
| 配置 | `configs/daily.toml`（`hema-split-coin`，位于今日签到与看剧之间） |
| 设备层兜底 | `coinpilot/device.py`（`adb_dump_mode()`，见 §6） |

`daily-signin` 的浮层关闭改为复用 `find_modal_close` / `WelfareView.close_modal(is_open=...)`，
行为与测试保持不变。

---

## 5. 运行

```bash
# 只跑平分金币
python main.py -s 192.168.43.1:5555 --app hema --tasks split-coin

# 今日签到 + 平分金币 + 看剧
python main.py -s 192.168.43.1:5555 --config configs/daily.toml --only-apps hema
```

可调参数：

| 参数 | 默认 | 说明 |
|---|---|---|
| `enter_timeout` | 8s | 进入福利中心的等待 |
| `page_timeout` | 8s | 点击「去打卡」后等待活动页 |
| `confirm_timeout` | 6s | 点击打卡按钮后等待成功浮层/「明天再来」 |
| `close_timeout` | 3s | 关闭成功浮层 |
| `max_attempts` | 2 | 整个流程最多尝试次数 |
| `max_scrolls` | 30 | 查找任务入口时回顶/扫描滑动上限 |
| `scroll_interval` | 0.8s | 扫描每次滑动后的等待 |

---

## 6. 真机问题与处理：u2 长 H5 列表丢节点

43.1 实测：uiautomator2 的常驻 `UiAutomation` 在福利中心 H5 列表滚动约 3 屏后
会整体丢失 WebView 子节点（`dumpWindowHierarchy` 只剩原生标题/余额/宝箱），
导致「平分金币」等中下部任务行完全不可见；同时它也会阻止 adb
`uiautomator dump` 启动（进程被 `Killed`）。

处理：

- `Device.adb_dump_mode()`：临时停掉 u2 服务（`stop_uiautomator`），期间
  `dump / app_current / window_size / screenshot / press_back` 自动回退到 adb
  实现，`uiautomator dump` 能返回完整 H5 DOM 与当前可见节点的真实 bounds；
  退出时恢复 u2（失败则保持 adb 后端）。
- `SplitCoinTask` 在福利中心定位入口 + 点击「去打卡」期间使用该模式；
  进入 `WebActivity` 活动页后恢复 u2 快照（u2 在单屏活动页可正常读取）。
- `WelfareTaskLocator.is_at_bottom` 改为只认可见面节点（`area > 0`）的
  「活动规则 / 如有疑问」：adb dump 会带出离屏 DOM 节点（bounds 0,0），
  不修正会在页面顶部就误判到底。

---

## 7. 测试记录

单测：`tests/test_hema_split_coin.py`（30 项）覆盖标题规则、行解析与状态、
活动页状态（空白按钮 / 带文案按钮 / 明天再来 / 浮层）、按钮排除视频与提醒、
匿名 X 关闭、任务成功 / 已打卡 / 页面幂等 / 未找到 / 不可读屏 / 重试 / 超时 /
无法识别按钮、参数与注册。

真机（43.1，2026-12-18）：

| 场景 | 结果 |
|---|---|
| 调研阶段手动点「去打卡」→ 空白按钮 → 弹「已完成今日打卡」 | 成功；余额/进度变为「再连续打卡4天」 |
| 重新进入福利中心 | 行变为「再打卡4天…」+「已打卡」 |
| `--tasks split-coin`（当日已打卡） | 扫描定位到行 → 识别「已打卡」→ `unavailable`，原因「今日已打卡」，未点击 |
| 待打卡全流程 | 当日已打卡未能真机复验；单测覆盖，次日补验 |
