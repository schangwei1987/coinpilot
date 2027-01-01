# -*- coding: utf-8 -*-
"""
抖音极速版（com.ss.android.ugc.aweme.lite）常量与可调参数。

43.1 / 201（JER-AN20，1080×2340，41.7.0，2027-01-01）实测口径，
202（PCT-AL10，Android 10，1080×2310，41.7.0）补充：

- 首页、右下「开宝箱」浮标、赚钱任务面板、签到浮层全部在
  ``SplashActivity`` 内，Activity 无法区分页面，页面识别只能靠控件特征；
- 202 的底部导航 tab 文案不进无障碍树（201 进），首页判定用右上红包控件
  兜底；底部浮标 kfi 与右上红包控件都能打开赚钱任务面板（同一面板）；
- 右下浮标点开全屏「赚钱任务」面板，面板是自绘 View：标题、按钮、金额都
  不进无障碍树（无障碍树里只有几行任务描述），所以面板内容一律走 OCR；
- 「新人签到领金币」右侧按钮「去签到」点下即发放签到奖励（浮层「明日签到
  +3500金币」+「+7100 签到奖励」），属不可逆动作，点过就不能再点；
- 关闭该浮层用返回键（实测有效，且不会退出面板）；签到后同一行的按钮
  从「去签到」变成「去查看」（标题与描述不变）—— 这是「今日已签到」的
  信号；读不到按钮按 unknown 处理（可能是 OCR 漏读，不能当已完成）；
- 面板「预约领金币 / 领金币」行点按钮进入 H5 页「天天预约领金币」
  （``BulletContainerActivity``，仍在抖音包内）：页面按钮在无障碍
  content-desc 里（立即预约领取 / 直接领 / 继续预约明日金币 / 开心收下），
  但「恭喜预约成功」弹窗只在 OCR 里；预约后页面/面板行都出现
  「已预约，HH:MM:SS后可领取」。
"""

# ---- 应用 ----
APP_PACKAGE = "com.ss.android.ugc.aweme.lite"
APP_NAME = "抖音极速版"

# ---- Activity ----
HOME_ACTIVITY = "com.ss.android.ugc.aweme.splash.SplashActivity"
HOME_ACTIVITY_HINT = "SplashActivity"
# 落地页 / 广告 / H5 容器：这些 Activity 上不跑起点页视觉识别。
LANDING_ACTIVITY_HINTS = (
    "BulletContainerActivity",
    "AnnieXHostActivity",
    "openadsdk",
    "bytedance",
    "adsdk",
    "beizi",
    "sigmob",
)

# ---- 首页（推荐信息流）----
# 底部导航（无障碍可读）首页 / 朋友 / 消息 / 我；顶部同城 / 团购 / 关注 /
# 商城 / 推荐。两者同时存在才算停在首页。
# 202（PCT-AL10，Android 10，1080×2310）实测：底部导航 tab 的文案不进无障碍
# 树，只有 4 个无文案可点击节点；此时以「顶部 tab + 右上红包控件」兜底
# （红包控件面板打开后消失，不会把面板误判成首页）。
HOME_TAB_TEXT = "首页"
HOME_TAB_LABELS = ("首页，按钮", "首页")
HOME_TOP_TAB_LABELS = ("推荐，已选中，按钮", "推荐")

# ---- 右上「红包」控件（赚钱任务面板入口 / 首页锚点）----
# 201/202 实测：可点击 ViewGroup rid=kyl（混淆短名，随版本变），内层可点击
# FrameLayout e5q，均无文案；202 bounds [840,384][1080,624]、201
# [864,384][1080,600]，中心约 (0.90w, 0.21h)。两台机器点它都打开赚钱任务
# 面板（与底部浮标同一面板），面板打开后控件消失。
EARN_PACKET_X_RANGE = (0.75, 1.00)
EARN_PACKET_Y_RANGE = (0.14, 0.30)

# ---- 「开宝箱」浮标（赚钱任务面板入口）----
# 实测 bounds (427,2160)-(652,2340)，rid 被混淆成 kfi（随版本变，不能做身份）；
# 只用「右下区域 + 无文案的可点击节点」识别，取不到时按几何中心兜底点击。
# 注意：面板打开后 kfi 仍在无障碍树里，不能当「只在首页」的锚点。
EARN_FLOAT_X_RANGE = (0.35, 0.65)
EARN_FLOAT_Y_RANGE = (0.90, 1.00)
EARN_FLOAT_POINT = (0.50, 0.962)

# ---- 赚钱任务面板（自绘，必须 OCR）----
# 面板第一屏（顶部）是所有任务的起点和终点：开始和结束都要回到面板并回顶。
# 第一屏锚点：限时任务首行（新人签到）的倒计时描述只在面板第一屏出现。
EARN_PANEL_TITLE = "赚钱任务"
EARN_PANEL_ANCHORS = ("赚钱任务", "金币收益", "现金收益", "限时任务", "日常任务")
# 面板特有的无障碍描述（首页没有）：用于低成本判断覆盖层存在。
EARN_PANEL_DESC_PATTERN = r"^距\d+月\d+日签到结束还剩\d+天$"
EARN_PANEL_CONTAINER_RID = "dialog_container"
EARN_PANEL_ROOT_RID = "root_view"
EARN_PANEL_ENTER_TIMEOUT = 8.0
EARN_PANEL_ENTER_POLL = 0.5
EARN_PANEL_SCAN_SWIPES = 4
EARN_PANEL_SCROLL_INTERVAL = 0.8
EARN_PANEL_SCROLL_FROM_RATIO = 0.72
EARN_PANEL_SCROLL_TO_RATIO = 0.34
EARN_PANEL_SCROLL_TOP_MAX = 6   # 回顶第一屏最多下拉次数
EARN_ENTER_CLICK_COOLDOWN = 3.0  # 首页点入口后未进入面板时的点击冷却

# ---- 面板任务行（OCR 行聚合）----
ROW_BUTTON_MIN_X_RATIO = 0.55    # 右侧按钮/状态文案的横向起点
ROW_BUTTON_Y_BAND_RATIO = 0.025  # 与标题垂直中心差上限（屏高比例）
ROW_DESC_MAX_GAP_RATIO = 0.05    # 描述与标题底边的最大垂直间距（屏高比例）
ROW_BUTTON_TEXTS = (
    "去签到", "立即签到", "签到", "去领取", "立即领取", "领取",
    "去观看", "去完成", "领取奖励", "去提现",
    "去预约", "立即预约",
)
ROW_DONE_BUTTON_TEXTS = (
    "去查看", "已完成", "已领取", "已签到", "明天再来", "明日再来", "明日可领",
    "已预约",
)

# ---- 新人签到领金币 ----
SIGNIN_TASK_KEY = "signin"
SIGNIN_ROW_TEXT = "新人签到领金币"
SIGNIN_ENTRY_TEXTS = ("去签到", "立即签到", "签到")
# 点「去签到」后弹出「明日签到 +3500金币」浮层 +「+7100 签到奖励」。
SIGNIN_POPUP_HINTS = ("明日签到", "签到奖励", "签到成功", "已签到")
SIGNIN_POPUP_TIMEOUT = 8.0
SIGNIN_POPUP_POLL = 1.0
SIGNIN_POPUP_CLOSE_TIMEOUT = 4.0

# ---- 预约领金币 / 领金币（两天循环）----
# 2027-01-01 实测（201/202，41.7.0）：
# - 第一天（未预约）：标题「预约领金币」+ 按钮「去预约」+ 描述「今日预约，明日领金币」；
# - 预约后当天：标题「明日0点领金币」+ 按钮「已预约」+ 描述「已预约，HH:MM:SS后可领取」
#   （201 上该行移到限时任务末尾，按钮可能被右下浮标遮挡，描述在无障碍树里）；
# - 第二天（可领取）：标题「领金币」+ 按钮「去领取」+ 描述「已预约，24点前可领取」。
# 点按钮都进入 H5 页「天天预约领金币」（BulletContainerActivity，抖音包内）：
# - 预约：立即预约领取 → 弹窗「恭喜预约成功 / 记得明日来领奖励」→ 点「不用提醒我也能来」；
# - 领取：看视频10秒领（默认，收益最大）/ 直接领 → 弹窗「金币领取成功 +N」→
#   点「继续预约明日金币」直接完成明日预约 → 再点「不用提醒我也能来」。
# 行描述（无障碍 content-desc 与 OCR 都有）三态模式，归一化后 fullmatch。
RESERVE_TASK_KEY = "reserve"
RESERVE_ROW_TEXT = "预约领金币"
RESERVE_TITLE_TEXTS = ("预约领金币", "领金币", "明日0点领金币")
RESERVE_ENTRY_TEXTS = ("去预约", "立即预约")
CLAIM_ENTRY_TEXTS = ("去领取", "立即领取", "领取")
RESERVED_BUTTON_TEXTS = ("已预约",)
RESERVE_DESC_PATTERNS = {
    "pending_reserve": r"^今日预约,明日领金币$",
    "pending_claim": r"^已预约,(24点前|今日)可领取$",
    "reserved": r"^已预约,\d{1,2}:\d{2}:\d{2}后可领取$",
}
# 预约页（H5）
RESERVE_PAGE_TITLE = "天天预约领金币"
RESERVE_PAGE_ACTIVITY_HINT = "BulletContainerActivity"
# 页面就绪判据：无障碍树里至少有其一（领钱进度 / 立即预约领取 / 直接领）。
RESERVE_PAGE_DESC_TEXTS = ("领钱进度", "立即预约领取", "直接领")
RESERVE_CONFIRM_TEXT = "立即预约领取"
RESERVE_SUCCESS_TEXTS = ("恭喜预约成功", "记得明日来领奖励")
RESERVE_NO_REMIND_TEXT = "不用提醒我也能来"
RESERVE_NO_REMIND_KEY = "不用提醒"
RESERVE_REMIND_TEXT = "提醒我来领"
CLAIM_VIDEO_TEXT = "看视频10秒领"
CLAIM_VIDEO_KEY = "看视频"
CLAIM_DIRECT_TEXT = "直接领"
CLAIM_SUCCESS_TEXTS = ("金币领取成功", "领取成功")
CLAIM_CONTINUE_RESERVE_TEXT = "继续预约明日金币"
CLAIM_ACCEPT_TEXT = "开心收下"
# 视频领取结束后可能出现的确认按钮（只认整行文案，避免误点长文案）。
CLAIM_REWARD_CONFIRM_TEXTS = ("领取奖励", "开心收下")
CLAIM_MODES = ("video", "direct")
CLAIM_MODE_VIDEO = "video"
CLAIM_MODE_DIRECT = "direct"
RESERVE_POPUP_TIMEOUT = 8.0
RESERVE_POPUP_POLL = 1.0
RESERVE_CLOSE_TIMEOUT = 4.0
RESERVE_VIDEO_TIMEOUT = 30.0
RESERVE_VIDEO_POLL = 1.0

# ---- 开屏 / 激励广告关闭 ----
AD_SKIP_TEXTS = ("跳过", "跳过广告")
AD_SKIP_MAX_Y_RATIO = 0.30
AD_SKIP_SETTLE = 1.2

# ---- 任务标题规则（声明式身份，对齐快手/河马 TASK_TITLE_RULES）----
# 字段：titles（精确标题）、patterns（归一化后 re.fullmatch 的正则）、
# fallback_pattern / fallback_requires_button、button_patterns /
# description_patterns（可选行内容约束）。归一化：NFKC + casefold + 去空白。
# 身份只由标题规则决定；按钮文案只用于 pending/done 状态与动作选择。
TASK_TITLE_RULES = {
    # 赚钱任务面板「限时任务」首行：新人签到领金币
    "signin": {
        "patterns": (r"^新人签到领金币.*$",),
    },
    # 预约领金币 / 领金币：三态标题（未预约 / 可领取 / 已预约后显示「明日0点领金币」）
    "reserve": {
        "patterns": (
            r"^预约领金币.*$",
            r"^明日0点领金币.*$",
            r"^领金币.*$",
        ),
    },
}
