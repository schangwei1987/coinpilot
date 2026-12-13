# -*- coding: utf-8 -*-
"""河马剧场（com.dz.hmjc）常量与可调参数。

本应用 v1 只做「默认首页看剧」：打开 App、停在当前剧集、监测右上角
金币控件的黄色环形进度、每集随机看 30~45 秒后上滑下一集。
不点击金币控件、不领奖、不操作广告/福利中心。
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
ENTRY_TIMEOUT = 25.0          # start() 回到看剧页的超时
FINISH_TIMEOUT = 10.0         # finish() 回到看剧页的超时（不重启）
PROGRESS_RETRY_WAIT = 1.0     # 环读取失败后的重试等待
