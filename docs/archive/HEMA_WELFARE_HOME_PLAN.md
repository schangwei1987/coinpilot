# 河马剧场重构方案：福利中心作为任务起点页

> **归档**：本文件为历史记录，内容已冻结，不再随代码更新；现行规则与最新文档见 [docs/README.md](../README.md)。

> 状态：**已实施**（2026-12-17）  
> 涉及应用：河马剧场 `hema`（`com.dz.hmjc`）  
> 原则：本方案只重构起点页与导航/弹窗基础设施，不改变现有任务业务行为、配置格式、任务键和断点状态结构。

---

## 1. 背景与结论

河马剧场当前 `home_module = ModuleId.DRAMA`（看剧首页/播放页），福利中心由 `daily-signin` 等任务自行从看剧页点击金币控件进入。

评审结论：

- **`home_module` 改为 `ModuleId.WELFARE`（福利中心）**，对齐快手 `home_module = TASK_CENTER`（“去赚钱”任务列表页）的模型。
- 福利类任务（今日签到、后续的平分金币等）统一从福利中心任务列表页开始和收尾，按标题行定位任务。
- `watch-drama` 属于特殊任务，从福利中心显式前往看剧页（DRAMA）。
- 到达福利中心时如遇入口遮挡层，参考快手的 `TaskCenterPopupGuard` 做清理；但**只在到达起点页时执行**，不影响任务内业务弹窗。
- 从看剧页进入福利中心复用金币控件入口；从福利中心回看剧页按一次返回。

已确认的评审决定：

1. `home_module` 改为 `ModuleId.WELFARE`。
2. `--open-only` 语义变为“打开应用并停在福利中心”，同步更新文档与帮助文案。
3. `watch-drama` 收尾统一回到起点页（福利中心），与 runner 模型保持一致。
4. 入口弹窗守卫首版只处理真机已确认的规则；未知遮挡层**不盲点**，只记录日志/事故现场。
5. Navigator 的 home 弹窗钩子采用通用命名 `clear_home_popups` / `home_popups`，同时兼容快手旧命名 `clear_task_center_popups` / `task_center_popups`，本期不强制重命名快手实现。
6. 按 Step 1~5 拆分独立提交：先落地 Navigator 通用化与河马双向导航并验证，再切换 `home_module`。

---

## 2. 目标与非目标

### 2.1 目标

1. `HEMA.home_module = ModuleId.WELFARE`：执行器、会话、断点恢复默认把界面对齐到福利中心。
2. 双向导航：
   - DRAMA → WELFARE：看剧页点击右上角金币控件进入福利中心；
   - WELFARE → DRAMA：按一次返回。
3. 福利中心作为 home 后，到达起点页时清理入口遮挡弹窗（参考快手弹窗守卫）。
4. `watch-drama` 显式 `nav.ensure(ModuleId.DRAMA)` 前往看剧页；福利任务不再各自实现“从看剧页进福利中心”的入口逻辑。
5. 保持现有任务业务行为不变（签到流程、看剧流程、参数、断点键）。

### 2.2 非目标

- 本期不新增「平分金币」等福利任务；只重构起点页与导航/弹窗基础设施，为后续加任务铺路。
- 不改变快手行为。
- 不修改配置格式（`configs/*.toml`）、任务键和断点状态结构。

---

## 3. 目标形态

| 角色 | 河马模块 | 说明 |
|---|---|---|
| 起点页 / home | `WELFARE`（`WelfareActivity`） | 所有任务开始前与结束后所在页面；`--open-only` 也停在这里 |
| 看剧页 | `DRAMA`（`MainActivity` 信息流 / `NewPlayDetailActivity`） | `watch-drama` 显式前往；也用于看剧任务内部恢复 |
| 广告/其它 | `AD` / `OTHER` | 保持现有策略 |

典型流程：

- **冷启动**：启动页/广告 → 看剧页（`MainActivity`）→ 点击金币控件 → 福利中心 → 清理入口弹窗 → 起点就绪。
- **daily-signin**：已在福利中心 → 找「今日签到」行 → 签到 → 收尾仍在福利中心。
- **watch-drama**：从福利中心 `nav.ensure(DRAMA)`（按一次返回，落到信息流或播放页均可）→ 看剧 → 收尾回福利中心。
- **恢复/重启**：
  - 第 1 次恢复 `ensure_home`：从任意页回福利中心（看剧页则点金币控件进入）；
  - 第 2 次 `session.restart()`：重启应用后先落到看剧页，再自动点金币控件进入福利中心（**本方案最需要关注的可靠性路径**）。
- **看剧任务内部重试**：`nav.restart(ModuleId.DRAMA)` 仍显式以看剧页为目标，重启后直接停在看剧页，不受 home 变更影响。

---

## 4. 分阶段实施

### Step 1：通用化 Navigator 的 home 契约（先不动河马行为）

文件：`coinpilot/navigator.py`

1. **允许从 home 离开到其他模块**
   - 当前 `_navigate` 在“当前模块 == home 且目标 != home”时直接返回 `False`，不调用 `leave_step`。
   - 改为：当前模块 == home 且目标 != home 时，调用该 home 模块的 `leave_step`；若返回 `False` 再返回 `False`。
   - 快手 `TaskCenterModule.leave_step` 返回 `False` 的原语义保持不变，不会误按返回退出快手；河马 `WelfareModule.leave_step` 按一次返回，可直接使用。

2. **home 入口弹窗钩子通用化**
   - Navigator 当前 `_clear_home_popups` / `_home_popup_xml_present` 只认快手命名。
   - 优先查找通用属性 `clear_home_popups` / `home_popups`，找不到时回退 `clear_task_center_popups` / `task_center_popups`，保证快手零改动可运行。
   - 日志中“任务中心入口弹窗”“回到起点页（去赚钱）”等快手专属字样改为通用文案或按应用 label 生成。

3. **测试**
   - 新增/回归 `Navigator` 测试：
     - home 模块 `leave_step` 返回 `False` 时导航返回 `False`（快手任务中心不按返回）；
     - 返回 `True` 时能离开 home 并到达目标模块。
   - 快手现有启动、任务中心弹窗清理、视频流回起点测试全部保持通过。

### Step 2：河马双向导航（DRAMA ↔ WELFARE）

文件：`coinpilot/apps/hema/modules/drama.py`、`coinpilot/apps/hema/modules/welfare.py`

1. **DRAMA → WELFARE：`DramaModule.leave_step`**
   - 复用 `welfare.entry_bounds(screen, ring)` 定位金币控件；点击后等待进入 `WelfareActivity`（用 activity / `in_welfare` 判定，超时参考 `WELFARE_ENTER_WAIT`，默认 5s）。
   - `welfare.enter_welfare(ctx)` 依赖 `TaskContext`，需抽出基于 `device` / `nav` / `screen` 的辅助函数，供 `DramaModule` 与现有 `WelfareView.enter` 共用。
   - 防止连续误点：点击后等待进入判定；点击未成功时做短暂冷却（模块实例记录上次点击时间/次数），且仅在控件仍存在、页面仍识别为看剧页时点击。
   - 失败返回 `False`，由 Navigator 继续等待/超时后走重启兜底；不主动按返回（避免退出 App）。

2. **WELFARE → DRAMA：`WelfareModule.leave_step`**
   - 保持按一次返回。
   - 若真机发现福利中心以 `MainActivity` +「福利中心/日常任务」文案残留，现有 `OtherModule` 也会按返回，导航可绕回看剧页再进入；本期先按现状验证，不扩大 `WelfareModule` 识别范围。

3. **测试**
   - 看剧页点击金币控件后进入福利中心（模拟 activity 切换）；
   - 找不到金币控件 / 点击无反应时不重复刷点击、返回 `False`；
   - 从福利中心按返回进入 DRAMA；
   - 非本应用 / 启动页转场时不会误点控件。

### Step 3：切换 home 并调整河马任务

文件：`coinpilot/apps/hema/profile.py`、`coinpilot/apps/hema/tasks/daily_signin.py`、`coinpilot/apps/hema/tasks/watch_drama.py`、`coinpilot/apps/hema/modules/welfare.py`

1. **`HEMA.home_module = ModuleId.WELFARE`**
   - `visual_skip_activity_hints` 已包含福利中心 Activity，`Navigator.at()` 的视觉起点兜底会跳过，以模块识别为准。
   - `home_activity_hint` 保持 `MainActivity`（转场等待逻辑使用）。

2. **`WelfareView` 补齐 home 门面契约**
   - 增加 `is_start_page()`（在福利中心返回 `True`）；
   - 已有 `scroll_to_top`、`is_visible`；可选增加 `ensure()` / `restart()` 与快手 `TaskCenter` 对齐。

3. **`DailySignInTask` 简化**
   - `can_start`：以福利中心为正常起点；保留“在 DRAMA 时也允许”的兼容判断，防止恢复路径直接调用 `start` 时误跳过。
   - `start`：优先 `ctx.nav.ensure(ModuleId.WELFARE, timeout=enter_timeout, restarts=0)` / `view.enter`，移除“先确保 DRAMA 再进入福利中心”的双步逻辑；失败返回 `False`。
   - `run`、定位扫描、浮层确认、重试逻辑保持不变。
   - `finish` 仍先关签到浮层，再回 home（此时 home 即福利中心）。

4. **`WatchDramaTask` 调整（关键）**
   - **`can_start` 必须改**：当前要求当前屏就是 DRAMA，切换 `home=WELFARE` 后 runner 会把界面停在福利中心，任务会被直接 SKIPPED。改为：当前在 DRAMA 或福利中心（或至少本应用在前台且可从 home 离开）即允许，真正进入放在 `start()`。
   - `start()` 已有 `ctx.nav.ensure(ModuleId.DRAMA, ...)`，依赖 Step 1/2 的“从福利中心按返回离开 home”生效。
   - 内部 `_claim_rewards` 的进/出福利中心、`nav.restart(ModuleId.DRAMA)`、广告恢复逻辑不变。
   - `finish()` 继承 BaseTask 回到 home=WELFARE（看剧结束后回福利中心）。

5. **文档 / CLI 语义**
   - `--open-only` 从“打开并停在看剧首页”变为“打开并停在福利中心”，更新 `main.py` 说明、README、`docs/HEMA_*.md`。

6. **测试**
   - `HEMA.home_module == ModuleId.WELFARE`；
   - runner 初始 `ensure_start`、task finish、`session.ensure_home` 以 WELFARE 为目标；
   - `watch-drama` 在福利中心时 `can_start=True` 且 `start` 能导航到 DRAMA；
   - `daily-signin` 从福利中心启动，原有签到测试更新后全部通过；
   - `tests/test_hema_signin.py`、`tests/test_hema_watch_drama.py`、`tests/test_cli.py`、`tests/test_apps.py` 相应断言更新。

### Step 4：福利中心入口弹窗守卫（参考快手）

文件：`coinpilot/apps/hema/overlays/welfare_popups.py`（新增）、`coinpilot/apps/hema/overlays/__init__.py`、`coinpilot/apps/hema/spec.py`

1. **结构借鉴快手 `TaskCenterPopupGuard`**
   - 规则字段：`PopupRule(key, xml_anchors, template=None, close=(...), relative_tap=None, back_safe=False)`；
   - 策略顺序：XML 文案/关闭按钮 → 通用视觉 X（如需要）→ 规则内归一化坐标 → 返回键（默认禁用，仅 `back_safe=True` 且按完仍在福利中心才允许）；
   - 关闭后必须重新截图/识别验证：仍在福利中心且弹窗消失，才计成功。

2. **作用域严格限制**
   - 只在 Navigator **到达 home（福利中心）时**调用（对应快手的 `_clear_home_popups`），不在任务 `run()` 过程中调用，也不放进每轮无条件的 `dismiss_blocking`。
   - 明确排除签到业务浮层（「连续签到得金币」/「立即签到」等锚点），避免提前关掉任务要操作的弹窗。
   - 未知弹窗**不盲点**：没有匹配规则的遮挡层只记录日志/事故现场，返回未清除，交给导航超时/重启或人工定位；后续根据真机采集逐步补规则。

3. **规则来源**
   - 先用 `--dump-ui` / `--inspect` 在真机进入福利中心，采集入口遮挡层的实际形态（文案锚点、关闭控件、是否 H5 内浮层、是否 WebView 无关闭节点需要 OCR/视觉）。
   - 首版只落地已确认的规则；未确认前该守卫等价于空操作，不引入盲点风险。

4. **测试**
   - 命中规则 → 点击关闭 → 验证消失、计数正确；
   - 签到浮层不匹配入口规则、不会被误关；
   - 未知遮挡层不点击；
   - 多弹窗连续关闭有轮次上限，关闭后离开福利中心能检测到并重新导航。

### Step 5：收尾与回归

- 更新 `docs/apps/hema/HEMA_SIGNIN.md`、`docs/apps/hema/HEMA_WATCH_DRAMA.md`、`docs/architecture/ARCHITECTURE.md`（起点页描述）、`main.py` 注释。
- 全量单测：`python -m unittest discover -s tests`。
- 真机验收清单：
  1. 冷启动：原生首页/启动广告 → 自动点金币控件进福利中心 → 入口无遮挡；`--open-only` 停在福利中心。
  2. 签到：待签到、已签到、福利中心列表先滚动过再进入、入口弹窗存在时。
  3. 看剧：从福利中心返回看剧页（分别覆盖信息流和播放页进入福利中心后的返回路径）、看剧运行、满环领取、异常重启。
  4. 编排：`configs/daily.toml`（`--only-apps hema`）先签到后看剧，结束回到福利中心。
  5. 恢复：任务中强杀/断网/锁屏（先解锁）、重启应用后能自动重新进入福利中心并恢复任务。
  6. 快手回归：启动、任务中心弹窗清理、视频流回「去赚钱」不变。

---

## 5. 文件改动清单

| 文件 | 改动 |
|---|---|
| `coinpilot/navigator.py` | home 离开判断委托 `leave_step`；home 弹窗钩子通用化（兼容旧命名） |
| `coinpilot/apps/hema/profile.py` | `home_module = ModuleId.WELFARE` |
| `coinpilot/apps/hema/modules/drama.py` | `leave_step` 实现点击金币控件进入福利中心（带等待/防连点） |
| `coinpilot/apps/hema/modules/welfare.py` | 抽出 nav 可复用的进入辅助；`WelfareView.is_start_page`；home 弹窗钩子接入 |
| `coinpilot/apps/hema/overlays/welfare_popups.py`（新增） | 福利中心入口弹窗守卫规则/检测/关闭/验证 |
| `coinpilot/apps/hema/overlays/__init__.py` | 注册守卫，提供 `clear_home_popups` / `home_popups` |
| `coinpilot/apps/hema/spec.py` | 弹窗锚点/策略常量、等待常量 |
| `coinpilot/apps/hema/tasks/daily_signin.py` | `start` 简化，`can_start` 对齐 |
| `coinpilot/apps/hema/tasks/watch_drama.py` | `can_start` 允许从福利中心启动；其余保持 |
| `tests/test_navigator.py` / `tests/test_hema_*.py` / `tests/test_apps.py` / `tests/test_cli.py` | 新增/更新测试 |
| `main.py` / `README.md` / `docs/*` | 起点页与 `--open-only` 说明 |

---

## 6. 风险与缓解

| 风险 | 影响 | 缓解 |
|---|---|---|
| 从看剧页点金币控件进入福利中心不稳定（转场、广告、控件未渲染） | 启动/恢复失败率上升 | 仅在识别为 DRAMA 且控件可见时点击；点击后验证 activity；冷却防连点；超时交给 Navigator 重启兜底；真机覆盖启动广告场景 |
| 福利中心 H5 入口弹窗无 XML 关闭节点 | 守卫失效或误点 | 首版只做已确认规则 + 验证后关闭；未知不盲点；必要时补 OCR/视觉 X；保留日志/事故现场 |
| 弹窗守卫误关业务弹窗 | 签到流程被破坏 | 只在对齐 home 时执行；排除签到浮层锚点；关闭后验证页面未离开福利中心 |
| Navigator 通用改动影响快手 | 快手回归 | Step 1 独立提交并先跑快手全量相关测试；`TaskCenterModule.leave_step=False` 语义保持 |
| `watch-drama` 在福利中心被 `can_start` 跳过 | 任务不执行 | 明确修改 `can_start` 并加单测覆盖“home=福利中心 → watch-drama 会启动” |
| 启动/任务切换多一次进出，耗时长 | 体验/总时长 | 可接受；先测量实际耗时，必要时优化等待轮询间隔 |
| `--open-only` 语义变化 | 使用习惯/文档不一致 | 帮助文本与文档同步；本期不新增“停在看剧首页”参数 |

---

## 7. 实施顺序

按以下顺序分别提交，前两步验证通过后再切换 `home_module`：

1. Step 1：Navigator home 契约通用化 + 回归测试。
2. Step 2：河马 DRAMA ↔ WELFARE 双向导航 + 模块测试。
3. Step 3：切换 `home_module`、调整 `daily-signin` / `watch-drama`、更新文档与测试。
4. Step 4：福利中心入口弹窗守卫（先真机采集规则，再落地）。
5. Step 5：全量测试与真机验收。
