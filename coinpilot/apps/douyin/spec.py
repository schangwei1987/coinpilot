# -*- coding: utf-8 -*-
"""
抖音极速版（com.ss.android.ugc.aweme.lite）常量与可调参数。

43.1 / 201（JER-AN20，1080×2340，41.7.0，2027-01-01）实测口径：

- 首页、右下「开宝箱」浮标、赚钱任务面板、签到浮层全部在
  ``SplashActivity`` 内，Activity 无法区分页面，页面识别只能靠控件特征；
- 右下浮标点开全屏「赚钱任务」面板，面板是自绘 View：标题、按钮、金额都
  不进无障碍树（无障碍树里只有几行任务描述），所以面板内容一律走 OCR；
- 「新人签到领金币」右侧按钮「去签到」点下即发放签到奖励（浮层「明日签到
  +3500金币」+「+7100 签到奖励」），属不可逆动作，点过就不能再点；
- 关闭该浮层用返回键（实测有效，且不会退出面板）；签到后同一行的按钮
  从「去签到」变成「去查看」（标题与描述不变）—— 这是「今日已签到」的
  信号；读不到按钮按 unknown 处理（可能是 OCR 漏读，不能当已完成）。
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
HOME_TAB_TEXT = "首页"
HOME_TAB_LABELS = ("首页，按钮", "首页")
HOME_TOP_TAB_LABELS = ("推荐，已选中，按钮", "推荐")

# ---- 「开宝箱」浮标（赚钱任务面板入口）----
# 实测 bounds (427,2160)-(652,2340)，rid 被混淆成 kfi（随版本变，不能做身份）；
# 只用「右下区域 + 无文案的可点击节点」识别，取不到时按几何中心兜底点击。
EARN_FLOAT_X_RANGE = (0.35, 0.65)
EARN_FLOAT_Y_RANGE = (0.90, 1.00)
EARN_FLOAT_POINT = (0.50, 0.962)

# ---- 赚钱任务面板（自绘，必须 OCR）----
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

# ---- 面板任务行（OCR 行聚合）----
ROW_BUTTON_MIN_X_RATIO = 0.55    # 右侧按钮/状态文案的横向起点
ROW_BUTTON_Y_BAND_RATIO = 0.025  # 与标题垂直中心差上限（屏高比例）
ROW_DESC_MAX_GAP_RATIO = 0.05    # 描述与标题底边的最大垂直间距（屏高比例）
ROW_BUTTON_TEXTS = (
    "去签到", "立即签到", "签到", "去领取", "立即领取", "领取",
    "去观看", "去完成", "领取奖励", "去提现",
)
ROW_DONE_BUTTON_TEXTS = (
    "去查看", "已完成", "已领取", "已签到", "明天再来", "明日再来", "明日可领",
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
}
