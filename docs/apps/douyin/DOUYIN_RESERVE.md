# 抖音极速版「预约领金币 / 领金币」（reserve）验证记录与实现说明

> 状态：**已实现**（2027-01-01）；真机已验证预约、直接领奖 + 续约、已预约
> 跳过三条路径；2027-01-02 201 真机验证**新版领取页变体**（单个「领取金币」
> 主按钮 + 看视频奖金）领取 + 续约全流程；**旧版「看视频10秒领」路径仍待
> 真机复验**。
> 验证日期：2027-01-01（21:07–21:30）、2027-01-02（12:52–13:01）。
> 设备：
> - 202：PCT-AL10，Android 10，1080×2310，抖音极速版 41.7.0（`192.168.0.202:5555`）
> - 201：JER-AN20，Android 12，1080×2340，抖音极速版 41.7.0（`192.168.0.201:5555`）
>
> 用户要求：**金币收益最大化，默认按「看视频领取」方案**（`看视频10秒领`），
> `直接领` 仅作降级。

## 实现状态（2027-01-01）

- 任务 `reserve`（预约领金币）已按本方案落地：
  - `coinpilot/apps/douyin/tasks/reserve.py`（`ReserveTask`）
  - `coinpilot/apps/douyin/modules/reserve.py`（`ReserveModule` / `ReserveView` /
    `is_reserve_page`，`ModuleId.RESERVE`）
  - `coinpilot/apps/douyin/modules/earn.py`（`reserve_desc_state` /
    `reserve_row_state`）
  - `spec.py` 常量与 `TASK_TITLE_RULES["reserve"]`、按钮白名单追加
    `去预约` / `立即预约` / `已预约`
  - 注册：`tasks/registry.py`、`tasks/declarations.py`、`cli.py`、
    `configs/all_tasks.toml`、`README.md`、`TASK_STANDARD.md` §7
  - 单测：`tests/test_douyin_reserve.py`（63 条）
- 真机已验证（`main.py --app douyin --tasks reserve`）：
  - 202（`已预约` 按钮可读）：`done.already_done`；
  - 201（`已预约` 按钮被浮标遮挡，仅描述可读）：`done.already_done`；
  - 预约 / 领取 + 续约 / 视频领取路径的页面流程按 §1 的手工实测结果实现，
    自动化全流程待 2027-01-02 两台设备重新进入「领金币 / 去领取」后复验。
- 已知环境现象：202 曾在预约页停留后被 `ExcitingVideoActivity` 广告页
  （右上角 `17s X`、无「跳过」文案）挡住，返回键关不掉，任务导航超时重启后
  恢复；该页与 `reserve` 无关（`ad_skip` 目前只认顶部「跳过」文案），视频
  领取路径复验时重点观察。

## 0. 结论摘要

- 这是**一个任务行、两天的循环**：
  - 第一天（未预约）：面板行 `预约领金币` + 按钮 `去预约` + 描述 `今日预约，明日领金币`；
  - 预约后当天：行标题变 `明日0点领金币` + 按钮 `已预约` + 描述 `已预约，HH:MM:SS后可领取`；
  - 第二天（可领取）：行标题变 `领金币` + 按钮 `去领取` + 描述 `已预约，24点前可领取`。
- 点面板按钮都会打开 H5 页 **「天天预约领金币」**（`BulletContainerActivity`），
  真正的动作都在该页完成：
  - 预约：`立即预约领取` → 弹窗「恭喜预约成功 / 记得明日来领奖励」→ 点
    **`不用提醒我也能来`**（不点「提醒我来领」，避免系统通知权限）；
  - 领取：`看视频10秒领`（**默认，收益最大**）或 `直接领` → 弹窗
    「金币领取成功 +N」→ 点 **`继续预约明日金币`** 直接完成明日预约
    （用户提示的「去领取完成之后可以直接预约」**已实测成立**）→ 再点
    `不用提醒我也能来`。
- 任务按**单任务 `reserve`** 实现：面板行三态由「标题 + 同行按钮 + 描述」
  判定；`reserved`（已预约）判 `done.already_done`，待预约 / 待领取分别走
  预约流程 / 领取 + 续约流程，成功后判 `done.completed`。
- 今日 201 验证领取时用了 `直接领`（+848）；`看视频10秒领`（9424）路径
  **尚未真机验证**，需在 2027-01-02（两台设备今天都已预约，明天都会出现
  `领金币 / 去领取`）先验证视频路径，再按本方案落地。

## 1. 真机验证记录

### 1.1 面板任务行三态（OCR + 无障碍描述）

面板是自绘 View：**标题/按钮/金额只在 OCR 里**，但**行描述在无障碍树里**
（`content-desc`），可作低成本锚点。

| 状态 | 行标题（OCR） | 同行按钮（OCR） | 行描述（OCR = a11y content-desc） | 202 实测 bounds | 201 实测 bounds |
| --- | --- | --- | --- | --- | --- |
| 待预约（第一天） | `预约领金币` + `最高45` | `去预约` | `今日预约，明日领金币` | 标题 `[175,1250][401,1293]`；按钮 `[867,1282][988,1324]`；描述 `[174,1320][541,1361]` | 未出现（201 今天已是第二天） |
| 待领取（第二天） | `领金币` + `最高9424` | `去领取` | `已预约，24点前可领取` | 未出现（202 今天未预约） | 标题 `[173,1512][311,1557]`；按钮 `[867,1545][989,1587]`；描述 `[175,1586][547,1622]` |
| 已预约（今天已约） | `明日0点领金币` + `最高45` / `最高1524` | `已预约` | `已预约，HH:MM:SS后可领取`（倒计时逐秒变） | 标题 `[177,1249][473,1292]`；按钮 `[868,1282][988,1324]`；描述 `[175,1322][612,1359]` | 标题 `[177,2094][473,2134]`；描述 `[176,2165][612,2201]`；**按钮被右下「开宝箱」浮标（点击领100）遮住，OCR 读不到** |

要点：

1. 三态标题不同（`预约领金币` / `领金币` / `明日0点领金币`），标题规则
   必须三条都认；`^领金币` 不会误配 `新人签到领金币`（后者不以「领金币」开头）；
2. 预约后行会**换位置**：202 仍在第一屏第 2 行；201 掉到「限时任务」末尾
   （`逛街赚钱` 下方，y≈2094），且按钮可能被底部浮标遮挡 —— 所以
   「已预约」判定**允许只靠描述**（`已预约，HH:MM:SS后可领取`），不能要求
   一定读到按钮；
3. 预约成功前后**金币余额不变**（202：16923 → 16923），预约本身不发币；
4. 领完奖励并续约后，行同样变为「明日0点领金币 / 已预约 / 倒计时」。

### 1.2 202：预约领金币（第一天）

1. 面板点 `去预约`（中心 (927,1303)）→ 打开 H5 页 **「天天预约领金币」**
   （`com.ss.android.ugc.aweme.bullet.ui.BulletContainerActivity`，仍是
   `com.ss.android.ugc.aweme.lite` 包）。
2. 页面初始态（OCR）：
   - 标题 `天天预约领金币`；按钮 `立即预约领取`（a11y desc
     `[387,1359][693,1411]`，不可点击标记）；
   - 文案 `今日预约，明日可领取`、`直接领 ¥15 或 看视频10秒领 ¥45`；
   - 进度：`拆开礼包 ✓ → 点击预约（当前）→ 明日领取金币`；
   - a11y desc 还有 `领钱进度`、`直接领`、`看视频10秒领`。
3. 点 `立即预约领取`（(540,1385)）→ 自绘弹窗（**只在 OCR 里**）：
   - `恭喜预约成功` / `记得明日来领奖励`；
   - 按钮 `提醒我来领`（红色，会走通知权限）、**`不用提醒我也能来`**（文字按钮）；
   - 右上角 X。
4. 点 `不用提醒我也能来`（(541,1340)）→ 页面下方出现倒计时
   `已预约，02:50:16后可领`，主按钮变为 `看视频10秒领 ¥45` / `直接领 ¥15`
   （此时点它们只提示 `倒计时结束后才能领取哦`，是明日领取的预览）。
5. **可能追加弹出广告类弹窗**（202 本次连续出现两个，201 没有）：
   - `恭喜获得惊喜奖励 / 56金币 / 观看20秒视频后领取` + `领取奖励` + X；
   - `获得团购限时低价 / 塔斯汀 ¥0.01 / 立即购买` + X。
   本次用 X 坐标关闭（不点 `领取奖励` / `立即购买`）。**返回键能否关闭
   这类弹窗未验证**（见 §5）。
6. 按一次返回键 → 回到赚钱任务面板，行变
   `明日0点领金币 / 最高45 / 已预约 / 已预约，02:49:55后可领取`。

### 1.3 201：领金币（第二天，含「领取后直接预约」）

1. 面板点 `去领取`（(928,1566)）→ 同一 H5 页「天天预约领金币」，领取态：
   - OCR：`看视频奖金 9424金币`、按钮 `看视频10秒领 9424`（粉色主按钮，
     区域约 `[209,1282][871,1489]`，a11y 拆成 `看视频`/`10`/`秒`/`领` 四段）、
     按钮 `直接领 ¥848`（黄色次按钮，a11y desc `直接领 [387,1561][540,1613]`）；
   - 文案 `已预约，今日可领取`；进度 `拆开礼包 ✓ → 点击预约 ✓ → 今日领取金币`；
   - a11y desc 还有 `领钱进度`。
2. 本次验证点了 `直接领`（(541,1587)）→ 自绘弹窗：
   - `金币领取成功` + `+848`（a11y desc `金币领取成功`、`848`）；
   - 主按钮 **`继续预约明日金币`**（a11y desc `[312,1412][768,1475]`，
     角标 `最高1524`）、次按钮 `开心收下`（a11y desc `[426,1654][654,1717]`）、
     底部圆形 X。
3. 点 `继续预约明日金币`（(541,1444)）→ 弹窗
   `恭喜预约成功 / 记得明日来领奖励 / 提醒我来领 / 不用提醒我也能来`。
4. 点 `不用提醒我也能来`（(541,1375)）→ 本次没有追加广告弹窗，页面直接显示
   `已预约，02:48:26后可领`（按钮 `看视频10秒领 ¥1524` / `直接领 ¥136`）。
5. 返回键 → 面板行变为 `明日0点领金币 / 最高1524 / 已预约 / 已预约，02:48:01后可领取`。
6. 余额 11968 → 19716（OCR）；弹窗确认额是 `+848`，余额增量更大（差额来源
   未查明，不影响判定：以弹窗 + 面板行状态为准）。

**结论**：`去领取 → 领奖成功弹窗 → 继续预约明日金币 → 预约成功弹窗 → 不用提醒我也能来`
就是「去领取完成之后直接预约」的完整链路，已真机验证。

### 1.5 201：领取页新变体（2027-01-02，单个「领取金币」主按钮）

1. 面板行仍为 `领金币 / 去领取 / 已预约，24点前可领取`；点「去领取」进入同一
   H5 页「天天预约领金币」，但领取页 UI 与 §1.3 的旧版不同：
   - 页面中部「看视频奖金 1524金币」+ **单个粉色主按钮「领取金币」**
     （a11y desc `领取金币` `[438,1359][642,1411]`，OCR 同文案）；
   - 文案 `已预约，今日可领取`；**没有** `看视频10秒领` / `直接领` 按钮，
     a11y desc 只有 `领取金币`、`领钱进度`。
   - 旧实现 `page_state()` 只认 `直接领` desc，判 `unknown` → BLOCKED
     `claim_page_unready`（本次首跑现场：
     `debug/incidents/20270102-125253_192.168.0.201_5555_douyin_预约领金币_10180`）。
2. 点「领取金币」（(540,1385)）→ **直接到账，无广告/视频页**（1 秒内）→ 自绘
   弹窗 `金币领取成功 +1524`（a11y desc `金币领取成功`、`1524`）+
   `继续预约明日金币`（a11y desc）+ `开心收下`。
3. 点 `继续预约明日金币` → 页面出现倒计时 desc `11:03:33` + OCR 弹窗
   `恭喜预约成功 / 记得明日来领奖励 / 提醒我来领 / 不用提醒我也能来`；
4. 点 `不用提醒我也能来` → 弹窗关闭，页面倒计时继续；
5. 返回键 → 面板行变 `明日0点领金币 / 已预约（按钮被浮标遮挡）/ 已预约，11:03:12后可领取`
   → 任务复核 `reserved`（`done.already_done`）。

实现适配：`spec.CLAIM_BUTTON_TEXT = "领取金币"` 并加入
`RESERVE_PAGE_DESC_TEXTS`；`ReserveView.page_state()` 见 desc `领取金币` 判
`claim_ready`；新增 `ReserveView.tap_claim_button()`（a11y desc 优先、OCR 整行
兜底，避免误点进度文案「今日领取金币」）；`ReserveTask._run_claim()` 在
`video` 模式先试 `看视频10秒领` → 再试 `领取金币` → 才降级 `直接领`，`direct`
模式先试 `直接领` → 再试 `领取金币`；证据新增 `claim_action`（实际点的按钮）。

### 1.4 页面与弹窗的可定位性

| 元素 | 无障碍树 | OCR | 说明 |
| --- | --- | --- | --- |
| 预约页整体 | `BulletContainerActivity` + desc `领钱进度` | `天天预约领金币` | 模块识别可只用 a11y；该 Activity 已在 `LANDING_ACTIVITY_HINTS` |
| `立即预约领取` | desc `立即预约领取` `[387,1359][693,1411]` | 同文案 | 可走 a11y |
| `直接领` | desc `直接领` `[387,1561][540,1613]` | `直接领 ¥848` | 可走 a11y |
| `看视频10秒领` | desc `看视频`/`10`/`秒`/`领`（四段） | `看视频10秒领 9424` | 走 OCR 整行更稳（中心约 (540,1390)） |
| `继续预约明日金币` / `开心收下` | desc 同名 | 同文案 | 可走 a11y |
| `金币领取成功` 弹窗 | desc `金币领取成功`、`848` | `金币领取成功`、`+848` | 可走 a11y |
| `恭喜预约成功` 弹窗 | **不在树里** | `恭喜预约成功`、`记得明日来领奖励`、`不用提醒我也能来` | 必须 OCR |
| 预约后倒计时 | desc `HH:MM:SS`（如 `02:47:03`） | `已预约，02:47:03后可领` | 两者都可用 |
| 追加广告弹窗 | 不在树里 | `恭喜获得惊喜奖励` / `获得团购限时低价` | 本次用 X 关闭；需确定返回键行为 |

## 2. 任务设计

### 2.1 任务键、标题规则与按钮白名单

- 任务键：`reserve`；label：`预约领金币`；别名：
  `reserve`、`reserve-coin`、`claim-coin`、`预约`、`预约领金币`、`领金币`、
  `天天预约领金币`、`抖音预约`。
- `spec.TASK_TITLE_RULES["reserve"]`：

  ```python
  "reserve": {
      "patterns": (
          r"^预约领金币.*$",
          r"^明日0点领金币.*$",
          r"^领金币.*$",
      ),
  },
  ```

- `spec.ROW_BUTTON_TEXTS` 追加 `去预约`、`立即预约`；
  `spec.ROW_DONE_BUTTON_TEXTS` 追加 `已预约`（`去领取` 已在白名单里）。
- 新增 `spec` 常量：`RESERVE_TASK_KEY="reserve"`、`RESERVE_ROW_TEXT="预约领金币"`、
  `RESERVE_PAGE_TITLE="天天预约领金币"`、`RESERVE_ENTRY_TEXTS`、`CLAIM_ENTRY_TEXTS`、
  `RESERVED_BUTTON_TEXTS`、`RESERVE_DESC_PATTERNS`、`RESERVE_PAGE_*` 文案锚点、
  `CLAIM_MODE_VIDEO="video"` / `CLAIM_MODE_DIRECT="direct"`。

### 2.2 行状态机（`reserve_row_state(row)`）

| 状态 | 条件 | 动作 |
| --- | --- | --- |
| `pending_reserve` | 按钮 ∈ {去预约, 立即预约}（或描述 `今日预约，明日领金币` + 按钮可读） | 预约流程 |
| `pending_claim` | 按钮 ∈ {去领取, 立即领取, 领取} | 领取 + 续约流程 |
| `reserved` | 按钮 ∈ {已预约}，**或**按钮读不到但描述匹配 `已预约，\d{1,2}:\d{2}:\d{2}后可领取` | 不点，DONE `done.already_done` |
| `unknown` | 读不到按钮且描述不足以判 `reserved`（如只有标题） | 不点，BLOCKED |
| `unsupported` | 行完整但按钮不在任何白名单 | 不点，FAILED `failed.unsupported` |

- `reserved` 允许仅凭描述判定：201 实测 `已预约` 按钮会被底部浮标遮挡，且描述
  明确带倒计时（a11y + OCR 都有），不会把「待领取」误判成「已预约」
  （待领取描述是 `已预约，24点前可领取` / `已预约，今日可领取`，不含倒计时）；
- 待预约 / 待领取仍要求读到按钮（读不到按 `unknown`，由框架重试）。

### 2.3 流程

`start()` 与 `signin` 一致：`EarnView.ensure()` 回到赚钱任务面板第一屏。

`run()`：

1. `EarnView.locate_row("reserve", reserve_row_state, ...)`（回顶 + 逐屏下滑）；
2. `no_ocr` → `failed.env`；`left` → BLOCKED；`not_found` → `TaskUnavailableError`
   （`unavailable.entry_missing`）；`unknown` → BLOCKED；`unsupported` →
   `failed.unsupported`；`reserved` → `done.already_done`；
3. `pending_reserve` → 预约流程：

   ```text
   点面板「去预约」
     → 等预约页就绪（a11y desc 立即预约领取 / OCR 天天预约领金币）
     → 点「立即预约领取」
     → 等确认：OCR「恭喜预约成功」或页面「已预约，HH:MM:SS后可领」
         → 有「恭喜预约成功」弹窗：点 OCR「不用提醒我也能来」
     → 回面板（返回键；追加广告弹窗随页面一起丢弃）
     → 重新定位该行，确认状态为 reserved
     → DONE done.completed（evidence: state=reserved, popup=...）
   ```

4. `pending_claim` → 领取 + 续约流程（默认 `claim_mode="video"`）：

   ```text
   点面板「去领取」
     → 等领取页就绪（a11y desc 直接领 或 OCR 看视频10秒领 / 已预约，今日可领取）
     → 领取：
         video（默认）：点 OCR「看视频10秒领」→ 看 10 秒视频 → 等「金币领取成功」
           （2027-01-02 201 新变体没有「看视频10秒领」：改点 a11y desc / OCR
           整行「领取金币」，直接到账后同样等「金币领取成功」）
         direct（降级）：点 a11y desc「直接领」→ 等「金币领取成功」
           （新变体没有「直接领」时也回落到「领取金币」）
     → 领奖确认后点「继续预约明日金币」（a11y desc / OCR）
     → 等「恭喜预约成功」弹窗 → 点「不用提醒我也能来」
     → 回面板 → 重新定位该行，确认状态为 reserved
     → DONE done.completed（evidence: claimed=..., reserved=True）
   ```

   - 若领奖弹窗里没有 `继续预约明日金币`：点 `开心收下`/返回 → 回面板重新定位；
     行是 `pending_reserve` 则复用预约流程补约；行是 `reserved` 直接算完成；
   - 领奖已确认但续约未确认 → BLOCKED（`state="claimed_not_reserved"`），
     下次运行看到 `去预约` 会补约，不会重复领奖。

5. `is_done(ctx)`：面板可见 + 行状态 `reserved` → `True`；`pending_*` → `False`；
   其余 `None`。
6. `finish(ctx)`：同 `signin`：浮层/弹窗在才关，`nav.ensure(EARN)` 回面板并
   `scroll_to_top()`。

### 2.4 结果语义与安全约束

| 场景 | 结果 | 代码 |
| --- | --- | --- |
| 预约成功（弹窗/页面 + 面板行 `reserved` 确认） | DONE | `done.completed` |
| 领奖 + 续约成功（面板行 `reserved` 确认） | DONE | `done.completed` |
| 行已是 `已预约`（今天已约） | DONE | `done.already_done` |
| 扫到底无此行 | UNAVAILABLE | `unavailable.entry_missing` |
| 缺 OCR 依赖 | FAILED | `failed.env` |
| 读不到按钮/行不完整/读行时离开面板/打不开面板/打开预约页失败 | BLOCKED | `blocked.*` |
| 按钮不在白名单 | FAILED | `failed.unsupported` |
| 已点领取/预约但未确认成功 | FAILED | `failed.side_effect_unconfirmed`（绝不重投） |
| 领奖成功但续约失败 | BLOCKED | `blocked.*`（`state=claimed_not_reserved`） |

- `TaskSpec`：`resume_policy="checkpoint"`、`max_recoveries=0`、
  `capture_policy="on_blocked"`（与 `signin` 一致：领取不可逆，不自动重投）；
- 不点 `提醒我来领`（避免通知权限弹窗）、不点 `领取奖励`（20 秒视频）、
  不点 `立即购买`、不点页面右上 `看20秒视频` 红包；
- `直接领` 只在 `claim_mode="direct"` 或视频路径不可用时使用（用户要求
  金币最大化，默认 `video`）。

### 2.5 页面门面与模块

- `modules/earn.py`：`rows_from_ocr` / 白名单支持新按钮文案；新增
  `reserve_row_state(row)`；`EarnView` 不变（`locate_row` / `click_row` 复用）。
- 新增 `modules/reserve.py`：
  - `ModuleId.RESERVE = "reserve"`（`ids.py`）；
  - `ReserveModule.detect`：`pkg == douyin` 且 `activity` 含
    `BulletContainerActivity` 且 a11y desc 命中 `领钱进度` / `立即预约领取` /
    `直接领`（不需要 OCR）；`leave_step` 按一次返回键；
  - `ReserveView(device, nav, overlays)`：`ensure_page(timeout)`、
    `find_desc(label)`（a11y + OCR 兜底）、`tap_desc(label)`、
    `ocr_lines(screen)`（复用 `EarnView` 的 OCR 引擎加载）、
    `tap_ocr(contains)`、`wait_ocr(contains, timeout)`、
    `wait_reserved(timeout)`、`page_state()`；
  - 注册到 `modules/__init__.py` 的 `build_modules` / `build_views`。
  - 注意：预约页是 `BulletContainerActivity`（已在 `LANDING_ACTIVITY_HINTS`），
    现有导航在 OTHER 下也会按返回键退出；新增模块后退出路径更明确，
    返回键一次即回面板（已实测）。

### 2.6 任务参数（构造参数 = 声明参数 = CLI 参数）

| 参数 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `enter_timeout` | float | 8.0 | 打开面板 / 进入预约页的超时（秒） |
| `popup_timeout` | float | 8.0 | 等待预约/领奖确认弹窗或页面状态的超时（秒） |
| `close_timeout` | float | 4.0 | 关闭弹窗/返回后的稳定等待（秒） |
| `scan_swipes` | int | 4 | 面板找不到行时最多下滑屏数 |
| `scroll_interval` | float | 0.8 | 每滑一屏的等待（秒） |
| `claim_mode` | string | `video` | `video`=看视频10秒领（收益最大）/ `direct`=直接领（降级） |
| `video_timeout` | float | 30.0 | 看视频领取后等待奖励确认的最长秒数（仅 `video`） |

CLI：`--douyin-reserve-enter-timeout`、`--douyin-reserve-popup-timeout`、
`--douyin-reserve-close-timeout`、`--douyin-reserve-scan-swipes`、
`--douyin-reserve-claim-mode`、`--douyin-reserve-video-timeout`
（`scroll_interval` 仅配置，与 `signin` 口径一致）。

## 3. 接入清单（文件级）

| 文件 | 改动 |
| --- | --- |
| `coinpilot/apps/douyin/spec.py` | 新常量；`ROW_BUTTON_TEXTS` / `ROW_DONE_BUTTON_TEXTS` 追加；`TASK_TITLE_RULES["reserve"]` |
| `coinpilot/apps/douyin/modules/ids.py` | `ModuleId.RESERVE` |
| `coinpilot/apps/douyin/modules/earn.py` | `reserve_row_state`、描述模式辅助 |
| `coinpilot/apps/douyin/modules/reserve.py` | 新增：`ReserveModule`、`ReserveView` |
| `coinpilot/apps/douyin/modules/__init__.py` | 注册模块与页面门面 |
| `coinpilot/apps/douyin/tasks/reserve.py` | 新增：`ReserveTask` |
| `coinpilot/apps/douyin/tasks/registry.py` | `TASK_SPECS["reserve"]`（`resume_policy="checkpoint"`、`max_recoveries=0`、`capture_policy="on_blocked"`） |
| `coinpilot/apps/douyin/tasks/declarations.py` | `TASK_DECLARATIONS["reserve"]` |
| `coinpilot/apps/douyin/cli.py` | `TASK_PARAM_CLI["reserve"]` + `--douyin-reserve-*` |
| `configs/all_tasks.toml` | 新增 `[[tasks]] id="douyin-reserve"` 段 |
| `tests/test_douyin_reserve.py` | 新增单测（见 §4） |
| `docs/standards/TASK_STANDARD.md` §7 | 抖音表加 `reserve` 行 |
| `docs/apps/douyin/DOUYIN_RESERVE.md` | 实现后把本方案整理为任务标定文档 |
| `docs/README.md` | 应用文档索引加行 |
| `README.md` | 抖音任务章节加 `reserve` |
| `CHANGELOG.md` | `python scripts/changelog.py add "..."` |

## 4. 测试计划（`tests/test_douyin_reserve.py`）

1. 标题规则：`预约领金币` / `预约领金币 最高45` / `领金币` / `明日0点领金币`
   命中 `reserve`；`新人签到领金币`、`看广告赚金币` 不命中；
2. 行聚合：`去预约` / `已预约` / `去领取` 与标题配对；左侧按钮不配对；
   描述 `已预约，HH:MM:SS后可领取` 配对成功；
3. 状态分类：`pending_reserve`、`pending_claim`、`reserved`（按钮读得到 /
   按钮被遮挡仅描述）、`unknown`、`unsupported`；
4. 页面识别：`ReserveModule` 识别预约页（a11y desc）；面板不被误判；
   `ReserveView` 文案定位（a11y + OCR 兜底）；
5. 预约流程：成功（弹窗 + 面板复核）、弹窗缺失但页面 `已预约`、确认失败
   `failed.side_effect_unconfirmed`、页面打不开 BLOCKED；
6. 领取流程：`video` 成功 + 续约成功；`direct` 成功 + 续约成功；
   `继续预约明日金币` 缺失 → 回面板补约；领奖未确认 →
   `failed.side_effect_unconfirmed` 且只点一次；续约失败 →
   BLOCKED `claimed_not_reserved`；
7. `is_done` / `start` / `finish` / `can_start`；参数校验；
8. 声明与 CLI 映射（对齐 `tests/test_douyin_signin.py` 的声明测试）。

## 5. 待验证项（2027-01-02，两台设备届时均为 `领金币 / 去领取`）

1. **视频领取路径（默认方案）**：点 `看视频10秒领 9424` 后打开什么页面/
   Activity、倒计时形态、10 秒后奖励如何到账（自动 / 弹窗）、是否出现
   `继续预约明日金币`、如何返回预约页；是否有广告跳过按钮（**10 秒内不能
   误点跳过**）。（2027-01-02 201 领取页已是新变体「领取金币」，该路径仍未
   真机复验；新变体点「领取金币」直接到账，未出现广告/视频页）
2. 视频路径无广告填充时的表现（是否有提示 / 是否自动降级为 `直接领`）；
3. 追加广告弹窗（`惊喜奖励` / `获得团购限时低价`）时**返回键**是否能关闭
   弹窗（不退出预约页 / 不回桌面）；若不能，补 OCR 相对定位 X 的关闭方式；
4. 领奖后点 `开心收下`（不点 `继续预约明日金币`）时面板行是否变为
   `预约领金币 / 去预约`（兜底补约路径）；
5. 建议分配：202 验证 `video` 全流程，201 验证 `direct` 全流程与返回键关弹窗。

## 6. 风险与兜底

- **视频路径未验证**：先验证再定默认；若视频路径不稳定，保留
  `claim_mode="direct"` 可配置降级（收益 848 vs 9424，用户要求最大化时
  优先视频）；
- **追加广告弹窗**：确认成功后不追着关弹窗，直接返回面板（弹窗属于 H5 页，
  随页面丢弃）；若返回键被弹窗吞掉，导航循环会继续按返回直到面板可见；
- **按钮被浮标遮挡**：`reserved` 允许按描述判定；`pending_*` 读不到按钮按
  BLOCKED 重试，不盲点；
- **跨零点**：预约后倒计时到 0 行变 `领金币 / 去领取`，状态机按实时行判定，
  不需要日期逻辑。
