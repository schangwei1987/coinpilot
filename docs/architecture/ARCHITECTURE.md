# 架构设计：coinpilot（当前接入快手极速版）

> **2026-12 应用边界**：顶层包已改名为 `coinpilot`，新增
> `coinpilot/apps/`（`AppProfile` / `AppSession` / 应用注册表）。
> 当前注册快手档案 `kuaishou` 与河马剧场 `hema`（实验性看剧任务）；`daily.toml` 的 `version = 2`
> 已支持 `app` / `default_app` / `app_grouping` / `app_switch_interval`，
> 为后续接入更多应用预留。详见 `coinpilot/apps/base.py` 与
> `configs/daily.toml` 的注释。
>
> **2026-12 P2 断点续跑**：`daily.toml` 支持 `[resume]` / `[logging]`
> 和任务 `id`；状态文件为
> `state/<设备>/<state_key>/<YYYY-MM-DD>.json`，按任务级别跳过/重做，
> 提供 `--status` 与 `--fresh`。实现见 `coinpilot/runtime/checkpoint.py`。
>
> **2026-12 P3 多设备**：新增 `coinpilot/fleet.py`（supervisor）与
> `coinpilot/worker.py`（单设备进程）；`configs/devices.toml` 支持
> 无线预连接、`apps` 过滤、`start_delay`；多设备默认同步启动，
> 日志/状态/设备锁按设备隔离。详见 README「多设备运行」。
>
> **2026-12 P4 卡死恢复**：新增 `coinpilot/runtime/recovery.py`
> （TaskExecutor + 恢复阶梯）；Device 操作刷新 Watchdog；任务卡死/异常时
> 采集截图 + UI dump + 日志尾部到 `debug/incidents/`；配置见 `[recovery]`。
>
> **2026-12 P6 文档与真机回归**：完整分层、断点、多设备、恢复和日志见
> 本文 §18；2026-12-11 真机结果见 [REGRESSION.md](../archive/REGRESSION.md)。
>
> **2026-12 应用代码隔离**：快手业务实现已归入
> `coinpilot/apps/kuaishou/`，包括 `spec.py`、`vision.py`、`modules/`、
> `overlays/` 与 `tasks/`。公共调度、设备、Screen、时间/等待工具、
> 基类契约、TaskSpec、模块识别内核和调度仍由应用共享；模块 ID 定义在
> 应用包内（快手为 `apps/kuaishou/modules/ids.py`），默认起始模块由
> `AppProfile` 提供。快手业务实现只通过 `apps/kuaishou/` 访问；
> 设备与导航默认值位于 `runtime_defaults.py`，公共识别器位于
> `runtime/recognizer.py`。旧的顶层业务兼容模块已移除；新增应用应直接使用
> 自己的档案和实现，避免依赖快手默认行为。
>
> **2026-11 真机更新**：日常任务新增独立任务「连续刷广告得金币」
> （任务键 `watch-continuous-ad`），与本文的「刷广告视频赚金币」是两个不同的任务。
> 新形态、入口条件、关闭流程与真机实测见
> [MODULE_ARCHITECTURE.md](MODULE_ARCHITECTURE.md) §14。
>
> 新增组合任务「连续打卡白拿新款手机」（任务键 `checkin-phone`）：
> 匹配任务中心标题并点击任务行标题 → 打卡 H5 活动页，当前实现「每日签到」子任务，
> 见本文 §16。**2026-12 起任务行改名为「连续打卡 白拿好礼」，按钮变为
> 「去打卡」**；任务键别名新增「连续打卡 白拿好礼」，入口查找兼容新旧两套文案。
>
> 新增基础模块「小说」与任务「看小说领金币」（任务键 `watch-novel`）：
> 任务中心 →「领福利」→ 小说频道 → 最近阅读/推荐小说 → 阅读页，
> 每 5~10 秒翻一页并监测金币进度，见本文 §17。
>
> Phase 2 已完成：页面退出统一由 `Navigator` + 各模块 `leave_step()` 负责，
> 关闭按钮收敛为 `overlays/close_button.py` 的候选链；任务层不再直接按返回键。
> Phase 3 已完成：`pages.py` 已拆分并删除，页面能力进 `modules/*View`、
> 控件进 `overlays/`；`TaskContext` 核心依赖为 `device + nav + center`
> （2026-12 升级后增加 `app/session/watchdog/incident/recovery`）。
> 详见同文档 §9 Phase 2/3 与 §14.4/§14.5。

## 1. 背景与约束

### 1.1 业务目标

把应用各自的 **home 起点页**作为统一起点（快手极速版：「去赚钱」页；
河马剧场：福利中心 `WelfareActivity`，由应用档案的 `home_module` 指定）：

1. 所有任务从起点页开始；
2. 每个小任务有**开始条件**和**结束条件**；
3. 开始条件满足 → 执行小任务；结束条件满足 → 退出任务，回到起点页。

> 离开起点页到其它模块时，`Navigator` 委托 home 模块的 `leave_step`：
> 快手任务中心返回 `False`（再按返回会退出应用）；河马福利中心按一次返回
> 回到看剧页。起点页入口弹窗钩子优先使用 `clear_home_popups` / `home_popups`，
> 兼容快手的 `clear_task_center_popups` / `task_center_popups`。

第一个小任务：连续看视频。

- **开始条件**：当前页面有底部导航即可；直接点击底部「首页」标签进入视频流，
  不再经过任务中心的「领金币 / 去看视频」入口。
- **消费判定**：小任务页左上角有红包进度环；每 5 秒采样一次角度，
  相邻两次角度差小于阈值（默认 1°）→ 当前视频无产出 → 上滑下一个；
  当前页面没有进度条时也直接记无产出并切下一个。
- **结束条件**：连续 5 个视频都没有产生进度（不产生金币）→ 结束任务。

第二个小任务：看广告得金币（任务中心「日常任务」列表）。

- **开始条件**：任务中心按标题匹配「看广告得金币」行，点击标题区域进入；
  右侧「领福利」文案作为任务行状态信息，
  进入奖励视频页（`AwardVideoPlayActivity`）。
- **成功判定**：左上角 `video_countdown` 文案从「Xs后可领取XXX金币」
  变成「已成功领取XXX金币」；每 5 秒读取一次。
- **无效广告**：进入后抓不到有效倒计时（广告没加载出来）→ 立即退出，
  有弹窗就点 X，回到任务中心继续领福利。
- **收尾**：按返回键 → 「再看1个」弹窗点 X（`content-desc=close_view`）→ 回任务中心。
- **结束条件**：「领福利」入口消失（当日次数用尽）或连续 5 次没抓到有效广告。

第三个小任务：刷广告视频赚金币（日常任务第二行）。

- **开始条件**：「刷广告视频赚金币」行的「领福利」可点击；点击进入
  `PhotoDetailActivity` 广告视频流。
- **消费判定**：左上角进度环，每 5 秒测一次圆弧角度；Δ 小于阈值（默认 1°）→
  当前广告视频无进度 → 上滑下一个。页面没有进度条时同样记无进度并切下一个；
  视频自动切换导致进度环重置时按负 Δ 处理。
- **结束条件**：左上角 `X/Y` 计数达到总数（如 50/50，完成任务）；
  连续 5 个视频无进度作为安全阀。

第四个小任务：领取宝箱（任务中心右侧浮动挂件）。

- **开始条件**：宝箱挂件可领取，或存在冷却倒计时。
- **领取**：若出现奖励选择框，选择右侧「看视频领更多」/「再看…视频」高奖励项；
  进入 HomeActivity 视频流后跟随右侧挂件 `pendant_task_status` 的 `mm:ss`
  倒计时，停滞时上滑，结束后点「已完成」回任务中心，再次点宝箱直接领取。
- **冷却**：每 60 秒检查一次，直到没有可领取宝箱和倒计时才结束。
- **关闭弹窗**：点右上角 X（不能用返回键，会退出任务中心）。

### 1.2 关键约束：页面是自绘 WebView

任务中心和看视频页的核心内容**不进入 Android 无障碍树**：

- `uiautomator dump` 只能拿到底部导航（首页/朋友/去赚钱/我）和红包装饰的
  `content-desc="tk_uge_red_packet"`；
- 「连续看视频 7 天 14.13 元必到账」「领金币」「去看视频」等文字一律拿不到；
- WebView 由快手自研内核 `com.kuaishou.webkit.WebView` 渲染，未开启远程调试端口。

例外：任务中心下半部分的**「日常任务」列表**（`看广告得金币`、`刷广告视频赚金币`、
`领福利` 等）实测会进入无障碍树，并且带可用的 `text` / `clickable` / `bounds`。
因此看广告任务直接按文本定位，不需要视觉识别；只有顶部的「连续看视频」区块
仍然是自绘的，需要颜色/几何识别。

任务中心行统一解析为 `TaskEntry`：固定显示名、原始标题、按钮文案、描述、
标题/按钮 bounds 和按钮可点击状态。每个任务的标题匹配规则以声明式配置放在
`spec.py` 对应任务配置节的 `*_TASK_TITLE_RULE` / 汇总表 `TASK_TITLE_RULES`
（标题原文、正则、兜底条件、可选按钮/描述约束），`task_matching.py` 只负责
编译和执行匹配。默认只用任务标题规则匹配；按钮和描述仅在任务规则明确要求时
参与匹配，通常作为状态信息交给任务自身处理。点击入口使用标题区域；匹配结果
通过 `TaskContext.task_entry` 提供给任务生命周期。看视频任务和宝箱挂件不是
任务中心任务行，仍由各自入口识别逻辑处理。

因此**不能靠控件文字定位**。本框架的取舍是：

- **不引入 OCR**（模型体积大、每帧耗时高、需要额外安装）；
- 用**截图 + 颜色/几何特征**定位三个关键目标：起点页操作按钮、奖励弹窗按钮、红包进度环；
- 仅保留少量无障碍信息做**页面状态判断**（是否在看视频页、底部标签位置）。

## 2. 总体架构

> 下图是 Phase 3 之前的历史调用链；当前完整分层（应用层 / 运行时 /
> 多设备 / 断点 / 恢复）见本文 §18。

```
main.py
      │
      ▼
coinpilot/cli.py ────────── 解析参数、组装对象
      │
      ▼
coinpilot/orchestrator.py → runner.py  调度：起点页 → 任务列表 → 回到起点
      │
      ├──────────────► coinpilot/apps/kuaishou/modules/      页面模块 + 页面门面
      │                 task_center.py          任务中心（起点页）
      │                 video_feed.py           看视频页
      │                 ad_video.py             广告页
      │                      │
      │                      ▼
      │                 coinpilot/apps/kuaishou/overlays/     倒计时 / 进度环 / 关闭按钮 / 宝箱
      │                 coinpilot/apps/kuaishou/vision.py     截图视觉识别（纯 Pillow）
      │
      ├──────────────► coinpilot/apps/kuaishou/tasks/
      │                 base.py        BaseTask / TaskContext
      │                 watch_video.py WatchVideoTask
      │
      └──────────────► coinpilot/device.py
                        uiautomator2 / adb 双后端
                              │
                              ▼
                           Android 手机
```

### 2.1 模块职责

| 模块 | 职责 | 不做什么 |
|---|---|---|
| `device.py` / `screen.py` | 设备操作与应用无关的屏幕快照 | 不包含应用业务逻辑 |
| `runtime/recognizer.py` | 通用识别调度；具体模块与 Overlay 检测由应用注入 | 不包含快手识别规则 |
| `apps/<app>/vision.py` | 应用自己的截图识别 | 不操作设备、不读无障碍 |
| `apps/<app>/modules/` | 应用页面识别与页面级动作；公共契约位于 `modules/base.py` | 不实现具体任务算法 |
| `apps/<app>/overlays/` | 应用叠加控件；公共契约位于 `overlays/base.py` | 不做页面导航 |
| `apps/kuaishou/interact.py` | 快手视频流随机互动 | 不属于公共运行时 |
| `tasks/base.py` | 应用无关的任务生命周期契约 | 不包含具体任务 |
| `apps/<app>/tasks/` | 应用任务实现与该应用的任务注册表 | 不负责公共调度 |
| `tasks/spec.py` | 应用无关的 `TaskSpec` 与参数校验 | 不维护某个应用的任务清单 |
| `tasks/registry.py` | 使用调用方提供的 specs 解析别名/任务列表并构造任务 | 不定义应用任务 |
| `apps/<app>/cli.py` | 应用专属命令行参数及其到任务参数的映射 | 不实现公共 CLI 流程 |
| `runtime_defaults.py` | 设备与导航共享默认值 | 不存放应用 UI 锚点 |
| `plan.py` | 编排配置加载（.toml/.json）、随机参数表达式、校验 | 不操作设备 |
| `orchestrator.py` | 按配置逐项执行、应用分组、多轮循环、断点感知 | 不关心具体任务细节 |
| `runner.py` | 按顺序执行任务，失败隔离，保证回到起点 | 不关心具体任务细节 |
| `apps/kuaishou/spec.py` | 快手常量、UI 锚点与任务默认参数 | — |

## 3. 任务生命周期

```python
class BaseTask(ABC):
    name: str

    def can_start(self, ctx) -> bool:   # 开始条件：只检查，不改状态
    def start(self, ctx) -> bool:       # 执行开始动作，确认进入任务页面
    def run(self, ctx) -> None:         # 任务主体，内部按结束条件 return
    def finish(self, ctx) -> None:      # 收尾，默认回到起点页
```

`TaskContext` 持有 `device`、`nav`、`center`、`app`、`session`，
以及运行时注入的 `watchdog`、`incident`、`recovery`；任务通过它访问设备与页面。
任务选择在 `cli.py` 完成：`--tasks` 接受 `watch-video` / `watch-ad` /
`watch-ad-video` / `watch-continuous-ad` / `watch-short-drama` /
`watch-hot-drama` / `checkin-phone` / `watch-novel` / `claim-chest` / `all`
（也接受中文名），按给定顺序构造任务列表后交给 `TaskRunner`。

Runner 的执行时序：

```
ensure(起点页)
for task in tasks:
    if not task.can_start(ctx):  跳过
    if not task.start(ctx):      记录失败，回起点，继续下一个
    try:
        task.run(ctx)            结束条件满足后 return
    finally:
        task.finish(ctx)         无论成功/异常，都回到起点页
```

失败隔离：单个任务异常不会中断后续任务；`finish` 在 `finally` 中执行。

### 3.1 任务编排：`--config`

命令行 `--tasks` 适合临时选择任务；需要「固定顺序 + 随机数量 + 多轮循环」时用
`--config FILE`（`.toml` / `.json`）。两者二选一，配置示例见 `configs/daily.toml`。

```
cli.py
  └─ plan.load_plan(path)          校验任务键/参数名/表达式
       └─ PlanRunner(ctx, plan)    orchestrator.py
            for 每轮:
                重新解析参数（随机表达式重新抽样）→ build_task()
                TaskRunner(..., between_tasks=随机任务间隔).run()
                随机轮次间隔
```

要点：

- **参数白名单**由 `tasks/spec.py` 从任务构造函数签名自动推导，
  配置文件写错参数名在连接设备前就报错；
- `--tasks` 模式的应用专属参数由对应应用档案提供给公共 CLI；`--list-tasks`
  与任务构造共用该应用的映射，未列入的
  构造参数（如 `round_delay_min`）只能在 `--config` 的 `[tasks.params]`
  中设置；
- **随机表达式**（`random(10,20)` / `choice(...)` / `{random=[10,20]}`）
  在每轮开始时重新抽样，因此每轮数量不同；实现集中在 `plan.resolve_value()`；
- `rounds = 0` 表示无限循环；某轮未能回到起点页时停止后续轮次，避免空转；
- `--dry-run` 只加载配置并打印抽样结果，不连接设备；
- 新增任务只需实现任务类并在 `TASK_SPECS` 注册一行，配置即可使用其全部构造参数。

## 4. 看视频任务入口

看视频任务不再经过任务中心，直接点底部「首页」进入视频流：

```
can_start:
    已在视频流 → 可以开始
    当前页面有可点击的底部「首页」标签 → 可以开始

start:
    VideoFeedView.enter_from_home_tab()
        点击底部「首页」→ 等待识别到视频流（FEED_TIMEOUT）
    进入后检查红包挂件 → 缺失则走 _recover_widget()
```

底部标签通过无障碍树的 content-desc（`首页`）定位，不需要视觉识别。
任务中心仍然作为快手其它任务的起点，由 `TaskRunner` 在每轮任务前 `ensure()`；
其它应用由各自的 `home_module` 决定起点页（如河马剧场的福利中心）。

### 4.1 `ensure()`：把任意页面拉回起点

```
ensure(timeout=25s, restarts=2):
    导航一次（超时 25s）：
        若快手不在前台 → 启动应用
        若视觉上找到区块操作按钮 → 已在起点页，返回
        若在看视频页 → 点底部「去赚钱」；没有标签则返回键
        若存在底部「去赚钱」标签 → 点击
        否则 → 返回键（处理我的收益、金币商城等页面）
        最后一次尝试：页面下拉回顶再找锚点
    导航失败 → 重启应用（restart_app + 再导航），最多 restarts 次
```

页面导航和「重启应用」是两个基础函数，其他任务统一复用：

| 基础函数 | 位置 | 作用 |
|---|---|---|
| `Navigator.ensure()` | navigator.py | 任意页面 → 目标模块（默认任务中心）；导航失败自动重启兜底 |
| `Navigator.restart()` | navigator.py | 强制重启应用 → 回到目标模块（挂件缺失、直播广告退不出去时共用） |
| `AppSession.ensure_home()` / `restart()` | apps/session.py | 以应用为单位的起点页对齐/重启 |
| `Device.swipe_up()` | device.py | 随机起点/时长的上滑，切换下一个视频 |
| `VideoInteractor.like()/favorite()/comment()` | interact.py | 单项互动；`interact_if_needed()` 按概率组合调用 |
| `VideoTaskBase.interact()` | tasks/base.py | 视频类任务共用的「按概率互动 + 异常忽略」入口 |

## 5. 看视频任务

### 5.1 小任务页的结构

看视频页就是普通推荐流，区别是左上角有一个红包挂件：

- 挂件在无障碍树里有 `content-desc="tk_uge_red_packet"`，bounds 为
  `[60,459][210,609]`（1080×2310 实机）；
- 挂件外圈是一个**环形进度条**：深灰圆底 + 黄色圆弧；
- 圆弧从正上方（270°）开始顺时针增长；
- **每个新视频进度环会重置**，随观看时长增长。

### 5.2 进度测量

```python
measure_arc(img, bounds) -> int | None
```

1. 由挂件 bounds 求圆心 `(cx, cy)` 和半径 `R`；
2. 对 0°~359° 每一度，在半径 `[0.80R, 0.98R]` 的环带内采样像素；
3. 命中黄色（`R>195, G>145, B<115`）记为覆盖；
4. 从 270° 顺时针统计连续覆盖长度，允许 3° 小缺口；
5. 返回覆盖角度（0~360）；完全没有黄色返回 `None`。

采样点避开挂件中间的红色信封和金色装饰，只取最外圈。

### 5.3 单个视频的无产出判定

```
等待视频加载（VIDEO_LOAD_WAIT）
若整个页面没有进度条（挂件不存在）：
    记一次无产出 → 上滑下一个（不互动、不等待）
否则：
    p0 = 当前进度（圆弧未出现按 0）

    循环：
        等待 SAMPLE_INTERVAL
        若超过单视频最长观看时间 → 切换下一个
        p1 = 当前进度
        若挂件还在但圆弧读不到 → 按 0 处理
        若挂件消失 → 记无产出，切换下一个
        Δ = p1 - p0
        若 Δ < -90：
            进度被重置
            若 p0 ≥ 300（之前接近满格）→ 视为有产出
            p0 = p1，继续
        若 Δ ≥ EPSILON（默认 1°）：
            有产出，p0 = p1，继续
        否则：
            判定当前视频无产出 → 上滑下一个
```

阈值默认 1°，只要进度环还在增长就继续看，避免过早切走导致完播率低；
只有真正停滞（或页面没有进度条）才切换。

几个设计点：

- **满格后重置**：实测进度环满格后会归零。归零本身可能意味着刚领到红包，
  所以 `p0 ≥ 300` 的重置计为有产出；否则只重新计时，避免把跨视频的残留读数算成产出。
- **加载等待**：上滑后前 3~4 秒可能还读到上一个视频的满格进度，先等待再取基线。
- **安全阀**：单视频最多看 120 秒，避免进度环卡死导致无限等待。

### 5.4 结束条件

对每个视频记录 `productive`（是否至少出现过一次进度增长）：

- 有产出 → 连续无产出计数清零；
- 无产出 → 计数 +1；
- 计数达到 `MAX_DEAD_VIDEOS`（默认 5）→ 结束任务，回起点页。

这是一个「连续」判据：中间只要出现一个正常视频，计数就重置。

### 5.5 页面识别与挂件恢复

红包挂件 `tk_uge_red_packet` 偶尔不会渲染（实测从底部「首页」进入视频流后
有一定概率出现），此时只看挂件会把"已进入看视频页"误判成"没进去"。

`is_feed_visible()` 采用两级判断：

1. 挂件存在 → 在看视频页；
2. 挂件不存在时，若前台是 `HomeActivity` 且层级里出现视频流特征控件
   （`暂停视频` / `未点赞` / `评论` / `分享` / `音乐转盘` / `作者头像`）→ 仍在看视频页。

任务中心 WebView 的层级里不会出现上述特征控件（实测为 0），因此不会误判。

确认在看视频页但挂件缺失时，`_recover_widget()` 执行：

```
最多 3 次：
    am force-stop 快手
    重新启动并等待识别到视频流
    未识别到视频流 → enter_from_home_tab() 点底部「首页」
    等待挂件渲染（最多 8s）
```

实测重启 + 重进是唯一可靠的恢复方式（单纯返回/重进不会让挂件重新出现），
但这只用于**刚进入视频页时**。任务运行中某个视频页面没有进度条时不再等待/重启，
直接记一次无产出并上滑下一个；连续 `MAX_DEAD_VIDEOS` 个视频无进度后结束任务。

其他异常：

- 上滑后看视频页暂时不可见：最多等 4 秒，仍不可见则按一次返回键；
- 返回后仍不在看视频页：结束当前任务，由 runner 收尾回起点；
- `--max-videos` 提供调试上限，避免调参时无限刷。

### 5.6 随机互动与切换延时

每个视频加载完成后、开始计时前，`VideoInteractor` 用三次独立的随机判定
决定三个动作，互不影响：可以三个都不做，也可以三个都做。点赞/收藏顺序随机，
评论会打开面板所以固定最后执行：

| 动作 | 概率参数 | 定位 | 细节 |
|---|---|---|---|
| 点赞 | `LIKE_PROBABILITY` 0.30 | desc 前缀 `未点赞` | 已点赞自动跳过 |
| 收藏 | `FAVORITE_PROBABILITY` 0.15 | desc 前缀 `未收藏` | 已收藏自动跳过 |
| 评论 | `COMMENT_PROBABILITY` 0.05 | desc 前缀 `评论` | 打开面板、输入随机短评、发送、关闭 |

评论流程需要处理面板动画和输入框状态变化：

```
点击「评论」按钮
轮询最多 ~5s：
    出现 EditText（resource-id=.../editor）→ 已聚焦
    或出现「发条有爱评论~」提示 → 点击它，再轮询 EditText
输入随机文案（uiautomator2 ACTION_SET_TEXT，支持中文）
轮询「发送」按钮（text=发送 / finish_button）
点击发送 → 点击「关闭评论区」或返回键 → 确认回到视频流
```

互动完成后重新读取进度基线，避免评论期间视频暂停影响消费判定。

切换视频的延时独立随机：`random.uniform(1.0, 5.0)` 秒，在判定当前视频无产出、
确定还要继续之后再等待，然后上滑。可通过 `--swipe-delay-min/max` 调整。

### 5.7 点击 / 滑动轨迹随机化

目标是避免"每次操作都命中同一个像素、走同一条轨迹"这种机械特征。

| 操作 | 随机化方式 |
|---|---|
| 无障碍控件的点击 | `jittered_point(bounds)`：控件中心 ±`TAP_JITTER_MAX_PX`（24px），并保留 20% 边缘安全区，保证落点在控件内 |
| 视觉识别的按钮 | `vision._random_point(bbox)`：在按钮包围盒中央 60% 区域均匀取点 |
| 上滑 | 横坐标 ±5% 屏宽、起止高度 ±2% 屏高，时长随机 0.20~0.35s |
| 点赞/收藏顺序 | 随机打乱 |
| 切换视频前 | 随机延时 1~5s |

实现入口：

- `Device.click_bounds(bounds)`：内部调用 `jittered_point()` 后 `tap`；
- `vision.find_start_action()` / `find_modal_continue()`：返回包围盒内的随机点；
- `WatchVideoTask._swipe_next()`：生成随机滑动参数。

**边界说明**：轨迹随机化只减少"固定坐标/固定轨迹"这一项特征，
不是绕过风控的保证；采样节奏、使用频率、账号行为等仍是主要因素。

## 6. 视觉识别原理

### 6.1 起点页操作按钮

锚点是「连续看视频」区块底部的进度条：

- 浅粉底轨：`R≥250, 230≤G≤239, 235≤B≤243`
- 强粉填充：`R>235, G<185, B<195`
- 同一行里同时出现两者，且总宽度 ≥ 220px → 认为命中进度条；
- 操作按钮位于进度条右侧、垂直居中 ±70px 范围内，取强粉色像素的包围盒中心。

优点：无论按钮文字是「领金币」还是「去看视频」，都能定位；进度条位置比按钮更稳定。

### 6.2 奖励弹窗按钮

「继续赚钱」按钮是橙→粉渐变大胶囊：

- 橙色：`R>225, 110<G<215, B<150`
- 粉色：`R>225, G<130, 70<B<190`
- 同一行同时出现较宽的橙色区和粉色区，且整体跨度 > 屏幕宽度 33%；
- 只保留**连续行**（高度 ≥ 80px）形成的区域，取其中面积最大的。

连续行约束避免了把普通页面的橙色文字和粉色按钮误判为弹窗。

### 6.3 红包进度环

见 5.2。关键点是只采样最外圈环带，避开挂件内部的红色信封与金色装饰。

### 6.4 Weditor 评估

**结论：Weditor 能定位视频流按钮，但不能解决任务中心的兼容性问题，不建议作为运行时依赖。**

Weditor 本质上是一个基于 `uiautomator2.dump_hierarchy()` 的 Web 界面检查器，
看到的是和我们代码完全相同的无障碍树。

| 目标 | 是否在无障碍树 | Weditor 能否定位 | 本框架如何做 |
|---|---|---|---|
| 点赞 / 评论 / 收藏 / 分享 | 是（desc + bounds + clickable） | 能 | 已用 desc 前缀定位 |
| 评论输入框 / 发送按钮 | 是（resource-id / text） | 能 | 已用 resource-id / text 定位 |
| 底部「去赚钱」标签 | 是 | 能 | 已用 desc 定位 |
| 「连续看视频…」区块 /「领金币」/「去看视频」 | **否**（自绘 WebView） | **不能** | 截图颜色/几何识别 |
| 红包进度环 | **否**（只有挂件的 desc，没有圆弧数据） | **不能** | 截图测量黄色圆弧角度 |

因此：

- 对视频流按钮，Weditor 能做的，`uiautomator2` 本身就能做，引入它没有运行时收益；
- 对任务中心，Weditor 的层级面板同样是空的，OCR/视觉识别仍然不可替代；
- Weditor 项目长期未更新，可能与当前 u2 版本产生依赖冲突，不适合装进生产环境。

提升兼容性的正确做法是**定位优先级链**，已在代码中落地：

1. `resource-id`（评论输入框、发送按钮）——最稳定；
2. `content-desc` 前缀（`未点赞` / `评论` / `未收藏`）——文案里的数字变化不影响；
3. `text` 精确匹配（`发送`）；
4. 视觉/颜色兜底（起点页按钮、奖励弹窗、进度环）；
5. 全部失败时记录日志并跳过该动作，不影响主流程。

需要人工检查界面时，用内置的：

```bash
python main.py --dump-ui debug/
```

会在 `debug/` 下保存 `screen.png` 和 `ui.xml`，效果等价于 Weditor 的检查面板。

当前环境已把 Weditor 作为**可选调试工具**装好（`requirements.txt` 中已固定
`setuptools<81`、`tornado<6.6`），启动方式：

```bash
python -m weditor          # 浏览器打开 http://localhost:17310
python -m weditor --quit   # 停止
```

它只用于人工查看层级和坐标；任务代码里不 import weditor，也不依赖它运行。

### 6.5 为什么不用 OCR

| 方案 | 问题 |
|---|---|
| PaddleOCR / RapidOCR | 需要安装约 50~100MB 依赖，首次加载慢，每帧 0.3~1s |
| Windows OCR | 需要 PowerShell/WinRT 桥接，跨平台性差，异步 API 实现复杂 |
| 模板匹配 | 需要为每个分辨率/主题准备模板，按钮文案变化即失效 |
| **颜色/几何特征** | 零依赖、单帧 < 0.2s、对文案变化不敏感；代价是换机型后需重新标定 |

## 7. 参数表

| 参数 | 位置 | 默认值 | 说明 |
|---|---|---|---|
| `SAMPLE_INTERVAL` | apps/kuaishou/spec.py | 5.0s | 进度采样间隔 |
| `PROGRESS_EPSILON` | apps/kuaishou/spec.py | 1.0° | 无产出判定阈值（越小看得越久） |
| `MAX_DEAD_VIDEOS` | apps/kuaishou/spec.py | 5 | 连续无产出视频数 → 结束 |
| `VIDEO_LOAD_WAIT` | apps/kuaishou/spec.py | 3.0s | 滑动后加载等待 |
| `MAX_WATCH_PER_VIDEO` | apps/kuaishou/spec.py | 120s | 单视频安全阀 |
| `SWIPE_DELAY_MIN/MAX` | apps/kuaishou/spec.py | 1~5s | 切换视频前的随机延时 |
| `TAP_JITTER_MAX_PX` | `coinpilot/runtime_defaults.py` | 24px | 点击点相对控件中心的最大偏移 |
| `SWIPE_X_JITTER_RATIO` | `coinpilot/runtime_defaults.py` | 0.05 | 滑动横向随机幅度（占屏宽） |
| `SWIPE_Y_JITTER_RATIO` | `coinpilot/runtime_defaults.py` | 0.02 | 滑动纵向随机幅度（占屏高） |
| `SWIPE_DURATION_MIN/MAX` | `coinpilot/runtime_defaults.py` | 0.20~0.35s | 滑动时长随机范围 |
| `LIKE_PROBABILITY` | apps/kuaishou/spec.py | 0.30 | 每视频点赞概率 |
| `FAVORITE_PROBABILITY` | apps/kuaishou/spec.py | 0.15 | 每视频收藏概率 |
| `COMMENT_PROBABILITY` | apps/kuaishou/spec.py | 0.05 | 每视频评论概率 |
| `COMMENT_TEXTS` | apps/kuaishou/spec.py | 5 条短评 | 评论文案池 |
| `WIDGET_WAIT` | apps/kuaishou/spec.py | 8s | 进入看视频页后等待挂件渲染 |
| `RECOVER_ATTEMPTS` | apps/kuaishou/spec.py | 3 | 挂件缺失时重启应用重试次数 |
| `FEED_HINTS` | apps/kuaishou/spec.py | 见源码 | 无挂件时用于识别视频流的特征控件 |
| `START_PAGE_TIMEOUT` | `coinpilot/runtime_defaults.py` | 25s | 回应用起点页超时 |
| `START_RESTART_ATTEMPTS` | `coinpilot/runtime_defaults.py` | 2 | 导航失败后重启应用的次数 |
| `DEFAULT_RED_PACKET_BOX` | apps/kuaishou/spec.py | (60,459,210,609) | 挂件兜底 bounds |
| `AD_TASK_TITLE` | apps/kuaishou/spec.py | 看广告得金币 | 日常任务行标题（text 定位） |
| `AD_CLAIM_TEXT` | apps/kuaishou/spec.py | 领福利 | 行右侧按钮文案 |
| `AD_COUNTDOWN_RID` | apps/kuaishou/spec.py | …/video_countdown | 广告倒计时文案控件 |
| `AD_CLAIMED_PREFIX` | apps/kuaishou/spec.py | 已成功领取 | 领取完成后的文案前缀 |
| `AD_CLOSE_DESC` | apps/kuaishou/spec.py | close_view | 「再看1个」弹窗关闭 X |
| `AD_SAMPLE_INTERVAL` | apps/kuaishou/spec.py | 5.0s | 倒计时读取间隔 |
| `AD_MAX_WAIT` | apps/kuaishou/spec.py | 180s | 单次广告等待安全阀 |
| `AD_ENTER_TIMEOUT` | apps/kuaishou/spec.py | 12s | 点击领福利后等广告页 |
| `AD_PROBE_TIMEOUT` | apps/kuaishou/spec.py | 10s | 进入后抓有效倒计时的等待 |
| `AD_PROBE_INTERVAL` | apps/kuaishou/spec.py | 1.0s | 抓有效倒计时的轮询间隔 |
| `AD_VALID_HINTS` | apps/kuaishou/spec.py | 后可领取 / 已成功领取 | 有效广告文案判据 |
| `AD_POPUP_TIMEOUT` | apps/kuaishou/spec.py | 6s | 等弹窗 X |
| `AD_BACK_TIMEOUT` | apps/kuaishou/spec.py | 12s | 关弹窗后等回任务中心 |
| `AD_MAX_ROUNDS` | apps/kuaishou/spec.py | 0 | 调试轮数上限（0=不限） |
| `AD_MAX_FAILURES` | apps/kuaishou/spec.py | 5 | 连续无效广告 → 结束 |
| `AD_BACK_DELAY_MIN/MAX` | apps/kuaishou/spec.py | 1~5s | 领取完成后到返回键的随机延时 |
| `AD_ROUND_DELAY_MIN/MAX` | apps/kuaishou/spec.py | 1~4s | 轮间随机间隔 |
| `AD_VIDEO_TASK_TITLE` | apps/kuaishou/spec.py | 刷广告视频赚金币 | 日常任务行标题 |
| `AD_VIDEO_ACTIVITY_HINT` | apps/kuaishou/spec.py | PhotoDetailActivity | 广告视频页 Activity |
| `AD_VIDEO_WIDGET_RID` | apps/kuaishou/spec.py | …/icon_container | 左上角进度环 bounds |
| `AD_VIDEO_COUNTER_RID` | apps/kuaishou/spec.py | …/award_shopping_count_text_view | X/Y 计数 |
| `AD_VIDEO_SAMPLE_INTERVAL` | apps/kuaishou/spec.py | 5.0s | 进度采样间隔 |
| `AD_VIDEO_PROGRESS_EPSILON` | apps/kuaishou/spec.py | 1.0° | 无进度 → 切换下一个的阈值 |
| `AD_VIDEO_MAX_WATCH` | apps/kuaishou/spec.py | 120s | 单视频安全阀 |
| `AD_VIDEO_MAX_DEAD` | apps/kuaishou/spec.py | 5 | 连续无进度 → 结束 |
| `AD_VIDEO_ENTER_TIMEOUT` | apps/kuaishou/spec.py | 15s | 点击领福利后等页面 |
| `CHEST_CLAIM_PREFIX` | apps/kuaishou/spec.py | 点击领 | 可领取宝箱的文案前缀 |
| `CHEST_REWARD_TITLE` | apps/kuaishou/spec.py | 开宝箱奖励已到账 | 领取成功弹窗标题 |
| `CHEST_CLOSE_CLASS` | apps/kuaishou/spec.py | android.widget.Image | 弹窗 X 的 class |
| `CHEST_REWARD_TIMEOUT` | apps/kuaishou/spec.py | 8s | 点击后等奖励弹窗 |
| `CHEST_CLOSE_TIMEOUT` | apps/kuaishou/spec.py | 6s | 等 X / 弹窗消失 |
| `CHEST_CLOSE_*_RATIO` | apps/kuaishou/spec.py | 0.8 / 0.3 | X 位于屏幕右上角 |
| `CHEST_CLOSE_MIN/MAX_PX` | apps/kuaishou/spec.py | 40~120px | X 按钮尺寸范围 |
| `CHECKIN_TASK_TITLE` | apps/kuaishou/spec.py | 连续打卡 白拿好礼 | 任务中心行标题（2026-12 起） |
| `CHECKIN_TASK_TITLE_ALIASES` | apps/kuaishou/spec.py | 连续打卡白拿新款手机 | 旧版行标题，入口查找兼容 |
| `CHECKIN_PAGE_HINT` | apps/kuaishou/spec.py | 今日打卡任务 | 打卡活动页锚点 |
| `CHECKIN_PENDING_PREFIX` | apps/kuaishou/spec.py | 去 | 子任务待完成按钮前缀 |
| `CHECKIN_DONE_TEXT` | apps/kuaishou/spec.py | 已完成 | 子任务完成后的按钮文案 |
| `CHECKIN_ENTRY_SCROLLS` | apps/kuaishou/spec.py | 30 | 任务中心入口最多下滑查找屏数 |
| `CHECKIN_ACTION_TIMEOUT` | apps/kuaishou/spec.py | 15s | 点击子任务后等「已完成」 |
| `CHECKIN_MAX_ROUNDS` | apps/kuaishou/spec.py | 20 | 单次运行子任务点击上限 |

颜色阈值集中在 `vision.py` 顶部，换机型时应优先调整这里。

## 8. 扩展新任务

1. 在 `coinpilot/apps/kuaishou/tasks/` 新建文件，继承 `BaseTask`；
2. 实现 `can_start` / `start` / `run`，必要时覆写 `finish`；
3. 页面级动作放到 `modules/*View`，纯视觉识别放到 `vision.py`，
   叠加控件放到 `overlays/`；
4. 在 `coinpilot/apps/kuaishou/tasks/registry.py` 的 `TASK_SPECS` 注册一行（如有需要设置
   `resume_policy`），CLI 与 `--config` 会自动识别。

示例骨架（真实的看广告实现见 `tasks/watch_ad.py`）：

```python
from .base import BaseTask
from ..modules import ModuleId

class ExampleTask(BaseTask):
    name = "示例任务"

    def can_start(self, ctx) -> bool:
        return (ctx.nav.ensure(ModuleId.TASK_CENTER)
                and ctx.center.action_point() is not None)

    def start(self, ctx) -> bool:
        # 在起点页点击对应入口...
        return True

    def run(self, ctx) -> None:
        # 任务主体：按结束条件 return
        ...

    def finish(self, ctx) -> None:
        super().finish(ctx)  # 默认回起点
```

约定：

- `can_start` 不得改动界面状态；
- `run` 必须在结束条件满足时主动 `return`；
- `finish` 必须保证界面回到起点页；
- 新增快手视觉锚点时，颜色阈值写在 `apps/kuaishou/vision.py`，参数放
  `apps/kuaishou/spec.py`，不要散落在任务代码里。

## 9. 标定与排障

### 9.1 换机型/换主题后

1. 手机停在起点页，`python main.py --open-only`（快手停在「去赚钱」，河马停在福利中心）；
2. 抓一张截图，确认「连续看视频」进度条和按钮的位置；
3. 用取色工具采样进度条底轨、填充、按钮的主色，更新 `vision.py` 的颜色阈值；
4. 用 `--verbose` 跑 `--max-videos 1`，确认起点页按钮和弹窗按钮能被找到；
5. 在看视频页采样挂件外圈黄色，确认 `measure_arc` 返回值随观看增长。

### 9.2 常见问题

| 现象 | 原因 / 处理 |
|---|---|
| 一直提示「未找到起点页按钮」 | 页面不在顶部，或颜色阈值不匹配；先手动回顶、重新标定 |
| 点击后没进入小任务页 | 重试逻辑会再回起点；检查弹窗按钮是否被识别 |
| 看不到红包挂件 | 刚进入视频页时会自动重启应用重进；运行中按无进度切下一个，连续多个后结束 |
| 进度始终 0 或 None | 挂件不可见，或黄色阈值偏严；确认 `tk_uge_red_packet` 存在 |
| 每个视频都被判定无产出 | `epsilon` 大于实际每 5s 的进度增量，或页面确实没有进度条；看日志 Δ 值调参 |
| 长时间停在同一个视频 | 进度环持续增长会被一直判定为有产出；`MAX_WATCH_PER_VIDEO` 是安全阀 |

## 10. 看广告得金币任务

### 10.1 页面与控件

任务中心「日常任务」列表：

| 控件 | 定位方式 | 实测值（PCT-AL10 1080×2310） |
|---|---|---|
| 行标题 | `text="看广告得金币"` | `[165,1338][435,1404]` |
| 领福利按钮 | `text="领福利"` + `clickable=true` | `[849,1353][1041,1452]` |
| 广告页 Activity | `AwardVideoPlayActivity` | 点击后进入 |
| 倒计时文案 | `resource-id=…/video_countdown` | 「24s后可领取327金币」 |
| 领取完成 | 同一控件文案前缀 `已成功领取` | 「已成功领取327金币」 |
| 弹窗关闭 X | `content-desc="close_view"` | 回退后出现在 `[828,807][924,903]` |
| 直播广告页 Activity | `PhotoDetailActivity`（`live_audience_plugin`） | 真机实测，**不是** `AwardVideoPlayActivity` |
| 直播广告关闭 X | `resource-id=…live_audience_plugin:id/live_close` | `[978,141][1050,213]`，点击后弹「再看1个」 |
| 直播广告兜底 X | `content-desc`/`text` 含 `close`、`关闭`；或右上角匿名图标 | 按 30~150px、右侧 72%/顶部 22% 兜底 |
| 惊喜活动页 | `text="完成全部任务可得"`、`到底啦！` | 仍是 `AwardVideoPlayActivity`，无倒计时 |
| 惊喜活动关闭 | 「广告」文本所在的最小可点击容器 | `[861,153][1038,225]`，点后弹确认框 |
| 惊喜活动确认框 X | `content-desc="close_view"` | `[828,873][924,969]`，点后整个活动页退出 |

**行与按钮配对**：同一列表里有多个「领福利」（刷广告视频等行也有），
按钮和标题不在同一个节点里。`find_task_rows("watch-ad")` 按任务标题规则匹配行，
再用**垂直重叠度**把标题、行描述和右侧按钮配成 `TaskEntry`：
按钮 bounds 与标题 bounds 在 y 轴重叠最大的那一对，避免误点相邻行；
按钮文案作为状态信息随行返回，不参与入口筛选。

### 10.2 单轮流程与失败处理

```
start():    ensure() → find_task_row("watch-ad", scrolls=3) → 点击标题 → wait_visible()
            └─ 等不到标准 Activity 但已离开任务中心 → 视为直播形式广告
run():      for each round:
              if 不在广告页: _open_entry()（重新找入口并点击）
              is_surprise_form()?  # 「惊喜活动 金币不停」，无倒计时
                  是 → close_surprise_ad()：点「广告 | ✕」→ 点 close_view
                       → 回任务中心（不重启）→ 连续无效 +1 → 继续
              wait_countdown()     # 短轮询抓有效文案
                  抓不到 → is_live_form()?
                      是 → wait_live_ad()：等 30s → 点右上角 X → 按完成处理
                           关不掉 → _restart_recover() → 连续无效 +1 → 继续
                      否 → _leave_ad() → 连续无效 +1 → 回任务中心 → 继续领福利
              wait_claimed()       # 每 AD_SAMPLE_INTERVAL 读一次 video_countdown
              随机停留 1~5s
              _leave_ad()          # 返回 → close_popup() 点 X → 回任务中心
              入口消失 / 连续无效达到 AD_MAX_FAILURES → return
```

**有效广告判定**：`video_countdown` 文案包含「后可领取」或「已成功领取」
（`AD_VALID_HINTS`）。进入广告页后最多等 `AD_PROBE_TIMEOUT`（默认 10s），
每 `AD_PROBE_INTERVAL`（默认 1s）读一次；始终抓不到时分两种情况：

```
is_live_form()?   # 快手在前台 + 不在任务中心 + 读不到倒计时
  是 → wait_live_ad()
        前 AD_LIVE_WAIT 秒轮询：出现倒计时 → 转正常流程；离开页面 → "gone"
        之后 AD_LIVE_CLOSE_TIMEOUT 秒内找右上角 X 并点击 → "closed"
        始终没有 X → "" → _restart_recover() 强杀应用重进
  否 → _leave_ad()      # 按返回，出现弹框就点 X
       _recover_task_center()
       continue         # 重新点领福利
```

直播形式广告的要点（真机实测 1080×2310）：

- Activity 是 `PhotoDetailActivity`（`live_audience_plugin`），
  `is_visible()` 为 False，必须靠 `is_live_form()` 识别；因此 `run()` 的
  轮次入口用 `is_visible() or is_live_form()` 判断，否则 `_open_entry()`
  会把已经打开的直播广告页导航走；
- 没有 `video_countdown`，`is_live_form()` 只看「app 在前台、
  `日常任务` 锚点消失、没有倒计时」；
- 关闭按钮通常观看约 30s 后才出现（`AD_LIVE_WAIT`），先等再找；
- `find_live_close()` 依次匹配：`AD_LIVE_CLOSE_RIDS`
  （`…live_audience_plugin:id/live_close`）→ `content-desc`/`text` 含
  `close`、`关闭` → 右上角匿名图标（30~150px、右侧 72%、顶部 22%）；
- 点 `live_close` 后会浮出「再看1个」弹窗（`close_view`，实测
  `[828,807][924,903]`），上一条的文本匹配会顺带把它点掉，随后
  `日常任务` 锚点出现，`wait_live_ad()` 返回 `"closed"`；
- 最多点 2 次，关掉后立即停手，避免在任务中心等页面误触右上角图标；
- 直播广告按返回键通常退不出去，`_leave_ad()` / `_back_on_task_center()`
  失败时统一走 `_restart_recover()`：`am force-stop` → 重新启动 → `ensure()`；
- 关闭成功计入一次有效广告（无效计数清零），回到任务中心后入口
  `领福利` 仍在则继续下一轮。

**「惊喜活动 金币不停」页**（真机实测 `AwardVideoPlayActivity`，无倒计时）：

- 识别：`is_surprise_form()` 在 dump 里找 `完成全部任务可得` /
  `金币会场` / `到底啦！`，不依赖图片标题；
- 它在进入后立刻可判定，`run()` 先做一次快速识别，命中就不等
  `AD_PROBE_TIMEOUT`（默认 10s）；
- 关闭：`find_surprise_close()` 用「广告」文本找到包含它的最小可点击
  容器（实测 `[861,153][1038,225]`，是一个匿名 ViewGroup）；点击其右侧
  （X 的位置）后弹出「完成全部任务 可领…」确认框，`close_view` 在
  `[828,873][924,969]`；
- `close_surprise_ad()` 点胶囊 → `close_popup()` 点 `close_view`，活动页
  和确认框一起退出，回到任务中心，**不重启应用**；
- 该页没有产生有效广告，按连续无效 +1 计数；关不掉时退回
  `_leave_ad()`（返回键 → 重启兜底）。

- 无效计数只在**抓不到有效广告**时累加；抓到任意有效倒计时即清零；
- 连续 `AD_MAX_FAILURES`（默认 5）次无效 → 结束任务；
- `wait_claimed()` 每次先确认广告页仍可见，避免页面被意外切走后空等；
- 确认领取成功后**不立即关闭**，随机等待 `AD_BACK_DELAY_MIN~MAX`（默认 1~5s）
  再按返回键，避免「到点秒退」的机械特征；
- `_leave_ad()` 无论是否确认领取成功都会执行，保证不会卡在广告页；
  不在广告页时不再按返回键（可能退出应用），但仍会检查并关闭残留弹框；
- 第一次返回后弹窗的 X 立即出现；若某次没有弹窗，`_leave_ad()` 会再按一次返回；
- `_back_on_task_center()` 以「日常任务」文案为锚点轮询，最多等 `AD_BACK_TIMEOUT`；
- 每轮结束后重新查找「看广告得金币」行的「领福利」：找不到即认为当日入口
  用完，主动结束任务；
- `--max-ads N` 只用于调试：统计的是**尝试轮数**（含无效广告），
  生产默认 `0`（直到入口消失）。

### 10.3 与看视频任务的差异

| 项目 | 看视频 | 看广告 |
|---|---|---|
| 入口定位 | 截图颜色/几何（自绘区块） | 无障碍 text（日常任务列表） |
| 进度判定 | 红包圆弧角度视觉测量 | 倒计时控件文案 |
| 结束条件 | 连续 5 个视频无产出 | 入口消失或连续 5 次抓不到有效广告 |
| 收尾 | 回起点页 | 返回 + 关闭弹窗 + 回任务中心 |

## 11. 领取宝箱任务

### 11.1 控件与状态

宝箱是任务中心右侧的浮动挂件，文案会随时间变化：

| 状态 | text | clickable | 说明 |
|---|---|---|---|
| 可领取 | `点击领176` | true | 开始条件满足 |
| 倒计时 | `19:55 领58` | true | 等待后重新检查 |
| 图片版 | 无（纯图片） | true | 按位置/结构识别，点击后由弹窗区分状态 |
| 无挂件 | — | — | 当天已领完，结束 |

`ChestOverlay.find_claim()` 在完整的 dump 里识别「点击领XXX」：支持单个可点击节点，
也支持右侧浮动挂件中拆开的非可点击文案节点。新版宝箱是纯图片浮层（实测
1080×2340 容器 `[836,1136][1044,1344]`，内部有等大 ImageView，文字不进入
无障碍树），此时按「右侧、屏高 42%~62%、带大尺寸 ImageView 的匿名可点击容器」
识别（`CHEST_WIDGET_*`）。`find_countdown()` 识别分钟倒计时。
没有可领取宝箱也没有倒计时才表示当天已领完。

图片版无法在点击前读取状态：点击后若弹出「倒计时结束，才能开宝箱哦」，说明
仍在冷却；关闭提示后每 60 秒再点一次，冷却时间从弹窗里的 `mm:ss 后开` 读取。

### 11.2 领取与关闭弹窗

```
点击宝箱挂件
      │
      ├─ 弹「倒计时结束，才能开宝箱哦」→ 冷却中
      │     ├─ 从 `mm:ss 后开` 读取剩余时间（仅用于日志）
      │     └─ 点 X 关闭 → 每 60 秒再点一次
      │
      ├─ 奖励选择弹窗（若出现）
      │     └─ 选择右侧视频高奖励 → HomeActivity 视频流
      │           └─ 右侧挂件 kem_activity_task_pendant
      │                 ├─ pendant_task_status 显示 mm:ss 倒计时
      │                 ├─ 倒计时停滞 → 上滑换视频（待真机验证）
      │                 └─ 变成「已完成」→ 点挂件回任务中心
      │
      ▼
再次点击宝箱（奖励选择已消失）
      │
      └─ 等待「开宝箱奖励已到账」弹窗
      │
      ├─ 找右上角的 X
      │     ├─ 新版：content-desc="关闭弹窗" 的 Button
      │     └─ 旧版：class=android.widget.Image、clickable=true、
      │           无 text/desc/rid、x≥0.8W、y≤0.3H、尺寸 40~120px
      └─ 点击 X → 等标题消失 → 检查冷却/下一箱
```

**视频奖励不是广告 Activity**：实测点「看视频领更多」后进入
`HomeActivity` 普通视频流，挂件 `pendant_task_status` 显示 `00:17` 这类
`mm:ss` 倒计时；倒计时结束变成「已完成」，点挂件回到任务中心。因此不能
复用 `AdVideoView`/`AdSession`（它们等待 `AwardVideoPlayActivity` 的
「Xs后可领取」）。

**为什么不用返回键**：实测在奖励弹窗上按返回会直接退出任务中心回到首页，
而不是只关弹窗，所以必须点 X。

**弹窗遮挡起点页**：奖励弹窗带深色遮罩，会把「连续看视频」进度条压暗，
导致 `ensure()` 的颜色识别失败。为此 `ensure()` 在找不到锚点时先检查
`开宝箱奖励已到账` 是否在层级里，是则调用 `ChestPage.close_reward()` 关掉再继续。

`ClaimChestTask.finish()` 也会兜底关闭残留弹窗；奖励在点击时已经到账，
关弹窗失败不影响领取结果。

## 12. 刷广告视频赚金币任务

### 12.1 页面与控件

入口：日常任务第二行「刷广告视频赚金币」，按标题匹配并点击标题区域后进入
`PhotoDetailActivity` 广告视频流。

| 控件 | 定位 | 实测值（1080×2310） |
|---|---|---|
| 进度环 | `resource-id=com.kuaishou.nebula:id/icon_container` | `[33,585][183,735]` |
| 进度计数 | `resource-id=…/award_shopping_count_text_view` | `3/50` |
| 点赞 | desc 前缀 `未点赞` | `[771,1113][1080,1323]` |
| 评论 | desc 前缀 `评论` | `[771,1323][1080,1533]` |
| 收藏 | desc 前缀 `未收藏` | `[771,1533][1080,1743]` |
| 评论输入框 | `…:id/editor`（点击提示后出现） | `[33,869][1047,1043]` |
| 发送 | `text=发送` / `…:id/finish_button` | `[879,1061][1047,1157]` |
| 关闭评论 | desc `关闭评论区` | `[942,855][1056,975]` |

`AdVideoPage.state()` 一次 dump 同时取回进度环 bounds 和 `X/Y` 计数：

```python
icon_container                      -> bounds
award_shopping_count_text_view      -> (done, total)
```

### 12.2 消费判定与结束条件

```
每次采样：
    state() 读 bounds + X/Y
    done >= total        → 完成任务，return
    bounds 为空          → 仍在 Activity 内则记无进度并切下一个；已离开则结束
    progress(bounds)     → measure_arc 角度
    Δ < -90°             → 进度重置（视频自动切换），p0 = p1 继续
    Δ >= 1°              → 继续看，p0 = p1
    Δ < 1°               → 当前广告视频无进度，上滑下一个
```

要点：

- 进度环直接复用红包挂件的 `measure_arc()`：只采样外圈 `0.80R~0.98R`，
  避开中间金币图案；
- 广告流会自动切换下一个视频，切换后进度环从 0 重新增长（实测
  `360° → 33°`），按负 Δ 处理，不会误判成「无进度」；
- 单次采样差值小于阈值（默认 1°）或页面没有进度条就主动上滑；
  上滑后最多等 10s 页面恢复，期间若 Activity 已离开则结束任务；
- `done >= total` 是主要结束条件（如 50/50）；连续 5 个视频无进度作为安全阀；
- `--max-ad-videos N` 用于调试。

### 12.3 随机互动

点赞/收藏/评论直接复用 `VideoInteractor`。实测该 Activity 的评论面板与
看视频页一致：点「评论」→「发条有爱评论~」→ `editor` → 输入 → 发送 →
关闭评论区。概率参数与看视频任务共用 `--like-prob` / `--favorite-prob` /
`--comment-prob` / `--no-interact`。

## 13. 已知限制

- **强依赖视觉标定**：颜色阈值基于 1080×2310 实机，换分辨率/深色模式可能失效；
- **无法读取文字**：不做 OCR；看视频区块仍只能靠视觉特征判断，
  看广告任务则依赖「日常任务」列表的可读控件（该部分会进无障碍树）；
- **页面滚动**：起点页若被滚到很下方，`ensure()` 只会尝试一次回顶；
- **评论会真实发布**：默认只有 5% 的视频会评论，文案为正向短评；
  不希望发布时用 `--comment-prob 0` 或 `--no-interact`；
- **风控与频率**：脚本按真实观看节奏（≥5 秒）操作，但仍建议控制使用频率；
- **无线 adb 稳定性**：无线调试可能因 WiFi/省电策略断开，设备层会自动重连；
  频繁掉线时建议改用 USB 数据线；
- **单轮执行**：每次调用执行一轮任务列表；看广告任务在内部循环直到入口消失，
  如需整轮长驻，可在 runner 外加循环；
- **广告内容不可控**：奖励视频可能包含跳转按钮/倒计时结束图标，脚本不会点击
  这些区域，只读取左上角文案并等待自然结束。

## 14. 看短剧领金币任务（2026-11 真机实测，1080×2340）

### 14.1 入口与页面

| 项 | 实测值 |
|---|---|
| 入口 1（任务） | 日常任务行 `text="看短剧领金币"` + 右侧 `text="去领取"` |
| 入口 2（全局） | 任意信息流左下角 `text="看全集"`；任务进行中变成 `text="观看完整短剧，继续领金币"` → `PhotoDetailActivity` |
| 按钮可点击性 | 任务按钮文字不可点击；可点击的是整行容器 `[41,1662][1039,1826]` |
| 进入后 Activity | `HomeActivity`（频道）或 `PhotoDetailActivity`（详情页） |
| 频道锚点 | 左上角 `text="看短剧"` 控件（**只有任务入口有**） |
| 详情页锚点 | `nasa_detail_title_serial_info` / `element_caption_label`「第N集」 |
| 剧集入口按钮 | `text="观看完整短剧，继续领金币"`（旧版「查看完整短剧继续计时」），与「看全集」都能进入剧集 |
| 退出拦阻 | 频道返回弹「确定要离开吗」，点「狠心离开」；详情页返回直接回信息流 |
| 任务中心 Activity | 离开短剧后可能落到 `GrowthRnActivity`，标题是「任务中心」 |

因此：

- `ShortDramaModule` **不按 Activity 判定**：有「看短剧」控件（70）、详情页
  标题（68）、「第N集」+「全M集」（66）、「…完整短剧…」浮层（62）都能
  识别，高于普通视频流（52）；信息流底部同样有「第N集」，用
  `tube_panel_episode_name` 排除；
- 只有任务入口的频道/详情页有「看短剧」领金币控件；「看全集」进入的
  详情页没有该控件，任务改用「第N集」变化计时；
- `TaskCenterModule` 增加「任务中心」标题锚点（58 分），适配
  `GrowthRnActivity` 版本的任务中心（该页可能没有「日常任务」列表标题）；
- `DailyTaskEntryOverlay` 不再要求按钮文字节点可点击，按文字 bounds 点击，
  覆盖 WebView 自绘按钮；同排配对仍用垂直重叠度，避免点到相邻行。

### 14.2 进度弧测量

左上角控件由「红包图片 + 灰色胶囊 + 黄色进度弧」组成：

- 文案 `text="看短剧"` 的最小无障碍容器就是胶囊外框（实测
  `[51,558][219,639]`）；
- 黄色弧从胶囊**左上角**（上边起点）开始顺时针填充；
- 胶囊外框实测 `[51,558][219,639]`，是**圆角矩形 + 上下直线段**（不是
  纯椭圆）；无障碍树里同时还有红包袋图片容器（`[27,399][243,615]`，高约
  文字的 5 倍），不能把它当成胶囊；
- 只有胶囊容器缺失时才用几何兜底：文字 `[90,578][180,619]`（th=41）→
  `[49,558][221,639]`。**兜底的上边必须上移 th/2**，否则采样路径落在
  进度弧下方，会读到恒 0；
- `vision.measure_capsule_arc(img, bounds)` 按体育场形（stadium）轮廓采样
  360 个点，每个点允许 ±3px 邻域找黄色（直线段/圆角处的 bounds 偏差），
  起点附近允许 12 个采样点的缺口，取最远连续覆盖点，返回 0~360°；
- 进度弧量的是**领金币奖励周期**（约 60~70 秒一圈，切集/奖励周期结束
  归零），不是本集播放进度；当前任务**不读进度弧**，每集只看到
  `SHORT_DRAMA_EPISODE_SECONDS_MIN/MAX`（默认 30~45 秒）就上滑下一集；
- **详情页部分剧集禁止截屏**（`screencap` 返回 0 字节 / 截图全黑），
  这也是任务改为只按集数判断的原因之一。

### 14.2.1 上滑手势与分享浮层（2026-12 实测）

- 在短剧播放页/详情页用 uiautomator2 的注入式 `swipe` 上滑，会被快手
  识别成**长按**，弹出「分享给朋友」浮层（好友列表 + 分享到微信 /
  不感兴趣 / 举报 / 倍速），不会切视频；同一坐标改用
  `adb shell input swipe` 则能正常上滑。u2 的注入式 `click` 同样会在
  信息流「看全集」上触发长按分享浮层，`adb shell input tap` 正常进入
  详情页。`Device.swipe()` / `Device.tap()` 因此改为**优先 adb、u2 兜底**；
- 浮层会盖住详情页标题和「第N集」锚点，但它**不是**离开详情页：任务
  用 `SHORT_DRAMA_SHARE_PANEL_TEXT`/`SHORT_DRAMA_SHARE_PANEL_RID` 识别后
  按返回关闭，继续观看，不计入「本集播完」；
- 任务每集看 30~45 秒主动上滑下一集；上滑/切集后可能先落到广告/推荐视频
  （仍是 `PhotoDetailActivity`，底部提示「上滑继续观看短剧」），详情页
  锚点会消失，但**短剧没有结束**：连续 `SHORT_DRAMA_LEFT_CONFIRM`（3）次
  读不到锚点才认定页面已切换，随后重新找入口/上滑；
- **详情页之外**的广告（`commercial_neo` 广告播放器/顶部「广告」标识/
  `AwardVideoPlayActivity`）等待 `SHORT_DRAMA_AD_SKIP_WAIT`（10 秒）后尝试
  上滑跳过；仍不行再按返回或交给广告模块退出。详情页常驻的
  `ad_serial_*` / 相似推荐容器不作为广告依据，避免正常剧集被误判。

### 14.2.2 两种信息流入口与新版页面（2026-12-21 真机 3146612633000U6，1080×2400）

- **入口 1「看全集」**（普通短剧信息流）：`text="看全集"` 无 rid、
  `clickable=true`，实测 `[560,2137][695,2204]`，位于 `tube_tk_info_panel`
  内；adb tap 中心 `(627,2170)` 后 1~4 秒进入 `PhotoDetailActivity`。
- **入口 2「观看完整短剧，继续领金币」**（任务进行中的变体）：粉色整行
  按钮，文字节点无 rid、`clickable=false`（`[119,2115][582,2226]`），
  包住文字的按钮容器 `[33,2115][712,2226]` 才是 `clickable=true`；
  `find_drama_cta()` 优先返回这个可点击容器（面积 ≤ 文字节点 4 倍），
  没有容器时返回最小文字节点；adb tap 中心后同样进入 `PhotoDetailActivity`。
- **新版信息流集数没有 rid**：`tube_panel_episode_name` 不存在，
  「第1集 / 全120集」是 `tube_tk_info_panel` 内的无 rid 文本；
  `has_episode_info()` 排除面板内节点，并在存在「看全集」入口时直接判为
  非详情页，避免把信息流误判成详情页。
- **新版详情页**：标题锚点 `nasa_detail_title_serial_info` 可能不存在
  （标题是 `username_group` 下无 rid 文本）；详情页判定靠
  `element_caption_label`「第N集｜剧名」，总集数从底部
  `nasa_similar_photo_bottom_bar_title`「选集 · 全M集」兜底解析。
- **返回落点**：按返回通常回 `HomeActivity` 且入口仍在（可再次进入）；
  有时先落 `GrowthRnActivity`（任务中心），再按一次返回才回首页。
  `_ensure_feed()` 处理这种情况，避免把任务中心当信息流上滑。
- **详情页看不到红包控件**：「查看收益/查收益」只在信息流出现，任务每
  `SHORT_DRAMA_STATUS_CHECK_INTERVAL`（默认 180 秒）或每
  `SHORT_DRAMA_STATUS_CHECK_EPISODES`（默认 5 集）回信息流确认一次；
  未完成时重新点击当前出现的入口（看全集或 CTA，哪个出现点哪个）。

### 14.3 任务流程（2026-12 更新：按片段观看 + 整部刷新）

```
start:
  already 详情页? → 直接执行
  信息流/短剧频道当前视频有入口（看全集 或 完整短剧 CTA）? → 直接点进详情页
  已在短剧频道但当前视频没入口? → 交给 run() 上滑找
  ensure(TASK_CENTER) → 找「看短剧领金币 + 去领取」→ 点击
  等待详情页或领金币控件（先出现入口就点它）
  超时但已离开任务中心 → 认定为广告页，交给 run()

run:
  左上角红包控件变成「查看收益/查收益」→ 任务已完成，return
  max_minutes/max_episodes/max_dramas 仅调试用；默认不限时
  不在详情页:
      广告 → 等 10s 上滑跳过
      有「看全集」或「观看完整短剧，继续领金币」→ 点击进入详情页
      落在任务中心（GrowthRnActivity）→ 按返回回首页信息流
      都没有 → 连续无入口 +1；上滑；达到 max_dead → return
  在详情页:
      每 5s 轮询「第N集/全M集」、完成状态和广告
      出现「分享给朋友」浮层 → 按返回关闭，继续看（不算离开）
      本剧累计 30~40 分钟 → 退出详情页 + 回信息流 + 上滑刷新到下一部
      每集看 30~45 秒 → 上滑下一集，确认集数变化
      每 180 秒或每 5 集 → 回信息流确认红包控件；未完成则重新点入口
      广告 → 等 10s 上滑跳过
  退出详情页/本剧结束 → 回信息流/处理任务中心落点 → 上滑下一条视频 → 回到开头

finish:
  nav.ensure(TASK_CENTER)
    → ShortDramaModule.leave_step: 挽留框「狠心离开」→ 顶部返回 → 返回键
```

### 14.4 参数

| 参数 | 位置 | 默认值 | 说明 |
|---|---|---|---|
| `SHORT_DRAMA_TASK_TITLE` | apps/kuaishou/spec.py | 看短剧领金币 | 日常任务行标题 |
| `SHORT_DRAMA_TASK_TITLE_RULE` | apps/kuaishou/spec.py | `{"titles": (SHORT_DRAMA_TASK_TITLE,)}` | 入口标题匹配规则 |
| `SHORT_DRAMA_WIDGET_TEXT` | apps/kuaishou/spec.py | 看短剧 | 左上角领金币控件文案 |
| `SHORT_DRAMA_EARNINGS_TEXT` | apps/kuaishou/spec.py | 查看收益 | 红包变成该文案 → 任务完成，结束 |
| `SHORT_DRAMA_EARNINGS_TEXTS` | apps/kuaishou/spec.py | 查看收益/查收益 | 完成态兼容的两种文案 |
| `SHORT_DRAMA_CTA_HINT` | apps/kuaishou/spec.py | 完整短剧 | 「查看/观看完整短剧…」入口 |
| `SHORT_DRAMA_FULL_SERIES_TEXT` | apps/kuaishou/spec.py | 看全集 | 信息流左下角全集入口 |
| `SHORT_DRAMA_EPISODE_SECONDS_MIN/MAX` | apps/kuaishou/spec.py | 30/45s | 每集看多久后上滑下一集 |
| `SHORT_DRAMA_ROTATE_MINUTES_MIN/MAX` | apps/kuaishou/spec.py | 30/40min | 一部短剧看多久后换下一部 |
| `SHORT_DRAMA_AD_SKIP_WAIT` | apps/kuaishou/spec.py | 10s | 广告出现后多久尝试上滑跳过 |
| `SHORT_DRAMA_DETAIL_TITLE_RID` | apps/kuaishou/spec.py | nasa_detail_title_serial_info | 详情页无控件时的锚点 |
| `SHORT_DRAMA_CAPTION_RID` | apps/kuaishou/spec.py | element_caption_label | 详情页「第N集」 |
| `SHORT_DRAMA_TOTAL_RID` | apps/kuaishou/spec.py | nasa_continue_title | 「全M集」 |
| `SHORT_DRAMA_FEED_EPISODE_RID` | apps/kuaishou/spec.py | tube_panel_episode_name | 信息流「第N集」，用于排除 |
| `SHORT_DRAMA_FEED_PANEL_RID` | apps/kuaishou/spec.py | tube_tk_info_panel | 信息流短剧信息面板，面板内无 rid 的集数也排除 |
| `SHORT_DRAMA_STATUS_CHECK_INTERVAL` | apps/kuaishou/spec.py | 180s | 详情页内回信息流确认完成状态的间隔（0 = 不检查） |
| `SHORT_DRAMA_STATUS_CHECK_EPISODES` | apps/kuaishou/spec.py | 5 | 每看 N 集回信息流确认一次（0 = 不检查） |
| `SHORT_DRAMA_SHARE_PANEL_TEXT` | apps/kuaishou/spec.py | 分享给朋友 | 详情页分享浮层锚点（关闭后继续） |
| `SHORT_DRAMA_SHARE_PANEL_RID` | apps/kuaishou/spec.py | share_to_layout | 分享浮层 rid |
| `SHORT_DRAMA_LEFT_CONFIRM` | apps/kuaishou/spec.py | 3 | 连续 N 次读不到锚点才认定页面切换 |
| `SHORT_DRAMA_SAMPLE_INTERVAL` | apps/kuaishou/spec.py | 5.0s | 集数/完成状态轮询间隔 |
| `SHORT_DRAMA_MAX_DEAD` | apps/kuaishou/spec.py | 5 | 连续无短剧入口 → 结束 |
| `SHORT_DRAMA_MAX_MINUTES` | apps/kuaishou/spec.py | 0 | 调试用总时长上限；0 = 不限 |
| `max_episodes` / `max_dramas` | 任务参数 | 0 | 调试：最多看 N 集/N 部 |

任务不读进度弧，进度弧测量代码仅保留在 `ShortDramaRingOverlay` 中。

对应命令行：`--short-drama-minutes` / `--max-episodes` / `--max-dramas` /
`--drama-interval` / `--drama-episode-min` / `--drama-episode-max` /
`--drama-rotate-min` / `--drama-rotate-max` / `--drama-max-dead`。
配置文件里直接写任务构造参数。

## 16. 连续打卡白拿好礼（2026-11 真机实测，1080×2340）

### 16.1 入口与页面

| 项 | 实测值 |
|---|---|
| 任务中心入口 | 2026-12 起行标题 `text="连续打卡 白拿好礼"` + 右侧 `content-desc="去打卡"`；旧版为 `text="连续打卡白拿新款手机"` + `content-desc="去领取"`（`text` 为空）。入口由 `CHECKIN_TASK_TITLE_RULE` 通配匹配 `^连续打卡.*白拿.*$`（兼容新旧标题），按钮文案作为行状态信息传递 |
| 入口位置 | 任务中心列表很长且懒加载，实测同一版本有时在第 1 屏、有时在列表底部 |
| 进入后 Activity | `com.yxcorp.gifshow.webview.KwaiYodaWebViewActivity` |
| 页面标题 | `完成365天打卡任务 白拿好礼`（H5 TextView） |
| 今日进度 | `今日打卡任务` + `X/Y`（两个 TextView，同一行）；实测三子任务时为 `0/3` |
| 子任务行 | `观看精彩视频`（`看5分钟完成打卡`）/ `每日签到`（`点击签到按钮`）/ `观看广告（n/10）`（`观看10个广告完成打卡`）/ `下载并体验XXX`（如 `下载并体验元宝`，`问问 AI，完成一次有效体验`）；右侧 `android.widget.Button` |
| 子任务按钮 | 视频/广告都是 `text="去观看"`；签到 `text="去签到"`；下载体验初始 `text="去下载"`，触发后变 `text="去体验"`（仍待完成）；完成后 `text="已完成"`；只能靠同一行标题区分 |
| 子任务弹窗 | 底部抽屉，`text="可任选一方式完成任务"`；底部按钮 `Button "去看视频" / "去看广告" / "去下载"`，bounds `[198,1965][882,2154]`；右上角 X 是匿名 `android.view.View`（`[963,942][1041,1020]`），现有 `CloseButtonOverlay` 的 anonymous 链路找不到 |
| 下载体验子任务 | 行按钮「去下载」→ 弹窗默认选中「1.下载指定APP并体验」，底部「去下载」→ 跳到华为应用市场 `com.huawei.appmarket/...DisFullDetailActivity`；等待 30 秒后 `Device.launch()` 拉回快手仍在打卡 H5，弹窗保持打开（需关闭）；行按钮变「去体验」，进度 `X/Y` 不立即增加，本次运行直接跳过该子任务 |
| 视频子任务 | 弹窗「去看视频」→ HomeActivity 视频流；左上角挂件 `resource-id=com.kuaishou.nebula:id/pendant_task_status`，`text="倒计时 mm:ss"`；视频播完停「点击重播」，上滑后倒计时继续 |
| 广告子任务 | 弹窗「去看广告」→ `AwardVideoPlayActivity`；倒计时结束「已成功领取奖励」后按一次返回回到打卡 H5，行标题 `观看广告（n/10）` 递增；弹窗保持/重新打开 |
| 弹窗第二项 | `跳过今日任务 / 快速通`，消耗 800（视频）或 9000（广告）金币，**自动化不能点** |
| 完成态 | `X == Y`（实测签到后 `0/1` → `1/1`）；按钮变灰但仍 `clickable=true` |
| 快速通图标 | 每行右上角 `Image "快速通"` 与按钮顶部重叠；`click_bounds` 的 ±24px 抖动可能误触，子任务点击固定取按钮下部中心 |

与任务中心顶部的自绘 WebView 不同，这个 H5 的文案**会进入无障碍树**，
不需要 OCR / 颜色标定。首帧可能只有 `webview` 骨架、H5 尚未渲染，因此
`CheckinView.wait_visible()` 需要轮询到 `今日打卡任务` 出现。

### 16.2 模块与任务

- `modules/checkin.py`：
  - `CheckinModule.detect()`：`今日打卡任务`（66）→ `完成365天打卡任务`
    （64，H5 渲染中兜底）；有 `去` 开头的 Button 时附加 `checkin_pending`；
  - `CheckinModule.leave_step()`：按一次返回即回任务中心；
  - `Subtask(title, hint, button, progress)`：把同一行的标题和按钮配对；
    `key` 去掉 `（n/m）`，作为重试计数的稳定 key；
  - `find_pending_subtasks()`：只返回**左侧有同一行标题**的 Button，
    两个「去观看」靠标题区分，弹窗底部「去看视频/去看广告」不会混入；
  - `CheckinView`：`progress()` / `pending_subtasks()` / `subtask()` /
    `tap_subtask()`（点按钮下部中心）/ `wait_subtask_done()` /
    `wait_subtask_progress()` / 弹窗 `popup_open()/tap_popup_action()/
    close_popup()` / 视频 `video_countdown_seconds()`；
  - 识别只认 `android.widget.Button`，避免把「更多」「更换好礼」「查看」
    等可点击文字当成子任务按钮。
- `modules/ad_video.py`：新增 `AdSession.watch_one()` / `leave_to()`，
  把「普通/直播/惊喜活动广告的识别与领取」和「退出广告页到目标模块」
  从 `WatchAdTask` 抽出来；`WatchAdTask` 与打卡广告子任务共用。
- `modules/video_feed.py`：新增 `VideoFeedView.swipe_next()`，
  把「上滑 + 转场/误入其它页面后的视频流恢复」从 `WatchVideoTask` 抽出来；
  打卡视频子任务共用。
- `overlays/daily_task_entry.py`：`find_rows_by_rule()` 按任务标题规则匹配行，
  标题/按钮文本同时兼容 `text` 与 `content-desc`，返回统一 `TaskEntry`；
  标题点击范围收窄到左侧避开右侧遮挡。
- `modules/task_center.py`：`find_task_row(task_key, scrolls)` /
  `find_task_rows(task_key)` 按任务键查行，就地找不到时回顶再逐屏下滑；
  入口位置随版本/账号变化，不能只回顶查找。
- `tasks/checkin_phone.py`（任务键 `checkin-phone`）：
  `can_start` → 已在活动页则检查是否已完成；在任务中心则交给 `start()`
  深滚动找入口 → 点击标题 → `run()` 循环处理待完成子任务 →
  `_run_pending()` 按行标题分流：
  - 观看精彩视频：弹窗「去看视频」→ 等待挂件倒计时 → 停滞上滑 →
    归零/消失后回任务中心再重进 H5 校验；
  - 每日签到：点按钮 → 等这一行「已完成」；
  - 观看广告：弹窗「去看广告」→ `AdSession` 看完一个 → 回 H5 →
    `观看广告（n/10）` 递增 → 循环到该行完成；
  - 下载并体验XXX：点击行按钮 → 弹窗「去下载」→ 等待离开快手（跳到
    应用商店）→ 等 `download_wait`（默认 30 秒）→ `Device.launch()` 拉回
    快手并确认回到打卡页 → 关闭弹窗 → 记入本轮跳过集合，继续下一个子任务；
  → `X == Y` 时结束（只剩已跳过的下载体验任务时也结束）→ `finish()` 由
  `CheckinModule.leave_step()` 返回任务中心。

### 16.3 参数

| 参数 | 位置 | 默认值 | 说明 |
|---|---|---|---|
| `CHECKIN_TASK_TITLE` | apps/kuaishou/spec.py | 连续打卡 白拿好礼 | 任务中心行标题（2026-12 起） |
| `CHECKIN_TASK_TITLE_ALIASES` | apps/kuaishou/spec.py | 连续打卡白拿新款手机 | 旧版行标题 |
| `CHECKIN_TASK_TITLES` | apps/kuaishou/spec.py | 上面两者 | 入口查找时依次尝试 |
| `CHECKIN_TASK_TITLE_RE` | apps/kuaishou/spec.py | `^连续打卡.*白拿.*$` | 入口标题通配匹配正则 |
| `CHECKIN_TASK_TITLE_RULE` | apps/kuaishou/spec.py | `{"patterns": (CHECKIN_TASK_TITLE_RE,)}` | 入口标题匹配规则 |
| `CHECKIN_PAGE_HINT` | apps/kuaishou/spec.py | 今日打卡任务 | 活动页锚点（主） |
| `CHECKIN_PAGE_TITLE_HINT` | apps/kuaishou/spec.py | 完成365天打卡任务 | H5 渲染中兜底锚点 |
| `CHECKIN_PROGRESS_RE` | apps/kuaishou/spec.py | `(\d+)\s*/\s*(\d+)` | 今日进度 X/Y |
| `CHECKIN_BUTTON_CLASS` | apps/kuaishou/spec.py | android.widget.Button | 子任务按钮 class |
| `CHECKIN_PENDING_PREFIX` | apps/kuaishou/spec.py | 去 | 待完成按钮文案前缀 |
| `CHECKIN_DONE_TEXT` | apps/kuaishou/spec.py | 已完成 | 子任务完成后的按钮文案 |
| `CHECKIN_ACTIVITY_HINT` | apps/kuaishou/spec.py | KwaiYodaWebViewActivity | 活动页 Activity（跳过起点视觉识别） |
| `CHECKIN_ENTER_TIMEOUT` | apps/kuaishou/spec.py | 15s | 点击去领取后等 H5 渲染 |
| `CHECKIN_ENTRY_SCROLLS` | apps/kuaishou/spec.py | 30 | 任务中心最多下滑查找多少屏 |
| `CHECKIN_ACTION_TIMEOUT` | apps/kuaishou/spec.py | 15s | 点击子任务后等按钮变「已完成」 |
| `CHECKIN_ROUND_DELAY_MIN/MAX` | apps/kuaishou/spec.py | 1~3s | 子任务之间的随机间隔 |
| `CHECKIN_MAX_ROUNDS` | apps/kuaishou/spec.py | 20 | 单次运行处理子任务次数上限（安全阀） |
| `CHECKIN_MAX_ATTEMPTS` | apps/kuaishou/spec.py | 2 | 普通子任务（签到等）尝试上限 |
| `CHECKIN_NAV_MAX_ATTEMPTS` | apps/kuaishou/spec.py | 3 | 视频/广告子任务尝试上限 |
| `CHECKIN_SUBTASK_PROGRESS_RE` | apps/kuaishou/spec.py | `[（(](\d+)/(\d+)[）)]` | 行标题里的子任务进度 |
| `CHECKIN_SUBTASK_TAP_Y_RATIO` | apps/kuaishou/spec.py | 0.75 | 点按钮下部中心，避开「快速通」 |
| `CHECKIN_AD_MAX_ADS` | apps/kuaishou/spec.py | 15 | 广告子任务单次安全上限 |
| `CHECKIN_AD_MAX_FAILURES` | apps/kuaishou/spec.py | 3 | 连续广告失败 → 放弃广告子任务 |
| `CHECKIN_AD_PROGRESS_TIMEOUT` | apps/kuaishou/spec.py | 10s | 回 H5 后等行内进度增加 |
| `CHECKIN_POPUP_HINT` | apps/kuaishou/spec.py | 可任选一方式完成任务 | 子任务弹窗锚点 |
| `CHECKIN_POPUP_ACTION_VIDEO/AD/DOWNLOAD` | apps/kuaishou/spec.py | 去看视频 / 去看广告 / 去下载 | 弹窗底部按钮 |
| `CHECKIN_DOWNLOAD_TITLE_PREFIX` | apps/kuaishou/spec.py | 下载并体验 | 下载体验子任务行标题前缀 |
| `CHECKIN_DOWNLOAD_WAIT` | apps/kuaishou/spec.py | 30s | 跳到应用商店后的等待时间（任务参数 `download_wait`） |
| `CHECKIN_DOWNLOAD_LAUNCH_TIMEOUT` | apps/kuaishou/spec.py | 12s | 点击去下载后等待离开快手的上限 |
| `CHECKIN_DOWNLOAD_RETURN_TIMEOUT` | apps/kuaishou/spec.py | 15s | 拉回快手后等待回到打卡页的上限 |
| `CHECKIN_POPUP_BUTTON_Y_RATIO` | apps/kuaishou/spec.py | 0.89 | 弹窗按钮不在无障碍树时的兜底点 |
| `CHECKIN_VIDEO_COUNTDOWN_RID` | apps/kuaishou/spec.py | `...:id/pendant_task_status` | 视频倒计时挂件 |
| `CHECKIN_VIDEO_COUNTDOWN_RE` | apps/kuaishou/spec.py | `倒计时\s*(\d+):(\d+)` | 倒计时解析 |
| `CHECKIN_VIDEO_STALL_POLLS` | apps/kuaishou/spec.py | 2 | 倒计时连续不变 → 上滑 |
| `CHECKIN_VIDEO_POLL_INTERVAL` | apps/kuaishou/spec.py | 3s | 倒计时采样间隔 |
| `CHECKIN_VIDEO_MAX_SECONDS` | apps/kuaishou/spec.py | 0 | 固定安全上限；0 = 取消，只按倒计时 + 缓冲 |
| `max_rounds` / `action_timeout` / `max_attempts` | 任务参数 | 同上 | 配置文件和 `--max-checkin` 可覆盖 |
| `nav_max_attempts` / `ad_max_ads` / `ad_max_failures` / `video_*` / `download_wait` | 任务参数 | 同上 | 配置文件可直接覆盖 |

### 16.4 扩展子任务

组合任务后续增加新的今日打卡子任务时：

1. 子任务如果只是「点一下按钮就完成」，`_run_pending()` 的默认分支
   会自动处理（按行标题等待「已完成」）；
2. 需要跳转页面的，在 `_run_pending()` 里按**行标题关键字**增加一个
   handler（不要再按按钮文案，两个跳转子任务都叫「去观看」）；
   页面识别/退出复用对应模块与 Navigator；
3. 子任务自己的进度如果写在标题里（如 `（n/10）`），用
   `Subtask.progress` 读取；时间型（如看 5 分钟）优先读页面上的倒计时，
   不要把分钟数写死在任务里；
4. 结束条件保持 `今日打卡任务 X/Y` 的 `X == Y`，不随子任务增加而改变。

## 17. 看小说领金币（2026-12 真机实测，1080×2340）

### 17.1 入口与页面

| 项 | 实测值 |
|---|---|
| 任务中心入口 | 行标题 `看小说领金币` + 右侧按钮 `领福利`（旧版本可能是「去领取」） |
| 频道页 Activity | `com.kuaishou.novel.home.NovelHomeActivity` |
| 频道页锚点 | `home_root` / `task_recycle` / `task_item_root`（`growth_novel_plugin`）或 Activity `NovelHomeActivity`；兼容旧版 `最近阅读`、`推荐小说`、`book_name`、`book_module_title`；冷启动无阅读历史时页面只有福利卡片 + 排行榜（`ug_novel_rank_list_*`），仍可识别 |
| 书名 / 点击 | `growth_novel_plugin:id/book_name`；同区块有可点击的 `book_group` / `ViewGroup`，点书名文字即可进入阅读页 |
| 选书策略 | **默认只选最近阅读**；部分设备频道页还有「排行榜/热门榜」等可点击标签，选书优先 `book_name` 并跳过榜单标签 |
| 阅读页 Activity | `com.kuaishou.novel.home.read.ReaderActivityV2` |
| 阅读页锚点 | `pageTitleTv`（章节标题）、`pageContentTextView`（正文）；底部工具栏（上一章/下一章/目录）会自动隐藏 |
| 金币控件 | `growth_novel_plugin:id/coin_text`（仅用于识别阅读页信号，任务不再依赖金币进度） |
| 顶部福利卡片 | 横向排列三张卡片（签到 / 时长 / 阅读），顺序不固定、点击后会重排，支持左右滑动；容器 `task_item_root`，标题 `task_item_title`，副标题 `task_item_sub_title`，按钮 `task_item_button`，阶段标签 `stage_item_text` |
| 卡片状态 | 签到：`今日签到领X金币`+`立即领取` → `明日签到领X金币`+`明日再来`；时长：`再看N分钟可领X金币`+`去阅读`（阶段 `已领/60分钟/120分钟`）→ `已看N分钟可领X金币`+`立即领取`；阅读：`边看小说边赚金币`+`立即领取`（`有N金币可领取`）→ 按钮变 `去阅读`（`累计获得N金币`） |
| 卡片横向滑动 | 慢速拖动（duration 0.8s、约 0.4 屏宽）无惯性；**最左端大幅右滑会触发页面返回**，回滚必须按卡片剩余可见宽度小步进行，最左端 100px 小步过冲不会返回 |
| 翻页 | 正文区域**左滑**（屏宽 85%→15%、屏高 55%）翻下一页；「下一章」按钮常驻，点了会跳章，不能用作翻页 |
| 书籍介绍页 | 推荐小说可能先落在介绍页（`tv_intro_text`，无 `pageTitleTv`/`pageContentTextView`）；左滑一次进入正文，最多重试 2 次 |
| 中途广告 | 广告卡片容器 `pageAdPageView` / `fl_ad_parent` / `fl_ad_container`；整张卡片可点，关闭 X 是右上角 30×30 匿名 ImageView（实测 `[873,454][903,484]`，点 `(888,469)` 可关闭） |
| 退出 | 阅读页返回 → 频道；频道返回 → 任务中心；有退出确认弹窗时点「确定/退出」 |

### 17.2 模块与任务

- `modules/novel.py`（基础模块 `ModuleId.NOVEL`，priority 64）：
  - `NovelModule.detect()`：阅读页锚点/按钮 70 分，频道页区块 68 分；
    任务中心里的「看小说领金币」入口不是小说页；
  - `NovelModule.leave_step()`：退出确认弹窗 → 返回键，由 Navigator 循环到任务中心；
  - `NovelView`：`open_book()`（默认只选最近阅读；没有时才回退推荐小说；
    选书优先 `book_name`，跳过「排行榜/热门榜」等标签）、
    `enter_from_intro()`（介绍页左滑进正文）、`turn_page()`（正文左滑；
    仅「下一页」按钮可兜底）、`finished()`、`wait_visible()/wait_reader()`；
    两个独立的卡片操作：
    - `read_reading_progress()`：**只横向滑动、不点击卡片**，从最左扫到最右
      收集三张卡片的完整帧，从「时长」卡片解析服务端已读分钟
      （`已看N分钟` 直接取 N；`再看N分钟` = 下一个未领取阶段分钟 - N）；
    - `claim_ready_rewards()`：横向滑动读取每张卡片状态（签到是否已签到、
      时长是否完成、阅读是否领取），逐个点击完整可见的「立即领取」，
      点击后卡片会重排/回到最左，所以每轮重新扫描，直到没有可领取项；
  - `scan_cards()` / `_move_to_leftmost()`：卡片列表是自由滚动的
    RecyclerView（不吸附），最左端再右滑会触发页面返回，因此回滚时按左侧
    被裁切卡片的剩余可见宽度右滑，左侧卡片完整可见但 x1 小于左边距时用
    100px 小步试探，卡片不再移动即到最左；最左端 100px 过冲不会返回。
- `tasks/watch_novel.py`（任务键 `watch-novel`）：
  - `can_start`：在小说页或任务中心都返回 True，由 `start()` 深滚动查找入口
    （入口可能在列表底部）；`is_done` 需要横向滑动卡片才能判断，返回 None；
  - `run`：循环「进入小说频道 → 读取服务端已读分钟 → 是否完成」：
    - 已读 ≥ 目标（默认 120 分钟）→ 反复调用领奖函数直到都领取 → `DONE`；
    - 时长卡片有已达阶段可领取（`已看N分钟…` + 立即领取）但已读 < 目标 →
      服务端此时只显示已达阶段分钟数（真实累计分钟要领取后才会在下一阶段
      `再看N分钟` 显示），先领奖再重新读取进度，避免把进度读小后重复阅读；
      连续 `NOVEL_CLAIM_STALL_LIMIT` 次领奖后进度仍不变则 `BLOCKED`；
    - 未完成 → 继续阅读 `目标 - 已读 + goal_buffer_minutes`（默认 3 分钟），
      超过 `max_minutes` 时按 `max_minutes` 读；读完回频道重复上述逻辑；
    - 读不到进度 → 按 `fallback_minutes`（默认 120 分钟）兜底读一轮，下一轮
      仍读不到才结束；兜底期间读到进度就恢复按服务端进度走；
    - 阅读页每 5~10 秒随机翻页；页面出现完成提示会提前回频道核对进度；
  - 广告覆盖：阅读中途大面积广告会吞掉左滑。任务识别 `pageAdPageView` /
    `fl_ad_container` 等广告容器、「跳过广告/关闭广告/广告/了解详情」短文案
    和 WebView/VideoView 覆盖层；关闭顺序为「跳过/关闭文字 → 右上角匿名 X →
    广告卡片下方空白区域翻页 → 返回 → 右上角固定坐标」，**不走 surprise
    整卡候选**。下方空白区域限制在广告下沿 +40px、不超过屏高 88%，
    因为实测屏幕最下方 y≈90% 是阅读进度跳转（会跳到 51.87%）。即使广告层
    没有可读文字，也会在连续 `NOVEL_PAGE_STALL_CONFIRM` 次「左滑后正文指纹
    不变」时判定被拦截并尝试恢复；
  - 结束：已读达到目标并领完奖励 → 读不到进度且兜底读完 → 页面
    `NOVEL_END_HINTS` 回频道核对 → 调试参数 `max_pages` / `max_books` →
    连续打不开小说 / 关不掉广告 / 不在小说页；
    `find_end_hint` 排除卡片 RID（`task_item_title` / `stage_item_text`
    等），弱提示「明日再来/已领完/已达上限」必须带「小说/阅读/金币/任务」
    上下文，避免卡片「明日再来」误判为阅读任务完成；
  - `finish`：回到小说频道再调用一次领奖函数，然后交给
    `NovelModule.leave_step()` 逐级返回任务中心。

### 17.3 参数

| 参数 | 位置 | 默认值 | 说明 |
|---|---|---|---|
| `NOVEL_TASK_TITLE` | apps/kuaishou/spec.py | 看小说领金币 | 任务中心行标题 |
| `NOVEL_TASK_TITLE_RULE` | apps/kuaishou/spec.py | `{"titles": (NOVEL_TASK_TITLE,)}` | 入口标题匹配规则 |
| `NOVEL_ENTRY_SCROLLS` | apps/kuaishou/spec.py | 30 | 任务中心最多下滑查找屏数 |
| `NOVEL_CHANNEL_HINTS/RIDS` | apps/kuaishou/spec.py | 最近阅读、推荐小说… | 旧版频道页锚点 |
| `NOVEL_HOME_ACTIVITY_HINTS` / `NOVEL_HOME_RIDS` / `NOVEL_RANK_RIDS` | apps/kuaishou/spec.py | NovelHomeActivity、home_root、task_recycle、ug_novel_rank_list_* | 新版频道页结构锚点与兜底 |
| `NOVEL_READER_HINTS/RIDS` | apps/kuaishou/spec.py | 上一章、目录、pageTitleTv… | 阅读页锚点 |
| `NOVEL_READER_COIN_RID` | apps/kuaishou/spec.py | `...:id/coin_text` | 金币控件（仅识别信号） |
| `NOVEL_CARD_ROOT/TITLE/SUB_TITLE/BUTTON/STAGE_RID` | apps/kuaishou/spec.py | `task_item_root` 等 | 频道顶部三张福利卡片控件 |
| `NOVEL_CARD_CLAIM_TEXT` / `NOVEL_CARD_GO_READ_TEXT` | apps/kuaishou/spec.py | 立即领取 / 去阅读 | 卡片按钮状态 |
| `NOVEL_END_HINTS` | apps/kuaishou/spec.py | 今日已完成 / 明天再来… | 任务完成提示 |
| `NOVEL_END_EXCLUDE_RIDS` | apps/kuaishou/spec.py | task_item_title 等 | 卡片文案，不能当页面完成 |
| `NOVEL_END_CONTEXT_HINTS` | apps/kuaishou/spec.py | 小说/阅读/金币/任务 | 弱完成提示的上下文要求 |
| `NOVEL_TURN_SWIPE_X1/X2/Y_RATIO` | apps/kuaishou/spec.py | 0.85 / 0.15 / 0.55 | 左滑翻页轨迹 |
| `NOVEL_TURN_SWIPE_DURATION` | apps/kuaishou/spec.py | 0.45s | 左滑时长 |
| `NOVEL_INTRO_RIDS` / `NOVEL_INTRO_ATTEMPTS` | apps/kuaishou/spec.py | tv_intro_text… / 2 | 介绍页识别与进入正文重试 |
| `NOVEL_OPEN_SETTLE` | apps/kuaishou/spec.py | 2.0s | 点书后等待页面稳定 |
| `NOVEL_LEFT_CONFIRM` | apps/kuaishou/spec.py | 3 | 连续 N 次读不到阅读页才认为离开 |
| `NOVEL_AD_SKIP/LABEL/CLOSE_HINTS` | apps/kuaishou/spec.py | 跳过广告/广告/关闭… | 阅读页广告识别与关闭文案 |
| `NOVEL_AD_MIN_AREA_RATIO` | apps/kuaishou/spec.py | 0.30 | 大面积广告层最小占比 |
| `NOVEL_AD_MAX_FAILURES` | apps/kuaishou/spec.py | 10 | 连续关不掉广告 → 结束 |
| `NOVEL_AD_SKIP_TAP_OFFSET` | apps/kuaishou/spec.py | 40px | 无关闭控件时点广告下沿下方 |
| `NOVEL_AD_SKIP_MAX_Y_RATIO` | apps/kuaishou/spec.py | 0.88 | 下方点击最高位置，避开底部进度跳转 |
| `NOVEL_PAGE_STALL_CONFIRM` | apps/kuaishou/spec.py | 3 | 正文指纹连续不变 → 判定被拦截 |
| `NOVEL_PAGE_INTERVAL_MIN/MAX` | apps/kuaishou/spec.py | 5 / 10s | 翻页随机间隔 |
| `NOVEL_READING_TARGET_MINUTES` | apps/kuaishou/spec.py | 120 | 每日阅读目标分钟数 |
| `NOVEL_READING_GOAL_BUFFER_MINUTES` | apps/kuaishou/spec.py | 3.0 | 目标分钟之外的缓冲 |
| `NOVEL_FALLBACK_MINUTES` | apps/kuaishou/spec.py | 120.0 | 读不到进度时的兜底阅读分钟数 |
| `NOVEL_FALLBACK_MAX_ROUNDS` | apps/kuaishou/spec.py | 1 | 兜底读一轮后仍读不到 → 结束 |
| `NOVEL_CLAIM_STALL_LIMIT` | apps/kuaishou/spec.py | 3 | 已达阶段连续领取后进度仍不变 → 结束 |
| `NOVEL_READING_DONE_RE` / `NOVEL_READING_REMAIN_RE` | apps/kuaishou/spec.py | `已看N分钟` / `再看N分钟` | 时长卡片服务端阅读进度 |
| `NOVEL_CARD_SWIPE_*` / `NOVEL_CARD_ROLLBACK_MAX_SWIPES` | apps/kuaishou/spec.py | 0.31 / 0.40 / 0.8s / 1.2s / 12 | 卡片横向滑动与安全回滚 |
| `NOVEL_CARD_RIGHT_PROBE_PX` | apps/kuaishou/spec.py | 100px | 回滚最左的小步试探（过冲不返回） |
| `NOVEL_MAX_MINUTES` | apps/kuaishou/spec.py | 0 | 单次阅读最大分钟数（0 = 不限） |
| `NOVEL_MAX_OPEN_FAILURES` | apps/kuaishou/spec.py | 3 | 连续打不开小说 → 结束 |
| `max_minutes` / `max_pages` / `max_books` / `page_interval_*` / `target_minutes` / `fallback_minutes` / `goal_buffer_minutes` | 任务参数 | 同上 | 配置文件与 CLI 可覆盖 |

## 18. 2026-12 架构升级（多应用 / 断点 / 多设备 / 恢复 / 日志）

本节记录在原有「模块 + 控件 + 任务」架构之上新增的运行时层。原有任务算法、
视觉阈值和采样节奏保持不变。

### 18.1 分层

```text
main.py
  └─ coinpilot/cli.py                 参数解析、单设备装配、fleet 分发
       ├─ coinpilot/fleet.py         多设备 supervisor
       │    └─ coinpilot/worker.py   每台设备一个进程
       └─ PlanRunner                 按配置执行
            ├─ AppSession             应用会话（AppProfile）
            │    ├─ Navigator        识别 / 退出 / 重启
            │    ├─ Recognizer + modules/ + overlays/
            │    └─ tasks/            该应用的任务
            ├─ RunState              任务级断点
            │    └─ StatefulTaskRunner
            ├─ TaskExecutor          Watchdog + 恢复阶梯
            ├─ IncidentRecorder      事故现场
            └─ RunLog                run.log / events.jsonl / summary
```

### 18.2 应用边界

`coinpilot/apps/base.py`：

| 字段 | 说明 |
|---|---|
| `key` / `label` / `package` | 应用键、中文名、Android 包名 |
| `aliases` | CLI/配置别名，如 `ks` / `快手` |
| `spec` | 应用常量命名空间（当前快手指向 `apps/kuaishou/spec.py`） |
| `vision` | 视觉识别模块 |
| `build_modules()` / `build_overlays()` / `build_views()` / `detect_overlays()` | 页面模块、叠加控件、页面门面工厂和控件识别器 |
| `tasks` | 该应用的任务注册表 |
| `home_activity_hint` / `visual_skip_activity_hints` | 起点页/广告页识别 |

- `AppSession` 负责把设备 + 应用档案装配成 Navigator、Recognizer 和 `TaskContext`；
- `AppSession` 要求每个应用提供 `detect_overlays()`，防止非快手页面使用快手控件识别规则；
- `Navigator` 通过 `AppProfile.build_views()` 装配页面门面，要求提供
  `ModuleId.TASK_CENTER`；公共导航器不再直接构造快手页面门面；
- 快手业务配置源为 `apps/kuaishou/spec.py`；`coinpilot/apps/kuaishou/spec.py` 仅保留兼容导出，
  新应用不应从该兼容模块读取快手常量；
- `Navigator` 不再写死 `config.APP_PACKAGE`，前台判断/启动/重启都使用 `app.package`；
- `AppSession.deactivate()` 用 force-stop 停用旧应用，供混合应用调度切换；
- 当前注册 `kuaishou` 与 `hema`；新增应用应提供自己的模块、控件、页面门面和任务工厂，
  再在 `apps/registry.py` 注册。快手业务仍直接使用 `apps/kuaishou/spec.py`，应用隔离还需逐步完成。

配置 `version = 2` 支持：

```toml
default_app = "kuaishou"
app_grouping = "consecutive"        # consecutive / by_app / none
app_switch_interval = "random(10, 30)"

[[tasks]]
app = "kuaishou"
task = "watch-video"
```

`version = 1` 仍兼容，等价于 `default_app = "kuaishou"`。

### 18.3 任务级断点

状态文件：

```text
state/<设备>/<state_key>/<YYYY-MM-DD>.json
```

- 状态按自然日分开；`[resume].day_reset_hour`/顶层 `day_reset_hour` 可调整日界；
- 条目键是 `PlanItem.item_id`：显式 `id` 优先，否则自动 `app:task:序号`；
- 状态机：`pending` / `running` / `done` / `unavailable` / `failed` / `limit` / `interrupted`；
- `done` 跳过；`verify_done = true` 时对支持 `is_done(ctx)` 的任务再复核；
- `running`（进程中途退出）下次从头重做该任务；
- `failed` / `interrupted` 按 `[resume].max_attempts` 重试；
- `unavailable` 不当作完成，下次重新检查 `can_start()`；
- 已开始过的任务复用状态里的参数，未开始的任务重新抽样；
- 轮次只有所有条目到达终态才标记 `done`；否则保留断点供下次重试；
- 方案 SHA-256 变化时重开已完成轮次，已完成条目仍会跳过，新条目会执行；
- 同一台设备使用 `state/<设备>/.device.lock` 防止并发运行。

CLI：

```bash
python main.py --config configs/daily.toml --status
python main.py --config configs/daily.toml --fresh
```

### 18.4 多设备

```text
main.py --config daily.toml --fleet configs/devices.toml
  └─ fleet.py
       ├─ 解析设备清单 / adb 设备
       ├─ 无线预连接（adb connect + 重试）
       ├─ 统一 start_at
       └─ 每台设备启动 one worker process
```

- `configs/devices.toml` 支持 `serial` / `name` / `apps` / `enabled` / `start_delay`；
- serial 带端口 = 无线，不带端口 = USB；
- 无线设备自动 `adb connect`，预连接失败默认跳过；`--require-all` 整体退出；
- 多设备默认同步启动；`--start-lead` 预留应用启动时间，`--no-sync-start` 关闭；
- 每台设备独立进程、日志、状态和 `.device.lock`；
- `logs/fleet-<时间>/` 包含 `supervisor.log`、`summary.json`、
  每台设备的 `console.log` 和独立 run 目录。

### 18.5 卡死恢复与事故现场

`coinpilot/runtime/recovery.py`：

- Watchdog 两个时钟：
  - `io_timeout`：设备操作（dump/截图/tap/swipe/back/launch）；
  - `progress_timeout`：任务主循环里的 `ctx.progress()` / `task_progress()`；
- `Device._touch_io()` 在每次设备操作前 `check()` 并刷新 IO 时钟；
- `RecoveryRequested` 继承 `BaseException`，避免被任务里的 `except Exception` 吞掉；
- 恢复阶梯（`[recovery].max_recoveries`）：
  1. `task.recover(ctx, reason)`；
  2. `Navigator.ensure(TASK_CENTER)`；
  3. `AppSession.restart()`；
  4. `AppSession.deactivate()` + `ensure_home()`；
  5. 仍失败 → 任务失败，继续后续任务；
- `start()` 返回 False（入口不存在/页面未就绪）直接记为 `unavailable`，
  不进入恢复循环；
- 事故目录 `debug/incidents/<时间>_<设备>_<应用>_<任务>_<pid>/`：
  `incident.json`、`screen_before.png`、`ui_before.xml`、
  `screen_after.png`、`ui_after.xml`、`log_tail.txt`；
- `incident.json` 包含 item_id、参数、卡死原因、恢复次数、模块识别、
  当前 Activity、分辨率；
- `capture_on_start_end`、`screenshot_on_error`、`keep_days` 可配置。

### 18.6 日志

`[logging]` 配置：

```toml
[logging]
dir = "logs"
level = "INFO"
console = true
file = true
jsonl = true
max_bytes = 10000000
backup_count = 10
keep_days = 14
log_tail_lines = 500
```

每次运行输出：

```text
logs/<设备>/<日期>/<方案>/<run_id>/
  run.log
  events.jsonl
  summary.json
```

- 日志上下文通过 `contextvars` 注入设备/应用/轮次/item/task；
- `events.jsonl` 每条日志一行 JSON，便于后续分析；
- `--log-dir` / `--log-level` / `--no-log-file` 覆盖配置；
- `--list-tasks` / `--dry-run` 不创建日志目录。

### 18.7 兼容性与限制

- `version = 1` 配置、`--tasks`、`--rounds`、`--dry-run`、`--list-tasks` 保持兼容；
- `--tasks` 是临时模式，不读写断点状态；
- 快手模块仍直接使用 `apps/kuaishou/spec.py` 常量；新增应用应使用自己的 `spec`；
- 当前接入快手极速版与河马剧场（实验性看剧任务）；河马剧场的领奖/广告任务尚未接入；
- 多设备真实并行、部分任务入口缺失场景仍需在对应账号/版本上回归；
- 视觉阈值仍强依赖分辨率和主题，换机型需重新标定。

### 18.8 真机回归

回归记录见 [REGRESSION.md](../archive/REGRESSION.md)。2026-12-11 的 smoke2 在
PCT-AL10 1080×2310 上完成：

- 看视频 / 看广告 / 打卡 / 小说 / 宝箱：done；
- 连续刷广告 / 看短剧 / 看热门短剧：任务中心无入口，unavailable；
- 总耗时约 3 分 30 秒，exit 0；
- 热门短剧入口缺失时约 28 秒返回 unavailable，生成 1 个事故包；
- 断点配置第二次运行直接「第 1 轮已完成，跳过」；
- fleet 单设备 worker 同步启动、日志/状态隔离、汇总正常。
