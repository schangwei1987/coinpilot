# 河马福利中心统一定位（方案 A）

> 实施日期：2026-12-15  
> 目标：解决两台设备（43.1 / 43.250）福利中心任务清单不同、H5 节点滚动
> 消失导致的定位不一致问题。

## 1. 背景

实测结论：

- 进入福利中心后 H5 文本约需 4s 才进入无障碍树，固定等待 2s 不稳定；
- 滚动 2~3 屏后无障碍树中 H5 节点整体消失，只剩原生标题/余额/宝箱节点；
- 两台设备任务顺序、数量、金额、按钮文案不同（43.1 有 40 笔现金奖励、
  新人签到；43.250 有提现 0.3 元、每天打卡、惊喜签到等）；
- 单次大滑动会跳过首屏任务行，回顶固定 3 次不足以从底部回到顶部。

## 2. 实现

### 2.1 新模块

`coinpilot/apps/hema/modules/welfare_locator.py`

| 名称 | 说明 |
|---|---|
| `WelfareTaskRow` | 一行任务：标题、描述、按钮、标题/按钮 bounds、来源（`a11y`/`ocr`） |
| `TaskQuery` | 语义匹配：标题前缀/包含 + 按钮文案候选，忽略动态金额/天数 |
| `rows_from_nodes()` | 从无障碍节点或 OCR 伪节点解析可见任务行（标题取与按钮垂直重叠最高者） |
| `rows_from_ocr_lines()` | 将 OCR 文字行转换为任务行 |
| `RapidOcrEngine` / `default_ocr_engine()` | 可选 OCR 后端，未安装依赖时静默关闭 |
| `WelfareTaskLocator` | 等待渲染、回顶锚点循环、小步扫描、OCR 兜底、安全区点击 |

### 2.2 门面与任务接入

- `welfare.py`
  - 预置 `SIGNIN_QUERY`（`今日签到` + `去签到`）与 `DRAMA_CLAIM_QUERY`
    （`看剧领金币` + `去领取`）；
  - `WelfareView` 增加 `locator()` / `wait_ready()` / `ensure_top()` /
    `visible_tasks()` / `locate_task()` / `click_task()`；
  - `signin_state_with_locator()`：无障碍状态优先，缺失节点时用统一任务行/OCR 兜底。
- `daily_signin.py`：先 `wait_ready` 轮询等待 H5 文本，再定位签到入口；
  回顶默认上限提升为 30 次。
- `watch_drama.py`：`_find_drama_claim` 复用统一行解析；`_locate_drama_claim`
  未命中时交给定位器（回顶 → 小步扫描 → OCR 兜底）。

### 2.3 严格扫描与到底判定

`DailySignInTask._locate_entry` 不再因为首屏有「日常任务」标题但无「今日签到」行
就直接判 done：

1. 当前屏先看是否实际出现「今日签到」行（按钮「去签到」→ pending，其他按钮 → done）；
2. 否则调用 `WelfareTaskLocator.scan_query()`：先回到顶部，再逐屏小步下滑；
3. 每屏用无障碍行（缺失时 OCR）查找目标；
4. 到底判定同时支持：
   - 文本锚点「活动规则」/「如有疑问参考」；
   - 连续 `WELFARE_BOTTOM_STABLE_SWIPES` 次滑动后截图主体区域无变化
     （`WELFARE_BOTTOM_DIFF_THRESHOLD`，按 Pillow 像素差计算，不依赖 H5 节点）；
5. 只有到达底部仍无该行才返回 done，日志记录扫描屏数、可读/不可读屏数。

真机实测（2026-12-15，未安装 OCR）：43.1 扫描 12 屏到底（可读 4 屏）、
43.250 扫描 14 屏到底（可读 4 屏）。H5 节点在滚动若干屏后会整体缺失，
因此下方任务行要逐行核对文字需要安装可选 OCR 依赖，否则日志会提示
「N 屏 H5 节点缺失且未启用 OCR，未能逐行核对文字」。

> 2026-12-18 补充：43.1 上 uiautomator2 常驻服务滚动后丢 H5 节点且阻止
> adb `uiautomator dump`，`Device.adb_dump_mode()` 可临时停 u2 切 adb dump
> 拿到完整 DOM 与可见节点 bounds（`split-coin` 定位入口时使用）。
> adb dump 会带出离屏节点（bounds 0,0），`is_at_bottom` 只认可见节点的
> 「活动规则 / 如有疑问」。

`is_done()` 也改为严格判断：只有当前屏实际看到「今日签到」行（按钮已非
「去签到」）才返回 True；只看到「日常任务」标题返回 None，交给 run 扫描。

### 2.4 点击安全区

- 目标行按钮中心需位于屏幕 25%~75% 高度；
- 与右下宝箱浮窗（文案以「点击领」开头）重叠时视为不安全；
- `click()` 可先 `adjust_to_safe()` 小步滚动把目标移入安全区，再点击。

### 2.5 OCR 兜底（可选）

当前环境未安装 OCR 库，因此默认 `default_ocr_engine()` 返回 `None`，
仍以无障碍节点为主。需要启用时安装：

```bash
pip install rapidocr_onnxruntime
```

安装后当当前屏无障碍节点缺失（`h5_ready` 为 False 且解析不到任务行）时，
自动对当前截图做 OCR，并复用同一套行解析/语义匹配/安全点击逻辑。
也可在测试/调用方显式传入自定义 `ocr_engine`（实现 `recognize(image)`
返回 `OcrLine` 列表）。

## 3. 测试

`tests/test_hema_welfare_locator.py` 覆盖：

- 行解析（标题/描述/按钮配对、同左边缘描述不抢占标题、重复下载任务、
  宝箱浮窗不作为任务行）；
- 语义匹配（前缀/包含、动态金额、按钮候选）；
- OCR 兜底（无障碍缺失、OCR 失败保护、有节点时不调用 OCR）；
- `wait_ready` 轮询、回顶锚点循环、最大滑动上限；
- 向下小步扫描定位、底部规则锚点停止；
- 安全点击区、宝箱遮挡拒绝、点击前微调；
- 签到 OCR 状态判定与签到任务等待渲染流程。
