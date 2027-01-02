# 抖音极速版「看视频赚金币」（watch-video）

> 真机标定：2027-01-02，抖音极速版 41.7.0（`com.ss.android.ugc.aweme.lite`）
> - 202：PCT-AL10，Android 10，1080×2310（`192.168.0.202:5555`）
> - 201：JER-AN20，Android 12，1080×2340（`192.168.0.201:5555`）—— 本次未在
>   201 上复测右上角控件（201 停在桌面），几何常量以 202 为准。

## 1. 页面链路

```text
首页信息流（起点，ModuleId.HOME；不是 home_module = EARN）
      │  右上角圆形控件：内层进度环 rid=…:id/progress，环内数字 = 今日看视频已赚金币
      │  每 sample_interval（默认 5s）读一次 OCR：
      │    · Δ ≥ epsilon（默认 1）→ 有产出，继续看
      │    · Δ < epsilon 连续 stall_samples（默认 2）次 → 无产出，上滑下一个
      │    · 控件消失（广告 / 直播 / 详情页）→ 立即上滑
      │    · 单视频 max_watch_per_video（默认 45s）安全阀 → 上滑
      ▼  每 claim_every_videos（默认 5）个视频
点右上角控件 → 赚钱任务面板第一屏（与底部「赚钱」浮标同一面板）
      │  卡片：「连续看视频30天赚44元」 描述「已打卡2天 今天可赚14545金币」
      │  按钮：
      │    · 「立即领取」  → pending_claim → 点它
      │    · 「去看视频」  → pending_watch（今日已领）→ 只记证据
      ▼
领取弹窗（OCR）：「恭喜获得看视频奖励」+「+592 金币」+「看广告再赚 1238」+「开心收下」
      │  只点「开心收下」，不点「看广告再赚 N」
      ▼
退回首页 → 重开面板复核（实测关弹窗后按钮不刷新，必须重开）
      │  按钮变「去看视频」→ 本次记 claimed
      ▼
继续看视频；max_videos / max_minutes → limit.cap
```

命令：

```bash
python main.py -s 192.168.0.202:5555 --app douyin --tasks watch-video
python main.py -s 192.168.0.202:5555 --app douyin --tasks watch-video \
  --douyin-watch-video-max-videos 10 --douyin-watch-video-claim-every 5
```

## 2. 页面结构（202 实测）

### 2.1 首页右上角金币控件

| 项 | 202 实测 |
| --- | --- |
| 外层可点击容器 | `[840,328][1080,568]`（rid 混淆短名 `kzc` / `e71`） |
| 内层进度环 | `com.ss.android.ugc.aweme.lite:id/progress`（rid 真名）`[876,364][1044,532]` |
| 环内数字 OCR 落点 | 约 `[918,385][1001,427]` |
| 点击中心 | `(960, 448)` → 约 `(0.89w, 0.19h)`，打开赚钱任务面板 |

要点：

1. **数字不在无障碍树里**（节点 `text`/`content-desc` 均为空），只能 OCR；
   进度环节点 rid 是真名 `:id/progress`，作为首选锚点，取不到时退回
   「右上角区域内无文案可点击节点」（`watch_widget_bounds`）；
2. OCR 只裁环内中间 80% 区域（`WATCH_WIDGET_INNER_RATIO=0.80`）：视频字幕
   （「文明」「银装素裹」等）会叠在环边缘，实测整屏 OCR 会读进来；裁剪 + 只认
   `^[+＋]?\d{1,7}$` 的纯数字行 + 取面积最大行，可稳定读到 3~4 位数字；
3. **数字是累计值，不是倒计时**：202 实测同一视频 35 秒内读数恒定（`625`）；
   上滑换视频后每 5 秒 +40 金币（`625 → 665 → 705 → 745 → 785`），到单视频封顶
   后不再变化（`787 → 788 → 788`）；个别视频全程不涨（读到 `1079` 恒定 40s、
   `494` 恒定 70s）。所以「5 秒内不涨」= 该视频无产出 = 该上滑；
4. 控件在广告页、直播间、详情页等页面不渲染 → `watch_widget_bounds` 返回 None
   → 任务按「控件消失」立即上滑。

### 2.2 赚钱任务面板卡片（OCR，自绘面板）

| 状态 | 标题（OCR） | 按钮（OCR） | 描述（OCR） |
| --- | --- | --- | --- |
| 待领取 | `连续看视频30天赚44元` | `立即领取` | `已打卡2天 今天可赚14545金币` |
| 已领取 | 同上 | `去看视频` | 同上（格子变 `493/13306` 等进度） |
| 完成类 | 同上 | `已领取` 等完成文案 | — |
| 读不到按钮 | — | 空 | — |
| 其它按钮 | — | `unsupported` | — |

- 标题规则：`^连续看视频\d+天赚.*$`（天数/金额随活动变）；`去看视频` 已加入
  `ROW_BUTTON_TEXTS`，否则 `rows_from_ocr` 配不到右侧按钮会判 `unknown`；
- 四个「今天」格子 `108 + 128 + 168 + 188 = 592`，与弹窗金额一致 → 「立即领取」
  是**打包领取当日 4 档里程碑**，一天一次。

### 2.3 领取弹窗（OCR）

- 标题 `恭喜获得看视频奖励`；金额大号数字 `+592` + `金币`；
- 次要按钮 `看广告再赚 1238`（**不点**，会再看广告）；主按钮 `开心收下`（只认整行文案）；
- **关闭后行状态不会立刻刷新**：202 实测点「开心收下」2 秒后行按钮仍读到
  「立即领取」；退回首页重新点控件打开面板后才读到「去看视频」。所以领取后
  复核一律「回首页 → 重开面板」；
- 余额印证：领取后重开面板「金币收益」`6925 → 7517`（+592）。

## 3. 流程与决策

1. `start()`：`HomeView.ensure()` 回首页信息流 → `wait_watch_widget()` 等控件；
   控件始终不出现 → 返回 `False`（B，框架重启自愈）；
2. `run()` 主循环（每个视频一轮）：
   - `grace`（默认 4s）等新视频开始计费；
   - `FeedSampler`（`reset_drop=-10^9`，金币累计值只增不减，没有「归零重置」）：
     基线取首次读数（读不到按 0），每次采样差 ≥ epsilon → 有产出；连续
     `stall_samples` 次无产出 → `stalled`；控件消失 → `Probe(stop="widget_missing")`；
     单视频 `max_watch_per_video` → `timeout`；
   - 无产出累加 `dead_streak`，有产出清零；
   - 每 `claim_every_videos` 个视频 → `_claim_if_any()`：
     - 点右上控件开面板（失败回退底部「赚钱」浮标）→ `locate_row("watch-video", watch_row_state)`；
     - `pending_claim` → 点按钮 → 等弹窗 → 点「开心收下」→ 等弹窗消失 → 回首页 →
       重开面板复核（`pending_watch`/`done`/`empty`/弹窗已确认都算 claimed）→
       回首页继续；
     - `pending_watch` / `done` / `not_found` / `unknown` / `unsupported` →
       记证据，不点击，回首页继续；
     - 连续 `claim_max_empty` 次没有 claimed → 本次不再检查面板；
   - `max_videos`（调试上限）/ `max_minutes`（默认 30 分钟）→ `limit.cap`；
   - 连续 `max_dead_videos`（默认 8）个视频无产出 → `limit.incomplete`；
   - 随机延时后 `swipe_up`，1.5s 内不在首页信息流则等 8s、按返回键、再回首页 tab；
3. 每轮调 `task_progress(ctx, "第 N 个视频")` 防 watchdog 误判。

## 4. 结果语义与安全约束

| 场景 | 结果 | 代码 |
| --- | --- | --- |
| 达到 `max_videos` / `max_minutes` | LIMIT | `limit.cap` |
| 连续 `max_dead_videos` 个视频无产出 | LIMIT | `limit.incomplete` |
| 点了「立即领取」但弹窗和行状态都没确认到账 | FAILED | `failed.side_effect_unconfirmed` |
| 缺少 `rapidocr_onnxruntime` | FAILED | `failed.env` |
| 回首页失败 / 控件始终缺失 / 面板打不开 / 上滑后回不到信息流 / 读卡片时离开面板 | BLOCKED | `blocked.*` |

- 这个任务**没有完成态**（当日看视频收益只在 24 点清零，随时可看）：正常结束
  一律 `limit.*`；
- 领取弹窗一出现即视为领取成功（弹窗已确认）；未弹窗时以重开面板后的行状态
  为准，`pending_claim` 仍成立 → `failed.side_effect_unconfirmed` 绝不重投；
- `resume_policy="always"`、`max_recoveries=1`（仅允许 1 次瞬态重启）、
  `capture_policy="on_blocked"`；
- 不点「看广告再赚 N」、不点卡片内的其它元素。

## 5. 实现文件

- `coinpilot/apps/douyin/spec.py`：`WATCH_*` 常量、`TASK_TITLE_RULES["watch-video"]`、
  `ROW_BUTTON_TEXTS` 增加 `去看视频`；
- `coinpilot/apps/douyin/modules/home.py`：`watch_widget_bounds()`、`HomeView`
  的 `watch_probe()` / `read_watch_coins()` / `wait_watch_widget()` /
  `open_panel_by_widget()`；
- `coinpilot/apps/douyin/modules/earn.py`：`watch_row_state()`、`EarnView` 的
  `watch_popup_lines` / `wait_watch_popup` / `wait_watch_popup_gone` /
  `tap_popup_accept`；
- `coinpilot/apps/douyin/tasks/base.py`：`home_view(ctx)`；
- `coinpilot/apps/douyin/tasks/watch_video.py`：`WatchVideoTask`；
- 注册：`tasks/registry.py`、`tasks/declarations.py`、`cli.py`、
  `configs/all_tasks.toml`、`docs/standards/TASK_STANDARD.md` §7、`README.md`、
  `CHANGELOG.md`；
- 单测：`tests/test_douyin_watch_video.py`（46 条）。

## 6. 真机验证记录

- **2027-01-02 202 只读探测**：控件几何/OCR 读数节奏、点控件打开面板、
  点「立即领取」→ 弹窗 → 「开心收下」、重开面板按钮变「去看视频」、余额
  6925 → 7517（+592，与四个「今天」格子之和一致）；
- **2027-01-02 202 任务实测**
  `python main.py -s 192.168.0.202:5555 --app douyin --tasks watch-video --douyin-watch-video-max-videos 2 --douyin-watch-video-claim-every 1`：
  `start()` 回首页并识别到右上角控件 → 第 1/2 个视频各采样 2 次读数均不涨
  （`1016 → 1016`）→ 连续无产出 `1/8`、`2/8` → 每个视频后点控件开面板，
  卡片按钮为「去看视频」（当日已领）→ 不点击，返回键关面板回首页 → 上滑 →
  到 `max_videos=2` 结束 → `limit.cap`；`finish()` 回赚钱任务面板第一屏；
- 待办：201 未复测控件几何（202 为主机型）；「连续 8 个视频无产出」与
  「真正点一次立即领取」两条路径在自动化任务里待次日/再测验证（弹窗与按钮
  刷新已手工验证）。
