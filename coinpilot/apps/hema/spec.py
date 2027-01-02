# -*- coding: utf-8 -*-
"""河马剧场（com.dz.hmjc）常量与可调参数。

本应用 v1 只做「默认首页看剧」：打开 App、停在当前剧集、监测右上角
金币控件的黄色环形进度、每集随机看 30~45 秒后上滑下一集。
不点击金币控件、不领奖、不点广告；插屏广告只用返回键关闭。
"""

# ---- 应用 ----
APP_PACKAGE = "com.dz.hmjc"
APP_NAME = "河马剧场"

# ---- Activity ----
HOME_ACTIVITY = "com.dz.business.main.ui.MainActivity"
PLAYER_ACTIVITY = "com.dz.business.detail.ui.page.NewPlayDetailActivity"
SPLASH_ACTIVITY_HINT = "HotSplashActivity"
WELFARE_ACTIVITY = "com.dz.business.web.ui.page.WelfareActivity"
WEB_ACTIVITY = "com.dz.business.web.ui.page.WebActivity"

# ---- 页面锚点（resource-id）----
# 金币控件：红色礼包 + 黄色环形进度 + 底部「领 N 金币」文案。
WELFARE_CONTAINER_RID = "com.dz.hmjc:id/cl_welfare"
WELFARE_RING_RID = "com.dz.hmjc:id/circle_progress"
WELFARE_BKG_RID = "com.dz.hmjc:id/iv_welfare_progress_bkg"
WELFARE_TEXT_RID = "com.dz.hmjc:id/tv_welfare_receive"
WELFARE_CLOSE_RID = "com.dz.hmjc:id/iv_welfare_progress_close"  # 绝不点击

# 播放页 / 信息流锚点。
EPISODE_RID = "com.dz.hmjc:id/tv_chapter_index"      # 「第N集」
DRAMA_NAME_RID = "com.dz.hmjc:id/tv_name"
DRAMA_NAME_NEW_RID = "com.dz.hmjc:id/tv_name_new"
DRAMA_COLLAPSE_RID = "com.dz.hmjc:id/tvCollapseContent"
DRAMA_FULL_CHAPTER_RID = "com.dz.hmjc:id/tvFullChapter"
PLAY_PROGRESS_RID = "com.dz.hmjc:id/play_progress"
SEEK_BAR_RID = "com.dz.hmjc:id/seekBar"

# 首页底部导航：首页 / 剧场 / 商城 / 我的。
BOTTOM_TAB_RID = "com.dz.hmjc:id/textView_only"
BOTTOM_TAB_TEXTS = ("首页", "剧场", "商城", "我的")

# 用于从 MainActivity 上识别信息流/残留福利中心。
HOME_FEED_ANCHOR_RIDS = (
    DRAMA_NAME_NEW_RID,
    DRAMA_COLLAPSE_RID,
    DRAMA_FULL_CHAPTER_RID,
    PLAY_PROGRESS_RID,
    SEEK_BAR_RID,
)
WELFARE_CENTER_HINTS = ("福利中心", "日常任务")
# 2027-01-02 202 实测：首页信息流/底部导航的锚点在无障碍树里经常缺席（底栏
# 节点是 text_only_tab 且 text 为空），整屏只剩金币控件。金币控件只在看剧
# 首页/播放页出现，用它兜住 MainActivity 的识别，否则会被判成 other，入口
# 点击失败后 Navigator 只能空等超时再重启应用。
HOME_WIDGET_ANCHOR_RIDS = (
    WELFARE_CONTAINER_RID,
    WELFARE_RING_RID,
    WELFARE_BKG_RID,
)

# ---- 福利中心「今日签到」----
# 福利中心「日常任务」第一行：`今日签到 3888` + 「已连签N/7天」+ 右侧
# 「去签到」。点击后弹出原生浮层「连续签到得金币」，底部按钮文案是
# `立即签到 +3888金币`；签到成功后浮层变为「明日签到可领」，按钮变成
# 「看小视频最高再领N金币」，同时列表里的「今日签到」行会消失。
DAILY_TASKS_HEADER = "日常任务"
SIGNIN_ROW_TEXT = "今日签到"
SIGNIN_ENTRY_TEXT = "去签到"
SIGNIN_CONFIRM_TEXT = "立即签到"
SIGNIN_DONE_TEXT = "明日签到可领"
SIGNIN_MODAL_HINT = "连续签到得金币"
SIGNIN_ENTER_TIMEOUT = 8.0      # 从看剧页点击金币控件后等待福利中心
SIGNIN_MODAL_TIMEOUT = 6.0      # 点击「去签到」后等待签到浮层
SIGNIN_CONFIRM_TIMEOUT = 10.0   # 点击「立即签到」后等待浮层变成明日可领
SIGNIN_CLOSE_TIMEOUT = 3.0      # 关闭签到浮层
SIGNIN_MAX_ATTEMPTS = 2         # 整个签到流程最多尝试次数
SIGNIN_MAX_SCROLLS = 30         # 找不到签到行时回到列表顶部的最大滑动次数
SIGNIN_SCROLL_WAIT = 0.8        # 每次回顶滑动后的等待
SIGNIN_SCROLL_TOP_FROM_RATIO = 0.35
SIGNIN_SCROLL_TOP_TO_RATIO = 0.70
SIGNIN_CLOSE_X_RATIO_MIN = 0.75  # 浮层关闭 X 在屏幕右侧的比例下限
SIGNIN_CLOSE_Y_RATIO_MAX = 0.40  # 浮层关闭 X 在屏幕上半部分的比例上限

# ---- 看剧页手势 ----
# 播放页底部依次是「全集/选集」栏（约 74%~77%）和横幅广告（约 89%~95%），
# 左右两侧是菜单和点赞/评论按钮。上滑在一个安全矩形内随机取值：
#   横向起点 35%~65%，纵向起点 56%~68%、终点 12%~24%，时长 0.18~0.45s。
# 起点/终点/时长都随机，并带 ±2% 屏宽的横向漂移，减少固定手势特征。
SWIPE_X_RANGE = (0.35, 0.65)
SWIPE_START_RANGE = (0.56, 0.68)
SWIPE_END_RANGE = (0.12, 0.24)
SWIPE_DURATION_RANGE = (0.18, 0.45)

# ---- 进入看全集（播放页）----
# 2026-12-20 真机实测：首页信息流上滑只会换到下一部剧的第 1 集；点击信息流
# 卡片上的「点击查看全集·全M集·免费观看」（tvFullChapter）进入播放页
# NewPlayDetailActivity（有 tv_chapter_index「第N集」）后，上滑才会推进同一
# 部剧的集数（第1集 → 第2集 → 第3集）。
FULL_CHAPTER_TEXT_HINTS = ("点击查看全集", "观看完整合集", "查看完整合集")
FULL_CHAPTER_ENTER_TIMEOUT = 8.0   # 点击「点击查看全集」后等待播放页
FULL_CHAPTER_POLL_INTERVAL = 0.5

# ---- 广告 / 看视频页 ----
# 信息流会插入穿山甲/BeiZi 等广告。广告页没有金币控件，而且整屏都会把
# 上滑当成「打开详情」跳到抖音/闲鱼/落地页，所以只能用返回键关闭。
# 2027-01-02 深夜实测补全：快手联盟 com.kwad...KsRewardVideoActivity、
# smartdigimkt com.smartdigimkt...ATPortraitActivity、UBiX
# com.ubix...UBiXVideoActivity、百度 com.baidu.mobads...MobRewardVideoActivity
# 不在旧提示词里，is_ad_activity 返回 False，_wait_ad 只能等满
# ad_enter_timeout（20 秒）再靠截图兜底，一次 4 位翻卡白等约 80 秒。
AD_ACTIVITY_HINTS = ("openadsdk", "bytedance", "adsdk", "adactivity", "beizi",
                     "adbid", "rewardedvideoactivity", "sigmob", "qq.e",
                     "octopus", "kwad", "ksrewardvideo", "smartdigimkt",
                     "ubix", "mobrewardvideo")
# 播放页里的原生/激励广告仍停留在 NewPlayDetailActivity，只靠 Activity 和
# 旧文案识别不到。实测（2026-12-16，202）覆盖在播放页上的广告会暴露
# cl_ad_container / tv_slide_up 等容器，以及「广告 / 点击查看 /
# 上滑继续观看短剧 / VIP免广告 / 免20分钟广告」等文案。
AD_CONTAINER_RIDS = (
    "com.dz.hmjc:id/cl_ad_container",
    "com.dz.hmjc:id/tv_slide_up",
    "com.dz.hmjc:id/iv_slide_up",
    "com.dz.hmjc:id/tv_sky_text",
    "com.dz.hmjc:id/tv_bottom_btn",
    "com.dz.hmjc:id/llOpenVip",
    "com.dz.hmjc:id/llRewardAd",
    "com.dz.hmjc:id/coinDropTaskComp",
)
AD_TEXT_HINTS = ("跳过", "查看详情", "了解详情", "立即下载",
                 "摇一摇", "翻转手机", "关闭广告",
                 "上滑继续观看短剧", "点击查看", "VIP免广告",
                 "免20分钟广告", "广告")

# ---- 金币环形进度视觉标定 ----
# 实测黄色约 RGB(254, 208, 94)，环带在控件 bounds 的 0.90R~1.02R。
RING_YELLOW_R_MIN = 220
RING_YELLOW_G_MIN = 170
RING_YELLOW_G_MAX = 230
RING_YELLOW_B_MAX = 130
RING_YELLOW_RB_MIN = 90
RING_RADIUS_RATIOS = (0.90, 0.93, 0.96, 0.99, 1.02)
RING_SMALL_GAP_DEG = 3        # 抗锯齿造成的小缺口
RING_OCCLUDED_START = 130     # 红色礼包图标遮挡区起点（12 点方向顺时针）
RING_OCCLUDED_END = 230       # 遮挡区终点
RING_OCCLUDED_GAP_MAX = 100   # 允许跨遮挡区合并的最大缺口
RING_UNCERTAIN_MARGIN = 4     # 末端落在遮挡区边界 ±4° 时标 uncertain

# ---- 看剧页遮挡弹窗 ----
# 2026-12-20 201 实测：看剧页会弹出「青少年模式」引导弹窗，遮罩压暗页面、
# 拦截上滑，金币环测不到黄色。只点「我知道了」，绝不点「开启青少年模式」。
TEEN_MODE_POPUP_TITLE = "青少年模式"
TEEN_MODE_ENABLE_TEXT = "开启青少年模式"
TEEN_MODE_CONFIRM_TEXT = "我知道了"
TEEN_MODE_DISMISS_WAIT = 0.8

# ---- 看剧任务默认参数 ----
WATCH_MIN_SECONDS = 30.0
WATCH_MAX_SECONDS = 45.0
SAMPLE_INTERVAL_MIN = 3.5     # 观看窗口内环角度采样间隔（随机）
SAMPLE_INTERVAL_MAX = 5.0
MIN_SAMPLES = 2               # 少于 2 个有效采样无法判断“是否变化”
MAX_SAMPLES = 20              # 单集采样安全上限
MAX_DEAD_VIDEOS = 5           # 连续 N 集金币环角度不变 → 结束
MAX_MISSING_VIDEOS = 5        # 连续 N 次金币控件丢失 → 异常结束
PROGRESS_EPSILON = 3.0        # 环角度最大-最小 < 该值视为“不变”（噪声约 ±2°）
MAX_EPISODES = 0              # 调试上限，0 = 不限
MAX_MINUTES = 0.0             # 调试总时长上限，0 = 不限
POST_SWIPE_MIN = 1.5          # 上滑后等新集加载
POST_SWIPE_MAX = 3.0
OUTSIDE_WAIT = 10.0           # 离开看剧页后等待恢复的时间
WIDGET_WAIT = 8.0             # 启动/切集后等待金币控件渲染
P0_SETTLE_SECONDS = 1.5       # 找到控件后、取基线前等待画面稳定
ENTRY_TIMEOUT = 25.0          # start() 进入看剧页的超时
PROGRESS_RETRY_WAIT = 1.0     # 环读取失败后的重试等待

# ---- 异常恢复（广告/跳走）----
MISSING_GRACE = 6.0           # 控件消失后先等它回来，超时才计一次丢失
GRACE_INTERVAL = 0.5          # 宽限期内轮询间隔
AD_WAIT = 45.0                # 广告/看视频页最长处理时间
AD_SETTLE = 1.5               # 命中广告后先等画面/关闭按钮渲染
AD_BACK_INTERVAL = 1.5        # 广告页两次返回之间的间隔
MAX_AD_BACKS = 8              # 单次广告处理最多按返回次数（落地页可能需多次）
MAX_APP_RESTARTS = 5          # 连续恢复失败时关闭并重启河马的次数上限
MAX_APP_JUMPS = 5             # 连续被切到其它应用 N 次后结束并保存现场

# ---- 金币环满 / 自动领取 ----
FULL_RING_MIN_DEG = 355       # 环角度 >= 该值视为满环（测量噪声约 ±2°）
FULL_RING_EPISODES = 2        # 连续 N 集满环 → 视为奖励可领取
MAX_CLAIM_STEPS = 30          # 单次满环最多连续领取步数（防止死循环）
WELFARE_ENTER_WAIT = 5.0      # 点击金币控件后等待福利中心
WELFARE_ENTER_CLICK_COOLDOWN = 3.0  # 金币控件点击未进入福利中心后的冷却
# 2027-01-02 202 实测：cl_welfare [860,605][1080,922] 把环形进度、「再看
# 00:41」倒计时和底部「领N金币」文案团在一起，容器自身不可点，右上角
# iv_welfare_progress_close [1008,695][1051,738] 绝对不能点。容器中心落在
# 环形/倒计时上，历史 18 次点击失败 11 次；同一屏改点文案 bounds 的 197 次
# 只失败 14 次。文案节点缺失时先点环形进度，仍不行才点这条文案条（避开关闭 X）。
WELFARE_CTA_BAND_Y_RATIO = (0.78, 0.95)
WELFARE_CTA_BAND_X_MARGIN_RATIO = 0.10
# 2027-01-02 201 实测：文案节点缺失时点上面这条文案条 4 次全部没反应，
# 改点环形进度 4/4 进入。成功时 WelfareActivity 几乎瞬时切换，所以换下一个
# 候选目标只需短等；点击若把界面带到广告/其它应用，按返回的恢复等待另算。
WELFARE_ENTER_RETRY_WAIT = 2.5
WELFARE_ENTER_RECOVER_WAIT = 3.0
WELFARE_RENDER_WAIT = 1.5     # 福利中心 H5 渲染等待
WELFARE_CONTENT_WAIT = 6.0    # 等待 H5 日常任务文本进入无障碍树的超时
WELFARE_CONTENT_POLL = 0.5    # 等待 H5 文本时的轮询间隔
WELFARE_CLAIM_WAIT = 2.0      # 点击领取后的弹窗等待
WELFARE_CLAIM_INTERVAL = 0.8  # 两次领取之间的间隔
WELFARE_CLAIM_FAIL_LIMIT = 2  # 连续 N 次金额不变 → 认为领完
WELFARE_SCROLL_FROM_RATIO = 0.78
WELFARE_SCROLL_TO_RATIO = 0.50
WELFARE_LEAVE_BACKS = 3       # 领取后最多按几次返回退出福利中心
WELFARE_DRAMA_ROW_TEXT = "看剧领金币"
WELFARE_CLAIM_TEXT = "去领取"

# ---- 福利中心统一定位（方案 A）----
WELFARE_TOP_MAX_SWIPES = 30          # 回顶时最多向下拖拽次数（锚点/画面不再变化即停）
WELFARE_SCAN_MAX_SWIPES = 30         # 向下扫描任务列表最多次数
# 对齐快手任务中心 search_task_center：回顶到真正顶部 → 无惯性小步下滑到底。
WELFARE_TOP_FROM_RATIO = 0.30        # 回顶下拉起点（手指按下的 y 比例）
WELFARE_TOP_TO_RATIO = 0.82          # 回顶下拉终点
WELFARE_SCAN_FROM_RATIO = 0.72       # 扫描下滑起点（手指按下的 y 比例）
WELFARE_SCAN_TO_RATIO = 0.34         # 扫描下滑终点（一步约 0.38 屏，保留大量重叠）
# 2027-01-02 实测：福利中心列表里插的原生广告行（resource-id nativeView，
# clickable=true）会吃掉从它身上起手的拖拽，WebView 不滚 → 误判「滑不动」。
# 滑动无变化时换这些起手位置重试（终点同步下移，保持一步距离）。
WELFARE_SCAN_ALT_FROM_RATIOS = (0.94, 0.55)
WELFARE_SCAN_DURATION = 0.35         # 无惯性拖拽时长
WELFARE_SCAN_HOLD = 0.18             # 抬手前停顿，让速度归零（u2 分段注入用）
WELFARE_SCAN_SETTLE = 1.2            # 扫描每次滑动后的稳定等待
WELFARE_SCROLL_SETTLE = 0.8          # 回顶每次滑动后的稳定等待
WELFARE_SAFE_Y_MIN_RATIO = 0.25      # 点击安全区上边界
WELFARE_SAFE_Y_MAX_RATIO = 0.75      # 点击安全区下边界
WELFARE_SAFE_ADJUST_STEPS = 3        # 点击前微调滚动次数上限
WELFARE_BOX_TEXT_PREFIX = "点击领"   # 右下宝箱浮窗文案前缀
WELFARE_CLAIM_SCAN_SCROLLS = 3       # 看剧领金币未命中时最多向下扫描屏数
WELFARE_BOTTOM_DIFF_THRESHOLD = 0.003  # 节点指纹不可用时，截图平均像素差低于该值视为画面未移动
WELFARE_SCAN_STUCK_LIMIT = 2           # 连续 N 次画面无变化 → 判定滑不动（stuck，不是到底）

# ---- 福利中心任务标题规则（声明式身份，对齐快手 TASK_TITLE_RULES）----
# 字段（均由 task_matching 编译；未知字段启动即报错）：
#   titles: 精确标题候选（归一化后全文匹配）
#   patterns: 标题正则候选（对归一化文本 re.fullmatch；动态金额/天数用 .* 兜住）
#   fallback_pattern / fallback_requires_button: 主标题都不匹配时的兜底
#   button_patterns / description_patterns: 可选的行内容约束
# 归一化：NFKC + casefold + 去空白（兼容 OCR 空格与全半角差异）。
# 身份只由标题规则决定：按钮文案仅用于 pending/done 状态与动作选择，
# 不参与「这一行是不是该任务」的身份判定。
TASK_TITLE_RULES = {
    # 「今日签到 3888」：标题后跟动态金币数。
    "daily-signin": {
        "patterns": (r"^今日签到.*$",),
        "button_patterns": (r"^去签到$",),
    },
    # 「看剧领金币 90」：标题后跟动态金额。
    "watch-drama-reward": {
        "patterns": (r"^看剧领金币.*$",),
        "button_patterns": (r"^去领取$",),
    },
    # 「平分金币 66亿」：标题后跟动态奖池金额。
    "split-coin": {
        "patterns": (r"^平分金币.*$",),
        "button_patterns": (r"^去打卡$",),
    },
    # 「惊喜签到额外领」：福利中心顶部「惊喜奖励」卡片。
    "surprise-signin": {
        "patterns": (r"^惊喜签到额外领.*$",),
        "button_patterns": (r"^去领取$",),
    },
    # 「翻卡领积分 最高9999」/旧版「翻卡领金币 最高9999」：标题后跟动态最高值。
    # 按钮（领金币/领积分）只用于状态判定，不参与入口身份。
    "flip-card": {
        "patterns": (r"^翻卡领积分.*$", r"^翻卡领金币.*$"),
    },
    # 「每天打卡白拿现金」：福利中心日常任务行，右侧按钮「去领取」；
    # 打卡后重新进入福利中心，该行按钮变为完成类文案「明日再来」。
    "daily-cash": {
        "patterns": (r"^每天打卡白拿现金.*$",),
    },
}

# ---- 福利中心「每天打卡白拿现金」----
# 2027-01-02 0.202 实测（192.168.0.202，1080×2310，Android 10）：
# 福利中心日常任务行「每天打卡白拿现金」/「再打卡29天拿走12元现金」+「去领取」；
# 打卡后重新进入福利中心，该行按钮变为「明日再来」（今日已打卡）。
# 2027-01-02 0.201（3.18.0）实测该账号福利中心没有这一行（任务不存在 → UNAVAILABLE）。
# 点击「去领取」进入通用 H5（WebActivity）打卡活动页：
#   - 顶部「完成30天打卡任务 白拿好礼」「现金12元」「已坚持1天」；
#   - 进度锚点「今日打卡任务 X/Y」；
#   - 子任务行：「每日签到」/「点击按钮签到」+ 右侧「去签到」（无障碍树里
#     clickable=false，按 bounds 中心点击）；点击后行变「已完成今日签到」+
#     「已完成」，进度变 1/1；
#   - 打卡成功弹出「今日打卡已完成」浮层：累计打卡天数 /「看视频最高再领
#     N积分」（绝不能点）/「5s自动领积分 | 取消」，右上角匿名可点击
#     Image X [894,525][966,597]；不处理 5 秒后自动进入激励广告（穿山甲
#     TTRewardVideoActivity，跳过 →「再玩一会/奖励马上到手」→「残忍离开」）；
#   - 从广告放弃返回后可能再弹「再看一个视频即可获得 双倍 金币」浮层
#     （「2s自动领金币 | 取消」），同样只点「取消」；
#   - 后续子任务（看视频/看广告/下载等）遇到再补充，默认分支为「点一下完成」。
DAILY_CASH_TASK_KEY = "daily-cash"
DAILY_CASH_ROW_TEXT = "每天打卡白拿现金"
DAILY_CASH_ENTRY_TEXT = "去领取"
# 福利中心行按钮：待打卡白名单 / 完成类白名单（其余 → unsupported，不点击）。
DAILY_CASH_ROW_PENDING_TEXTS = ("去领取", "去打卡")
DAILY_CASH_ROW_DONE_TEXTS = ("已打卡", "已领取", "已完成", "明日再来",
                             "明天再来", "明日可领")
# 活动页锚点文案（任一出现在 XML 即可判定停在活动页）。
DAILY_CASH_PAGE_HINTS = ("今日打卡任务", "完成30天打卡任务")
# 进度文案归一化（NFKC + 去空白）后匹配，如「今日打卡任务0/1」。
DAILY_CASH_PROGRESS_RE = r"^今日打卡任务(\d+)/(\d+)$"
# 子任务行右侧按钮白名单：待完成 / 已完成（其余 → unsupported，不点击）。
DAILY_CASH_SUBTASK_PENDING_TEXTS = ("去签到", "去打卡", "去完成", "去观看",
                                    "去看看", "去领取")
DAILY_CASH_SUBTASK_DONE_TEXTS = ("已完成", "已打卡", "已签到", "已领取",
                                 "明日再来", "明天再来")
# 子任务按钮位于右半屏（左侧是标题/描述）。
DAILY_CASH_SUBTASK_LEFT_X_RATIO = 0.55
# 打卡成功浮层 / 追加视频浮层（只点「取消」或右上角 X）。
DAILY_CASH_MODAL_HINT = "今日打卡已完成"
# 双倍追加浮层：「再看一个视频即可获得 双倍 金币」+「Ns自动领金币 | 取消」。
DAILY_CASH_DOUBLE_MODAL_ANCHORS = ("再看一个视频",)
DAILY_CASH_DOUBLE_MODAL_TITLE = "双倍"
DAILY_CASH_MODAL_COUNTDOWN_HINT = "自动领"
DAILY_CASH_MODAL_CANCEL_TEXT = "取消"
DAILY_CASH_ENTER_TIMEOUT = 8.0
DAILY_CASH_PAGE_TIMEOUT = 8.0
DAILY_CASH_ACTION_TIMEOUT = 6.0
DAILY_CASH_CLOSE_TIMEOUT = 2.0
DAILY_CASH_BACK_TIMEOUT = 5.0
DAILY_CASH_POLL_INTERVAL = 0.3
DAILY_CASH_MAX_ATTEMPTS = 2
DAILY_CASH_MAX_ROUNDS = 0             # 调试上限，0 = 不限
DAILY_CASH_MAX_SCROLLS = 30
DAILY_CASH_SCROLL_INTERVAL = 0.8
DAILY_CASH_IDLE_LIMIT = 5             # 无待办子任务时的观察轮数（渲染过渡）
DAILY_CASH_MAX_CLOSE_STEPS = 6
DAILY_CASH_AD_TIMEOUT = 25.0          # 被自动带进广告后放弃返回的最长等待
DAILY_CASH_AD_BACK_COOLDOWN = 1.2
DAILY_CASH_MAX_AD_BACKS = 4

# ---- 福利中心「平分金币」----
# 任务行：「平分金币 66亿」/「再打卡N天可获平分资格」+「去打卡」；
# 打卡成功后重新进入福利中心变为「已打卡」（当前页不会立即刷新）。
# 点击「去打卡」进入通用 H5（WebActivity）打卡页：
#   - 锚点文案：「连续打卡7天」「平分N亿金币」「N.NN准时开奖」；
#   - 待打卡按钮：居中大号 clickable TextView，43.1 实测 text 为空、
#     bounds [246,1428][834,1596]（不能依赖按钮文案识别）；
#   - 打卡成功弹出「已完成今日打卡」浮层，右上角是匿名可点击 Image X，
#     底部「看视频最高再领 N 金币」绝不能点击；背景按钮变为「明天再来」；
#   - 底部还有「开启活动提醒」开关，不点击。
SPLIT_COIN_ROW_TEXT = "平分金币"
SPLIT_COIN_ENTRY_TEXT = "去打卡"
SPLIT_COIN_DONE_ROW_TEXT = "已打卡"
SPLIT_COIN_PAGE_HINTS = ("连续打卡7天", "准时开奖")
SPLIT_COIN_PAGE_DESC_PREFIX = "再连续打卡"
SPLIT_COIN_PAGE_DONE_TEXT = "明天再来"
SPLIT_COIN_MODAL_HINT = "已完成今日打卡"
SPLIT_COIN_VIDEO_HINT = "看视频最高再领"
SPLIT_COIN_REMIND_TEXT = "开启活动提醒"
SPLIT_COIN_CHECKIN_BUTTON_TEXTS = ("立即打卡", "去打卡", "打卡")
SPLIT_COIN_BUTTON_MIN_WIDTH_RATIO = 0.45
SPLIT_COIN_BUTTON_MIN_HEIGHT_RATIO = 0.03
SPLIT_COIN_BUTTON_Y_RANGE = (0.40, 0.80)
SPLIT_COIN_ENTER_TIMEOUT = 8.0
SPLIT_COIN_PAGE_TIMEOUT = 8.0
SPLIT_COIN_CONFIRM_TIMEOUT = 6.0
SPLIT_COIN_CLOSE_TIMEOUT = 3.0
SPLIT_COIN_BACK_TIMEOUT = 5.0
SPLIT_COIN_MAX_ATTEMPTS = 2
SPLIT_COIN_MAX_SCROLLS = 30
SPLIT_COIN_SCROLL_INTERVAL = 0.8

# 浮层关闭 X 通用几何（签到 / 平分金币共用）：右上角、近方形、无文案 Image。
MODAL_CLOSE_X_RATIO_MIN = 0.75
MODAL_CLOSE_Y_RATIO_MAX = 0.40

# ---- 福利中心「惊喜签到额外领」----
# 2026-12-20 43.250 实测：福利中心顶部「惊喜奖励」卡片第一行：
#   标题「惊喜签到额外领」/ 描述「12/14-12/20，每日签到领金币」/
#   右侧按钮「去领取」；点击后基础奖励立即到账（余额 +57182），同时弹出
#   「恭喜你获得 N金币」+「看视频最高再领 M金币」+「3s自动领金币 | 取消」，
#   右上角另有匿名 X。浮层约 3 秒不处理会自动进入激励广告（Sigmob /
#   腾讯），必须尽快点「取消」或右上角 X 关闭；从广告放弃返回后还可能再弹
#   「再看一个视频即可获得双倍金币」浮层，同样带 3 秒自动倒计时，绝不能
#   点其中的「领取」。
#   关闭浮层后整块「惊喜奖励」卡片从福利中心顶部消失（实测重新进入仍无），
#   因此顶部可见余额区但没有该行 → 视为今日已领取。
#   2026-12-29 0.201 实测新版把顶部「金币余额」改名为「积分余额」（同时
#   卡片整体下线，福利中心顶部直接是「积分余额 / 现金余额 / 日常任务」），
#   顶部锚点需同时兼容两种文案，否则永远无法确认已回到顶部。
SURPRISE_SIGNIN_TASK_KEY = "surprise-signin"
SURPRISE_SIGNIN_ROW_TEXT = "惊喜签到额外领"
SURPRISE_SIGNIN_ENTRY_TEXT = "去领取"
SURPRISE_SIGNIN_MODAL_HINTS = (
    "恭喜你获得", "恭喜获得", "看视频最高再领",
    "再看一个视频", "自动领金币", "双倍金币",
)
SURPRISE_SIGNIN_MODAL_CANCEL_TEXT = "取消"
SURPRISE_SIGNIN_TOP_ANCHOR = "金币余额"
SURPRISE_SIGNIN_TOP_ANCHORS = ("金币余额", "积分余额")
SURPRISE_SIGNIN_ENTER_TIMEOUT = 8.0
SURPRISE_SIGNIN_CONFIRM_TIMEOUT = 8.0
SURPRISE_SIGNIN_CLOSE_TIMEOUT = 1.0
SURPRISE_SIGNIN_POLL_INTERVAL = 0.2
SURPRISE_SIGNIN_MAX_ATTEMPTS = 2
SURPRISE_SIGNIN_MAX_MODALS = 4
SURPRISE_SIGNIN_MAX_SCROLLS = 8
SURPRISE_SIGNIN_SCROLL_INTERVAL = 0.6
SURPRISE_SIGNIN_MAX_AD_STEPS = 8
SURPRISE_SIGNIN_AD_WAIT = 0.6


# ---- 福利中心「翻卡领积分」----
# 2026-12-29 0.201 实测：日常任务行「翻卡领积分 最高9999」+ 描述
# 「翻卡看视频，翻多少张，赢多少位数的积分!」+ 右侧「领金币」按钮；
# 行下方 4 张卡「翻千位 / 翻百位 / 翻十位 / 个位」，未翻显示「开」，
# 已翻显示数字。点「领金币」弹出原生浮层 dlContinueDialog，三种变体：
#   - 初始：「今天已翻出N金币」/「还有M次翻卡机会」+「立即领取」/
#     「继续看视频翻X位」；
#   - 翻卡结果：「运气爆棚，恭喜你翻出 N 金币」（或「太幸运了…」）+
#     「放弃翻卡」/「继续看视频翻X位」；
#   - 未完成：「你未完成，可继续翻卡获得金币」+「立即领取」/
#     「继续看视频翻X位」。
# 右上角 X 为 imgContinueClose；点「放弃翻卡」或 X 关闭浮层不会清空已翻数字。
# 弹窗底部嵌有原生小广告（动画中），adb uiautomator dump 会因 idle 超时
# 丢掉弹窗节点，弹窗交互必须走 uiautomator2 dump（或 OCR 兜底）。
FLIP_CARD_TASK_KEY = "flip-card"
FLIP_CARD_ROW_TEXT = "翻卡领积分"
FLIP_CARD_ROW_TEXT_OLD = "翻卡领金币"
FLIP_CARD_ENTRY_TEXTS = ("领金币", "领积分", "去完成", "去领取")
# 2026-12-29 0.202 实测：翻卡行的「领金币」TextView 在无障碍树里
# clickable=false（整行容器也不可点，WebView 命中测试仍能响应点击），
# 定位器需要允许这些右侧文案即使不可点击也作为任务按钮配对。
# 2026-12-30 服务器设备实测（3.17.0，两台设备）：行右侧按钮变成置灰不可点的
# 「去完成」。入口定位已改为按标题规则锚定任务行、不再依赖按钮文案配对，
# 因此「去完成」只需加入翻卡待做状态文案，不需要进通用按钮白名单。
# 同一天 0.202 翻过至少一位后按钮变为可点的「去领取」，点击打开初始浮层
# （今天已翻出N金币 / 还有M次翻卡机会 + 立即领取 / 继续看视频翻X位）。
WELFARE_TEXT_BUTTON_TEXTS = ("领金币", "领积分")
FLIP_CARD_DONE_TEXTS = ("已完成", "已领取", "明日再来", "明日可领", "已翻完")
FLIP_CARD_DIALOG_RID = "com.dz.hmjc:id/dlContinueDialog"
FLIP_CARD_RIGHT_BUTTON_RID = "com.dz.hmjc:id/btnStyle2Right"
FLIP_CARD_LEFT_BUTTON_RID = "com.dz.hmjc:id/btnStyle2Left"
FLIP_CARD_CLOSE_RID = "com.dz.hmjc:id/imgContinueClose"
FLIP_CARD_CONTINUE_PREFIX = "继续看视频翻"
# 2026-12-29 0.202 实测：当天还没翻过任何一位时，「领金币」按钮置灰不可点，
# 需要先点卡片「翻个位」（开）进入「恭喜你，开始解锁视频翻金币~」浮层，
# 右侧按钮文案为「解锁看视频翻个位」；后续翻卡按钮仍为「继续看视频翻X位」。
FLIP_CARD_CONTINUE_PREFIXES = ("继续看视频翻", "解锁看视频翻")
FLIP_CARD_UNLOCK_HINTS = ("开始解锁", "翻得越多")
FLIP_CARD_START_CARD_HINT = "个位"
FLIP_CARD_OPEN_MARK = "开"             # 未翻卡片中央显示「开」
FLIP_CARD_ABANDON_TEXT = "放弃翻卡"
FLIP_CARD_CLAIM_TEXT = "立即领取"
FLIP_CARD_INCOMPLETE_HINT = "你未完成"
FLIP_CARD_RESULT_HINTS = ("运气爆棚", "太幸运了", "恭喜你翻出", "直接翻出")
FLIP_CARD_INITIAL_HINTS = ("今天已翻出", "次翻卡机会")
# 4 位全部翻完后入口行变成冷却卡片：「距下次翻卡 HH:MM:SS」+
# 「翻卡看视频，最高可领9999积分」，不再有「翻卡领积分」标题与「领金币」按钮。
FLIP_CARD_COOLDOWN_HINTS = ("距下次翻卡", "翻卡看视频，最高可领")
FLIP_CARD_ENTER_TIMEOUT = 8.0
FLIP_CARD_DIALOG_TIMEOUT = 5.0
FLIP_CARD_DIALOG_POLL = 0.3
FLIP_CARD_AD_ENTER_TIMEOUT = 20.0     # 实测广告加载可能超过 8 秒
FLIP_CARD_AD_WAIT_SECONDS = 32.0      # 不读广告进度，默认等 32 秒再关闭
FLIP_CARD_AD_POLL_INTERVAL = 0.5
FLIP_CARD_CLOSE_VERIFY_TIMEOUT = 2.0
FLIP_CARD_CLOSE_STEP_WAIT = 0.8
FLIP_CARD_MAX_CLOSE_STEPS = 10
FLIP_CARD_MAX_FLIPS = 6               # 单次最多翻卡轮次（正常 4 位，安全上限）
FLIP_CARD_MAX_POSITIONS = 4           # 卡片位数（千/百/十/个位），翻满即本轮完成
FLIP_CARD_MAX_INCOMPLETE_RETRIES = 5  # 同一位「未完成」最多重试次数
FLIP_CARD_CLAIM_TIMEOUT = 6.0         # 点击「立即领取」后等待浮层关闭/变化
FLIP_CARD_MAX_ATTEMPTS = 2
FLIP_CARD_MAX_SCROLLS = 30
FLIP_CARD_SCROLL_INTERVAL = 0.8
FLIP_CARD_SAFE_Y_MIN_RATIO = 0.30     # 待做任务滚到屏幕中部：上边界
FLIP_CARD_SAFE_Y_MAX_RATIO = 0.65     # 待做任务滚到屏幕中部：下边界

# ---- 广告页通用关闭（跳过 → 挽留弹窗确认）----
# 2026-12-29 0.201 实测（翻卡广告）：
#   - 穿山甲互动试玩 TTRewardVideoActivity：顶部「跳过」TextView（位置随
#     广告变化），点击后弹原生挽留弹窗「再玩一会 / 奖励马上到手」+
#     「继续试玩」/「残忍离开」；只点「残忍离开」。
#   - 穿山甲全屏激励视频 TTFullScreenVideoActivity：右上角「NNs | 跳过」，
#     点「跳过」直接回福利中心。
#   - 其它 SDK：Sigmob「跳过」→「是否放弃领奖？」→「是」；
#     腾讯「X」→「完整观看即可获得奖励 确认要离开吗？」→「放弃奖励离开」。
AD_SKIP_MAX_Y_RATIO = 0.30            # 「跳过」只在屏幕顶部区域查找
# 2027-01-02 0.201 实测快手联盟激励视频（com.kwad.sdk.api.proxy.app.
# KsRewardVideoActivity）：点「跳过」弹原生挽留弹窗「体验几秒就能获得奖励 /
# 确定退出吗？」+「坚持退出」/「去领奖励」；该弹窗文案不在原提示词里，
# 无法识别为 confirm 弹窗 → 只在弹窗背后空点「跳过」，10 步耗尽。
AD_ABANDON_PROMPT_HINTS = ("再玩一会", "奖励马上到手", "是否放弃领奖",
                           "确认要离开", "完整观看即可获得奖励",
                           "可获得奖励", "可得奖励", "温馨提示",
                           "确认要放弃", "确定退出")
# 2026-12-31 0.201 实测百度激励视频（com.baidu.mobads.sdk.api.
# MobRewardVideoActivity）：点「跳过」弹挽留弹窗「确认要放弃本次加速机会吗？」
# +「继续观看」/「残忍离开」，弹窗后仍残留「跳过」节点。
# 0.202 实测 AdBid（com.adbid.adx.activity.RewardedVideoActivity）：
# 右上角匿名 X → 「温馨提示 / 继续观看 Ns 可获得奖励」→「坚持退出」。
AD_ABANDON_CONFIRM_LABELS = ("残忍离开", "坚持退出", "放弃奖励离开",
                             "确认离开", "放弃奖励")
AD_ABANDON_YES_PROMPT = "是否放弃领奖"
AD_ABANDON_YES_LABELS = ("是",)
AD_CLOSE_LABELS = ("关闭广告", "关闭")
# 2026-12-30 0.202 实测 BeiZi 激励视频（com.beizi.ad.v2.activity.
# BeiZiNewRewardVideoActivity）结束卡：顶部可点 TextView
# 「已经获得奖励 ｜ 关闭」（rid beizi_reward_video_ad_end_car_close_tv），
# 文案带前缀不是精确「关闭」，返回键完全无效。
AD_CLOSE_RID_HINTS = ("beizi_reward_video_ad_end_car_close_tv",
                      "ad_end_car_close")
AD_NEVER_CLICK_LABELS = ("继续试玩", "继续浏览", "继续观看", "领取",
                         "立即领取", "立即前往", "免费下载", "立即下载",
                         "重玩", "反馈")
# 2027-01-02 深夜 0.201 实测 smartdigimkt 激励视频（com.smartdigimkt.sdk.
# basead.ui.ATPortraitActivity）：点顶部角落「X」/静音后进入
# sdm_myoffer_* 摇一摇 offer 落地页（「摇动或点击后跳转三方应用/详情页」
# +「点击查看详情」），无障碍树里没有任何关闭/跳过控件，点角落会跳出应用，
# 返回键 8 次无效。命中后不再点广告控件，直接拉回福利中心。
AD_LANDING_RID_HINTS = ("sdm_myoffer",)
AD_LANDING_TEXT_HINTS = ("摇动或点击后跳转", "点击后跳转三方应用")
# 点击「继续看视频翻X位」后等待广告期间，每隔这么久抓一次快照看是否
# 已经是广告页（部分 SDK Activity 不命中 AD_ACTIVITY_HINTS 时提前结束等待）。
FLIP_CARD_AD_SCREEN_POLL = 3.0
# 2026-12-30 0.201 实测 Maplehaze 互动激励视频
# （com.maplehaze.adsdk.video.MHRewardVideoNewActivity）：
# 「恭喜获得限时福利 / 点击宝箱 解锁福利」浮层，左上「N秒后可领取奖励」，
# 右上角 X 是自绘图标不在无障碍树里，返回键完全无效（连按 10 次无反应），
# 只有底部可点 TextView com.dz.hmjc:id/mh_reward_give_up 文案「放弃福利」。
AD_DIRECT_ABANDON_LABELS = ("放弃福利",)
# 2027-01-02 0.202 实测 Maplehaze 激励视频（MHRewardVideoNewActivity）：
# 点「放弃福利」关掉限时福利浮层后，激励视频继续倒计时「NS后可领取奖励」
# （rid sdk_reward_countdown）；倒计时结束前点右上角 X 会打开落地页
# （com.maplehaze.adsdk.WebViewActivity）或跳出应用，返回键也无效，
# 必须等倒计时结束再点 X。
AD_COUNTDOWN_WAIT_ACTIVITY_HINTS = ("maplehaze",)
AD_COUNTDOWN_MAX_WAIT = 90.0
# 2027-01-02 0.202 实测 Sigmob 激励视频（com.sigmob.sdk.base.common.
# PortraitAdActivity）结束卡：WebView「Endcard112」（rid endcard_btn /
# endcard_btn_box，文案「立即下载」）；关闭 X 画在 WebView 画布上不在
# 无障碍树里，OCR 也识别不到（只能认出旁边的「反馈」），按右上角固定位置
# 点击关闭（AD_CORNER_CLOSE_POINTS[0]）。
AD_ENDCARD_RID_HINTS = ("endcard",)
AD_ENDCARD_TEXT_HINTS = ("endcard",)
# 2027-01-01 0.201 实测 Octopus 插屏（com.octopus.ad.internal.activity.
# StopoverDialogActivity）：浮层「点击去逛 即刻提前领取」+「15秒」+
# 「立即前往」（陷阱，会跳落地页），底部可点 TextView com.dz.hmjc:id/tv_continue
# 文案「继续播放视频内容」是关闭插屏回到内容页的出口；返回键无效、角落没有 X。
# 只在 Octopus 插屏 Activity 下生效，避免误点激励视频挽留弹窗的「继续观看」。
AD_RESUME_ACTIVITY_HINTS = ("octopus",)
AD_RESUME_LABELS = ("继续播放视频内容",)
AD_RESUME_RIDS = ("com.dz.hmjc:id/tv_continue",)
# 同一画面连续返回键无效达到该次数后升级：先兜底点顶部角落关闭 X，
# 角落也用尽则提前结束关闭循环，交框架恢复（重启应用），不再空耗步数。
AD_BACK_ESCALATE_AFTER = 2
# 同一关闭控件（相同文案 + 相同 bounds）连续点击后画面指纹仍无变化达到该次数，
# 视为无效：记入已尝试集合，换下一个关闭方式（2026-12-31 百度激励视频「跳过」
# 节点残留，连点 10 次无效；2026-12-30 Maplehaze 同类）。
AD_CLICK_ESCALATE_AFTER = 2
# 顶部角落关闭 X 的兜底点击中心（屏宽/屏高比例，右上优先、再左上）；
# 点击区域为以该点为中心、宽 6% 屏宽 / 高 4% 屏高的矩形。
AD_CORNER_CLOSE_POINTS = ((0.93, 0.09), (0.07, 0.09))

# ---- 金币余额（截图数字识别）----
# 新版福利中心顶部把金币余额渲染成自定义滚动数字控件：无障碍树里的
# text 恒为「0123456789」重复 N 次（N = 余额位数），真实数字只画在画布上。
# 因此按「金币余额(币)」下方该节点的 bounds 裁剪截图、分割白色字形并做
# 0~9 模板匹配（模板见 assets/balance_digits/，40×40 灰度归一化字形）。
# 2026-12-29 新版把「金币」改名为「积分」（顶部「16067积分」/「积分余额」），
# 解析时两种单位与标签都要兼容。
BALANCE_LABELS = ("金币余额", "积分余额")
BALANCE_UNITS = ("金币", "积分")
BALANCE_TOP_Y_RATIO = 0.45         # 余额区只可能出现在屏幕上半部分（防列表里的「N积分」误判）
BALANCE_DIGIT_DIR = "assets/balance_digits"
BALANCE_DIGIT_SIZE = (40, 40)
BALANCE_DIGIT_MAX_DIFF = 0.06     # 最佳模板平均像素差上限（0~1）
BALANCE_DIGIT_MIN_MARGIN = 0.04   # 最佳与次佳数字的分差下限（0~1）
BALANCE_READ_ATTEMPTS = 6
BALANCE_READ_INTERVAL = 0.8
# 残缺 H5 无障碍树兜底（0.202：Android 10 + 华为 WebView 99 新连接接入已加载
# 页面时，树里常缺顶部余额标签/数字条或只剩「日常任务」标题）：
# 1) 顶部读不到时先小滑一段，让 H5 吸顶栏露出纯文本「N积分」再读；
#    吸顶栏在滚动约 100px 后出现，位移太大反而可能丢节点，故只滑约 0.07 屏。
BALANCE_STICKY_FROM_RATIO = 0.40   # 小滑起点（手指按下 y 比例）
BALANCE_STICKY_TO_RATIO = 0.33     # 小滑终点（抬起 y 比例）
BALANCE_STICKY_WAIT = 0.8          # 小滑后等待吸顶栏进入无障碍树
BALANCE_STICKY_ATTEMPTS = 2        # 吸顶栏读取重试次数（含首次）
BALANCE_STICKY_INTERVAL = 0.6      # 吸顶栏读取重试间隔
# 2) 仍读不到时离开福利中心再重新进入（重载 H5 页面，连接存活时加载的页面
#    无障碍树完整），重读一次；只重载一次，避免循环。
BALANCE_RELOAD_ATTEMPTS = 1

# ---- 福利中心入口弹窗守卫（参考快手 TaskCenterPopupGuard）----
# 规则表见 overlays/welfare_popups.py；只落地真机确认过的弹窗，不盲点未知遮挡层。
# 明确排除签到业务浮层（「连续签到得金币」/「立即签到」等），避免误关。
# 翻卡领金币结果浮层：「太幸运了，恭喜你直接翻出 8金币」+「放弃翻卡」/
# 「继续看视频翻十位」，会盖住福利中心任务列表；只点「放弃翻卡」，绝不点
# 右侧继续看视频。
WELFARE_FLIP_CARD_POPUP_ANCHOR = "放弃翻卡"
WELFARE_FLIP_CARD_POPUP_CONFIRM = "放弃翻卡"
# 2027-01-02 0.202 实测福利中心「翻倍任务开启」弹窗（原生，盖在签到浮层上）：
# 「翻倍任务开启 / 看内容领取金币 / 3300金币 / 去看内容」，右上角可点
# ImageView com.dz.hmjc:id/iv_stay_close；「去看内容」会跳走，不能点。
WELFARE_STAY_POPUP_ANCHOR = "看内容领取金币"
WELFARE_STAY_POPUP_CLOSE_RID = "com.dz.hmjc:id/iv_stay_close"
WELFARE_POPUP_CLOSE_LABELS = ("关闭", "关闭弹窗", "跳过", "×", "x")
WELFARE_POPUP_CLOSE_STRATEGIES = ("label", "anonymous", "visual_x",
                                  "relative_tap")
WELFARE_POPUP_TEMPLATE_DIR = "assets/popups"
WELFARE_POPUP_TEMPLATE_THRESHOLD = 20.0  # 缩略灰度图平均绝对差（0~255）
WELFARE_POPUP_SETTLE = 0.0              # 到达福利中心后的稳定等待
WELFARE_POPUP_CLICK_WAIT = 0.8          # 点击关闭控件后等待界面反应
WELFARE_POPUP_VERIFY_TIMEOUT = 2.0      # 单次关闭策略后等待弹窗消失
WELFARE_POPUP_POLL_INTERVAL = 0.4
WELFARE_POPUP_CLEAR_TIMEOUT = 12.0      # 一轮弹窗清理的总上限
WELFARE_POPUP_MAX_ROUNDS = 5            # 连续关闭弹窗的个数上限（安全阀）
WELFARE_POPUP_CLOSE_X_RATIO_MIN = 0.75  # 匿名关闭 X 在屏幕右侧的比例下限
WELFARE_POPUP_CLOSE_Y_RATIO_MAX = 0.40  # 匿名关闭 X 在屏幕上半部分的比例上限
WELFARE_POPUP_EXCLUDED_HINTS = (
    SIGNIN_MODAL_HINT,
    SIGNIN_DONE_TEXT,
    SIGNIN_CONFIRM_TEXT,
)
