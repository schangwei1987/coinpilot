# -*- coding: utf-8 -*-
"""快手极速版常量与可调参数。

组织约定：
- 公共配置在前（应用、无障碍、任务中心、关闭按钮、通用节奏）；
- 任务配置随后，顺序与 ``tasks/registry.py`` 一致；
- 每个任务节内按「入口（标题/规则/滚动）→ 页面识别 → 状态判定 → 节奏与安全阀」排列；
- 任务中心入口标题规则在任务节内声明，文末 ``TASK_TITLE_RULES`` 按任务键汇总。
"""

# ---- 应用 ----
APP_PACKAGE = "com.kuaishou.nebula"
APP_NAME = "快手极速版"

# ---- 公共：无障碍锚点 ----
START_TAB_DESC = "去赚钱"          # 底部「去赚钱」标签
HOME_TAB_DESC = "首页"             # 底部「首页」标签（看视频任务由此进入）
RED_PACKET_DESC = "tk_uge_red_packet"  # 看视频页左上角红包进度挂件
# 状态栏时钟等系统 UI 节点（部分机型 mm:ss 落在左上角，需排除）
SYSTEM_UI_RID_PREFIX = "com.android.systemui"

# ---- 公共：任务中心 ----
TASK_CENTER_HINT = "日常任务"        # 任务中心页面锚点
TASK_CENTER_TITLE = "任务中心"       # 任务中心标题（GrowthRnActivity 版没有「日常任务」）
TASK_CENTER_BOTTOM_HINT = "查看活动规则"  # 列表底部锚点，滑到底才出现
# 入口点击：任务行整行可点，优先点标题左侧区域，避开右侧宝箱挂件。
TASK_TITLE_CLICK_WIDTH_RATIO = 0.40  # 取标题左起 40% 宽度
TASK_TITLE_CLICK_MIN_WIDTH = 24      # 标题很窄时保留的最小点击宽度（px）
# 滚动查找时把标题滚到屏幕中间，避免停在底部显示不完整或被底栏/宝箱遮挡。
TASK_TITLE_CENTER_MIN_RATIO = 0.30
TASK_TITLE_CENTER_MAX_RATIO = 0.70
TASK_TITLE_CENTER_TARGET_RATIO = 0.50
TASK_TITLE_CENTER_MAX_ATTEMPTS = 3
TASK_TITLE_CENTER_WAIT = 1.0
# 任务中心滚动统一用无惯性拖拽：分段注入触摸事件，松手前停顿让速度归零，
# 避免 adb input swipe 的 fling 惯性把标题冲过目标或跳过入口行。
TASK_SCROLL_DRAG_DURATION = 0.35
TASK_SCROLL_DRAG_HOLD = 0.18
TASK_SCROLL_WAIT = 1.0                 # 每次滚动后的稳定等待（秒）
TASK_SCROLL_TOP_MAX = 30               # 回顶最多下拉次数（到顶即停）
TASK_SCROLL_STUCK_LIMIT = 2            # 连续 N 次下滑画面无变化 → 判定异常卡住
TASK_ENTRY_SCROLLS = 60                # 统一入口查找默认最多下滑屏数（新版任务中心列表很长）
# 回顶到顶判定：这些顶部锚点可见时不再继续下拉（「我的金币」等是当前版本
# 顶部卡片文案，「日常任务」是旧版列表标题）。
TASK_CENTER_TOP_HINTS = ("我的金币", "我的现金", "日常任务")
TASK_ACTION_MIN_X_RATIO = 0.75         # 行右侧按钮区起点（屏宽比例），排除标题旁奖励角标
TASK_ACTION_ROW_PAD = 24               # 行内按钮允许超出标题上下界的像素（排除底栏等跨行容器）

# ---- 公共：任务中心入口弹窗 ----
# 进入任务中心可能盖着活动弹窗（自绘卡片 + 右上角圆形 X）。规则表见
# overlays/task_center_popups.py：XML 文案锚点优先 → 截图模板匹配 → 右上角
# 匿名圆形 X 兜底。返回键默认禁用（可能直接退出任务中心），仅规则显式
# back_safe=True 且前后校验通过时使用。
TASK_CENTER_POPUP_INVITE_HINTS = (
    "限时邀1位好友", "去微信邀请好友",
)
TASK_CENTER_POPUP_CHECKIN_HINTS = (
    "今日打卡待完成", "立即打卡",
)
TASK_CENTER_POPUP_SIGNIN_HINTS = (
    # 背景任务行也会出现「连续签到14天得5.4元」，这里只用弹窗独有文案
    "断签将无法得到最终大奖", "明日签到可领",
)
TASK_CENTER_POPUP_INVITE_REWARD_HINTS = (
    # 2026-12-29 43.122 实测：「成功邀请1位好友 / 恭喜获得 / 现金奖励」
    # 红色红包弹窗，底部居中圆形 X，关闭前会挡住任务中心滚动。
    "成功邀请1位好友", "30天内不再提醒我该消息",
)
TASK_CENTER_POPUP_BROWSE_HINTS = (
    # 2026-12-31：「浏览内容领金币」弹窗；标题文本节点的父节点的兄弟节点
    # 是右上角 X 关闭按钮，由 parent_sibling 策略按 XML 层级定位点击。
    "浏览内容领金币",
)
TASK_CENTER_POPUP_KUAIYING_HINTS = (
    # 2026-12-31：「打开快影必得金币」弹窗；标题父节点与右上角 X 容器同属
    # 一个父布局，由 parent_sibling 策略按层级+方位评分定位 X 点击。
    "打开快影必得金币",
)
# 任务中心任务列表所在容器 class：列表行里的同名文案是普通任务行，不能当作
# 入口弹窗处理（2026-12-31/2027-01-02 实测「浏览内容领金币」「打开快影必得金币」
# 任务行位于 ScrollView 或任务中心 H5 WebView 内被误判为入口弹窗）。
TASK_CENTER_POPUP_LIST_ANCESTOR_CLASSES = (
    "android.widget.ScrollView", "android.webkit.WebView",
)
TASK_CENTER_POPUP_TEMPLATE_DIR = "assets/popups"
TASK_CENTER_POPUP_TEMPLATE_THRESHOLD = 20.0  # 缩略灰度图平均绝对差（0~255）
TASK_CENTER_POPUP_DIM_MIN_RATIO = 0.25  # 无标准 X 时模板兜底的压暗像素占比门槛
TASK_CENTER_POPUP_CLOSE_STRATEGIES = (
    "label", "anonymous", "visual_x", "relative_tap",
)
TASK_CENTER_POPUP_SETTLE = 0.6          # 到达任务中心后等待延迟弹窗的稳定期
TASK_CENTER_POPUP_CLICK_WAIT = 0.8      # 点击关闭控件后等待界面反应
TASK_CENTER_POPUP_VERIFY_TIMEOUT = 2.0  # 单次关闭策略后等待弹窗消失
TASK_CENTER_POPUP_POLL_INTERVAL = 0.4
TASK_CENTER_POPUP_CLEAR_TIMEOUT = 12.0  # 一轮弹窗清理的总上限
TASK_CENTER_POPUP_MAX_ROUNDS = 5        # 连续关闭弹窗的个数上限
TASK_CENTER_POPUP_VISUAL_MIN_RATIO = 0.025  # 圆形 X 最小边长（占屏宽）
TASK_CENTER_POPUP_VISUAL_MAX_RATIO = 0.12   # 圆形 X 最大边长（占屏宽）
TASK_CENTER_POPUP_VISUAL_SCAN_X = 0.78      # 视觉扫描区域：右侧 22%
TASK_CENTER_POPUP_VISUAL_SCAN_Y = (0.06, 0.30)  # 视觉扫描区域：顶部
# 圆形 X 圆底的灰度下限：弹窗会把背景压暗，圆底可能低到 120 左右
# （实测 2026-12-27「限时邀好友」弹窗为 (127,122,118)），不能按高亮灰筛。
TASK_CENTER_POPUP_VISUAL_BRIGHT = (70, 235)    # 圆形底灰度范围
TASK_CENTER_POPUP_VISUAL_CONTRAST = 25         # 圆底至少比周围背景亮这么多
TASK_CENTER_POPUP_VISUAL_SATURATION = 40       # 中性灰容差（max-min）
# 底部居中圆形 X（「成功邀请1位好友」红包弹窗）：位于屏幕下半部、水平居中、
# 无文案的 ImageView 关闭按钮。
TASK_CENTER_POPUP_CENTER_X_MAX_OFFSET_RATIO = 0.12  # 水平居中容差（占屏宽）
TASK_CENTER_POPUP_CENTER_X_MIN_Y_RATIO = 0.50       # 位于屏幕下半部

# ---- 公共：关闭按钮候选链（CloseButtonOverlay）----
# 具名候选之后，用右上角匿名图标兜底；阈值合并了直播广告和宝箱弹窗两套。
CLOSE_LABEL_HINTS = ("close", "关闭")       # content-desc / text 命中即视为关闭
CLOSE_TOP_RIGHT_RATIO = 0.72                # 候选位于屏幕右侧（x1 占屏宽比例）
CLOSE_TOP_RATIO = 0.22                      # 候选位于屏幕顶部（y1 占屏高比例）
CLOSE_MIN_PX = 30                           # 匿名候选尺寸范围（像素）
CLOSE_MAX_PX = 150
CLOSE_CLASSES = ("android.widget.Image",
                 "android.widget.ImageView",
                 "android.widget.ImageButton")
CLOSE_TAP_WAIT = 1.0                        # 点击关闭控件后等待界面反应

# ---- 公共：等待与随机互动 ----
FEED_TIMEOUT = 15.0
POST_TAP_WAIT = 0.8
SWIPE_DELAY_MIN = 1.0        # 判定无产出到上滑之间的随机延时
SWIPE_DELAY_MAX = 5.0
LIKE_PROBABILITY = 0.30      # 每个视频点赞的概率
COMMENT_PROBABILITY = 0.05   # 每个视频评论的概率
FAVORITE_PROBABILITY = 0.15  # 每个视频收藏的概率
COMMENT_TEXTS = ("不错不错", "拍得真好", "支持一下", "学习了", "666")
COMMENT_EDITOR_RID = "com.kuaishou.nebula:id/editor"
COMMENT_SEND_RID = "com.kuaishou.nebula:id/finish_button"

# ==== 任务配置（顺序与 tasks/registry.py 一致）====

# ---- 看视频任务（watch-video）----
# 原生视频流；红包挂件偶尔不渲染，用 FEED_HINTS 兜底判断「在看视频页」。
FEED_HINTS = ("暂停视频", "未点赞", "评论", "分享", "音乐转盘", "作者头像")
SAMPLE_INTERVAL = 5.0        # 每 5 秒采样一次红包进度
PROGRESS_EPSILON = 1.0       # 两次进度差 < 1° → 判定当前视频无产出（尽量看完）
MAX_DEAD_VIDEOS = 5          # 连续 5 个无进度视频 → 结束任务
VIDEO_LOAD_WAIT = 3.0        # 滑动后等待新视频加载
MAX_WATCH_PER_VIDEO = 120.0  # 单个视频最长观看时间（安全阀）
WIDGET_WAIT = 8.0            # 进入看视频页后等待挂件渲染的最长时间
RECOVER_ATTEMPTS = 3         # 进入视频页时挂件缺失，重启应用重试次数

# ---- 看广告得金币（watch-ad）----
# 入口：任务中心行标题；点击标题进入 AwardVideoPlayActivity，
# 倒计时在 video_countdown。行右侧按钮文案仅作为状态/识别信息。
AD_TASK_TITLE = "看广告得金币"
AD_TASK_TITLE_RULE = {"titles": (AD_TASK_TITLE,)}
AD_CLAIM_TEXT = "领福利"
AD_ACTIVITY_HINT = "AwardVideoPlayActivity"
AD_ENTRY_SCROLLS = 3                 # 任务中心入口最多下滑查找屏数
AD_COUNTDOWN_RID = "com.kuaishou.nebula.commercial_neo:id/video_countdown"
AD_CLAIMED_PREFIX = "已成功领取"    # 倒计时结束后文案前缀
AD_CLOSE_DESC = "close_view"        # 回退后「再看1个」弹窗的关闭 X
AD_SAMPLE_INTERVAL = 5.0            # 每次读取倒计时文案的间隔（秒）
AD_MAX_WAIT = 180.0                 # 单次广告最长等待时间（安全阀）
AD_ENTER_TIMEOUT = 12.0             # 点击入口后等待广告页出现
AD_PROBE_TIMEOUT = 10.0             # 进入广告页后抓取有效倒计时文案的等待时间
AD_PROBE_INTERVAL = 1.0             # 抓取有效文案的轮询间隔
AD_VALID_HINTS = ("后可领取", "已成功领取")  # 命中任一即认为抓到了有效广告
AD_REWARD_RE = r"(?:后可领取|已成功领取)\s*(\d+)\s*金币"
AD_MIN_REWARD_COINS = 50            # 奖励低于该值时结束本组广告
AD_CONTINUE_HINTS = ("领取奖励", "继续看广告")
AD_GROUP_END_HINTS = ("本组广告已完成", "已完成全部广告", "广告已全部看完")
AD_CONTINUE_WAIT = 8.0              # 等待广告完成页的继续/组结束状态
AD_NEXT_AD_TIMEOUT = 15.0           # 点击继续后等待下一条广告倒计时
AD_POPUP_TIMEOUT = 6.0              # 回退后等待关闭弹窗的 X
AD_BACK_TIMEOUT = 12.0              # 关闭弹窗后等待回到任务中心
AD_MAX_ROUNDS = 0                   # 调试用：最多执行 N 轮（含无效广告）；0 = 直到入口消失
AD_MAX_FAILURES = 5                 # 连续 N 次没抓到有效广告 → 结束任务
AD_BACK_DELAY_MIN = 1.0             # 领取完成后到按返回键之间的随机延时
AD_BACK_DELAY_MAX = 5.0
AD_ROUND_DELAY_MIN = 1.0            # 两轮广告之间的随机间隔
AD_ROUND_DELAY_MAX = 4.0

# 直播形式广告：没有 video_countdown，约 30s 后右上角才出现关闭按钮，返回键退不出。
AD_LIVE_WAIT = 30.0                 # 进入直播广告后等待关闭按钮出现的秒数
AD_LIVE_CLOSE_TIMEOUT = 12.0        # 等待/轮询关闭按钮的秒数（含「再看1个」弹窗）
AD_LIVE_CLOSE_RIDS = (
    "com.kuaishou.nebula.live_audience_plugin:id/live_close",
)

# 惊喜活动（无倒计时全屏活动页，仍是 AwardVideoPlayActivity）：
# 右上角「广告 | ✕」胶囊 → 确认框 → close_view 连同活动页一起退出。
AD_SURPRISE_HINTS = ("完成全部任务可得", "金币会场", "到底啦！")
AD_SURPRISE_CLOSE_TEXT = "广告"      # 胶囊里的文案，用于定位可点击容器
AD_SURPRISE_CLOSE_TOP_RATIO = 0.20   # 胶囊位于屏幕上部
AD_SURPRISE_CLOSE_TIMEOUT = 8.0      # 点击后等待 close_view 确认弹窗

# ---- 刷广告视频赚金币（watch-ad-video）----
# 入口：任务中心行标题 → PhotoDetailActivity 广告视频流（旧 X/50 形态）。
AD_VIDEO_TASK_TITLE = "刷广告视频赚金币"
AD_VIDEO_TASK_TITLE_RULE = {"titles": (AD_VIDEO_TASK_TITLE,)}
AD_VIDEO_ENTRY_SCROLLS = 3          # 任务中心入口最多下滑查找屏数
AD_VIDEO_ACTIVITY_HINT = "PhotoDetailActivity"
AD_VIDEO_WIDGET_RID = "com.kuaishou.nebula:id/icon_container"
AD_VIDEO_COUNTER_RID = "com.kuaishou.nebula.commercial_neo:id/award_shopping_count_text_view"
AD_VIDEO_SAMPLE_INTERVAL = 5.0      # 进度采样间隔
AD_VIDEO_PROGRESS_EPSILON = 1.0     # 两次进度差小于该角度 → 无产出，刷下一个
AD_VIDEO_MAX_WATCH = 120.0          # 单个广告视频最长观看时间（安全阀）
AD_VIDEO_MAX_DEAD = 5               # 连续 N 个无进度视频 → 结束
AD_VIDEO_ENTER_TIMEOUT = 15.0       # 点击入口后等待页面出现

# ---- 连续刷广告得金币（watch-continuous-ad）----
# 入口：任务中心另一独立行（与「刷广告视频赚金币」不是同一任务）；
# 进入 PhotoDetailActivity 的 commercial_neo 奖励视频页，底部倒计时拆成多个
# TextView，看完提示「恭喜～金币已到手」/「继续上滑得更多金币」；左上角
# video_close_icon 会弹挽留框，其 close_view 可直接退出回任务中心。
CONTINUOUS_AD_TASK_TITLE = "连续刷广告得金币"
CONTINUOUS_AD_TASK_TITLE_RULE = {"titles": (CONTINUOUS_AD_TASK_TITLE,)}
CONTINUOUS_AD_ENTRY_SCROLLS = 3      # 任务中心入口最多下滑查找屏数
AD_VIDEO_FEED_ROOT_RID = "com.kuaishou.nebula.commercial_neo:id/award_video_root_view"
AD_VIDEO_FEED_PLAYER_RID = "com.kuaishou.nebula.commercial_neo:id/award_video_player_container"
AD_VIDEO_FEED_COUNTDOWN_RID = "com.kuaishou.nebula:id/award_video_count_down_container"
AD_VIDEO_FEED_CLOSE_RID = "com.kuaishou.nebula.commercial_neo:id/video_close_icon"
AD_VIDEO_FEED_COUNTDOWN_RE = r"观看\s*(\d+)\s*秒后\s*可得\s*(\d+)\s*金币"
AD_VIDEO_FEED_CLAIMED_HINTS = ("金币已到手",)
AD_VIDEO_FEED_CONTINUE_HINTS = ("继续上滑",)
AD_VIDEO_FEED_END_HINTS = ("今日已达上限", "今日已完成", "明天再来", "明日再来")
AD_VIDEO_FEED_SAMPLE_INTERVAL = 2.0   # 倒计时/领取状态轮询间隔
AD_VIDEO_FEED_MAX_WATCH = 90.0        # 单条广告最长等待（安全阀）
AD_VIDEO_FEED_CLOSE_WAIT = 5.0        # 领取 toast 期间顶栏会消失，等关闭按钮恢复
AD_VIDEO_FEED_NEXT_TIMEOUT = 12.0     # 上滑后等待下一条广告出现
AD_VIDEO_FEED_MAX_FAILURES = 3        # 连续 N 条未完成 → 结束
AD_VIDEO_FEED_SAFETY_MAX = 50         # 单次运行的硬上限（没有计数控件时兜底）

# ---- 看短剧领金币（watch-short-drama）----
# 入口有三条：任务中心行标题；信息流左下角「看全集」；任务进行中的「完整短剧」CTA。
# 只有任务中心入口的页面有左上角「看短剧」红包控件；控件变「查看收益」才算完成。
# 返回时弹「确定要离开吗」，点「狠心离开」；详情页长按会弹「分享给朋友」浮层，
# 需按返回关闭且不能误判为离开详情页。
SHORT_DRAMA_TASK_TITLE = "看短剧领金币"
SHORT_DRAMA_TASK_TITLE_RULE = {"titles": (SHORT_DRAMA_TASK_TITLE,)}
SHORT_DRAMA_WIDGET_TEXT = "看短剧"           # 左上角领金币控件文案（精确匹配）
SHORT_DRAMA_EARNINGS_TEXT = "查看收益"       # 红包控件变成该文案 → 任务完成
SHORT_DRAMA_EARNINGS_TEXTS = ("查看收益", "查收益")
SHORT_DRAMA_CTA_HINT = "完整短剧"            # 兼容「查看/观看完整短剧…」
SHORT_DRAMA_CTA_EXTRA_HINTS = ("继续", "领金币", "计时", "观看")  # CTA 谓语，防误判
SHORT_DRAMA_FULL_SERIES_TEXT = "看全集"      # 信息流左下角全集入口
SHORT_DRAMA_CONTINUE_HINT = "上滑继续观看短剧"  # 剧集播完/推荐视频底部提示，上滑继续下一集
SHORT_DRAMA_DETAIL_TITLE_RID = (
    "com.kuaishou.nebula:id/nasa_detail_title_serial_info")
SHORT_DRAMA_CAPTION_RID = (
    "com.kuaishou.nebula:id/element_caption_label")
SHORT_DRAMA_FEED_EPISODE_RID = (
    "com.kuaishou.nebula:id/tube_panel_episode_name")
# 信息流左下角短剧信息面板；新版把「第N集 / 全M集」放这里且没有 rid，
# 面板内的集数标签不能当成详情页锚点。
SHORT_DRAMA_FEED_PANEL_RID = (
    "com.kuaishou.nebula:id/tube_tk_info_panel")
SHORT_DRAMA_TOTAL_RID = (
    "com.kuaishou.nebula:id/nasa_continue_title")
SHORT_DRAMA_EPISODE_RE = r"第\s*(\d+)\s*集"
SHORT_DRAMA_TOTAL_RE = r"全\s*(\d+)\s*集"
SHORT_DRAMA_SHARE_PANEL_TEXT = "分享给朋友"
SHORT_DRAMA_SHARE_PANEL_RID = "com.kuaishou.nebula:id/share_to_layout"
# 连续 N 次轮询读不到详情页锚点才认定切集，避免转场/浮层瞬时缺失误判。
SHORT_DRAMA_LEFT_CONFIRM = 3
SHORT_DRAMA_LEAVE_CONFIRM = "确定要离开吗"   # 返回时的挽留弹窗
# 挽留弹窗的离开按钮（不同版本文案不同：狠心离开 / 直接退出 / 坚持离开）
SHORT_DRAMA_LEAVE_TEXTS = ("狠心离开", "直接退出", "坚持离开")

# 短剧页弹窗守卫（short_drama_popups）：与小说 NovelPopupGuard 同构，
# 供 ShortDramaView.clear_popups() 统一调用。
# 关闭策略：
#   confirm       点规则 confirm_texts（挽留框在 keep 模式为「继续观看」，leave 模式为「狠心离开」）
#   positive_rid  点 confirm_rids 中的 resource-id
#   label         通用关闭按钮（close_view / label，如浮层右上角 X）
#   anonymous     匿名 X 候选（CloseButtonOverlay anonymous）
#   close_tap     弹窗右上角相对坐标兜底（针对无障碍树匿名可点击 View 的 X）
#   back          返回键（仅 back_safe=True 且按完仍在快手包内）
SHORT_DRAMA_POPUP_LEAVE_TITLE = "确定要离开吗"
SHORT_DRAMA_POPUP_LEAVE_ANCHORS = ("确定要离开吗", "要离开吗", "舍得离开")
SHORT_DRAMA_POPUP_STAY_TEXTS = ("继续观看", "继续看剧", "留下看看", "再看看")
SHORT_DRAMA_POPUP_SHARE_HINTS = ("分享给朋友", "分享得金币", "分享给好友")
SHORT_DRAMA_POPUP_SHARE_ANCHORS = ("分享给朋友", "分享得金币")
SHORT_DRAMA_POPUP_CLOSE_TAP = (0.92, 0.30)  # 1080 宽弹窗右上 X 附近兜底比例
SHORT_DRAMA_POPUP_CLICK_WAIT = 0.8          # 点击关闭控件后等待界面反应
SHORT_DRAMA_POPUP_VERIFY_TIMEOUT = 2.0      # 单次关闭策略后等待弹窗消失
SHORT_DRAMA_POPUP_POLL_INTERVAL = 0.4
SHORT_DRAMA_POPUP_CLEAR_TIMEOUT = 6.0       # 一轮弹窗清理的总上限
SHORT_DRAMA_POPUP_MAX_ROUNDS = 3            # 连续关闭弹窗的个数上限
SHORT_DRAMA_ENTER_TIMEOUT = 15.0             # 点击入口后等待短剧页
SHORT_DRAMA_FULL_ENTER_TIMEOUT = 10.0        # 点击「看全集」/「完整短剧」后等待详情页
SHORT_DRAMA_ENTRY_SCROLLS = 30               # 任务中心入口最多下滑查找屏数
SHORT_DRAMA_SAMPLE_INTERVAL = 5.0            # 集数/完成状态轮询间隔（秒）
SHORT_DRAMA_NEXT_TIMEOUT = 12.0              # 上滑后等待下一集/下一部出现的时间
SHORT_DRAMA_MAX_DEAD = 5                     # 连续 5 次没有可看的短剧 → 结束
SHORT_DRAMA_MAX_REENTRIES = 2                # 连续无入口时回任务入口重进短剧频道的次数上限
SHORT_DRAMA_MAX_MINUTES = 0.0                # 调试用总时长上限；0 = 不限，只按「查看收益」结束
# 详情页里看不到左上角红包控件（「查看收益」只在信息流出现），因此每隔
# 一段时间或看完 N 集回信息流确认一次任务是否完成；0 = 不检查。
SHORT_DRAMA_STATUS_CHECK_INTERVAL = 180.0    # 秒
SHORT_DRAMA_STATUS_CHECK_EPISODES = 5        # 每看 N 集
SHORT_DRAMA_FEED_RETURN_TIMEOUT = 10.0       # 离开详情后等待信息流/入口出现
# 每集看 30~45 秒上滑下一集；一部看 30~40 分钟换下一部（奖励计时会衰减）。
SHORT_DRAMA_EPISODE_SECONDS_MIN = 30.0
SHORT_DRAMA_EPISODE_SECONDS_MAX = 45.0
SHORT_DRAMA_ROTATE_MINUTES_MIN = 30.0
SHORT_DRAMA_ROTATE_MINUTES_MAX = 40.0
# 详情页广告只认 commercial_neo 播放器/活动页；下列常驻容器不能作为广告依据。
SHORT_DRAMA_AD_RIDS = (
    "com.kuaishou.nebula.commercial_neo:id/award_video_root_view",
    "com.kuaishou.nebula.commercial_neo:id/award_video_player_container",
    "com.kuaishou.nebula.commercial_neo:id/video_countdown",
)
SHORT_DRAMA_AD_TEXT = "广告"
SHORT_DRAMA_AD_SKIP_WAIT = 10.0              # 看到广告多少秒后尝试上滑跳过

# ---- 看热门短剧得海量金币（watch-hot-drama）----
# 入口：任务中心行标题；点击进入 PhotoDetailActivity 短剧信息流，左上角显示
# mm:ss 倒计时（归零重置并 +150 金币；最后一集暂停；行进度 X/5 对应每 20 分钟 +1）。
# 与「看短剧领金币」的区别：没有 text="看短剧" 红包控件。
HOT_DRAMA_TASK_TITLE = "看热门短剧得海量金币"
HOT_DRAMA_TASK_TITLE_RULE = {"titles": (HOT_DRAMA_TASK_TITLE,)}
HOT_DRAMA_DEFAULT_TOTAL = 5                  # 行进度默认 X/5
HOT_DRAMA_PROGRESS_RE = r"(\d+)\s*/\s*(\d+)"
# 今日任务完成后，任务行描述由「看20分钟必得600金币 X/5」变成
# 「明日再来必得金币」（X/Y 消失），右侧「去观看」变灰但仍显示。
# 完成态没有 X/Y，靠行描述里的完成提示识别，避免误判为进度读取失败。
HOT_DRAMA_ROW_DONE_HINTS = (
    "明日再来", "明天再来", "今日已完成", "任务已完成", "已领完",
    "已达上限", "已达今日上限",
)
HOT_DRAMA_COUNTDOWN_RE = r"(\d{1,2}):(\d{2})"
HOT_DRAMA_LAST_EPISODE_TEXT = "已是最后一集"
HOT_DRAMA_COMPLETED_TEXTS = ("已完成", "已领取")
HOT_DRAMA_WIDGET_X_RATIO = 0.30              # 整个节点必须在屏幕左侧 30%
HOT_DRAMA_WIDGET_Y_RATIO = 0.45              # 且在屏幕上方 45% 内
HOT_DRAMA_ENTER_TIMEOUT = 20.0               # 点击入口后等待倒计时出现
HOT_DRAMA_SAMPLE_INTERVAL = 5.0              # 倒计时采样间隔（秒）
# 倒计时可能一分钟才跳一次，普通停帧阈值放宽；最后一集另有 3s 确认。
HOT_DRAMA_STALL_SECONDS = 90.0
HOT_DRAMA_ENTRY_SCROLLS = 30                 # 任务中心入口最多下滑查找屏数
HOT_DRAMA_ENTRY_ATTEMPTS = 3                 # 入口可能先播奖励视频，最多重试几次
HOT_DRAMA_ENTRY_AD_WAIT = 45.0               # 入口奖励视频最多等多久领取完成
HOT_DRAMA_STALL_CONFIRM = 3.0                # 最后一集 + 倒计时 3 秒不动才上滑
HOT_DRAMA_LEFT_CONFIRM = 3                   # 连续 N 次读不到倒计时才认定离开
HOT_DRAMA_MAX_DEAD = 5                       # 连续停帧/恢复失败多少次后结束
HOT_DRAMA_MAX_MINUTES = 0.0                  # 调试用总时长上限；0 = 直到 X/5 满
# 金币奖励重置周期不固定，进度只能按实际观看时长累计，最终以行 X/5 为准。
HOT_DRAMA_MINUTES_PER_POINT = 20.0
HOT_DRAMA_AD_SKIP_WAIT = 10.0                # 倒计时消失且命中广告时等待秒数

# ---- 打开喜番看剧1分钟（open-xifan）----
# 入口：任务中心行标题「打开喜番看剧1分钟」，描述「看1分钟立领888金币」，
# 右侧按钮「去看剧」。点击后跳转外部 APP 喜番短剧（com.kwai.theater），
# 页面左侧出现倒计时控件 reward_count_info（文案「再看 00 : 59」）；
# 倒计时结束后任务完成，需要把快手拉回前台。完成后任务行会改名为
# 「看喜番短剧赚金币」（描述「继续看短剧赚更多」）且按钮变为「已完成」。
XIFAN_TASK_TITLE = "打开喜番看剧1分钟"
XIFAN_DONE_TITLE = "看喜番短剧赚金币"
XIFAN_TASK_TITLE_RULE = {
    "patterns": (r"^打开喜番看剧\d+分钟$", r"^看喜番短剧.*$"),
}
XIFAN_PENDING_BUTTONS = ("去看剧", "去观看", "去打开")
XIFAN_DONE_BUTTONS = ("已完成", "已领取", "已查看")
XIFAN_DONE_HINTS = ("已完成", "已领取")
XIFAN_APP_PACKAGE = "com.kwai.theater"
XIFAN_APP_NAME = "喜番短剧"
XIFAN_COUNTDOWN_RID = "com.kwai.theater:id/reward_count_info"
XIFAN_COUNTDOWN_RE = r"(\d{1,2})\s*[:：]\s*(\d{2})"
XIFAN_COUNTDOWN_DONE_HINTS = ("已完成", "已领取", "领取成功", "已到账", "可返回")
XIFAN_DESCRIPTION_RE = r"看\s*(\d+)\s*分钟"
XIFAN_ENTRY_SCROLLS = 30               # 任务中心入口最多下滑查找屏数
XIFAN_LAUNCH_TIMEOUT = 12.0            # 点击后等待跳转外部 APP
XIFAN_FALLBACK_SECONDS = 90.0          # 读不到倒计时时的兜底等待秒数
XIFAN_SAMPLE_INTERVAL = 2.0            # 外部 APP 倒计时采样间隔
XIFAN_POLL_INTERVAL = 0.5              # 返回任务中心后校验行状态的轮询间隔
XIFAN_ACTION_TIMEOUT = 10.0            # 等待任务行变为已完成
XIFAN_COUNTDOWN_GRACE = 15.0           # 倒计时归零后的额外缓冲
XIFAN_LEFT_CONFIRM = 3                 # 连续 N 次读不到倒计时控件才认定结束
XIFAN_MAX_WAIT = 300.0                 # 单次等待安全上限

# ---- 打开xx8秒必得金币（open-app-8s）----
# 任务中心行标题形如「打开京东8秒必得金币」「打开美团8秒必得金币」
# 「打开千问8秒必得金币」，xx 随任务刷新变化且可能同时存在多行。点击后
# 跳转到对应外部 APP，停留 9~10 秒凑足 8 秒时长再拉回快手任务中心；完成后
# 任务行刷新为另一个 APP（位置也可能变化），需要重新滑动查找。
OPEN_APP_TASK_TITLE = "打开xx8秒必得金币"
OPEN_APP_TASK_TITLE_RULE = {
    "patterns": (r"^打开.+8秒必得金币$",),
}
# 按钮 → 状态/动作的显式白名单（只用于状态分类，不参与入口身份判定）。
OPEN_APP_PENDING_BUTTONS = ("去打开", "去完成", "去查看", "去领取", "立即打开")
OPEN_APP_DONE_BUTTONS = ("已完成", "已领取", "已查看", "已打开",
                         "明日再来", "明日继续")
OPEN_APP_DONE_HINTS = ("已完成", "已领取", "明日再来")
OPEN_APP_ENTRY_SCROLLS = 30             # 任务中心入口最多下滑查找屏数
OPEN_APP_LAUNCH_TIMEOUT = 12.0          # 点击后等待跳转外部 APP 的秒数
OPEN_APP_STAY_SECONDS_MIN = 9.0         # 外部 APP 最短停留秒数
OPEN_APP_STAY_SECONDS_MAX = 10.0        # 外部 APP 最长停留秒数
OPEN_APP_ROUND_SETTLE = 1.0             # 拉回任务中心后到下一轮查找前的等待秒数
OPEN_APP_MAX_ROUNDS = 10                # 最多执行轮数；0 = 直到没有待执行行
OPEN_APP_STATE_RETRIES = 2              # 行不完整/过渡态时重抓快照的次数
OPEN_APP_POLL_INTERVAL = 0.5            # 重抓快照前的等待间隔（秒）

# ---- 连续打卡白拿好礼（checkin-phone）----
# 入口：任务中心行标题，通配匹配「连续打卡…白拿…」（兼容新旧标题与运营改名）；
# 点击标题进入 KwaiYodaWebViewActivity 打卡 H5。
# 页面「今日打卡任务 X/Y」+ 子任务行（Button：去… → 已完成）。X==Y 时结束。
CHECKIN_TASK_TITLE = "连续打卡 白拿好礼"        # 任务中心行标题（2026-12 起）
CHECKIN_TASK_TITLE_ALIASES = ("连续打卡白拿新款手机",)  # 旧版行标题
CHECKIN_TASK_TITLES = (CHECKIN_TASK_TITLE, *CHECKIN_TASK_TITLE_ALIASES)
# 入口匹配：连续打卡…白拿…（* 表示任意字符；匹配前已归一化去除空白）
CHECKIN_TASK_TITLE_RE = r"^连续打卡.*白拿.*$"
CHECKIN_TASK_TITLE_RULE = {"patterns": (CHECKIN_TASK_TITLE_RE,)}
CHECKIN_PAGE_HINT = "今日打卡任务"             # 活动页锚点（主）
CHECKIN_PAGE_TITLE_HINT = "完成365天打卡任务"   # 顶部标题（兜底锚点）
CHECKIN_PROGRESS_RE = r"(\d+)\s*/\s*(\d+)"
CHECKIN_BUTTON_CLASS = "android.widget.Button"
CHECKIN_PENDING_PREFIX = "去"                  # 待完成按钮文案前缀
CHECKIN_DONE_TEXT = "已完成"                   # 子任务完成后的按钮文案
CHECKIN_ACTIVITY_HINT = "KwaiYodaWebViewActivity"  # H5 活动页 Activity
CHECKIN_ENTER_TIMEOUT = 15.0                   # 点击入口后等待活动页渲染
CHECKIN_ENTRY_SCROLLS = 60                     # 任务中心入口最多下滑查找屏数（新版列表很长）
CHECKIN_ACTION_TIMEOUT = 15.0                  # 点击子任务后等待状态变化
CHECKIN_ROUND_DELAY_MIN = 1.0                  # 两个子任务之间的随机间隔
CHECKIN_ROUND_DELAY_MAX = 3.0
CHECKIN_MAX_ROUNDS = 20                        # 单次运行点击子任务次数上限
CHECKIN_MAX_ATTEMPTS = 2                       # 同一子任务点击仍未完成 → 放弃
CHECKIN_NAV_MAX_ATTEMPTS = 3                   # 需跳转页面的子任务（视频/广告）重试上限

# 子任务行：标题 + 右侧 Button；两个「去观看」靠同行标题区分，
# 标题内「（n/m）」是该子任务自己的进度。
CHECKIN_SUBTASK_PROGRESS_RE = r"[（(]\s*(\d+)\s*/\s*(\d+)\s*[）)]"
CHECKIN_SUBTASK_TITLE_RE = r"[一-鿿]"  # 标题必须含中文，排除日历数字
CHECKIN_SUBTASK_TAP_Y_RATIO = 0.75   # 点按钮下部中心，避开右上角「快速通」图标
CHECKIN_VIDEO_TITLE_HINT = "观看精彩视频"
CHECKIN_AD_TITLE_HINT = "观看广告"
CHECKIN_AD_DEFAULT_TOTAL = 10        # 行标题读不到 n/m 时的默认广告数
CHECKIN_AD_MAX_ADS = 15              # 单次进入广告子任务的安全上限
CHECKIN_AD_MAX_FAILURES = 3          # 连续多个广告失败后放弃该子任务
CHECKIN_AD_PROGRESS_TIMEOUT = 10.0   # 看完广告回到 H5 后等行内进度增加

# 子任务底部抽屉：「可任选一方式完成任务」；第二项「跳过/快速通」会消耗金币，
# 自动化不能点。
CHECKIN_POPUP_HINT = "可任选一方式完成任务"
CHECKIN_POPUP_ACTION_VIDEO = "去看视频"
CHECKIN_POPUP_ACTION_AD = "去看广告"
CHECKIN_POPUP_ACTION_DOWNLOAD = "去下载"
CHECKIN_POPUP_OPEN_TIMEOUT = 6.0
CHECKIN_POPUP_CLOSE_TIMEOUT = 5.0
CHECKIN_POPUP_BUTTON_Y_RATIO = 0.89  # 底部「去看视频/去看广告」按钮中心（屏高比例）
CHECKIN_POPUP_BUTTON_DARK_MAX = 70   # 无障碍树没暴露按钮时的像素兜底：中心亮度阈值
CHECKIN_POPUP_CLOSE_X_RATIO = 0.928  # 抽屉右上角 X（屏宽比例）
CHECKIN_POPUP_CLOSE_Y_RATIO = 0.425  # 抽屉右上角 X（屏高比例）
CHECKIN_POPUP_CLOSE_MIN_PX = 40
CHECKIN_POPUP_CLOSE_MAX_PX = 140

# 观看视频子任务：视频流左上角挂件「倒计时 mm:ss」；播完停在「点击重播」需上滑。
CHECKIN_VIDEO_COUNTDOWN_RID = "com.kuaishou.nebula:id/pendant_task_status"
CHECKIN_VIDEO_COUNTDOWN_RE = r"倒计时\s*(\d+):(\d+)"
CHECKIN_VIDEO_REPLAY_HINT = "点击重播"
CHECKIN_VIDEO_ENTER_TIMEOUT = 15.0
CHECKIN_VIDEO_POLL_INTERVAL = 3.0
CHECKIN_VIDEO_STALL_POLLS = 2        # 连续几次读到的倒计时不变就上滑
CHECKIN_VIDEO_MAX_SECONDS = 0.0      # 固定安全上限（秒）；0 = 取消，只按倒计时 + 缓冲
CHECKIN_VIDEO_EXTRA_BUFFER = 60.0    # 首次倒计时之外额外给的缓冲（秒）

# 下载并体验子任务：跳到应用商店等待 30s 后拉回快手；不会立即增加进度 X/Y，
# 处理完直接跳过，关闭抽屉后继续下一项。
CHECKIN_DOWNLOAD_TITLE_PREFIX = "下载并体验"
CHECKIN_DOWNLOAD_WAIT = 30.0          # 跳到外部应用商店后的等待秒数
CHECKIN_DOWNLOAD_LAUNCH_TIMEOUT = 12.0  # 点击去下载后等待离开快手的秒数
CHECKIN_DOWNLOAD_RETURN_TIMEOUT = 15.0  # 拉回快手后等待回到打卡页的秒数

# ---- 金币大挑战（gold-challenge）----
# 入口：任务中心行标题「金币大挑战」，必须精确匹配。
# 注意「投币瓜分百亿金币」是另一个活动，不能当别名入口；其页面特征也不能用
# 「瓜分百亿金币」这种任务中心也会出现的子串。
GOLD_CHALLENGE_TASK_TITLE = "金币大挑战"
GOLD_CHALLENGE_TASK_TITLE_RULE = {"titles": (GOLD_CHALLENGE_TASK_TITLE,)}
GOLD_CHALLENGE_FOREIGN_TITLE = "投币瓜分百亿金币"
GOLD_CHALLENGE_INELIGIBLE_HINTS = (
    "不符合活动规则", "不能参与活动", "无法参与活动", "不符合参与条件",
    "暂不符合活动", "不符合参与资格", "您不符合活动",
)
GOLD_CHALLENGE_FOREIGN_PAGE_HINTS = ("3步立赚金币",)
GOLD_CHALLENGE_SIGNUP_TEXT = "去报名"
GOLD_CHALLENGE_DAILY_OPEN_TEXT = "去打卡"
GOLD_CHALLENGE_COMPLETE_TEXT = "去查看"
GOLD_CHALLENGE_COMPLETE_ENTRY_TEXTS = ("去查看", "明天再来")
GOLD_CHALLENGE_SIGNUP_HINTS = ("投币报名", "立即报名")
GOLD_CHALLENGE_SIGNUP_DONE_HINTS = ("报名成功", "已报名", "已参与")
# 活动页识别（配合 KwaiRnActivity）：真机页面顶部标题「金币大挑战」是图片
# logo，无障碍树里没有该文本；改用活动页稳定文案，任一项命中即可。
GOLD_CHALLENGE_EVENT_HINTS = (
    "期金币奖池",                        # 奖池标题「1226期金币奖池」
    "5天挑战",                           # 顶部阶段条
    "报名后，完成5日挑战任务，瓜分金币奖池",  # 报名/挑战期副标题
    "投入金币后，未完成挑战失去瓜分资格",    # 已报名后说明文案
)
GOLD_CHALLENGE_DAILY_TASK_TITLE = "打卡任务"
GOLD_CHALLENGE_DAILY_CLAIM_TEXT = "去签到"
GOLD_CHALLENGE_DAILY_CLAIM_TEXTS = ("去签到", "去完成")
# 2026-12 起「今日任务」拆为 3 个子任务：看视频打卡 / 看1个广告 / 打卡任务。
# 已完成统一显示「已完成」；待完成按钮按子任务分别为「去完成」「去观看」
# 「去签到」（打卡任务新版本也可能用「去完成」，按行标题精确区分）。
GOLD_CHALLENGE_VIDEO_TASK_TITLE = "看视频打卡"
GOLD_CHALLENGE_VIDEO_OPEN_TEXTS = ("去完成",)
GOLD_CHALLENGE_VIDEO_PROGRESS_RE = \
    r"已观看\s*(\d+)\s*分钟\s*/\s*(\d+)\s*分钟"
GOLD_CHALLENGE_VIDEO_COUNTDOWN_RID = \
    "com.kuaishou.nebula:id/pendant_task_status"
GOLD_CHALLENGE_VIDEO_COUNTDOWN_RE = r"倒计时\s*(\d+):(\d+)"
GOLD_CHALLENGE_VIDEO_DEFAULT_SECONDS = 120.0
GOLD_CHALLENGE_VIDEO_ENTER_TIMEOUT = 15.0
GOLD_CHALLENGE_VIDEO_POLL_INTERVAL = 1.0  # 读不到倒计时时的采样间隔
# 能读到倒计时时不需要每秒采样：倒计时按秒跳，5 秒一次足以分辨在走还是停住。
GOLD_CHALLENGE_VIDEO_COUNTDOWN_POLL_INTERVAL = 5.0
GOLD_CHALLENGE_VIDEO_EXTRA_BUFFER = 30.0
GOLD_CHALLENGE_VIDEO_PER_ENTRY_SECONDS = 60.0  # 单次进入最多等待的观看时长
GOLD_CHALLENGE_VIDEO_MAX_WAIT = 360.0
GOLD_CHALLENGE_VIDEO_RETURN_GRACE = 5.0
# 视频页倒计时停滞（视频播完停住）连续 N 次采样不变就上滑换下一条；
# 读不到倒计时挂件时按 [MIN, MAX] 随机间隔上滑，避免一直停在同一条短视频。
GOLD_CHALLENGE_VIDEO_STALL_POLLS = 3
GOLD_CHALLENGE_VIDEO_SWIPE_MIN = 20.0
GOLD_CHALLENGE_VIDEO_SWIPE_MAX = 30.0
GOLD_CHALLENGE_VIDEO_SWIPE_WAIT = 1.5
GOLD_CHALLENGE_AD_TASK_TITLE = "看1个广告"
GOLD_CHALLENGE_AD_OPEN_TEXTS = ("去观看",)
GOLD_CHALLENGE_AD_ENTER_TIMEOUT = 15.0
GOLD_CHALLENGE_AD_RETURN_TIMEOUT = 15.0
GOLD_CHALLENGE_SUBTASK_DONE_TEXT = "已完成"
GOLD_CHALLENGE_PROGRESS_POLL_TIMEOUT = 5.0
GOLD_CHALLENGE_DAILY_SCROLLS = 2
GOLD_CHALLENGE_SCROLL_WAIT = 1.0
GOLD_CHALLENGE_DAILY_DONE_HINTS = (
    # 浮层标题可能丢掉「完」字，实测出现「成今日任务」
    "明日记得来瓜分", "完成今日任务", "成今日任务",
    "已完成全部任务", "今日任务已完成",
)
GOLD_CHALLENGE_DAILY_DONE_OK_TEXTS = ("我知道了", "知道了", "好的", "确定", "完成")
# 领奖入口：实测 12 月新版任务中心行标题为「金币大挑战」、描述
# 「今日可以瓜分金币啦！」时按钮文案是「去瓜分」。虽然 3 天挑战（投币瓜分
# 百亿金币）也可能用「去瓜分 / 立即瓜分」，但入口按行标题精确匹配
# 「金币大挑战」，不会串到另一个活动行上。
GOLD_CHALLENGE_CLAIM_ENTRY_TEXTS = (
    "领奖", "去领奖", "立即领奖", "领取奖励", "去领取", "立即领取", "领取",
    "去瓜分", "立即瓜分",
)
# 领奖浮层：操作按钮「再来一轮」；第N期挑战成功用正则避免命中「挑战成功人数」。
# 实测 0.201 新版浮层标题与「再来一轮」按钮都是图片，无障碍树里只有按钮内的
# 「1000金币」副标题和下方的「审核成功后立刻到账」说明，按结构定位按钮。
GOLD_CHALLENGE_CLAIM_POPUP_TEXTS = ("再来一轮",)
GOLD_CHALLENGE_CLAIM_POPUP_RE = r"第\s*\d+\s*期挑战成功"
GOLD_CHALLENGE_CLAIM_POPUP_HINTS = (
    "成功获得瓜分奖励", "审核成功后立刻到账",
)
GOLD_CHALLENGE_CLAIM_POPUP_COST_RE = r"\d+\s*金币"
GOLD_CHALLENGE_CLAIM_POPUP_BELOW_HINT = "审核成功后立刻到账"
GOLD_CHALLENGE_CLAIM_POPUP_ABOVE_HINT = "成功获得瓜分奖励"
GOLD_CHALLENGE_CLAIMED_HINTS = (
    "领奖成功", "已领奖", "奖励已到账", "已获得奖励",
)
# 点击「再来一轮」后的「已报名N期」浮层，关闭按钮形如「记得12.17日来打卡」。
GOLD_CHALLENGE_CLAIM_RENEWED_RE = r"已报名\s*\d+\s*期"
GOLD_CHALLENGE_CLAIM_RENEWED_BUTTON_RE = r"记得.*来打卡"
GOLD_CHALLENGE_CLAIM_POLL_TIMEOUT = 8.0
GOLD_CHALLENGE_CLAIM_POLL_INTERVAL = 0.5
# 活动页文案已出现但领奖浮层等 RN 弹层尚未渲染时的短暂等待上限。
GOLD_CHALLENGE_STAGE_SETTLE_TIMEOUT = 8.0
GOLD_CHALLENGE_STAGE_SETTLE_POLL_INTERVAL = 0.5
GOLD_CHALLENGE_PAGE_WAIT = 20.0
GOLD_CHALLENGE_PAGE_POLL_INTERVAL = 0.5
GOLD_CHALLENGE_DAILY_POLL_TIMEOUT = 12.0
GOLD_CHALLENGE_DAILY_POLL_INTERVAL = 1.0
GOLD_CHALLENGE_POST_ACTION_WAIT = 1.0
GOLD_CHALLENGE_ENTRY_SCROLLS = 30  # 任务中心入口最多下滑查找屏数

# ---- 投币瓜分百亿金币（coin-split）----
# 入口标题精确匹配「投币瓜分百亿金币」，避开上方「瓜分百亿」横幅。
# 无弹窗时主页面文案在 XML 可读（去签到/立即打卡/报名下期/明日瓜分/期已打卡）；
# 进入时的收益弹窗、打卡完成弹窗和「报名下期」档位浮层均不进无障碍树，
# 必须用 OCR 识别文案与坐标，不能盲猜固定坐标点击投币按钮。
COIN_SPLIT_TASK_TITLE = "投币瓜分百亿金币"
COIN_SPLIT_TASK_TITLE_RULE = {"titles": (COIN_SPLIT_TASK_TITLE,)}
COIN_SPLIT_ACTIVITY_HINT = "KwaiYodaWebViewActivity"
COIN_SPLIT_PAGE_ANCHORS = ("瓜分百亿金币", "3步立赚金币")
# 入口识别只看标题精确匹配（按钮随账号状态有「去瓜分/去打卡」等变体，不做白名单拦截）；
# 按钮为「明天再来」（或描述含「打卡成功」）表示今日已签到。
COIN_SPLIT_ENTRY_DONE_BUTTONS = ("明天再来", "明日再来")
COIN_SPLIT_ENTRY_DONE_DESC_HINTS = ("打卡成功", "已打卡", "明天记得来瓜分")
COIN_SPLIT_SIGNIN_BUTTON_TEXTS = ("去签到", "去打卡")
COIN_SPLIT_MAIN_SIGNIN_HINTS = ("立即打卡",)
COIN_SPLIT_SIGNED_HINTS = ("已打卡", "明日瓜分")
COIN_SPLIT_NEXT_SIGNUP_TEXT = "报名下期"
COIN_SPLIT_SIGNUP_SUBMIT_TEXT = "立即投币"
COIN_SPLIT_BALANCE_PREFIX = "余额"
COIN_SPLIT_REWARD_POPUP_ANCHORS = ("开心收下",)
COIN_SPLIT_REWARD_POPUP_HINTS = ("成功瓜分", "我的收益")
COIN_SPLIT_SIGNIN_POPUP_ANCHORS = ("我知道了",)
COIN_SPLIT_SIGNIN_POPUP_HINTS = ("打卡任务完成", "明日一定来瓜分")
COIN_SPLIT_POPUP_DISMISS_TEXTS = ("开心收下", "我知道了", "知道了", "好的")
COIN_SPLIT_MILESTONE_HEADER = "累计参与额外得金币"
COIN_SPLIT_MILESTONE_DONE_TEXT = "已领取"
COIN_SPLIT_MILESTONE_REQUIRE_RE = r"投币\s*\d+\s*期"
COIN_SPLIT_ENTRY_SCROLLS = 30
COIN_SPLIT_PAGE_TIMEOUT = 20.0
COIN_SPLIT_ACTION_TIMEOUT = 12.0
COIN_SPLIT_POLL_INTERVAL = 1.0
COIN_SPLIT_POST_TAP_WAIT = 2.5
COIN_SPLIT_MAX_STEPS = 14
COIN_SPLIT_SIGNUP_POLL_TIMEOUT = 8.0

# ---- 看小说领金币（watch-novel）----
# 入口：任务中心行标题；进入小说频道后顶部横向排列三张福利卡片
# （签到 / 时长 / 阅读），顺序不固定、点击后会重排，可左右滑动：
#   - 读取进度：只滑动不点击，遍历三张卡片，从「时长」卡片解析服务端已读分钟；
#   - 领取奖励：滑动读取每张卡片状态，逐个点击「立即领取」直到领完。
# 阅读页左滑翻页（不能点「下一章」，会直接跳章），并关闭阅读页广告覆盖层。
NOVEL_TASK_TITLE = "看小说领金币"
NOVEL_TASK_TITLE_RULE = {"titles": (NOVEL_TASK_TITLE,)}
NOVEL_ENTRY_SCROLLS = 30                 # 任务中心入口最多下滑查找屏数

# 频道页顶部三张福利卡片（顺序不固定，可横向滑动，点击后会重排）
NOVEL_CARD_ROOT_RID = \
    "com.kuaishou.nebula.growth_novel_plugin:id/task_item_root"
NOVEL_CARD_TITLE_RID = \
    "com.kuaishou.nebula.growth_novel_plugin:id/task_item_title"
NOVEL_CARD_SUB_TITLE_RID = \
    "com.kuaishou.nebula.growth_novel_plugin:id/task_item_sub_title"
NOVEL_CARD_BUTTON_RID = \
    "com.kuaishou.nebula.growth_novel_plugin:id/task_item_button"
NOVEL_CARD_STAGE_RID = \
    "com.kuaishou.nebula.growth_novel_plugin:id/stage_item_text"
NOVEL_CARD_CLAIM_TEXT = "立即领取"       # 可领取
NOVEL_CARD_GO_READ_TEXT = "去阅读"       # 阅读卡领取后 / 时长未达阶段
NOVEL_CARD_SIGNED_TEXTS = ("明日再来", "已签到", "已领完")
NOVEL_CARD_SIGNIN_HINTS = ("签到",)
# 听小说卡片：标题「再听N分钟可领X金币 / 已听N分钟可领X金币」，按钮「去听书」，
# 阶段「1分钟 / 5分钟 / 15分钟」。它与阅读时长卡片都有「分钟」阶段，必须先按
# 文案识别成独立类型，否则会被误当成阅读时长卡片，覆盖掉真实看书进度。
NOVEL_CARD_LISTEN_HINTS = ("听小说", "边听小说", "听书", "再听", "已听")
NOVEL_CARD_LISTEN_BUTTON_HINTS = ("去听书",)
NOVEL_CARD_READING_HINTS = ("边看小说边赚金币",)
NOVEL_CARD_READING_SUB_HINTS = ("金币可领取", "累计获得")
NOVEL_CARD_STAGE_CLAIMED_TEXT = "已领"
NOVEL_CARD_STAGE_MINUTE_RE = r"(\d+)\s*分钟"
NOVEL_CARD_DONE_HINTS = ("明日再来", "明天再来", "已领完", "已领取",
                         "今日已完成", "已达上限")

# 服务端阅读进度（时长卡片）：未达阶段「再看N分钟可领X金币」，
# 已达阶段「已看N分钟可领X金币」；阶段标签「已领 / 60分钟 / 120分钟」。
# 「再看N分钟」时已读 = 下一个未领取阶段分钟 - N；「已看N分钟」直接取 N。
NOVEL_READING_DONE_RE = r"已(?:看|阅读)\s*(\d+)\s*分钟"
NOVEL_READING_REMAIN_RE = r"再看\s*(\d+)\s*分钟"
NOVEL_READING_TARGET_MINUTES = 120        # 每日阅读目标（分钟）
NOVEL_READING_GOAL_BUFFER_MINUTES = 3.0   # 目标分钟之外的缓冲
NOVEL_FALLBACK_MINUTES = 120.0            # 读不到进度时的兜底阅读分钟数（0 = 不限）
NOVEL_FALLBACK_MAX_ROUNDS = 1             # 兜底读一轮后仍读不到进度 → 结束

# 卡片横向滑动：慢速拖动（无惯性）从左扫到右，保证每张卡片都完整经过屏幕；
# 需要向右回滚时按卡片剩余可见宽度计算步长，避免在最左端过冲触发页面返回。
NOVEL_CARD_SWIPE_Y_RATIO = 0.31          # 卡片行中心 y 比例
NOVEL_CARD_SWIPE_DISTANCE_RATIO = 0.40   # 单次左滑距离（屏宽比例）
NOVEL_CARD_SWIPE_DURATION = 0.8
NOVEL_CARD_SWIPE_SETTLE = 1.2            # 滑动后等待停稳（秒）
NOVEL_CARD_MAX_SWIPES = 8                # 单方向最多滑动次数
NOVEL_CARD_ROLLBACK_MAX_SWIPES = 12      # 回滚到最左最多滑动次数
NOVEL_CARD_WIDTH_RATIO = 0.805           # 卡片全宽（屏宽比例，兜底估算）
NOVEL_CARD_LEFT_PADDING_MIN_PX = 57      # 最左位置卡片 x1 下限（小于它说明左侧还有卡片）
NOVEL_CARD_RIGHT_PROBE_PX = 100          # 小步右滑试探距离（过冲不会触发页面返回）
NOVEL_CARD_RIGHT_MAX_DISTANCE_RATIO = 0.40
NOVEL_CARD_MIN_SWIPE_PX = 30
NOVEL_CARD_CLAIM_WAIT = 1.5              # 点击「立即领取」后等待刷新
NOVEL_CARD_CLAIM_MAX_ROUNDS = 8          # 领奖函数最多点击次数
NOVEL_CLAIM_MAX_CALLS = 4                # 任务完成后最多调用领奖函数次数
NOVEL_CLAIM_STALL_LIMIT = 3              # 已达阶段连续领取 N 次仍无进展 → 结束
NOVEL_CHANNEL_PULL_TOP = (0.30, 0.85)    # 频道被下滑时手指下拉回顶的起止 y 比例
# 阅读页/转场残影的 activity：这些帧里也会出现 book_name（推荐列表），
# 只凭 rid 不能判成频道页，否则会把「读不到进度」误判成频道无卡片。
NOVEL_READER_ACTIVITY_HINTS = ("ReaderActivity", "NovelReaderActivity",
                               "NovelActivity", "BookActivity")
# 频道页锚点（必须够具体，避免把任务中心入口行当成小说页）
NOVEL_CHANNEL_HINTS = ("最近阅读", "推荐小说", "小说书城", "猜你喜欢")
NOVEL_CHANNEL_RIDS = (
    "com.kuaishou.nebula.growth_novel_plugin:id/book_name",
    "com.kuaishou.nebula.growth_novel_plugin:id/book_module_title",
)
# 新版频道页（2026-12-31 202 实测）：冷启动没有阅读历史时顶部只有福利
# 卡片 + 排行榜，没有「最近阅读/推荐小说」区块，书名 RID 也变成
# ug_novel_rank_list_*；改为按小说插件首页自身结构识别，不再依赖下方
# 区块是否加载/是否有阅读历史。
NOVEL_HOME_ACTIVITY_HINTS = ("NovelHomeActivity",)
NOVEL_HOME_RIDS = (
    "com.kuaishou.nebula.growth_novel_plugin:id/home_root",
    "com.kuaishou.nebula.growth_novel_plugin:id/task_recycle",
    NOVEL_CARD_ROOT_RID,
)
NOVEL_RANK_RIDS = (
    "com.kuaishou.nebula.growth_novel_plugin:id/ug_novel_rank_list_module_title",
    "com.kuaishou.nebula.growth_novel_plugin:id/ug_novel_rank_list_book_name",
)
NOVEL_SEARCH_HINT = "搜书名/作者"
NOVEL_HOME_TEXT_HINTS = ("今日已赚", "做任务赚金币")
NOVEL_RECENT_SECTIONS = ("最近阅读",)
NOVEL_RECOMMEND_SECTIONS = ("推荐小说", "猜你喜欢")
NOVEL_SECTION_SKIP_TEXTS = ("更多", "换一换", "查看全部", "全部", "分类",
                            "排行", "书架", "搜索", "最近阅读", "推荐小说",
                            "猜你喜欢", "连载", "完结", "免费", "会员",
                            "最新章节", "排行榜", "完整榜单", "热门榜",
                            "完结榜", "飙升榜", "连载榜", "榜单")
NOVEL_BOOK_NAME_RID = "com.kuaishou.nebula.growth_novel_plugin:id/book_name"
NOVEL_BOOK_SECTION_MAX_GAP_RATIO = 0.45  # 书标题距区块标题的最大屏高比例
NOVEL_CONTINUE_TEXTS = ("继续阅读", "开始阅读", "立即阅读", "免费阅读")
# 阅读页锚点：章节操作按钮比「第N章」可靠，避免把目录章节名当阅读页
NOVEL_READER_HINTS = ("上一章", "下一章", "目录", "加入书架", "本章完",
                      "已读完", "自动阅读")
NOVEL_READER_RIDS = (
    "com.kuaishou.nebula.growth_novel_plugin:id/pageTitleTv",
    "com.kuaishou.nebula.growth_novel_plugin:id/pageContentTextView",
    "com.kuaishou.nebula.growth_novel_plugin:id/pagePagesTv",
)
NOVEL_READER_COIN_RID = "com.kuaishou.nebula.growth_novel_plugin:id/coin_text"
NOVEL_READER_PROGRESS_RID = \
    "com.kuaishou.nebula.growth_novel_plugin:id/pagePagesTv"
# 推荐小说先落在书籍介绍页，需再左滑进入正文。
NOVEL_INTRO_RIDS = (
    "com.kuaishou.nebula.growth_novel_plugin:id/tv_intro_text",
    "com.kuaishou.nebula.growth_novel_plugin:id/tv_intro",
)
# 正文/简介内容：判断完成与金币进度时排除，避免文中文案误判为界面提示。
NOVEL_CONTENT_RIDS = (
    "com.kuaishou.nebula.growth_novel_plugin:id/pageContentTextView",
    "com.kuaishou.nebula.growth_novel_plugin:id/tv_intro_text",
)
NOVEL_CHAPTER_RE = r"第\s*[0-9零一二三四五六七八九十百千万两]+\s*[章节]"
NOVEL_ACTIVITY_HINTS = ("NovelHomeActivity", "NovelActivity", "BookActivity",
                        "ReaderActivity", "NovelReaderActivity")
# 金币控件（仅用于识别阅读页信号，任务不再依赖金币进度）
NOVEL_COIN_HINTS = ("金币",)
# 完成提示：频道页签到卡片的「明日再来」不是阅读完成，须排除对应卡片 RID。
NOVEL_END_HINTS = ("今日已完成", "今日已达上限", "明天再来", "明日再来",
                   "任务已完成", "金币已达上限", "已达上限", "今日已领完",
                   "已领完")
NOVEL_END_STRONG_HINTS = ("今日已完成", "任务已完成", "金币已达上限")
NOVEL_END_CONTEXT_HINTS = ("小说", "阅读", "金币", "任务")
NOVEL_END_EXCLUDE_RIDS = (
    "com.kuaishou.nebula.growth_novel_plugin:id/task_title",
    "com.kuaishou.nebula.growth_novel_plugin:id/task_title_last",
    "com.kuaishou.nebula.growth_novel_plugin:id/task_sub_title",
    "com.kuaishou.nebula.growth_novel_plugin:id/task_item_title",
    "com.kuaishou.nebula.growth_novel_plugin:id/task_item_sub_title",
    "com.kuaishou.nebula.growth_novel_plugin:id/task_item_button",
    "com.kuaishou.nebula.growth_novel_plugin:id/stage_item_text",
)
# 翻页：正文页与介绍页都用左滑；不能点「下一章」（会直接跳章）。
NOVEL_TURN_BUTTON_TEXTS = ("下一页",)
NOVEL_TURN_SWIPE_X1_RATIO = 0.85
NOVEL_TURN_SWIPE_X2_RATIO = 0.15
NOVEL_TURN_SWIPE_Y_RATIO = 0.55
NOVEL_TURN_SWIPE_DURATION = 0.45
NOVEL_INTRO_ATTEMPTS = 2                 # 介绍页左滑进入正文的最多尝试次数
NOVEL_LEFT_CONFIRM = 3                   # 连续 N 次读不到阅读页锚点才认定离开
# 阅读页广告：先找跳过/关闭文字，再找卡片右上角匿名 X；不能走 surprise 整卡候选。
# 无控件时点广告下沿 +40px 空白处，且限制在屏高 88% 内，避开底部进度跳转条。
NOVEL_AD_SKIP_HINTS = ("跳过广告", "跳过", "关闭广告")
NOVEL_AD_LABEL_HINTS = ("广告", "了解详情", "立即下载", "查看详情", "摇一摇")
NOVEL_AD_CLOSE_TEXTS = ("跳过广告", "关闭广告", "跳过", "关闭", "X", "×")
NOVEL_AD_OVERLAY_CLASSES = ("webview", "videoview", "surfaceview")
NOVEL_AD_RIDS = (
    "com.kuaishou.nebula.growth_novel_plugin:id/pageAdPageView",
    "com.kuaishou.nebula.growth_novel_plugin:id/fl_ad_parent",
    "com.kuaishou.nebula:id/fl_ad_container",
)
NOVEL_AD_MIN_AREA_RATIO = 0.30           # 广告层至少占屏幕 30%
NOVEL_AD_CENTER_RATIO = 0.35             # 广告层需覆盖屏幕中间区域
NOVEL_AD_DISMISS_ATTEMPTS = 3
NOVEL_AD_MAX_FAILURES = 10               # 连续 N 次关不掉广告 → 结束任务
NOVEL_AD_SKIP_TAP_OFFSET = 40            # 广告卡片下沿再往下多少像素
NOVEL_AD_SKIP_MAX_Y_RATIO = 0.88         # 兜底点击的最高位置（屏高比例）
NOVEL_PAGE_STALL_CONFIRM = 3             # 正文指纹连续不变 → 判定翻页被拦截
NOVEL_AD_DISMISS_WAIT = 1.2
NOVEL_AD_FALLBACK_CLOSE_X_RATIO = 0.95   # 找不到控件时点右上角
NOVEL_AD_FALLBACK_CLOSE_Y_RATIO = 0.06
NOVEL_EXIT_CONFIRM_HINTS = ("退出阅读", "确定要退出", "退出小说")
NOVEL_EXIT_CONFIRM_BUTTONS = ("确定", "退出", "狠心退出")
# 小说页阻断弹窗守卫（规则表见 overlays/novel_popups.py）：
# 识别（XML 标题锚点 + 确认按钮）→ 按策略关闭 → 轮询验证消失。
# 实测首次进入频道的「内容公示」是系统 AlertDialog，确认按钮 resource-id
# 为 com.kuaishou.nebula:id/positive；弹窗盖住频道页时背景节点仍在无障碍树
# 里，点书/滑卡片会被拦截。新增弹窗只需在规则表加一条 NovelPopupRule。
NOVEL_POPUP_CONTENT_NOTICE_TITLE = "内容公示"
NOVEL_POPUP_CONTENT_NOTICE_CONFIRM_TEXTS = ("我知道了", "知道了", "好的")
NOVEL_POPUP_POSITIVE_RID = "com.kuaishou.nebula:id/positive"
NOVEL_POPUP_CLICK_WAIT = 0.8             # 点击关闭控件后等待界面反应
NOVEL_POPUP_VERIFY_TIMEOUT = 2.0         # 单次关闭策略后等待弹窗消失
NOVEL_POPUP_POLL_INTERVAL = 0.4
NOVEL_POPUP_CLEAR_TIMEOUT = 6.0          # 一轮弹窗清理的总上限
NOVEL_POPUP_MAX_ROUNDS = 3               # 连续关闭弹窗的个数上限
NOVEL_ENTER_TIMEOUT = 15.0               # 点击入口后等待小说页
NOVEL_READER_TIMEOUT = 12.0              # 点击一本书后等待阅读页
NOVEL_OPEN_SETTLE = 2.0                  # 点书后等待页面稳定（介绍页/正文页切换）
NOVEL_PAGE_INTERVAL_MIN = 5.0            # 翻页间隔（随机）
NOVEL_PAGE_INTERVAL_MAX = 10.0
NOVEL_MAX_MINUTES = 0.0                  # 单次阅读最大分钟数（0 = 不限）
NOVEL_MAX_IDLE = 3                       # 连续 N 次不在小说页 → 尝试重进/结束
NOVEL_MAX_OPEN_FAILURES = 3              # 连续 N 次打不开小说 → 结束
# 小说连载看完结束页（202 实测 ReaderActivityV2：「未完待续..」+
# 「作者努力更新中，明天再来看吧」+「加入书架/去书城」按钮；页面仍有
# pageTitleTv 但不是正文阅读页，左滑不翻页，服务端也不计阅读时长）。
# 看完后用返回键回频道，往下翻到「推荐小说」随机换一本。
NOVEL_BOOK_END_RIDS = (
    "com.kuaishou.nebula.growth_novel_plugin:id/tv_serial",
    "com.kuaishou.nebula.growth_novel_plugin:id/tv_serial_desc",
    "com.kuaishou.nebula.growth_novel_plugin:id/tv_goto_store",
)
NOVEL_BOOK_END_HINTS = ("未完待续", "作者努力更新中")
NOVEL_BOOK_TITLE_RID = \
    "com.kuaishou.nebula.growth_novel_plugin:id/pageTitleTv"
NOVEL_OPEN_NO_BOOK_REASON = "找不到可以阅读的小说"
NOVEL_RECOMMEND_SCROLL_MAX = 5           # 往下翻找推荐小说的最多屏数
NOVEL_CHANNEL_SCROLL_UP = (0.78, 0.32)   # 上滑往下翻的起止 y 比例
NOVEL_CHANNEL_SCROLL_DURATION = 0.4
NOVEL_CHANNEL_SCROLL_SETTLE = 0.8

# ---- 搜索赚金币（search-coin）----
# 入口：任务中心行标题；右侧按钮「去搜索」完成后变「已完成」。
# 点击进入 SearchActivity（已预置搜索词）→ 结果页右侧倒计时挂件，挂件消失即完成一次。
# 结果页持续播放动效，adb uiautomator dump 会超时；Device.dump 优先走 HTTP dump。
SEARCH_TASK_TITLE = "搜索赚金币"
SEARCH_TASK_TITLE_RULE = {"titles": (SEARCH_TASK_TITLE,)}
SEARCH_DONE_TEXT = "已完成"
SEARCH_ACTIVITY_HINT = "SearchActivity"
SEARCH_HISTORY_HINT = "历史搜索"      # 入口页锚点
SEARCH_DISCOVER_HINT = "搜索发现"     # 入口页锚点（历史为空时兜底）
SEARCH_BUTTON_TEXT = "搜索"
SEARCH_BUTTON_RID = "com.kuaishou.nebula:id/right_tv"
SEARCH_QUERY_RID = "com.kuaishou.nebula:id/search_result_text"  # 结果页顶部
SEARCH_PENDANT_RID = "com.kuaishou.nebula:id/pendant_task_status"
SEARCH_COUNTDOWN_RE = r"(?:倒计时\s*)?(\d{1,2}):(\d{2})"
SEARCH_ENTRY_SCROLLS = 30             # 任务中心入口最多下滑查找屏数
SEARCH_ENTER_TIMEOUT = 15.0           # 点击入口后等待 SearchActivity
SEARCH_RESULT_TIMEOUT = 15.0          # 点击搜索后等待结果页
SEARCH_COUNTDOWN_WAIT = 20.0          # 结果页等待放大镜挂件出现的上限
SEARCH_COUNTDOWN_MAX = 45.0           # 单次搜索倒计时最长等待（安全阀）
SEARCH_POLL_INTERVAL = 1.0            # 倒计时采样间隔
SEARCH_MISSING_CONFIRM = 2            # 连续 N 次读不到挂件即判定完成
SEARCH_SWIPE_INTERVAL = 3.0           # 等待倒计时期间上滑浏览结果
SEARCH_MAX_ROUNDS = 6                 # 单次运行搜索次数上限（每日实际 2 次）
SEARCH_MAX_FAILURES = 3               # 连续 N 次未确认完成 → 结束任务
SEARCH_ROUND_DELAY_MIN = 1.0          # 两次搜索之间的随机间隔
SEARCH_ROUND_DELAY_MAX = 3.0

# ---- 领取宝箱（claim-chest）----
# 宝箱挂件在任务中心右侧：可领取「点击领176」（部分版本拆成多段且不可点），
# 冷却「19:55 领58」。新版挂件是纯图片，只能按位置识别（约右上 70%~90% 宽、
# 42%~62% 高，尺寸 12%~30% 宽、6%~16% 高）。
CHEST_CLAIM_PREFIX = "点击领"       # 可领取状态文案前缀
CHEST_COUNTDOWN_RE = r"^\s*\d{1,2}:\d{2}\s*(?:领|后开|后可开)"
CHEST_CHOICE_TITLE_HINTS = ("请选择奖励", "请选择宝箱奖励")
CHEST_REWARD_TITLE = "开宝箱奖励已到账"  # 领取成功弹窗标题
CHEST_COOLDOWN_TITLE = "倒计时结束，才能开宝箱"  # 冷却时点击宝箱的提示
CHEST_MODAL_TITLES = (CHEST_REWARD_TITLE, CHEST_COOLDOWN_TITLE)
CHEST_REWARD_TIMEOUT = 8.0          # 点击后等待奖励弹窗
CHEST_CLOSE_TIMEOUT = 10.0          # 等待关闭 X / 弹窗消失（dump 较慢时留足时间）
CHEST_POLL_INTERVAL = 60.0          # 冷却期间每分钟重新检查
CHEST_CLOSE_DESC = "关闭弹窗"        # 新版弹窗 X 的 content-desc
CHEST_DAILY_TOTAL = 20                # 每日宝箱总数（成功弹窗也会给出）
CHEST_TOTAL_RE = r"今天共有(\d+)个宝箱可开启"
CHEST_INDEX_RE = r"第(\d+)个"
CHEST_SUMMARY_TITLE = "今天开宝箱共领"
CHEST_SUMMARY_TOMORROW = "明天继续开宝箱领金币"
CHEST_WIDGET_MIN_X_RATIO = 0.70     # 容器左边缘至少到屏宽 70%
CHEST_WIDGET_MIN_X2_RATIO = 0.90    # 容器右边缘至少到屏宽 90%
CHEST_WIDGET_MIN_Y_RATIO = 0.42     # 容器顶边在屏高 42%~62% 之间
CHEST_WIDGET_MAX_Y_RATIO = 0.62
CHEST_WIDGET_MIN_WIDTH_RATIO = 0.12
CHEST_WIDGET_MAX_WIDTH_RATIO = 0.30
CHEST_WIDGET_MIN_HEIGHT_RATIO = 0.06
CHEST_WIDGET_MAX_HEIGHT_RATIO = 0.16

# 宝箱「看视频领更多」：进入 HomeActivity 视频流，右侧挂件显示 mm:ss，
# 倒计时结束变「已完成」；点挂件回任务中心。
CHEST_VIDEO_PENDANT_RID = "com.kuaishou.nebula:id/pendant_task_status"
CHEST_VIDEO_PENDANT_CONTAINER_RID = (
    "com.kuaishou.nebula:id/kem_activity_task_pendant"
)
CHEST_VIDEO_COUNTDOWN_RE = r"(?:倒计时)?(\d{1,2}):(\d{2})"
CHEST_VIDEO_DONE_TEXTS = ("已完成", "已领取")
CHEST_VIDEO_ENTER_TIMEOUT = 15.0    # 选择视频奖励后等待挂件出现
CHEST_VIDEO_SAMPLE_INTERVAL = 2.0   # 倒计时采样间隔
CHEST_VIDEO_STALL_POLLS = 3         # 连续 N 次倒计时不变就上滑
CHEST_VIDEO_MAX_WAIT = 180.0        # 单个奖励视频的安全上限
CHEST_VIDEO_EXTRA_BUFFER = 60.0     # 首次倒计时之外额外等待的缓冲
CHEST_VIDEO_RETURN_TIMEOUT = 10.0   # 点「已完成」后等待回到任务中心

# ---- 到饭点领饭补（meal-subsidy）----
# 入口：任务中心行标题；进入 KwaiYodaWebViewActivity 的 H5 活动页（与打卡页同
# Activity，靠页面文案区分）。四个时段：已过未领「待补签」→ 看广告 →
# 「已补签」；未到时段显示 mm:ss 倒计时主按钮，不能提前点。
MEAL_TASK_TITLE = "到饭点领饭补"
MEAL_TASK_TITLE_RULE = {"titles": (MEAL_TASK_TITLE,)}
MEAL_ACTIVITY_HINT = "KwaiYodaWebViewActivity"
MEAL_PAGE_HINTS = ("补贴", "饭补", "待补签", "已补签")
MEAL_BUTTON_CLASS = "android.widget.Button"
MEAL_SLOT_KEYWORDS = ("早饭", "午饭", "晚饭", "夜宵",
                      "早餐", "午餐", "晚餐", "宵夜")
MEAL_PENDING_HINTS = ("待补签", "待领取", "领取", "去领", "领补贴")
MEAL_DONE_HINTS = ("已补签", "已领取", "已领", "已完成", "已领完")
# 到点可领的主按钮实测文案是「领取饭补48金币」（不含时段名），
# 不能只认「补贴」。
MEAL_CLAIM_HINTS = ("补贴", "饭补")
MEAL_COUNTDOWN_RE = r"\d{1,2}:\d{2}"
MEAL_COUNTDOWN_HINT = "后"
MEAL_POPUP_OK_TEXTS = ("开心收下", "知道了", "好的", "确定", "完成")
# 领取成功后会盖一层「恭喜获得<时段>补贴」浮层：除「看广告最多再得…金币」
# 加码入口外，唯一的关闭控件是无文案、屏幕水平居中的圆形 X。
MEAL_REWARD_POPUP_HINTS = ("恭喜获得", "最多再得")
MEAL_ENTRY_SCROLLS = 30               # 任务中心入口最多下滑查找屏数
MEAL_ENTER_TIMEOUT = 15.0             # 点击入口后等待 H5 页面出现
MEAL_CLICK_WAIT = 10.0                # 点击时段按钮后等待广告页/状态变化
MEAL_SLOT_UPDATE_TIMEOUT = 10.0       # 广告结束后等待时段变为已补签
MEAL_POLL_INTERVAL = 0.5
MEAL_MAX_ROUNDS = 8                   # 单次运行点击时段上限（安全阀）
MEAL_MAX_FAILURES = 3                 # 连续 N 次未确认完成 → 结束
MEAL_ROUND_DELAY_MIN = 1.0
MEAL_ROUND_DELAY_MAX = 3.0

# ---- 走路赚金币（walk-coin）----
# 入口：任务中心行标题；进入 KwaiYodaWebViewActivity 活动页（靠「今日步数」
# 区分）。达标后点「领取X金币」直接到账并变「再走N步领X金币」，无广告。
WALK_TASK_TITLE = "走路赚金币"
WALK_TASK_TITLE_RULE = {"titles": (WALK_TASK_TITLE,)}
WALK_ACTIVITY_HINT = "KwaiYodaWebViewActivity"
WALK_PAGE_HINTS = ("今日步数", "连续打卡7天领大奖")
WALK_BUTTON_CLASS = "android.widget.Button"
WALK_CLAIM_PREFIXES = ("领取", "立即领取", "去领取")
WALK_NOT_CLAIMABLE_HINTS = ("已领取", "已领", "再走", "未达到", "不可领取",
                            "明日再来", "已达上限")
WALK_POPUP_OK_TEXTS = ("开心收下", "知道了", "好的", "确定", "完成")
WALK_ENTRY_SCROLLS = 30
WALK_ENTER_TIMEOUT = 15.0
WALK_ACTION_TIMEOUT = 10.0            # 点击领取后等待按钮变为「再走...」
WALK_POLL_INTERVAL = 0.5
WALK_MAX_ROUNDS = 5                   # 单次运行领取次数上限（安全阀）
WALK_MAX_FAILURES = 3                 # 连续 N 次未确认领取 → 结束
WALK_ROUND_DELAY_MIN = 1.0
WALK_ROUND_DELAY_MAX = 3.0

# ---- 连续签到X天得X元（continuous-signin）----
# 入口：任务中心行标题形如「连续签到14天得0.1元」，天数和金额随账号变化；
# 行描述是运营文案不稳定。待签到按钮「立即签到/去签到」，已签到描述
# 「已签到X/Y天」、按钮「查看日历」。点击标题直接签到，已签到不可重复点击。
# 入口弹窗标题也可能是「连续签到…」，因此兜底匹配必须配对到同行右侧按钮；
# 状态未知时重试，不能当成今日已完成。
CONTINUOUS_SIGNIN_TITLE_RE = r"^连续签到\d+天得\d+(?:\.\d+)?元$"
CONTINUOUS_SIGNIN_TITLE_FALLBACK_RE = r"^连续签到.*$"
CONTINUOUS_SIGNIN_TASK_TITLE_RULE = {
    "patterns": (CONTINUOUS_SIGNIN_TITLE_RE,),
    "fallback_pattern": CONTINUOUS_SIGNIN_TITLE_FALLBACK_RE,
    "fallback_requires_button": True,
}
CONTINUOUS_SIGNIN_PENDING_BUTTONS = ("立即签到", "去签到")
CONTINUOUS_SIGNIN_VIDEO_BUTTONS = ("去看视频",)
CONTINUOUS_SIGNIN_DONE_BUTTONS = ("查看日历",)
CONTINUOUS_SIGNIN_SIGNED_RE = r"已签到\s*\d+\s*/\s*\d+\s*天"
# 兼容旧提示文案（不再作为待签到/已完成的核心判定依据）
CONTINUOUS_SIGNIN_PENDING_HINTS = (
    "点击领取今天奖励", "看广告领取今天奖励", "立即签到", "去签到", "待签到",
)
CONTINUOUS_SIGNIN_DONE_HINTS = (
    "已签到", "查看日历", "已完成", "已领取",
)
CONTINUOUS_SIGNIN_ENTRY_SCROLLS = 30           # 任务中心入口最多下滑查找屏数
CONTINUOUS_SIGNIN_ACTION_TIMEOUT = 10.0        # 点击标题后等待行状态变为已签到
CONTINUOUS_SIGNIN_MAX_ATTEMPTS = 2             # 同一行最多点击尝试次数
CONTINUOUS_SIGNIN_POLL_INTERVAL = 0.5          # 等待状态更新的轮询间隔
CONTINUOUS_SIGNIN_STATE_RETRIES = 2            # 行状态未知时重抓快照的次数

# 「去看视频」待领取：点击同一行右侧按钮进入视频流，任务挂件
# pendant_task_status 显示倒计时（mm:ss / 倒计时 mm:ss），耗尽后变「已完成」；
# 回任务中心校验行变为已签到。倒计时停滞或出现「点击重播」时上滑换视频。
CONTINUOUS_SIGNIN_VIDEO_DURATION_RE = r"看视频\s*(\d+)\s*(分钟|秒)"
CONTINUOUS_SIGNIN_VIDEO_COUNTDOWN_RE = r"(?:倒计时\s*)?(\d{1,2})\s*:\s*(\d{2})"
CONTINUOUS_SIGNIN_VIDEO_DONE_TEXTS = ("已完成", "已领取")
CONTINUOUS_SIGNIN_VIDEO_REPLAY_HINT = "点击重播"
CONTINUOUS_SIGNIN_VIDEO_ENTER_TIMEOUT = 15.0   # 点击按钮后等待视频挂件出现
CONTINUOUS_SIGNIN_VIDEO_SAMPLE_INTERVAL = 2.0  # 倒计时采样间隔
CONTINUOUS_SIGNIN_VIDEO_STALL_POLLS = 3        # 连续 N 次倒计时不变就上滑
CONTINUOUS_SIGNIN_VIDEO_MISSING_POLLS = 3      # 连续 N 次读不到挂件就结束等待
CONTINUOUS_SIGNIN_VIDEO_MAX_WAIT = 300.0       # 单次观看的安全上限（秒）
CONTINUOUS_SIGNIN_VIDEO_EXTRA_BUFFER = 60.0    # 倒计时之外额外等待的缓冲（秒）
CONTINUOUS_SIGNIN_VIDEO_ZERO_GRACE = 15.0      # 倒计时归零后等「已完成」的宽限（秒）
CONTINUOUS_SIGNIN_VIDEO_SWIPE_WAIT = 1.5       # 上滑换视频后的稳定等待（秒）

# ---- 观看直播赚海量金币（watch-live）----
# 入口标题完全匹配「观看直播赚海量金币」，点标题左侧进入 LiveSlideActivity 直播间。
# 任务挂件 kem_activity_task_pendant 内 pendant_task_status 文案为「倒计时14:51」
# （mm:ss），读满首个 15 分钟档变为「已完成」（不在直播间领奖，退出后回任务中心）。
LIVE_TASK_TITLE = "观看直播赚海量金币"
LIVE_TASK_TITLE_RULE = {"titles": (LIVE_TASK_TITLE,)}
LIVE_ACTIVITY_HINT = "LiveSlideActivity"
LIVE_PENDANT_STATUS_RID = "com.kuaishou.nebula:id/pendant_task_status"
LIVE_CLOSE_RID = "com.kuaishou.nebula.live_audience_plugin:id/live_close"
LIVE_COUNTDOWN_RE = r"(?:倒计时\s*)?(\d{1,3})\s*:\s*(\d{2})"
LIVE_DONE_TEXTS = ("已完成", "已领取", "领取奖励", "已达成", "任务完成")
LIVE_ENTRY_SCROLLS = 30
LIVE_ENTER_TIMEOUT = 12.0           # 点击入口后等待进入直播间（秒）
LIVE_SAMPLE_INTERVAL = 30.0         # 直播间时间控件读取间隔（秒）
LIVE_STALL_POLLS = 3                # 连续 N 次时间不变判定异常
LIVE_MISSING_GRACE = 10.0           # 刚进直播间挂件尚未挂载时的宽限等待（秒）
LIVE_EXIT_SETTLE = 2.0              # 退出直播间后的稳定等待（秒）
# 退出直播间偶尔弹挽留弹窗：点其中明确的退出/离开按钮关闭（规则见 overlays/page_popups.py）
LIVE_EXIT_POPUP_TEXTS = ("退出直播间", "离开直播间", "狠心离开", "确认离开")
LIVE_REENTER_SETTLE = 2.0           # 重新进入前的额外等待（秒）
LIVE_RECOVERY_ATTEMPTS = 5          # 单次异常恢复循环内最大重进次数
LIVE_MAX_REENTRIES = 0              # 整场任务重进直播间总次数上限；0 = 不限制
LIVE_MAX_MINUTES = 0.0              # 调试最长执行分钟数；0 = 不限制，直到挂件完成

# ---- 看直播90秒（watch-live-90s）----
# 任务中心任务行标题「看直播90秒」，右侧按钮「看精彩直播领金币」；点击按钮
# 进入直播间，挂件 pendant_task_status 倒计时（MM:SS）剩余 ≤5 秒后再等 3 秒
# 判定本轮完成；按返回键后关闭「退出直播间」确认框退出，默认最多执行 3 轮。
LIVE_90S_TASK_TITLE = "看直播90秒"
LIVE_90S_TASK_TITLE_RULE = {"titles": (LIVE_90S_TASK_TITLE,)}
LIVE_90S_ENTRY_BUTTON = "看精彩直播领金币"
LIVE_90S_PENDING_BUTTONS = ("看精彩直播领金币", "去观看", "去直播", "立即观看",
                            "观看直播", "去完成")
LIVE_90S_DONE_BUTTONS = ("已完成", "明日再来", "明日继续", "已领取")
LIVE_90S_DONE_HINTS = ("今日已完成", "明日再来")
LIVE_90S_MAX_ROUNDS = 3             # 最多执行轮数；0 = 直到任务行完成/入口消失
LIVE_90S_SAMPLE_INTERVAL = 5.0      # 倒计时读取间隔（秒）
LIVE_90S_END_THRESHOLD = 5          # 剩余秒数 ≤ 该值判定接近结束
LIVE_90S_END_EXTRA_WAIT = 3.0       # 到达阈值后的额外等待（秒）
LIVE_90S_MISSING_CONFIRM_WAIT = 2.0  # 读到过倒计时后控件消失的确认等待（秒）
LIVE_90S_TIMEOUT_BUFFER = 30.0      # 兜底超时 = 预计时长 + 该缓冲（秒）
LIVE_90S_DEFAULT_SECONDS = 90       # 无法从标题提取秒数时的默认直播时长
LIVE_90S_ENTRY_SCROLLS = 15         # 查找入口最多下滑屏数
LIVE_90S_ENTER_TIMEOUT = 12.0       # 点击入口后等待进入直播间的秒数
LIVE_90S_EXIT_TIMEOUT = 3.0         # 退出直播间时等待离开页面的秒数
LIVE_90S_EXIT_BACK_SETTLE = 0.8     # 按返回键后等待「退出直播间」确认框出现的秒数
LIVE_90S_ROUND_SETTLE = 1.5         # 退出直播间后到下一轮开始前的等待（秒）
LIVE_90S_STATE_RETRIES = 2          # 行不完整/过渡态时重抓快照的次数
LIVE_90S_POLL_INTERVAL = 0.5        # 重抓快照前的等待间隔（秒）

# ---- 天天抽大奖（lucky-draw）----
# 活动页在 KwaiYodaWebViewActivity 的 H5 里，标题「天天抽大奖」。
# 中心文案两态：
#   「抽奖800金币/次」   = 获取抽奖机会阶段（绝对不能点中心）
#   「抽奖可抽N次」      = 抽奖阶段（点中心抽奖）
# 入口不在任务中心：从「朋友」→ 消息搜索关键字 → 聊天记录 → 目标好友的
# 今日卡片进入；点击好友卡片即完成助力。分享在活动页底部无文案按钮 →
# 分享面板「私信朋友」→ IMSharePanelActivity 搜索好友并点「分享」。
LUCKY_DRAW_TASK_TITLE = "天天抽大奖"
LUCKY_DRAW_KEYWORD = "抽大奖"
LUCKY_DRAW_CARD_TITLE_KEYWORD = "抽大奖"
LUCKY_DRAW_TARGETS_DEFAULT = ""
LUCKY_DRAW_ACTIVITY_HINT = "KwaiYodaWebViewActivity"
LUCKY_DRAW_PAGE_HINTS = ("天天抽大奖", "转盘抽大奖")
LUCKY_DRAW_FRIENDS_TAB = "朋友"
LUCKY_DRAW_START_TAB = "去赚钱"
LUCKY_DRAW_FRIENDS_SEARCH_RID = "com.kuaishou.nebula:id/msg_search_btn"
LUCKY_DRAW_MESSAGE_SEARCH_ACTIVITY = "MessageSearchActivity"
LUCKY_DRAW_MESSAGE_SEARCH_HINT = "搜索联系人、群聊或聊天记录"
LUCKY_DRAW_CHAT_RECORD_HEADER = "聊天记录"
LUCKY_DRAW_CHAT_RECORD_SUFFIX_RE = r"(\d+)\s*条相关聊天记录"
LUCKY_DRAW_CHAT_SEARCH_ACTIVITY = "KwaiRnActivity"
LUCKY_DRAW_IM_CHAT_ACTIVITY = "IMChatActivity"
LUCKY_DRAW_IM_SHARE_ACTIVITY = "IMSharePanelActivity"
LUCKY_DRAW_CHAT_CARD_RID = "com.kuaishou.nebula.im_plugin:id/message_wrapper"
LUCKY_DRAW_CHAT_CARD_TITLE_RID = "com.kuaishou.nebula:id/title"
LUCKY_DRAW_CHAT_TIME_RID = "com.kuaishou.nebula:id/message_time"
LUCKY_DRAW_SHARE_SHEET_TITLE = "分享至"
LUCKY_DRAW_SHARE_SHEET_FRIEND = "私信朋友"
LUCKY_DRAW_SHARE_CLOSE_RID = "com.kuaishou.nebula:id/share_close_btn"
LUCKY_DRAW_SHARE_SEARCH_AREA_RID = (
    "com.kuaishou.nebula.im_plugin:id/share_panel_search_area")
LUCKY_DRAW_SHARE_SEARCH_EDIT_RID = (
    "com.kuaishou.nebula.im_plugin:id/share_search_edit_text")
LUCKY_DRAW_SHARE_SEARCH_CLEAR_RID = (
    "com.kuaishou.nebula.im_plugin:id/share_search_clear_button")
LUCKY_DRAW_SHARE_SEARCH_CANCEL_RID = (
    "com.kuaishou.nebula.im_plugin:id/share_search_cancel")
LUCKY_DRAW_SHARE_ITEM_NAME_RID = (
    "com.kuaishou.nebula.im_plugin:id/share_item_name")
LUCKY_DRAW_SHARE_ITEM_BUTTON_RID = (
    "com.kuaishou.nebula.im_plugin:id/share_item_button")
LUCKY_DRAW_SHARE_ACTION_TEXT = "分享"
LUCKY_DRAW_SHARED_TEXT = "捎句话"
LUCKY_DRAW_CENTER_COST_RE = r"抽奖\s*(\d+)\s*金币\s*/\s*次"
LUCKY_DRAW_CENTER_CHANCE_RE = r"抽奖可抽\s*(\d+)\s*次"
LUCKY_DRAW_TODAY_TIME_RE = r"^(?:今天\s*)?(\d{1,2})\s*:\s*(\d{2})$"
LUCKY_DRAW_DRAW_POPUP_HINTS = ("恭喜你", "抽中")
LUCKY_DRAW_DRAW_CLAIM_TEXT = "开心收下"
LUCKY_DRAW_SHARE_BUTTON_TEXT = "邀好友得抽奖机会"
LUCKY_DRAW_SHARE_BUTTON_MIN_WIDTH_RATIO = 0.55
LUCKY_DRAW_SHARE_BUTTON_MIN_Y_RATIO = 0.55
LUCKY_DRAW_SHARE_BUTTON_MAX_Y_RATIO = 0.95
LUCKY_DRAW_ENTER_TIMEOUT = 15.0       # 进入活动页/分享面板/聊天页等待（秒）
LUCKY_DRAW_ACTION_TIMEOUT = 12.0      # 单次动作（搜索/分享/抽奖弹窗）等待（秒）
LUCKY_DRAW_POLL_INTERVAL = 0.5        # 轮询间隔（秒）
LUCKY_DRAW_PAGE_SETTLE = 2.0          # 活动页识别后等待 H5 交互层就绪（秒）
LUCKY_DRAW_MAX_ASSIST_PASSES = 2      # 助力轮次（分享前后各一轮，兼容双设备并发）
LUCKY_DRAW_MAX_DRAWS = 20             # 单次运行最多抽奖次数（安全阀）
LUCKY_DRAW_BACK_MAX_ATTEMPTS = 8      # 逐级返回搜索页的最大返回次数
LUCKY_DRAW_TARGETS_SEPARATOR = ";"
LUCKY_DRAW_TARGETS_PAIR_SEP = "="
LUCKY_DRAW_TARGETS_FRIEND_SEP = ","

# ---- 任务中心入口匹配规则（按任务键汇总）----
# 每个任务的标题规则定义在各自任务节；由 task_matching.py 编译为 TaskTitleRule
# （匹配前归一化空白、全半角与大小写）。
# 字段：
#   titles: 精确标题候选（归一化后全文匹配）
#   patterns: 标题正则候选
#   fallback_pattern: 主标题都不匹配时的兜底正则
#   fallback_requires_button: 兜底命中时必须配对到同一行右侧按钮
#   button_patterns / description_patterns: 可选的行内容约束
TASK_TITLE_RULES = {
    "watch-ad": AD_TASK_TITLE_RULE,
    "watch-ad-video": AD_VIDEO_TASK_TITLE_RULE,
    "watch-continuous-ad": CONTINUOUS_AD_TASK_TITLE_RULE,
    "watch-short-drama": SHORT_DRAMA_TASK_TITLE_RULE,
    "watch-hot-drama": HOT_DRAMA_TASK_TITLE_RULE,
    "open-xifan": XIFAN_TASK_TITLE_RULE,
    "open-app-8s": OPEN_APP_TASK_TITLE_RULE,
    "checkin-phone": CHECKIN_TASK_TITLE_RULE,
    "gold-challenge": GOLD_CHALLENGE_TASK_TITLE_RULE,
    "coin-split": COIN_SPLIT_TASK_TITLE_RULE,
    "watch-novel": NOVEL_TASK_TITLE_RULE,
    "search-coin": SEARCH_TASK_TITLE_RULE,
    "meal-subsidy": MEAL_TASK_TITLE_RULE,
    "walk-coin": WALK_TASK_TITLE_RULE,
    "continuous-signin": CONTINUOUS_SIGNIN_TASK_TITLE_RULE,
    "watch-live": LIVE_TASK_TITLE_RULE,
    "watch-live-90s": LIVE_90S_TASK_TITLE_RULE,
}

# ---- 兜底 ----
# 1080x2310 实测的红包挂件 bounds；无障碍取不到时使用
DEFAULT_RED_PACKET_BOX = (60, 459, 210, 609)

__all__ = [name for name in globals() if name.isupper()]
