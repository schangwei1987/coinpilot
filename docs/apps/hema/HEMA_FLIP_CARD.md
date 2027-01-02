# 河马剧场「翻卡领积分」任务（flip-card）

> 实测日期：2026-12-29
> 设备：`192.168.0.201:5555`（1080×2340，`serial:TNL0220806015693`）
> 应用：河马剧场 `com.dz.hmjc`（新版顶部余额为「积分余额」）
> 入口：福利中心 →「翻卡领积分 最高9999」行 →「领金币」→ 浮层「继续看视频翻X位」

---

## 1. 范围

`flip-card` 做：

- 在福利中心「日常任务」找到「翻卡领积分 最高9999」行（兼容旧标题「翻卡领金币」）；
- 先把任务行滚到屏幕中部（避开右下角宝箱浮窗热区），点右侧「领金币」/
  「领积分」；按钮置灰不可点（新文案「去完成」）时改点「翻个位」卡片；
- 浮层 `dlContinueDialog` 点右侧「继续看视频翻X位」，进入广告后**不读进度**，
  固定等待 32 秒再关闭：顶部「跳过」→ 挽留弹窗「残忍离开」；
- 翻卡结果浮层（含「放弃翻卡」）→ 本次翻卡成功，继续点「继续看视频翻X位」
  翻下一位；「你未完成」浮层 → 继续看视频重试，直到翻出；
- 4 位全部翻完、入口变成「距下次翻卡 HH:MM:SS」冷却卡片后结束
  （此时奖励已到账，余额实测 +9678）；若浮层提供「立即领取」也会点击领取；
- 收尾关闭残留翻卡浮层（放弃翻卡 / 右上角 X），返回福利中心继续其他任务。

明确不做：

- 不点广告里的「继续试玩 / 继续浏览 / 继续观看 / 立即前往 / 免费下载 /
  立即下载 / 领取 / 重玩 / 反馈」或广告正文；
- 不读取广告倒计时、「观看 N 秒」进度、卡片数字或「还有 N 次翻卡机会」；
- 不进入外部应用；广告自动跳出河马时先返回再经 Navigator 拉回福利中心。

---

## 2. 页面结构（0.201 实测）

### 2.1 入口行

| 元素 | 文案 | 节点 |
|---|---|---|
| 标题 | `翻卡领积分 最高9999` | TextView，非 clickable |
| 描述 | `翻卡看视频，翻多少张，赢多少位数的积分!` | TextView |
| 按钮 | `领金币`（仍叫金币） | clickable TextView，右侧 |
| 四张卡 | `翻千位 / 翻百位 / 翻十位 / 个位`；未翻显示 `开`，已翻显示数字 | 行下方 |

4 位全部翻完后，整行变成冷却卡片：

```
距下次翻卡 00:57:08
翻卡看视频，最高可领9999积分                    [开/翻倍]
```

此时没有「翻卡领积分」标题与「领金币」按钮；任务据此判定今日已翻完
（`done.already_done`）。

**0.202 实测（1080×2310）补充：**

- 当天还没翻过任何一位时，「领金币」按钮置灰不可点，无障碍树里
  `clickable=false`；真正可点的是四张卡片（包住「翻个位」文字的
  clickable View）。任务此时先点卡片「翻个位」进入解锁浮层：
  `恭喜你，开始解锁视频翻金币~ 翻得越多，翻出金币越多！` +
  `放弃翻卡` / `解锁看视频翻个位`（右侧按钮前缀是「解锁看视频翻」）。
- 翻过至少一位后，「领金币」变回 `clickable=true`，点击后是常规浮层
  （「继续看视频翻X位」）。
- 定位器允许白名单文案（`领金币 / 领积分`）在不可点击时也作为任务按钮
  配对（`WelfareTaskRow.button_clickable` 记录是否可点）。
- OCR 兜底时拿不到 `clickable`（OCR 行恒为可点），卡片也只有 OCR 文字节点：
  定位器 `visible_nodes` 会合并 OCR 文字节点，任务按「翻个位」卡片上的
  「开」字样判断首次状态，优先点卡片而不是置灰的「领金币」；点按钮后
  未弹浮层时也会兜底改点卡片（2026-12-30 修复）。

**2026-12-30 服务器设备实测（3.17.0，两台设备 / 两个账号）：**

- 行右侧按钮文案变成置灰不可点的 `去完成`（`clickable=false`），不再是
  「领金币/领积分」；四张卡仍是 `开`，DOM 里只有「翻千位/翻百位/翻十位/
  翻个位」文字节点，没有包住文字的 clickable 容器，也没有「开」节点。
- 修复前定位器 `_is_button` 只放行可点击节点与「领金币/领积分」白名单，
  「去完成」无法配对任务行 → 整页扫描 7 屏后误报
  `unavailable.entry_missing`（实际入口在首屏「日常任务」第一行）。
- 现在入口定位改为**按标题规则锚定任务行**（`WelfareTaskLocator` 传
  `query` 时走 `_rows_from_title_query`）：标题命中「翻卡领积分」后，在
  同一行右侧任取动作节点，不再要求按钮文案在 `WELFARE_TEXT_BUTTON_TEXTS`
  白名单里；`FLIP_CARD_ENTRY_TEXTS` 加入「去完成」用于判定 `pending`。
  `button_clickable=false` 触发点击卡片，卡片 bounds 退回「翻个位」文字
  节点中心，实测可弹出解锁浮层 `解锁看视频翻个位`。
- 同一天 0.202 翻过至少一位后，按钮变为可点的 `去领取`（不再是
  「领金币」）；点击后弹出初始浮层「今天已翻出N金币 / 还有M次翻卡机会」
  + `立即领取` / `继续看视频翻X位`。`FLIP_CARD_ENTRY_TEXTS` 已包含
  `去领取`，按 `pending` 处理并直接点按钮。

### 2.2 翻卡浮层 `dlContinueDialog`

| 变体 | 文案 | 左按钮 `btnStyle2Left` | 右按钮 `btnStyle2Right` |
|---|---|---|---|
| 初始 | `今天已翻出78金币` / `还有2次翻卡机会`（`tvCoinTip1/2`） | `立即领取` | `继续看视频翻百位` |
| 翻卡结果 | `运气爆棚，恭喜你翻出` + 数字 + `金币`（`tvTitle`；也出现过「幸运暴击」「太幸运了」） | `放弃翻卡` | `继续看视频翻X位` |
| 未完成 | `你未完成，可继续翻卡获得金币`（`tvCenterCoinTip`） | `立即领取` | `继续看视频翻X位` |

- 右上角 X：`com.dz.hmjc:id/imgContinueClose`，点它或「放弃翻卡」关闭浮层
  不会清空已翻数字。
- 浮层底部嵌有原生小广告（动画中），**adb `uiautomator dump` 会报
  `could not get idle state` 并丢掉整个浮层节点**；浮层交互必须走
  uiautomator2 dump（或 OCR 兜底）。
- 长 H5 列表滚动后 u2 会丢节点：定位入口仍用 `device.adb_dump_mode()`，
  点击入口退出该模式后再读浮层。

### 2.3 广告类型与关闭路径

| 类型 | Activity | 特征 | 关闭路径 |
|---|---|---|---|
| 穿山甲互动试玩 | `com.dz.hmjc/...bytedance...TTRewardVideoActivity` | 顶部 `跳过` TextView，x 位置随广告变化（450/498/927 均见过）；有 `立即前往`、`继续试玩`、`重玩` | `跳过` → 挽留弹窗 `再玩一会 / 奖励马上到手`（`continue_button=继续试玩`、`exit_button=残忍离开`）→ `残忍离开` → 回福利中心 |
| 穿山甲全屏激励视频 | `com.dz.hmjc/...bytedance...TTFullScreenVideoActivity` | 右上角 `43s` + `| 跳过` | 点 `| 跳过` → 直接回福利中心（无挽留弹窗） |
| 穿山甲全屏直播广告（0.202） | `TTFullScreenVideoActivity`（`直播中`、`任务已完成，恭喜你获得奖励`） | 左上角匿名 X（`clickable=false`），右上角是静音图标 | 点左上角 X → 直接回福利中心；通用关闭会先试右上角静音、无变化再试左上角 X |
| AdBid 激励视频（0.202） | `com.dz.hmjc/com.adbid.adx.activity.RewardedVideoActivity` | 顶部「关闭」/匿名 X；「10秒更快拿奖 / 我要更快拿奖」是陷阱 | `关闭`/X → `温馨提示 / 继续观看 Ns 可获得奖励` → `坚持退出` |
| 其它 SDK（文档中惊喜签到遇到过） | Sigmob / 腾讯 `PortraitADActivity` | `跳过` → `是否放弃领奖？`；腾讯 X → `完整观看即可获得奖励 确认要离开吗？` | `是` / `放弃奖励离开` |
| Sigmob 结束卡（0.202，2027-01-02） | `PortraitAdActivity` 内嵌 WebView `Endcard112`（rid `endcard_btn` / `endcard_btn_box`，文案「立即下载」，旁边只有「反馈」按钮） | 关闭 X 画在 WebView 画布上，不在无障碍树里；OCR 也认不出 X（可能把「反馈」误认成「跳过」） | `find_endcard_close_action` 按右上角固定位置（`AD_CORNER_CLOSE_POINTS[0]`）点击，优先于 OCR |
| Maplehaze 激励视频倒计时（0.201/0.202，2027-01-02） | `MHRewardVideoNewActivity`：点「放弃福利」后视频继续，顶部「NS后可领取奖励」（rid `sdk_reward_countdown`）、右上角静音 + `sdk_reward_close` | 倒计时结束前点 X 会打开落地页 `com.maplehaze.adsdk.WebViewActivity` 或跳出应用，返回键无效；静音图标也会被当成关闭 X 候选 | `find_ad_countdown_seconds` 识别倒计时，Maplehaze Activity 下先等到倒计时结束（上限 `AD_COUNTDOWN_MAX_WAIT`）再点 X |
| Maplehaze 互动福利（0.202，2026-12-30） | `com.dz.hmjc/com.maplehaze.adsdk.video.MHRewardVideoNewActivity` | 「恭喜获得限时福利 / 点击宝箱 解锁福利」浮层，左上「N秒后可领取奖励」；无「跳过」，右上角 X 是自绘图标不在无障碍树里，**返回键完全无效**；只有底部 `mh_reward_give_up` 文案「放弃福利」 | 点「放弃福利」（只关福利浮层，倒计时奖励继续发放）→ 回翻卡结果浮层；`find_direct_abandon_action` 识别，OCR 兜底认「放弃福利」 |
| BeiZi 激励视频（0.202，2026-12-30） | `com.dz.hmjc/com.beizi.ad.v2.activity.BeiZiNewRewardVideoActivity` | 结束卡顶部可点 TextView「已经获得奖励 ｜ 关闭」（`beizi_reward_video_ad_end_car_close_tv`），无「跳过」，**返回键完全无效**；文案带前缀不是精确「关闭」 | 点「已经获得奖励 ｜ 关闭」；`find_labeled_close_action` 支持带前缀的关闭文案/rid，OCR 兜底也识别「…奖励…关闭」 |
| 百度激励视频（0.201，2026-12-31） | `com.dz.hmjc/com.baidu.mobads.sdk.api.MobRewardVideoActivity` | 点顶部「跳过」后弹挽留弹窗「确认要放弃本次加速机会吗？」+「继续观看」/「残忍离开」，弹窗后仍残留「跳过」节点 | `AD_ABANDON_PROMPT_HINTS` 加入「确认要放弃」→ 识别为 confirm 弹窗，点「残忍离开」 |
| UBiX 激励视频（0.201，2026-12-31） | `com.dz.hmjc/com.ubix.ssp.open.comm.UBiXVideoActivity` | 结束卡「恭喜获得奖励 … / 关闭广告」，`关闭广告` 节点 `clickable=false`；右上角匿名 X 无效，左上角是静音图标，返回键无效 | `find_labeled_close_action` 精确文案「关闭广告/关闭」不要求 clickable（可点节点仍优先），点 bounds 中心 |
| Octopus 插屏（0.201，2027-01-01） | `com.dz.hmjc/com.octopus.ad.internal.activity.StopoverDialogActivity` | 「点击去逛 即刻提前领取」+「15秒」+「立即前往」（陷阱，会跳落地页），底部可点 TextView「继续播放视频内容」（`com.dz.hmjc:id/tv_continue`）；返回键无效、角落没有 X | 点「继续播放视频内容」关闭插屏回内容页；`find_resume_action` 仅在 Octopus Activity 下生效（避免误点激励视频挽留弹窗的「继续观看」） |
| 快手联盟激励视频（0.201，2027-01-02） | `com.dz.hmjc/com.kwad.sdk.api.proxy.app.KsRewardVideoActivity` | 顶部「NS后可领取奖励」+「跳过」；点「跳过」弹挽留弹窗「体验几秒就能获得奖励 / 确定退出吗？」+「坚持退出」/「去领奖励」，弹窗后「跳过」节点仍残留；右侧信息流素材卡片会轮播（文案 + 1px bounds） | 点「坚持退出」（`AD_ABANDON_PROMPT_HINTS` 加入「确定退出」后由 `find_abandon_confirm_action` 识别）；「去领奖励」是陷阱不点；广告页画面指纹只看控件骨架（长素材文案忽略、bounds 量化），素材轮播不再让「同一控件连点无变化」的升级规则失效 |
| smartdigimkt 激励视频摇一摇落地页（0.201，2027-01-02 深夜） | `com.dz.hmjc/com.smartdigimkt.sdk.basead.ui.ATPortraitActivity` | 点顶部角落「X」/静音后进入 `sdm_myoffer_*` 摇一摇 offer 页（「摇动或点击后跳转三方应用/详情页」+「点击查看详情」），无障碍树里**没有任何关闭/跳过控件**；点角落会跳出应用，返回键 8 次无效 | `is_ad_landing_screen` 识别（rid 前缀 `sdm_myoffer` / 文案「摇动或点击后跳转」）后不再点广告控件，经 Navigator 拉回福利中心（`_recover_from_landing`），拉不回提前结束交框架恢复 |

实测注意：

- 「跳过」节点 `clickable=false`，点其 bounds 中心有效，不能按 clickable 过滤。
- 2026-12-30 现场：Maplehaze 互动福利浮层里返回键完全无效，原逻辑会空按
  10 次返回（约 50 秒）后判「广告无法关闭」。现在连续 2 次返回无效即升级
  （按返回次数计数，不再比对画面指纹）：OCR 认顶部角落 X / 直接放弃按钮，
  再兜底点右上、左上角落各一次（`AD_CORNER_CLOSE_POINTS`），仍无效提前结束
  交框架重启恢复（`back_ineffective`）。
- 广告加载可能超过 8 秒（实测 0.201 约 9~10 秒才切到 `TTRewardVideoActivity`），
  `ad_enter_timeout` 默认 20 秒。
- 2026-12-30 22:07 服务器 0.202 实测 BeiZi 激励视频：结束卡「已经获得奖励 ｜
  关闭」是顶部宽按钮（`[598,203][1037,289]`），不在角落且文案带前缀，
  原 `find_labeled_close_action` 只认精确「关闭/关闭广告」、OCR 又限制
  ≤6 字，导致 10 步全按返回键（返回无效）后判无法关闭。现在 a11y 识别
  rid `beizi_reward_video_ad_end_car_close_tv` 或「…奖励…关闭」文案，
  OCR 兜底同步支持；真机点该按钮可回到福利中心/翻卡结果浮层。
- 2026-12-30 17:35 服务器真机失败复盘（Maplehaze）：
  - 穿山甲挽留弹窗「再看45秒可得奖励 / 继续观看 / 坚持退出」未命中
    `AD_ABANDON_PROMPT_HINTS`，无法识别为 confirm 弹窗；已补充提示词
    「可得奖励」，命中后点击 `坚持退出`；
  - 关闭循环跑满 `max_close_steps` 最后一步才关掉广告时会直接判失败；
    现在循环结束前再探测一次页面，已关闭则按成功返回；
  - OCR 兜底在约 79% 屏宽处把广告内容误认成关闭 X，点击后打开广告落地页；
    右侧 OCR 关闭 X 收紧到 `x1 >= 85%` 屏宽。
- 2026-12-31 真机 43.1（1080×2340）验证：百度激励视频「跳过」→
  「残忍离开」（第 2 步）→ 翻卡成功；任务 `done（翻卡完成）`。UBiX
  「关闭广告」不可点场景用 0.201 事故现场 UI 树离线验证可命中。
- 30 秒等待不足：有一条广告写「观看29秒或点击视频，领积分」；默认
  `ad_wait_seconds = 32`。
- 宝箱浮窗 `boxTask_ll`（`[824,2058][1051,2260]`，热区覆盖右下角）会挡住
  屏幕底部的「领金币」按钮：待做任务必须先滚到屏幕中部（按钮中心
  y 在 30%~65% 屏高），且遮挡区包含 `boxTask_ll` 容器。
- 同一关闭控件（相同文案 + 相同 bounds）连续点击后画面指纹（忽略数字）仍无
  变化达到 `AD_CLICK_ESCALATE_AFTER`（2）次即判无效：记入已尝试集合、换下一个
  关闭方式（跳过 → 关闭广告 → 角落 X → 放弃福利 → 插屏退出 → OCR → 返回）。
  2026-12-31 百度激励视频「跳过」节点残留连点 10 次无效、2026-12-30 Maplehaze
  同类空耗均由该规则收敛。

---

## 3. 任务流程与结果语义

1. `start`：进入福利中心；
2. `_run_attempt`：
   - adb dump 读取整份 H5 DOM，若已是「距下次翻卡」冷却卡片 → `done.already_done`；
   - `locate_task_entry("flip-card")` 回顶扫描入口（`done_hints` 传入冷却文案，
     下滑途中看到「距下次翻卡」即按已完成结束，不再扫到底判缺失）；
   - 扫描到底无入口：先复核冷却卡片；本次 `run` 内已翻出 ≥1 位则按
     `done.completed`（`entry_gone_after_flips`，翻满后入口行可能整行消失且
     读不到冷却文案）；确实一位未翻才抛 `TaskUnavailableError`；
   - 行按钮 `领金币/领积分` → `pending`；完成类文案 → `done.already_done`；
     其它按钮 → `failed.unsupported`；
   - `scroll_to_middle` 把行滚到屏幕中部（无惯性拖拽，避开宝箱容器），点「领金币」；
3. `_flip_loop`：
   - 浮层有「继续看视频翻X位」→ 点击 → 等广告（最长 20 秒）→ 固定等 32 秒 →
     通用广告关闭（`跳过` → `残忍离开`）→ 回到浮层；
   - 已翻满 4 位（`FLIP_CARD_MAX_POSITIONS`）后浮层若仍给「继续看视频翻X位」，
     不再盲点（翻满后再点不再出广告，容易掉出福利中心丢状态），直接走
     `_claim` 领取/收尾；
   - 结果浮层 → `flips + 1`，继续翻下一位；
   - 「你未完成」浮层 → 不结束，继续点「继续看视频翻X位」重试（上限
     `max_incomplete_retries=5`）；
   - 浮层没有「继续看视频翻X位」→ 领取/收尾：有「立即领取」就点；
     只有「放弃翻卡」的结果浮层则先关闭、重新点入口打开浮层再领取；
   - 点「继续看视频翻X位」后没有进入广告且页面出现冷却卡片 → 本轮翻完
     （`flips>0` 记 `done.completed`，否则 `done.already_done`）；
4. `finish`：关闭残留翻卡浮层（放弃翻卡 / X），`super().finish` 回福利中心；
   现有福利中心入口守卫的 `flip_card_result` 规则作为兜底。

结果：

| 场景 | 结果 |
|---|---|
| 翻完/领取成功 | `done.completed`（「翻卡完成」/「翻卡领取成功」） |
| 翻出后入口消失（无冷却文案可读） | `done.completed`（`entry_gone_after_flips`） |
| 今日已翻完（冷却卡片 / 行按钮完成态 / 扫描见冷却文案） | `done.already_done` |
| 多次「未完成」/ 翻卡轮次上限 | `limit.incomplete` / `limit.cap` |
| 入口缺失（一位未翻） | `unavailable.entry_missing` |
| 入口按钮未定义 | `failed.unsupported` |
| 浮层/广告未出现、广告无法关闭、领取未确认、外部应用拉不回 | `blocked`（瞬态，交框架恢复） |

---

## 4. 实现位置

| 层 | 文件 |
|---|---|
| 任务 | `coinpilot/apps/hema/tasks/flip_card.py`（`FlipCardTask`） |
| 通用广告关闭 | `coinpilot/apps/hema/modules/ad.py`（`find_skip_action` / `find_abandon_confirm_action` / `find_direct_abandon_action` / `find_ad_close_candidates` / `is_ad_activity`） |
| 浮层解析 | `coinpilot/apps/hema/modules/welfare.py`（`flip_card_dialog` / `flip_card_cooldown_present` / `flip_card_row_state`） |
| 定位器 | `coinpilot/apps/hema/modules/welfare_locator.py`（`scroll_to_middle`、`boxTask_ll` 遮挡区） |
| 注册 / 参数 / CLI | `tasks/registry.py`、`tasks/declarations.py`、`cli.py` |
| 配置 | `configs/daily.toml`（`hema-flip-card`）、`configs/all_tasks.toml` |
| 测试 | `tests/test_hema_flip_card.py`（65 项） |

---

## 5. 运行

```bash
# 只跑翻卡领积分
python main.py -s 192.168.0.201:5555 --app hema --tasks flip-card

# 河马全部任务
python main.py -s 192.168.0.201:5555 --config configs/daily.toml --only-apps hema
```

可调参数：

| 参数 | 默认 | 说明 |
|---|---|---|
| `enter_timeout` | 8s | 进入福利中心 |
| `dialog_timeout` | 5s | 点击「领金币」后等待浮层 |
| `ad_enter_timeout` | 20s | 点击「继续看视频翻X位」后等待广告 |
| `ad_wait_seconds` | 32s | 进入广告后固定等待时间（不读进度） |
| `close_verify_timeout` | 2s | 关闭结果浮层后等待消失 |
| `poll_interval` | 0.5s | 等待广告关闭/页面状态的轮询间隔 |
| `max_close_steps` | 10 | 关闭广告最多步数 |
| `max_flips` | 6 | 单次执行最多翻卡轮次（正常 4 位） |
| `max_incomplete_retries` | 5 | 「你未完成」最多重试次数 |
| `claim_timeout` | 6s | 点击「立即领取」后等待浮层关闭 |
| `max_attempts` | 2 | 整个流程最多尝试次数 |
| `max_scrolls` | 30 | 查找入口回顶/扫描上限 |
| `scroll_interval` | 0.8s | 扫描滑动后的等待 |

---

## 6. 真机记录（0.201，2026-12-29）

| 场景 | 结果 |
|---|---|
| 手动点「领金币」 | 弹出 `dlContinueDialog` 初始浮层（今天已翻出 78 金币 / 还有 2 次翻卡机会） |
| 点「继续看视频翻十位」→ 广告等 30s → 跳过 → 残忍离开 | 结果浮层「运气爆棚，恭喜你翻出 78金币」；点「放弃翻卡」保留已翻数字 |
| 广告等 32s（任务首跑） | 广告约 9~10 秒才加载，原 8 秒超时误判 → 已改为 20 秒 |
| 跑任务翻最后一位（千位） | `跳过 → 残忍离开` 正常；结果浮层出现；再次点「继续看视频翻千位」后页面变为冷却卡片，余额 17777 → 27455（+9678） |
| 冷却状态再跑任务 | adb dump 读到「距下次翻卡」→ `done.already_done`（今日已翻完） |
| 跑 daily-signin 回归 | 正常（今日已签到） |

### 0.202 实测（2026-12-29，1080×2310，同版本 3.17.0）

| 场景 | 结果 |
|---|---|
| 未翻过任何一位 | 「领金币」置灰 `clickable=false`，卡片「翻个位」可点；点卡片 → 解锁浮层 `解锁看视频翻个位` |
| 解锁后广告 | AdBid `RewardedVideoActivity`；等 32 秒后点「关闭」→「坚持退出」→ 结果浮层「太幸运了，恭喜你直接翻出 7金币」 |
| 翻过一位后跑任务 | 「领金币」变为可点；任务自动翻完百位、千位：每次 `关闭` → `坚持退出`，再点「继续看视频翻千位」无广告且入口冷却 → `done("翻卡完成")`；积分 6096 → 11473（+5377） |
| 穿山甲全屏直播广告 | `TTFullScreenVideoActivity` 左上角匿名 X（右上角静音），点 X 直接回福利中心；`find_ad_close_candidates` 会先试右上角再试左上角 |
| 广告跳出河马 | 等待期间广告跳转到华为浏览器/系统页时先按返回拉回，再继续关闭循环 |

### 2027-01-01 服务器日志复盘（近一周 29 次 flip-card 记录）

服务器 `control.db` 近一周结果：`done.completed` 10、`unavailable.entry_missing` 6、
`failed.recovery_exhausted` 5（3 次 unconfirmed + 2 次广告无法关闭）、
`done.already_done` 4、`failed.interrupted` 4（用户中断）。对应规则修正：

- **翻完 4 位后误报 `unavailable.entry_missing`（917 / 823 / 743）**：日志显示
  翻满 4 位后再点一次「继续看视频翻千位」不出广告 → 掉出福利中心 → 重进后扫描
  7 屏可读但 DOM 里既无「翻卡领积分」标题也无「距下次翻卡」文案。`flips` 原本
  是 `_flip_loop` 局部变量，重试后丢失。现在 `self._flips_total` 跨 attempt
  保留，扫描无入口且已翻 ≥1 位按 `done.completed` 结束；另在翻满 4 位后不再
  盲点 continue，直接走领取/收尾。
- **冷却卡片不在首屏时扫描不认（P0-2）**：`WelfareScanReport` 新增 `done_hint`，
  `scan_query` 逐屏检查 `done_hints`（翻卡传 `FLIP_CARD_COOLDOWN_HINTS`），
  `locate_task_entry` 返回 `state="done"`。
- **广告关闭控件连点无效不升级（805 百度「跳过」连点 10 次；663 Maplehaze）**：
  关闭循环记录上一次点击 `(label, bounds)` 与画面指纹，同一动作连续 2 次画面
  无变化即记入 `tried_actions`、换下一个关闭方式。
- **Octopus 插屏无退出规则（851 首次尝试）**：`StopoverDialogActivity` 不在
  `AD_ACTIVITY_HINTS`，也没有识别「继续播放视频内容」；现补充 `octopus` hint
  与 `find_resume_action`（仅 Octopus Activity 生效）。
- **未处理（待真机验证）**：12-30 20:10–21:34 两台设备连续 3 次
  `unconfirmed`（福利中心 H5 列表空白，恢复只做重启/重进）；建议后续增加
  「切「福利商城」tab 再切回 / 下拉刷新」的 H5 重载恢复步骤。

### 2027-01-02 服务器日志复盘（今日 4 次 flip-card：全部 done，其中 2 次中途 blocked 后恢复）

服务器 `control.db` 今日结果：`done.completed` 4（其中 1055 恢复 2 次、
1077 恢复 1 次），0 次最终失败。中途 blocked 的现场与新增规则：

- **福利中心「翻倍任务开启」弹窗（0.202 09:57，1055 第 1 次 blocked）**：
  扫描时报「福利中心列表滑不动（连续 2 次画面无变化）」→ `unconfirmed` →
  重启应用恢复。事故现场显示原生弹窗「翻倍任务开启 / 看内容领取金币 /
  3300金币 / 去看内容」（`layout_root_center`、`tv_stay_subtitle`、
  `iv_stay_close`），并**盖在签到浮层「连续签到得积分 / 立即签到 +2888积分」
  上面**。新增 `stay_promo` 入口弹窗规则（锚点「看内容领取金币」+ 关闭 rid
  `iv_stay_close`，只点关闭 X 不点「去看内容」），`is_signin_modal` 不再把
  带该锚点的画面当签到浮层跳过；翻卡扫描前还会主动关闭签到浮层
  （`view.close_modal`），避免遮罩挡住列表。
- **Sigmob 结束卡（0.202 10:00，1055 第 2 次 blocked）**：`PortraitAdActivity`
  的 WebView 结束卡 `Endcard112`（「老板撒钱啦 / 立即下载」，树里只有
  「反馈」按钮，关闭 X 画在画布上）。OCR 把「反馈」误认成「跳过」、把
  信封按钮认成「关闭广告」，连点后返回键又因结束卡图片节点 text 是内容
  哈希（画面指纹每次都变）而没触发角落兜底，10 步耗尽。新增
  `find_endcard_close_action`：识别 `endcard` rid / `Endcard` WebView 后按
  右上角固定位置点 X；`_ad_screen_signature` 忽略 16 位以上十六进制内容哈希。
- **Maplehaze 激励视频倒计时（0.201 11:53，1077 第 1 次 blocked）**：
  点「放弃福利」后视频继续倒计时「21S后可领取奖励」；倒计时没走完时点
  `sdk_reward_close` 会打开 `com.maplehaze.adsdk.WebViewActivity` 落地页
  （或跳出应用），返回键无效；随后静音图标 `mh_reward_sdk_reward_mute`
  又被当成关闭 X 候选。新增 `find_ad_countdown_seconds`：Maplehaze Activity
  下倒计时期间不点 X/跳过（OCR 只允许找「放弃福利」），等倒计时结束
  （上限 `AD_COUNTDOWN_MAX_WAIT=90s`）再走关闭规则。
- 其余非规则问题：0.202 11:51 一轮里 uiautomator 层级连续为空自动重置 3 次
  （每次约 2 分钟，框架自动重连后完成）；「去完成」点击未出浮层后改点
  「翻个位」卡片已能兜底。

### 2027-01-02 18:44 失败复盘（0.201，记录 1099，`failed.recovery_exhausted`）

实际已翻出 3 位（积分到账，余额 15887），被记成 failed，是三个缺陷叠加：

1. **快手联盟挽留弹窗未识别**：`KsRewardVideoActivity` 点「跳过」后弹
   「体验几秒就能获得奖励 / 确定退出吗？」+「坚持退出」/「去领奖励」；
   `AD_ABANDON_PROMPT_HINTS` 没有「确定退出」，`find_abandon_confirm_action`
   返回 None → 判成普通广告页 → 只认顶部残留的「跳过」，连点 10 次全点在
   弹窗背后 → `max_steps`。现在提示词表加「确定退出」，「坚持退出」本来就在
   `AD_ABANDON_CONFIRM_LABELS` 里；「去领奖励」不在白名单，不会误点。
2. **素材轮播让指纹升级失效**：`_ad_screen_signature` 原先把素材文案和原始
   bounds 算进指纹，快手右侧信息流卡片轮播（「张姐瞧侽题」↔「哈尔滨李姐」，
   按钮 bounds 差 1px）导致每次 md5 都变，`AD_CLICK_ESCALATE_AFTER` 永不
   触发。现在 >8 字长文案归一化为 `#long`，bounds 改为「中心点 + 宽高」按
   8px 量化。
3. **扫描滑不动（`stuck`）+ 进度丢失**：`_swipe_content_up` 固定从 0.72 屏高
   起手，正好落在原生广告行 `nativeView [29,1663][1051,1879]`（clickable）
   上，拖拽被广告吃掉 → 连续 2 屏无变化 → `unconfirmed`。现在无变化时先换
   起手位置（`WELFARE_SCAN_ALT_FROM_RATIOS = (0.94, 0.55)`，终点同步平移）
   重试，仍无变化才判 `stuck`；另外 `unconfirmed` 且本次 `_flips_total > 0`
   时按 `done.completed` 收尾（`scan_unconfirmed_after_flips`），不再记 failed。

### 2027-01-02 深夜复盘（0.201 18:43 作业 + 部署后 22:28 / 22:58 两次恢复）

**主因：`_flips_total` 被框架恢复清零**。`run()` 开头无条件
`self._flips_total = 0`，但框架恢复（blocked → 重启应用）是对同一任务实例
再次调用 `run()`：18:44 那次已翻 3 位（积分到账），广告无法关闭触发恢复后
计数归零，重进扫描又滑不动 → `unconfirmed` → `_flips_total == 0` 的兜底不
命中 → 记 `failed.recovery_exhausted`。现在只在 `__init__` 清零，跨 attempt
与跨恢复都保留；广告关不掉但 `_flips_total > 0` 时直接按 `done.completed`
收尾（`ad_close_failed_after_flips`），不再 blocked 重启丢进度。

**广告 Activity 识别不全**：快手 `kwad` / 百度 `mobads` / `smartdigimkt` /
`UBiX` 不在 `AD_ACTIVITY_HINTS`，`is_ad_activity` 为 False，`_wait_ad` 只能
等满 `ad_enter_timeout=20s`（一次 4 位翻卡白等约 80 秒）。现在提示词补全，
且 `_wait_ad` 轮询期间每 `FLIP_CARD_AD_SCREEN_POLL`（3s）抓一次快照做
`looks_like_ad_screen` 早退。

**smartdigimkt 摇一摇落地页**：22:58 第 3 位点顶部角落「X」后跳出河马，
回到 `ATPortraitActivity` 的 `sdm_myoffer_*` 页（无障碍树只有 4 个节点，
无任何关闭/跳过控件），再点左上角静音图标后连按 8 次返回全无效 →
`max_steps`。现在 `is_ad_landing_screen` 命中后不再点广告控件，直接经
Navigator 拉回福利中心（`_recover_from_landing`），拉不回提前结束交框架恢复。

**返回键升级不再依赖画面指纹**：`ineffective_backs` 改为「连续按返回次数」，
点击其他控件 / 跳转恢复 / 状态回到 confirm 时归零。动画广告页指纹每步都变，
旧逻辑升级永不触发（22:58 现场 8 次返回空耗）。

> 真机测试前确认设备已解锁；锁屏时 `uiautomator dump` 只能看到系统锁屏。
