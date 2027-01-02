# -*- coding: utf-8 -*-
"""
抖音极速版（com.ss.android.ugc.aweme.lite）常量与可调参数。

43.1 / 201（JER-AN20，1080×2340，41.7.0，2027-01-01）实测口径，
202（PCT-AL10，Android 10，1080×2310，41.7.0）补充，2027-01-02 复测：

- 首页、底部「赚钱」浮标、赚钱任务面板、签到浮层全部在
  ``SplashActivity`` 内，Activity 无法区分页面，页面识别只能靠控件特征；
- 202 的底部导航 tab 文案不进无障碍树（201 进），首页判定用底部导航几何 /
  底部「赚钱」浮标兜底（右上红包控件 202 实测会镜像到左上，不作锚点）；
  底部浮标（201 kfi / 202 kgd）与右上红包控件都能打开赚钱任务面板（同一面板）；
- 底部浮标点开全屏「赚钱任务」面板，面板是自绘 View：标题、按钮、金额都
  不进无障碍树（无障碍树里只有几行任务描述），所以面板内容一律走 OCR；
  面板页 OCR 关键字：赚钱任务 / 金币收益 / 现金收益（第一屏标题「赚钱任务」）；
- 「新人签到领金币」右侧按钮「去签到」点下即发放签到奖励（浮层「明日签到
  +3500金币」+「+7100 签到奖励」），属不可逆动作，点过就不能再点；
- 关闭该浮层用返回键（实测有效，且不会退出面板）；签到后同一行的按钮
  从「去签到」变成「去查看」（标题与描述不变）—— 这是「今日已签到」的
  信号；读不到按钮按 unknown 处理（可能是 OCR 漏读，不能当已完成）；
- 面板「预约领金币 / 领金币」行点按钮进入 H5 页「天天预约领金币」
  （``BulletContainerActivity``，仍在抖音包内）：页面按钮在无障碍
  content-desc 里（立即预约领取 / 直接领 / 继续预约明日金币 / 开心收下），
  但「恭喜预约成功」弹窗只在 OCR 里；预约后页面/面板行都出现
  「已预约，HH:MM:SS后可领取」；
- 面板「看广告赚金币」行点「去观看」进入激励广告页
  （``com.ss.android.excitingvideo.ExcitingVideoActivity``，仍在抖音包内）：
  播放中没有「跳过」，右上角是「N秒后可领奖励」；广告结束右上角变
  「领取成功 ×」/「已领取 ×」，点 × 弹「再看一个视频额外获得 +N金币」挽留
  弹窗（领取奖励 / 坚持退出），点「坚持退出」回面板；回面板可能再弹
  「恭喜累计获得奖励 +N金币」（独立窗口，面板描述不在无障碍树里）。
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
    "ExcitingVideoActivity",
    "LivePlayActivity",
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
# 树，只有 4 个无文案可点击节点；此时用底部导航几何（≥3 个贴底的无文案可点
# tab）或底部「赚钱」浮标兜底（右上红包控件 202 实测会镜像到左上，不参与判定）。
HOME_TAB_TEXT = "首页"
HOME_TAB_LABELS = ("首页，按钮", "首页")
HOME_TOP_TAB_LABELS = ("推荐，已选中，按钮", "推荐")

# ---- 底部「赚钱」浮标（赚钱任务面板主入口）----
# 底部导航中间的固定槽位（201 kfi / 202 kgd，rid 混淆随版本变，不能做身份），
# 可点击、无文案；201 bounds (427,2160)-(652,2340)、202 (427,2130)-(652,2310)，
# 中心约 (0.50w, 0.96h)。2027-01-02 实测 201/202 点它都打开赚钱任务面板；
# 取不到时按几何中心兜底点击。
# 注意：面板打开后该节点仍在无障碍树里，不能当「只在首页」的锚点。
EARN_FLOAT_X_RANGE = (0.35, 0.65)
EARN_FLOAT_Y_RANGE = (0.90, 1.00)
EARN_FLOAT_POINT = (0.50, 0.962)

# ---- 右上「红包」控件（赚钱任务面板备选入口）----
# 可点击 ViewGroup rid=kyl（混淆短名，随版本变），内层可点击 FrameLayout e5q，
# 均无文案；201 [864,384][1080,600]、202 [840,384][1080,624]，中心约
# (0.90w, 0.21h)。点它同样打开赚钱任务面板（与底部浮标同一面板），面板打开
# 后控件消失。202 实测该控件会镜像到左上（[0,384][240,624]，内层
# [36,420][204,588]，y 带与右侧一致），所以只作备选入口，不能当首页判定锚点。
EARN_PACKET_X_RANGE = (0.75, 1.00)
EARN_PACKET_Y_RANGE = (0.14, 0.30)

# ---- 赚钱任务面板（自绘，必须 OCR）----
# 面板第一屏（顶部）是所有任务的起点和终点：开始和结束都要回到面板并回顶。
EARN_PANEL_TITLE = "赚钱任务"
EARN_PANEL_ANCHORS = ("赚钱任务", "金币收益", "现金收益", "限时任务", "日常任务")
# 面板页 OCR 识别关键字（201/202 实测）：面板是自绘 View，标题与收益卡都不进
# 无障碍树，只能靠 OCR；命中任一即认定在「赚钱任务」面板页。
EARN_PANEL_OCR_KEYWORDS = ("赚钱任务", "金币收益", "现金收益")
# 第一屏专属 OCR 锚点：标题「赚钱任务」只在第一屏出现，滚下去后标题栏变成
# 「金币收益 … 现金收益 … 返回顶部」；「金币收益 / 现金收益」吸顶常驻，
# 只能做页面级识别，不能用来判是否回顶。
EARN_PANEL_TOP_OCR_KEYWORD = "赚钱任务"
# 面板特有的无障碍描述（201 有，202 实测没有）：用于低成本判断覆盖层存在。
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
# 与标题垂直中心差上限（屏高比例）。签到/预约行是单行描述（按钮中心比
# 标题中心低约 30px）；「看广告赚金币」是两行描述，按钮中心低约 58~60px
# （201/202 实测），故取 0.03（2340 屏约 70px，远小于行间距 ~290px）。
ROW_BUTTON_Y_BAND_RATIO = 0.03
ROW_DESC_MAX_GAP_RATIO = 0.05    # 描述与标题底边的最大垂直间距（屏高比例）
ROW_BUTTON_TEXTS = (
    "去签到", "立即签到", "签到", "去领取", "立即领取", "领取",
    "去观看", "去完成", "领取奖励", "去提现",
    "去预约", "立即预约", "去看视频",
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
#   点「继续预约明日金币」直接完成明日预约 → 再点「不用提醒我也能来」；
#   2027-01-02 201 新变体：领取页只有单个「领取金币」主按钮（上方「看视频奖金
#   N金币」），点它直接到账，后续弹窗与续约流程相同。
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
# 页面就绪判据：无障碍树里至少有其一（领钱进度 / 立即预约领取 / 直接领 /
# 领取金币）。
RESERVE_PAGE_DESC_TEXTS = ("领钱进度", "立即预约领取", "直接领", "领取金币")
RESERVE_CONFIRM_TEXT = "立即预约领取"
RESERVE_SUCCESS_TEXTS = ("恭喜预约成功", "记得明日来领奖励")
RESERVE_NO_REMIND_TEXT = "不用提醒我也能来"
RESERVE_NO_REMIND_KEY = "不用提醒"
RESERVE_REMIND_TEXT = "提醒我来领"
CLAIM_VIDEO_TEXT = "看视频10秒领"
CLAIM_VIDEO_KEY = "看视频"
CLAIM_DIRECT_TEXT = "直接领"
# 2027-01-02 201 实测新领取页变体：只有单个「领取金币」主按钮（a11y desc
# 同名），上方「看视频奖金 N金币」；点它直接到账「金币领取成功 +N」，
# 没有「看视频10秒领 / 直接领」按钮。
CLAIM_BUTTON_TEXT = "领取金币"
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

# ---- 看广告赚金币（激励广告 ExcitingVideoActivity）----
# 2027-01-01 201/202 实测（41.7.0）：
# - 面板行：标题「看广告赚金币」+ 同行「最高20000」，按钮「去观看」，
#   描述「看20秒指定视频任务，单日最高可赚」/「20000金币」；
# - 点「去观看」进入激励广告页：视频广告是 ExcitingVideoActivity（播放中右上角
#   「N秒后可领奖励」/「Ns ×」，没有「跳过」，只能等播完）；直播形式广告是
#   LivePlayActivity（右上角「12s X」倒计时，结束后无障碍树顶部出现可点
#   「关闭」，点它才切回 ExcitingVideoActivity 结束卡「已领取 ×」）；
# - 广告结束右上角变成「领取成功 ×」（201）/「已领取 ×」（202），只在 OCR
#   里（OCR 可能把 × 拆掉只读到「领取成功」，× 在文字右侧 x2+0.85*行高）；
#   点胶囊右端的 × 弹挽留弹窗「再看一个视频额外获得 +N金币」+
#   「领取奖励」/「坚持退出」（自绘；202 无障碍树里也有这些 desc，点击走
#   坐标）；只点「坚持退出」回赚钱任务面板（「领取奖励」会再看一条广告）；
# - 广告中途会弹挽留：「再看N秒可领奖励 / 继续观看 / 坚持退出」或
#   「完成互动，领取金币福利 / 继续互动 / 坚持退出」→ 点「继续观看 / 继续互动」
#   继续看完（不点则倒计时走完广告退出且不发奖励，201 实测两次）；
# - 回面板可能弹「恭喜累计获得奖励 +N金币」+「评价并收下金币」（201 实测，
#   独立窗口；但无障碍 dump 有时抓到的是背后的面板/首页窗口，X 的 ImageView
#   候选要限制在标题行推算点附近）→ 点弹窗右上角 X 关闭（返回键会连面板一起关）；
# - 完成后面板行按钮变「MM:SS」倒计时（20 分钟冷却）+ 描述
#   「20分钟看一次广告，最高20000金币」，冷却结束变回「去观看」。
AD_TASK_KEY = "watch-ad"
AD_ROW_TEXT = "看广告赚金币"
AD_ENTRY_TEXTS = ("去观看",)
AD_COOLDOWN_BUTTON_PATTERN = r"^\d{1,2}:\d{2}$"   # 冷却倒计时按钮（归一化后 fullmatch）
AD_DONE_DESC_PATTERNS = (r"^20分钟看一次广告.*$",)  # 冷却期行描述
AD_PAGE_ACTIVITY_HINT = "ExcitingVideoActivity"
# 激励广告页 Activity（视频广告 / 直播形式广告）
AD_PAGE_ACTIVITY_HINTS = ("ExcitingVideoActivity", "LivePlayActivity")
AD_LIVE_ACTIVITY_HINT = "LivePlayActivity"
AD_LIVE_CLOSE_TEXTS = ("关闭",)     # 直播形式广告右上角无障碍可点关闭按钮
AD_LIVE_CLOSE_MIN_X_RATIO = 0.70    # 只在右上角找（201/202 实测 [960,143][1068,251]）
AD_LIVE_CLOSE_MAX_Y_RATIO = 0.16
AD_LIVE_CLOSE_WAIT = 15.0           # 没读到倒计时时至少等这么久才点「关闭」
AD_COUNTDOWN_PATTERNS = (r"\d+秒后可领奖励", r"^\d+\s*[sS]\b")  # 右上角倒计时（播放中）
AD_TOP_RIGHT_MIN_X_RATIO = 0.55     # 右上角区域（屏宽起点 / 屏高下界）
AD_TOP_RIGHT_MAX_Y_RATIO = 0.16
AD_END_PILL_TEXTS = ("领取成功", "已领取")          # 右上角奖励状态胶囊
AD_END_PILL_MAX_Y_RATIO = 0.30                     # 胶囊只在屏幕顶部 30%
AD_END_PILL_MIN_X_RATIO = 0.50                     # 且右半屏
AD_PILL_CLOSE_X_OFFSET_RATIO = 0.35  # 胶囊内 × 在行尾内侧（× 高度比例的偏移）
AD_PILL_CLOSE_X_RIGHT_OFFSET_RATIO = 0.85  # OCR 把 × 拆掉时，× 在文字右侧（× 高度比例）
AD_RETENTION_HINTS = ("再看一个视频额外获得",)
AD_RETENTION_EXIT_TEXT = "坚持退出"
AD_RETENTION_REWARD_TEXT = "领取奖励"  # 金额 > 阈值时点它再看一条广告
# 广告中途的挽留弹窗（互动/试玩广告常见）：点「继续观看 / 继续互动」别白看
AD_RETENTION_CONTINUE_TEXTS = ("继续观看", "继续互动")
# 挽留弹窗金额判读：金额行在「再看一个视频额外获得」下方这段区域里找
AD_RETENTION_AMOUNT_MAX_DY = 400
AD_RETENTION_AMOUNT_MAX_DX = 200
# 收益最大化（用户口径）：额外奖励 > 阈值时点「领取奖励」继续看下一条广告，
# 否则点「坚持退出」；金额读不到也按「坚持退出」处理（不冒险）。
AD_RETENTION_THRESHOLD = 500
AD_MAX_ROUNDS = 4          # 单次任务最多看几条广告（含第一条）
AD_NEXT_AD_TIMEOUT = 15.0  # 点「领取奖励」后等下一条广告就绪
AD_RETENTION_DIALOG_TIMEOUT = 8.0  # 等挽留弹窗稳定（「坚持退出」+ 金额可读）
AD_REWARD_POPUP_HINTS = ("恭喜累计获得奖励", "评价并收下金币")
AD_REWARD_POPUP_TITLE = "恭喜累计获得奖励"
AD_REWARD_POPUP_X_MAX_W_RATIO = 0.15  # 弹窗关闭 X 的 ImageView 尺寸上限（屏宽/屏高）
AD_REWARD_POPUP_X_MAX_H_RATIO = 0.08
AD_REWARD_POPUP_X_FALLBACK_DX = 0.07  # 无无障碍节点时按标题行几何推算 X
AD_REWARD_POPUP_X_FALLBACK_DY = 0.035
# 无障碍 ImageView 候选只在推算点附近才认（dump 可能抓到背后的面板/首页窗口）
AD_REWARD_POPUP_X_TOLERANCE_DX = 0.10
AD_REWARD_POPUP_X_TOLERANCE_DY = 0.08
AD_TIMEOUT = 60.0          # 单条广告最长等待（安全阀；实测 12~20 秒）
AD_POLL = 1.0
AD_CLOSE_TIMEOUT = 8.0     # 点关闭后等挽留弹窗 / 回面板
AD_CLOSE_POLL = 0.5
AD_POPUP_TIMEOUT = 3.0     # 回面板后等奖励弹窗出现
AD_POPUP_POLL = 0.5
AD_POPUP_CLOSE_SETTLE = 1.0

# ---- 看视频赚金币（首页信息流 + 右上角金币控件）----
# 2027-01-02 202（PCT-AL10，Android 10，1080×2310，41.7.0）实测：
# - 首页信息流右上角有圆形控件：可点击容器 [840,328][1080,568]（rid 是混淆
#   短名 kzc/e71），内层进度环 rid 是真名 ``com.ss.android.ugc.aweme.lite:id/
#   progress`` [876,364][1044,532]；环内数字是「今日看视频已赚金币」累计值，
#   不是倒计时；
# - 数字不进无障碍树，只能在环内区域 OCR：实测同一视频 35 秒恒定不变；
#   上滑换视频后每 5 秒 +40 金币直到单视频封顶；个别视频（如读到 1079、494）
#   全程不涨。所以「5 秒内不涨」就是该视频无产出，该上滑；控件消失（广告/
#   直播/详情页）同样该上滑；
# - 点控件中心（约 (0.89w, 0.19h)，实测 (960,448)）打开赚钱任务面板（与底部
#   「赚钱」浮标同一面板），第一屏第一行是「连续看视频30天赚44元」卡片：
#   描述「已打卡2天 今天可赚14545金币」，按钮「立即领取」可领当日 4 档
#   里程碑打包奖励（实测 108+128+168+188=592 金币）；点按钮弹窗「恭喜获得
#   看视频奖励 / 592 金币 / 看广告再赚1238」+ 按钮「开心收下」；点「开心
#   收下」后行按钮变「去看视频」，当日进度（如 493/13306）继续累计。
# - 注意：关弹窗后按钮不会立刻刷新（实测 2 秒后仍读到「立即领取」），必须
#   退回首页再重开面板才能读到「去看视频」；所以领取后的复核要重开面板。
WATCH_TASK_KEY = "watch-video"
WATCH_ROW_TEXT = "连续看视频30天赚44元"
WATCH_CLAIM_TEXTS = ("立即领取",)
WATCH_WATCH_TEXTS = ("去看视频",)
WATCH_TITLE_PATTERN = r"^连续看视频\d+天赚.*$"
# 领取弹窗（OCR）：标题只在弹窗里；按钮只点整行「开心收下」，不点
# 「看广告再赚N」（会再看广告）。
WATCH_POPUP_HINTS = ("恭喜获得看视频奖励",)
WATCH_POPUP_ACCEPT_TEXTS = ("开心收下",)
WATCH_POPUP_TIMEOUT = 8.0
WATCH_POPUP_POLL = 1.0
WATCH_POPUP_CLOSE_TIMEOUT = 4.0
# 右上角控件几何（屏宽/屏高比例）与 OCR 口径
WATCH_WIDGET_RID_TAIL = "progress"   # 进度环 rid 尾名（实测是真名，首选锚点）
WATCH_WIDGET_X_RANGE = (0.72, 1.00)
WATCH_WIDGET_Y_RANGE = (0.12, 0.32)
WATCH_WIDGET_POINT = (0.89, 0.19)    # 取不到节点时的几何兜底点
WATCH_WIDGET_INNER_RATIO = 0.80      # 环内只取中间 80% OCR，避开叠在环上的字幕
WATCH_WIDGET_WAIT = 8.0              # 进入首页后等控件渲染
WATCH_FEED_WAIT = 15.0               # 上滑后等首页信息流恢复
# 采样与上滑
WATCH_SAMPLE_INTERVAL = 5.0          # 每 5 秒读一次金币累计值
WATCH_PROGRESS_EPSILON = 1           # 两次读数差 < 1 金币即无产出
WATCH_STALL_SAMPLES = 2              # 连续 2 次无产出 → 该视频结束，上滑
WATCH_VIDEO_GRACE = 4.0              # 上滑后等新视频开始计费
WATCH_MAX_WATCH_PER_VIDEO = 45.0     # 单视频最长观看（安全阀）
WATCH_MAX_DEAD_VIDEOS = 8            # 连续无产出视频上限 → limit.incomplete
WATCH_MAX_VIDEOS = 0                 # 调试上限（0 = 不限）
WATCH_MAX_MINUTES = 30.0             # 时长安全阀（分钟，0 = 不限）
WATCH_CLAIM_EVERY_VIDEOS = 5         # 每看 N 个视频回面板看一次「立即领取」
WATCH_CLAIM_MAX_EMPTY = 3            # 连续 N 次没有可领奖励后不再检查
WATCH_SWIPE_DELAY_MIN = 1.0
WATCH_SWIPE_DELAY_MAX = 3.0

# ---- 读取金币余额（内部只读任务）----
# 2027-01-01 201/202 实测：赚钱任务面板第一屏顶部是「金币收益 >」+ 大号数字
# （201：19716；202：16923），右侧「现金收益 >」+ 现金（6.58）是独立余额，
# 绝不读取。面板是自绘 View，标题/金额都不进无障碍树，余额只能 OCR：
# 「金币收益」标题行下方最近、且与标题同列（横向重叠）的纯数字行；
# 现金金额带小数点，天然过不了「纯数字」校验。
BALANCE_TASK_KEY = "coin-balance"
BALANCE_LABEL = "金币收益"
BALANCE_CASH_LABEL = "现金收益"       # 独立余额，绝不读取（只用于文档/测试说明）
BALANCE_TOP_Y_RATIO = 0.35            # 余额区只在面板第一屏顶部
BALANCE_VALUE_MAX_DY_RATIO = 0.12     # 数字与标题底边的最大垂直间距（屏高比例）
BALANCE_READ_ATTEMPTS = 3             # 最多连续读取次数（两次一致才采信）
BALANCE_READ_INTERVAL = 0.8           # 两次读取之间的间隔（秒）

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
    # 赚钱任务面板「限时任务」：看广告赚金币（「去观看」→ 激励广告页）
    # 末尾「币」会被 OCR 混淆成「市」（201 实测读成「看广告赚金市」），
    # 身份前缀只到「看广告赚金」，既容忍该混淆又不会误配其它行。
    "watch-ad": {
        "patterns": (r"^看广告赚金.*$",),
    },
    # 赚钱任务面板第一屏「连续看视频30天赚44元」卡片（天数/金额随活动变，
    # 标题前缀固定；OCR 偶尔把「元」读成相近字，末尾放宽）。
    "watch-video": {
        "patterns": (WATCH_TITLE_PATTERN,),
    },
}
