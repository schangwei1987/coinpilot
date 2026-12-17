# -*- coding: utf-8 -*-
"""快手极速版常量与可调参数。"""

# ---- 应用 ----
APP_PACKAGE = "com.kuaishou.nebula"
APP_NAME = "快手极速版"

# ---- 无障碍描述（能拿到的那部分控件）----
START_TAB_DESC = "去赚钱"          # 底部「去赚钱」标签
HOME_TAB_DESC = "首页"             # 底部「首页」标签（看视频任务直接由此进入）
RED_PACKET_DESC = "tk_uge_red_packet"  # 看视频页左上角红包进度挂件

# ---- 金币大挑战 ----
# 任务中心入口只认这一个标题，且必须精确匹配（任务标题是唯一确认点）。
GOLD_CHALLENGE_TASK_TITLE = "金币大挑战"
# 任务中心里另有独立活动「投币瓜分百亿金币」（3 天挑战，落地页是 H5
# KwaiYodaWebViewActivity）。它与金币大挑战不是同一行、不是同一活动，
# 不能当作本任务的别名入口（曾因此误点进另一个活动，见 12-17 真机日志）。
GOLD_CHALLENGE_FOREIGN_TITLE = "投币瓜分百亿金币"
# 误入「投币瓜分百亿金币」H5 页时的页面特征；金币大挑战 RN 页没有这段文案。
# 注意不要用「瓜分百亿金币」做特征：它是「投币瓜分百亿金币」的子串，
# 任务中心列表里就有这行，会被误判。
GOLD_CHALLENGE_FOREIGN_PAGE_HINTS = ("3步立赚金币",)
GOLD_CHALLENGE_SIGNUP_TEXT = "去报名"
GOLD_CHALLENGE_DAILY_OPEN_TEXT = "去打卡"
GOLD_CHALLENGE_COMPLETE_TEXT = "去查看"
GOLD_CHALLENGE_COMPLETE_ENTRY_TEXTS = ("去查看", "明天再来")
# 「去瓜分 / 立即瓜分」属于 3 天挑战（投币瓜分百亿金币）的按钮文案，
# 不能出现在本任务的候选入口里。
GOLD_CHALLENGE_CLAIM_ENTRY_TEXTS = (
    "领奖", "去领奖", "立即领奖", "领取奖励", "去领取", "立即领取", "领取",
)
# 领奖浮层上的操作按钮：点击后领取本期奖励并支付下一期报名费。
GOLD_CHALLENGE_CLAIM_POPUP_TEXTS = ("再来一轮",)
# 领奖浮层文案：第N期挑战成功 / 成功获得瓜分奖励 / 审核成功后立刻到账。
# 用「第N期挑战成功」而不是「挑战成功」，避免匹配到页面下方的
# 「挑战成功人数」统计文案。
GOLD_CHALLENGE_CLAIM_POPUP_RE = r"第\s*\d+\s*期挑战成功"
GOLD_CHALLENGE_CLAIM_POPUP_HINTS = (
    "成功获得瓜分奖励", "审核成功后立刻到账",
)
GOLD_CHALLENGE_CLAIMED_HINTS = (
    "领奖成功", "已领奖", "奖励已到账", "已获得奖励",
)
# 点击「再来一轮」后弹出「报名成功 / 已报名N期瓜分竞赛」浮层，
# 关闭按钮文案形如「记得12.17日来打卡」。
GOLD_CHALLENGE_CLAIM_RENEWED_RE = r"已报名\s*\d+\s*期"
GOLD_CHALLENGE_CLAIM_RENEWED_BUTTON_RE = r"记得.*来打卡"
GOLD_CHALLENGE_CLAIM_POLL_TIMEOUT = 8.0
GOLD_CHALLENGE_CLAIM_POLL_INTERVAL = 0.5
GOLD_CHALLENGE_SIGNUP_HINTS = ("投币报名", "立即报名")
GOLD_CHALLENGE_SIGNUP_DONE_HINTS = ("报名成功", "已报名", "已参与")
GOLD_CHALLENGE_EVENT_HINT = "报名后，完成5日挑战任务，瓜分金币奖池"
GOLD_CHALLENGE_DAILY_TASK_TITLE = "打卡任务"
GOLD_CHALLENGE_DAILY_CLAIM_TEXT = "去签到"
# 点击「去签到」成功后会弹出「完成今日任务 / 明日记得来瓜分」浮层
# （实测无障碍树里标题可能丢掉「完」字，变成「成今日任务」），
# 此时底下的今日任务进度不再暴露；识别到浮层即视为打卡成功，
# 点「我知道了」关闭后结束，不再等待 1/1。
GOLD_CHALLENGE_DAILY_DONE_HINTS = (
    "明日记得来瓜分", "完成今日任务", "成今日任务",
    "已完成全部任务", "今日任务已完成",
)
GOLD_CHALLENGE_DAILY_DONE_OK_TEXTS = ("我知道了", "知道了", "好的", "确定", "完成")
GOLD_CHALLENGE_PAGE_WAIT = 20.0
GOLD_CHALLENGE_PAGE_POLL_INTERVAL = 0.5
GOLD_CHALLENGE_DAILY_POLL_TIMEOUT = 12.0
GOLD_CHALLENGE_DAILY_POLL_INTERVAL = 1.0
GOLD_CHALLENGE_POST_ACTION_WAIT = 1.0
# 任务中心列表很长（当前版本约需 10 次上滑才到底），最多下滑查找多少屏；
# 与其它任务中心入口任务保持一致，且循环会在到底时提前结束。
GOLD_CHALLENGE_ENTRY_SCROLLS = 30

# ---- 连续签到X天得X元（2026-12 真机实测，1080×2340）----
# 任务中心「日常任务」行标题形如「连续签到14天得0.1元」/「连续签到14天得5.4元」，
# 天数和金额会随活动/账号变化。行描述是运营文案，不稳定（见过「点击领取今天奖励」
# 和「看广告领取今天奖励」），不能作为待签到的唯一依据。
# 待签到：右侧按钮「立即签到」/「去签到」；
# 已签到：描述「12.4-12.17 | 已签到12/14天」，按钮变「查看日历」。
# 点击该行标题左侧区域即可直接完成签到（无活动页、无广告），金币到账后
# 同一行状态立即更新；已签到的行不能重复点击，否则可能打开日历页。
# 任务中心入口弹窗的标题同样是「连续签到14天得X元」，因此必须把标题和同一行
# 右侧的可点击按钮配对后才能认作任务行，按钮/描述都识别不了时视为未知状态，
# 重抓快照重试，不能当成「今日已完成」。
CONTINUOUS_SIGNIN_TITLE_PREFIX = "连续签到"
CONTINUOUS_SIGNIN_TASK_TITLE = "连续签到X天得X元"
CONTINUOUS_SIGNIN_TITLE_RE = (
    r"^连续签到\s*\d+\s*天\s*得\s*\d+(?:\.\d+)?\s*元"
)
CONTINUOUS_SIGNIN_PENDING_BUTTONS = ("立即签到", "去签到")
CONTINUOUS_SIGNIN_DONE_BUTTONS = ("查看日历",)
CONTINUOUS_SIGNIN_SIGNED_RE = r"已签到\s*\d+\s*/\s*\d+\s*天"
# 兼容旧提示文案（不再作为待签到/已完成的核心判定依据）
CONTINUOUS_SIGNIN_PENDING_HINTS = (
    "点击领取今天奖励", "看广告领取今天奖励", "立即签到", "去签到", "待签到",
)
CONTINUOUS_SIGNIN_DONE_HINTS = (
    "已签到", "查看日历", "已完成", "已领取",
)
CONTINUOUS_SIGNIN_ENTRY_SCROLLS = 30           # 任务中心列表很长，最多下滑查找多少屏
CONTINUOUS_SIGNIN_ACTION_TIMEOUT = 10.0        # 点击标题后等待行状态变为已签到的秒数
CONTINUOUS_SIGNIN_MAX_ATTEMPTS = 2             # 同一行最多点击尝试次数
CONTINUOUS_SIGNIN_POLL_INTERVAL = 0.5          # 等待状态更新的轮询间隔
CONTINUOUS_SIGNIN_STATE_RETRIES = 2            # 行状态未知时重抓快照的次数

# 视频流页面的特征控件。红包挂件偶尔不渲染，用这些兜底判断"在看视频页"
FEED_HINTS = ("暂停视频", "未点赞", "评论", "分享", "音乐转盘", "作者头像")

# ---- 应用内等待（秒）----
FEED_TIMEOUT = 15.0
POST_TAP_WAIT = 0.8

# ---- 看视频任务 ----
SAMPLE_INTERVAL = 5.0        # 每 5 秒采样一次红包进度
PROGRESS_EPSILON = 1.0       # 两次进度差 < 1° → 判定当前视频无产出（尽量看完）
MAX_DEAD_VIDEOS = 5          # 连续 5 个无进度视频 → 结束任务
VIDEO_LOAD_WAIT = 3.0        # 滑动后等待新视频加载
MAX_WATCH_PER_VIDEO = 120.0  # 单个视频最长观看时间（安全阀）
WIDGET_WAIT = 8.0            # 进入看视频页后等待挂件渲染的最长时间
RECOVER_ATTEMPTS = 3         # 进入视频页时挂件缺失，重启应用重试次数

# ---- 任务滑动等待 ----
SWIPE_DELAY_MIN = 1.0        # 判定无产出到上滑之间的随机延时
SWIPE_DELAY_MAX = 5.0

# ---- 随机互动 ----
LIKE_PROBABILITY = 0.30      # 每个视频点赞的概率
COMMENT_PROBABILITY = 0.05   # 每个视频评论的概率
FAVORITE_PROBABILITY = 0.15  # 每个视频收藏的概率
COMMENT_TEXTS = ("不错不错", "拍得真好", "支持一下", "学习了", "666")
COMMENT_EDITOR_RID = "com.kuaishou.nebula:id/editor"
COMMENT_SEND_RID = "com.kuaishou.nebula:id/finish_button"

# ---- 看广告得金币任务 ----
# 任务中心「日常任务」里，每行是「标题 + 右侧按钮」，两者在无障碍树里都可读。
TASK_CENTER_HINT = "日常任务"        # 任务中心页面锚点文案
TASK_CENTER_TITLE = "任务中心"       # 任务中心标题（GrowthRnActivity 版没有「日常任务」）
TASK_CENTER_BOTTOM_HINT = "查看活动规则"  # 任务中心列表底部锚点，滑到底才会出现

# ---- 任务中心入口点击策略 ----
# 任务行整行可点：优先点击标题，并尽量落在标题左侧区域，避开右侧宝箱挂件。
TASK_TITLE_CLICK_WIDTH_RATIO = 0.40  # 取标题左起 40% 宽度作为点击范围
TASK_TITLE_CLICK_MIN_WIDTH = 24      # 标题很窄时保留的最小点击宽度（px）
# 滚动查找任务标题时，把标题滚到屏幕中间区域再点击，避免停在底部
# 显示不完整/被底栏或宝箱遮挡导致点不中。
TASK_TITLE_CENTER_MIN_RATIO = 0.30
TASK_TITLE_CENTER_MAX_RATIO = 0.70
TASK_TITLE_CENTER_TARGET_RATIO = 0.50
TASK_TITLE_CENTER_MAX_ATTEMPTS = 2
TASK_TITLE_CENTER_WAIT = 1.0
AD_TASK_TITLE = "看广告得金币"      # 任务行标题
AD_CLAIM_TEXT = "领福利"            # 该行右侧按钮文案
AD_ACTIVITY_HINT = "AwardVideoPlayActivity"  # 奖励视频页 Activity
AD_COUNTDOWN_RID = "com.kuaishou.nebula.commercial_neo:id/video_countdown"
AD_CLAIMED_PREFIX = "已成功领取"    # 倒计时结束后文案前缀
AD_CLOSE_DESC = "close_view"        # 回退后「再看1个」弹窗的关闭 X
AD_SAMPLE_INTERVAL = 5.0            # 每次读取倒计时文案的间隔（秒）
AD_MAX_WAIT = 180.0                 # 单次广告最长等待时间（安全阀）
AD_ENTER_TIMEOUT = 12.0             # 点击领福利后等待广告页出现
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

# 直播形式广告：偶尔点击「领福利」后广告以直播形式播放，没有 video_countdown，
# 观看约 30s 后右上角才出现关闭按钮；按返回键通常退不出去。
AD_LIVE_WAIT = 30.0                 # 进入直播广告后等待关闭按钮出现的秒数
AD_LIVE_CLOSE_TIMEOUT = 12.0        # 等待/轮询关闭按钮的秒数（含「再看1个」弹窗）
AD_LIVE_CLOSE_RIDS = (                    # 实测的直播关闭按钮 resource-id
    "com.kuaishou.nebula.live_audience_plugin:id/live_close",
)

# 统一关闭按钮候选链（CloseButtonOverlay）：上面几档是具名候选，
# 这一档是「右上角匿名图标」兜底，合并了直播广告和宝箱弹窗两套阈值。
CLOSE_LABEL_HINTS = ("close", "关闭")       # content-desc / text 命中即视为关闭
CLOSE_TOP_RIGHT_RATIO = 0.72                # 候选位于屏幕右侧（x1 占屏宽比例）
CLOSE_TOP_RATIO = 0.22                      # 候选位于屏幕顶部（y1 占屏高比例）
CLOSE_MIN_PX = 30                           # 匿名候选尺寸范围（像素）
CLOSE_MAX_PX = 150
CLOSE_CLASSES = ("android.widget.Image",
                 "android.widget.ImageView",
                 "android.widget.ImageButton")
CLOSE_TAP_WAIT = 1.0                        # 点击关闭控件后等待界面反应

# 「惊喜活动 金币不停」：无倒计时的全屏活动页（实测仍是 AwardVideoPlayActivity）。
# 右上角是「广告 | ✕」胶囊，点击后弹「完成全部任务 可领…」确认框，
# 点确认框的 close_view 会连同活动页一起退出，回到任务中心。
AD_SURPRISE_HINTS = ("完成全部任务可得", "金币会场", "到底啦！")
AD_SURPRISE_CLOSE_TEXT = "广告"      # 胶囊里的文案，用于定位可点击容器
AD_SURPRISE_CLOSE_TOP_RATIO = 0.20   # 胶囊位于屏幕上部
AD_SURPRISE_CLOSE_TIMEOUT = 8.0      # 点击后等待 close_view 确认弹窗

# ---- 刷广告视频赚金币任务 ----
# 入口是日常任务第二行「刷广告视频赚金币」→「领福利」；
# 进入 PhotoDetailActivity 广告视频流，左上角有进度环 + X/50 计数。
AD_VIDEO_TASK_TITLE = "刷广告视频赚金币"
AD_VIDEO_ACTIVITY_HINT = "PhotoDetailActivity"
AD_VIDEO_WIDGET_RID = "com.kuaishou.nebula:id/icon_container"
AD_VIDEO_COUNTER_RID = "com.kuaishou.nebula.commercial_neo:id/award_shopping_count_text_view"
AD_VIDEO_SAMPLE_INTERVAL = 5.0      # 进度采样间隔
AD_VIDEO_PROGRESS_EPSILON = 1.0     # 两次进度差小于该角度 → 无产出，刷下一个
AD_VIDEO_MAX_WATCH = 120.0          # 单个广告视频最长观看时间（安全阀）
AD_VIDEO_MAX_DEAD = 5               # 连续 N 个无进度视频 → 结束
AD_VIDEO_ENTER_TIMEOUT = 15.0       # 点击领福利后等待页面出现

# ---- 连续刷广告得金币（新形态，2026-11 真机实测）----
# 任务中心第二行：标题「连续刷广告得金币」，按钮「领金币」。
# 点击进入 PhotoDetailActivity 的 commercial_neo 奖励视频页：
#   底部倒计时文案被拆成多个 TextView
#   （「观看」「23」「秒后 可得」「19金币」）；
#   看完出现「恭喜～金币已到手」，随后提示「继续上滑得更多金币」。
# 左上角 video_close_icon 点击会弹「别走！上滑1个」挽留框，
# 点其 close_view 会连同广告页一起退出回任务中心（不需要返回键）。
# 注意：它与「刷广告视频赚金币」是两个独立任务，入口文案不同：
#   刷广告视频赚金币：标题「刷广告视频赚金币」+ 按钮「领福利」→ 旧 X/50 形态
#   连续刷广告得金币：标题「连续刷广告得金币」+ 按钮「领金币」→ 本形态
CONTINUOUS_AD_TASK_TITLE = "连续刷广告得金币"
CONTINUOUS_AD_CLAIM_TEXT = "领金币"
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

# ---- 看短剧领金币（2026-11 真机实测，1080×2340）----
# 入口：
#   1. 任务中心「日常任务」行「看短剧领金币」+ 右侧「去领取」→ 短剧频道；
#      只有这条入口的页面上才有左上角「看短剧」红包控件（进度弧/领金币）。
#   2. 任意信息流左下角「看全集」→ 短剧详情页（PhotoDetailActivity）。
#      这条入口没有「看短剧」控件，也就没有领金币按钮；任务仍可观看。
#   3. 任务进行中左下角入口会从「看全集」变成「观看完整短剧，继续领金币」
#      （旧版「查看完整短剧继续计时」），两者点击后都进入剧集，任务统一处理。
# 观看策略：进入详情页后每集看 30~45 秒就上滑下一集；一部短剧累计看
# 30~40 分钟就退出、上滑刷新到下一部，避免在无效内容上耗时间。遇到广告
# 等待 10 秒后上滑跳过。左上角红包控件变成「查看收益」才是任务完成，
# 不再因为累计时长到了就退出（默认不限时）。
# 从短剧页返回会弹「确定要离开吗」，点「狠心离开」才真正回到任务中心。
SHORT_DRAMA_TASK_TITLE = "看短剧领金币"
SHORT_DRAMA_CLAIM_TEXT = "去领取"
SHORT_DRAMA_WIDGET_TEXT = "看短剧"           # 左上角领金币控件文案（精确匹配）
SHORT_DRAMA_EARNINGS_TEXT = "查看收益"       # 红包变成该文案 → 任务已完成，结束
SHORT_DRAMA_EARNINGS_TEXTS = ("查看收益", "查收益")  # 实测两种文案都出现过
SHORT_DRAMA_CTA_HINT = "完整短剧"            # 兼容「查看/观看完整短剧…」
SHORT_DRAMA_CTA_EXTRA_HINTS = ("继续", "领金币", "计时")  # 入口按钮的谓语，防误判
SHORT_DRAMA_FULL_SERIES_TEXT = "看全集"      # 信息流左下角进入全集的按钮
SHORT_DRAMA_DETAIL_TITLE_RID = (             # 详情页标题（没有红包控件时的锚点）
    "com.kuaishou.nebula:id/nasa_detail_title_serial_info")
SHORT_DRAMA_CAPTION_RID = (                  # 详情页「第N集｜…」
    "com.kuaishou.nebula:id/element_caption_label")
SHORT_DRAMA_FEED_EPISODE_RID = (             # 信息流「第N集」（不是详情页）
    "com.kuaishou.nebula:id/tube_panel_episode_name")
SHORT_DRAMA_TOTAL_RID = (                    # 「全M集」（可能 bounds 为 0）
    "com.kuaishou.nebula:id/nasa_continue_title")
SHORT_DRAMA_EPISODE_RE = r"第\s*(\d+)\s*集"
SHORT_DRAMA_TOTAL_RE = r"全\s*(\d+)\s*集"
# 详情页长按/误触会弹出「分享给朋友」浮层（内含分享到微信/不感兴趣/举报/
# 倍速）。浮层会盖住标题和集数锚点，必须识别并按返回关闭，不能当成离开详情页。
SHORT_DRAMA_SHARE_PANEL_TEXT = "分享给朋友"
SHORT_DRAMA_SHARE_PANEL_RID = "com.kuaishou.nebula:id/share_to_layout"
# 连续 N 次轮询都读不到详情页锚点才认定「本集播完/页面已切换」；
# 单次转场或浮层造成的瞬时缺失不触发切集。
SHORT_DRAMA_LEFT_CONFIRM = 3
SHORT_DRAMA_LEAVE_CONFIRM = "确定要离开吗"   # 返回时的挽留弹窗
SHORT_DRAMA_LEAVE_TEXT = "狠心离开"          # 挽留弹窗的离开按钮
SHORT_DRAMA_ENTER_TIMEOUT = 15.0             # 点击去领取后等待短剧页
SHORT_DRAMA_FULL_ENTER_TIMEOUT = 10.0        # 点击「看全集」/「完整短剧」后等待详情页
SHORT_DRAMA_SAMPLE_INTERVAL = 5.0            # 集数/完成状态轮询间隔（秒）
SHORT_DRAMA_NEXT_TIMEOUT = 12.0              # 上滑后等待下一集/下一部出现的时间
SHORT_DRAMA_MAX_DEAD = 5                     # 连续 5 次没有可看的短剧 → 结束
SHORT_DRAMA_MAX_MINUTES = 0.0                # 调试用总时长上限；0 = 不限，只按「查看收益」结束

# 每集观看 30~45 秒后上滑下一集；一部短剧累计 30~40 分钟就换下一部。
# 奖励计时会随时间/剧集衰减，及时刷新可避免无效观看时间。
SHORT_DRAMA_EPISODE_SECONDS_MIN = 30.0
SHORT_DRAMA_EPISODE_SECONDS_MAX = 45.0
SHORT_DRAMA_ROTATE_MINUTES_MIN = 30.0
SHORT_DRAMA_ROTATE_MINUTES_MAX = 40.0

# 详情页里的广告：活动页直接看 Activity；内嵌广告只看 commercial_neo 广告
# 播放器（带正面积）。注意 `ad_serial_bottom_right_container` /
# `nasa_similar_advertisement_content_container` 在普通详情页也会常驻，
# **不能**作为广告依据，否则正常剧集会被反复误判成广告。
SHORT_DRAMA_AD_RIDS = (
    "com.kuaishou.nebula.commercial_neo:id/award_video_root_view",
    "com.kuaishou.nebula.commercial_neo:id/award_video_player_container",
    "com.kuaishou.nebula.commercial_neo:id/video_countdown",
)
SHORT_DRAMA_AD_TEXT = "广告"
SHORT_DRAMA_AD_SKIP_WAIT = 10.0              # 看到广告多少秒后尝试上滑跳过

# ---- 看热门短剧得海量金币（2026-12 真机实测，1080×2340）----
# 入口：任务中心「日常任务」行「看热门短剧得海量金币」+ 右侧「去观看」，
# 行描述形如「看20分钟必得600金币 0 /5」。
# 点击后进入 PhotoDetailActivity 短剧信息流（不是 H5），左上角有一个
# mm:ss 倒计时控件（实测 [94,578][175,619]，胶囊 [51,558][219,639]）：
#   - 倒计时每 5 分钟归零一次，归零后自动重置为 05:00，金币 +150，无弹窗；
#   - 播到「已是最后一集」时倒计时暂停，上滑换一条短剧后继续，且上滑
#     不会重置倒计时；
#   - 任务行 0/5 是「20 分钟一次、每日 5 次」的进度（4 个 5 分钟周期
#     ≈ 20 分钟），完整完成约 100 分钟；
#   - 页面没有现有「看短剧领金币」任务的 text="看短剧" 控件，两者必须
#     按左上角控件区分。
HOT_DRAMA_TASK_TITLE = "看热门短剧得海量金币"
HOT_DRAMA_CLAIM_TEXT = "去观看"
HOT_DRAMA_DEFAULT_TOTAL = 5                  # 行进度默认 X/5
HOT_DRAMA_PROGRESS_RE = r"(\d+)\s*/\s*(\d+)"
HOT_DRAMA_COUNTDOWN_RE = r"(\d{1,2}):(\d{2})"
HOT_DRAMA_LAST_EPISODE_TEXT = "已是最后一集"
# 20 分钟累计完成后，左上角倒计时会变成「已完成」（实测同位置 mm:ss）
HOT_DRAMA_COMPLETED_TEXTS = ("已完成", "已领取")
HOT_DRAMA_WIDGET_X_RATIO = 0.30              # 整个节点必须在屏幕左侧 30%
HOT_DRAMA_WIDGET_Y_RATIO = 0.45              # 且在屏幕上方 45% 内
# 状态栏时钟也是 mm:ss（如「9:32」）；在部分机型上它落在左上角，
# 会被误认成热门短剧倒计时。倒计时/完成判断必须排除系统 UI 节点。
SYSTEM_UI_RID_PREFIX = "com.android.systemui"
HOT_DRAMA_ENTER_TIMEOUT = 20.0               # 点击去观看后等待倒计时出现
HOT_DRAMA_SAMPLE_INTERVAL = 5.0              # 倒计时采样间隔（秒）
# 5 分钟周期的倒计时逐秒变化；实测 10 分钟周期可能一分钟才跳一次，
# 所以普通停帧阈值放宽到 90s，最后一集停帧由「已是最后一集」3s 确认。
HOT_DRAMA_STALL_SECONDS = 90.0
HOT_DRAMA_ENTRY_ATTEMPTS = 3                 # 入口可能先播奖励视频，最多重试几次
HOT_DRAMA_ENTRY_AD_WAIT = 45.0               # 入口奖励视频最多等多久领取完成
HOT_DRAMA_STALL_CONFIRM = 3.0                # 最后一集 + 倒计时 3 秒不动才上滑
HOT_DRAMA_LEFT_CONFIRM = 3                   # 连续 N 次读不到倒计时才认定离开
HOT_DRAMA_MAX_DEAD = 5                       # 连续停帧/恢复失败多少次后结束
HOT_DRAMA_MAX_MINUTES = 0.0                  # 调试用总时长上限；0 = 直到 X/5 满
# 任务行每「看20分钟」+1 次进度。注意金币奖励周期不是固定 5 分钟：
# 实测依次出现过 05:00、05:00、09:56 的重置，不能按「重置次数」算进度，
# 只能累计实际观看时长，最终以任务行 X/5 为准。
HOT_DRAMA_MINUTES_PER_POINT = 20.0
HOT_DRAMA_AD_SKIP_WAIT = 10.0                # 倒计时消失且命中广告时等待秒数

# ---- 连续打卡白拿新款手机（2026-11 真机实测，1080×2340）----
# 入口：任务中心列表任务行 + 右侧按钮。2026-12 起快手把这一行改名为
# 「连续打卡 白拿好礼」（注意中间是半角空格），按钮从「去领取」变成
# 「去打卡」；老版本仍是「连续打卡白拿新款手机」+「去领取」，两者都认。
# 点击进入 H5 打卡活动页（KwaiYodaWebViewActivity，标题
# 「完成365天打卡任务 白拿好礼」）。与任务中心顶部自绘区块不同，这个
# 页面的 H5 文案会进入无障碍树，可以直接按文本定位：
#   - 进度：「今日打卡任务」+「X/Y」；
#   - 子任务行按钮：class=android.widget.Button，待完成时 text 以「去」开头
#     （实测「去签到」），完成后变成「已完成」。
# 组合任务：每日签到 / 看广告 / 看视频等子任务按需逐步补齐；
# 当 X==Y（今日子任务全部完成）时结束任务。
CHECKIN_TASK_TITLE = "连续打卡 白拿好礼"        # 任务中心行标题（2026-12 起）
CHECKIN_TASK_TITLE_ALIASES = ("连续打卡白拿新款手机",)  # 旧版行标题
CHECKIN_CLAIM_TEXT = "去打卡"                   # 行右侧按钮文案（2026-12 起）
CHECKIN_CLAIM_TEXT_ALIASES = ("去领取",)         # 旧版按钮文案
# 入口查找用：新旧两套文案都要试，新版本优先
CHECKIN_TASK_TITLES = (CHECKIN_TASK_TITLE, *CHECKIN_TASK_TITLE_ALIASES)
CHECKIN_CLAIM_TEXTS = (CHECKIN_CLAIM_TEXT, *CHECKIN_CLAIM_TEXT_ALIASES)
CHECKIN_PAGE_HINT = "今日打卡任务"             # 活动页锚点（主）
CHECKIN_PAGE_TITLE_HINT = "完成365天打卡任务"   # 顶部标题（兜底锚点）
CHECKIN_PROGRESS_RE = r"(\d+)\s*/\s*(\d+)"
CHECKIN_BUTTON_CLASS = "android.widget.Button"
CHECKIN_PENDING_PREFIX = "去"                  # 待完成按钮文案前缀
CHECKIN_DONE_TEXT = "已完成"                   # 子任务完成后的按钮文案
CHECKIN_ACTIVITY_HINT = "KwaiYodaWebViewActivity"  # H5 活动页 Activity
CHECKIN_ENTER_TIMEOUT = 15.0                   # 点击去领取后等待活动页渲染
CHECKIN_ENTRY_SCROLLS = 30                     # 任务中心列表很长且懒加载，最多下滑查找多少屏
CHECKIN_ACTION_TIMEOUT = 15.0                  # 点击子任务后等待状态变化
CHECKIN_ROUND_DELAY_MIN = 1.0                  # 两个子任务之间的随机间隔
CHECKIN_ROUND_DELAY_MAX = 3.0
CHECKIN_MAX_ROUNDS = 20                        # 单次运行点击子任务次数上限（安全阀）
CHECKIN_MAX_ATTEMPTS = 2                       # 同一子任务点击仍未完成 → 放弃
CHECKIN_NAV_MAX_ATTEMPTS = 3                   # 需跳转页面的子任务（视频/广告）重试上限

# 打卡子任务行：标题 + 右侧 Button。两个「去观看」靠同一行标题区分；
# 标题里的「（n/m）」是该子任务自己的进度（如观看广告 2/10）。
CHECKIN_SUBTASK_PROGRESS_RE = r"[（(]\s*(\d+)\s*/\s*(\d+)\s*[）)]"
CHECKIN_SUBTASK_TITLE_RE = r"[一-鿿]"  # 标题必须含中文，排除日历数字
CHECKIN_SUBTASK_TAP_Y_RATIO = 0.75   # 点按钮下部中心，避开右上角「快速通」图标
CHECKIN_VIDEO_TITLE_HINT = "观看精彩视频"
CHECKIN_AD_TITLE_HINT = "观看广告"
CHECKIN_AD_DEFAULT_TOTAL = 10        # 行标题读不到 n/m 时的默认广告数
CHECKIN_AD_MAX_ADS = 15              # 单次进入广告子任务的安全上限
CHECKIN_AD_MAX_FAILURES = 3          # 连续多个广告失败后放弃该子任务
CHECKIN_AD_PROGRESS_TIMEOUT = 10.0   # 看完广告回到 H5 后等行内进度增加

# 子任务弹窗（H5 底部抽屉）：「可任选一方式完成任务」+ 底部大按钮。
# 默认选中「1.观看…完成任务」；第二项「跳过今日任务/快速通」会消耗金币，不能点。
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

# 观看精彩视频子任务：原生视频流左上角挂件「倒计时 mm:ss」。
# 倒计时只在视频真正播放时走；视频播完会停在「点击重播」，需要上滑换一个。
CHECKIN_VIDEO_COUNTDOWN_RID = "com.kuaishou.nebula:id/pendant_task_status"
CHECKIN_VIDEO_COUNTDOWN_RE = r"倒计时\s*(\d+):(\d+)"
CHECKIN_VIDEO_REPLAY_HINT = "点击重播"
CHECKIN_VIDEO_ENTER_TIMEOUT = 15.0
CHECKIN_VIDEO_POLL_INTERVAL = 3.0
CHECKIN_VIDEO_STALL_POLLS = 2        # 连续几次读到的倒计时不变就上滑
CHECKIN_VIDEO_MAX_SECONDS = 420.0    # 安全上限（正常 5 分钟 + 缓冲）
CHECKIN_VIDEO_EXTRA_BUFFER = 60.0

# 下载并体验子任务（2026-12 真机实测，1080×2310）：
# 行标题形如「下载并体验元宝」，右侧按钮「去下载」（点击后变「去体验」）。
# 点击行按钮弹出底部抽屉，默认选中「1.下载指定APP并体验」，底部按钮「去下载」；
# 点击后跳到外部应用商店（实测华为应用市场 DisFullDetailActivity），等待 30 秒
# 后用 Device.launch() 拉回快手，仍停留在打卡 H5 且抽屉保持打开。
# 该子任务不会立即标记完成（进度 X/Y 暂不增加），处理完直接跳过做下一个。
CHECKIN_DOWNLOAD_TITLE_PREFIX = "下载并体验"
CHECKIN_DOWNLOAD_WAIT = 30.0          # 跳到外部应用商店后的等待秒数
CHECKIN_DOWNLOAD_LAUNCH_TIMEOUT = 12.0  # 点击去下载后等待离开快手的秒数
CHECKIN_DOWNLOAD_RETURN_TIMEOUT = 15.0  # 拉回快手后等待回到打卡页的秒数

# ---- 看小说领金币（2026-12 真机实测，基础模块 + 组合任务）----
# 入口：任务中心「看小说领金币」+ 右侧「领福利」→ 小说频道。
# 频道页有「最近阅读」「推荐小说」等区块；点一本小说进入阅读页后，
# 任务每 5~10 秒左滑翻一页，并通过无障碍树里的「金币」文案监测进度变化。
#
# 实测页面：
#   - 频道 NovelHomeActivity：最近阅读/推荐小说/book_name；
#   - 正文 ReaderActivityV2：pageTitleTv/pageContentTextView/coin_text；
#   - 推荐小说可能先落在书籍介绍页（tv_intro_text），左滑进入正文。
# 换版本后识别不到时，先
#   python main.py -s <serial> --dump-ui debug/novel/
# 抓一份控件树，再调整本节的 *HINTS / *RIDS / *RE 即可，任务逻辑不用改。
NOVEL_TASK_TITLE = "看小说领金币"
NOVEL_CLAIM_TEXT = "领福利"              # 实测 2026-12（旧版本可能是「去领取」）
NOVEL_CLAIM_TEXTS = ("领福利", "去领取")
NOVEL_ENTRY_SCROLLS = 30                 # 任务中心列表很长，最多下滑查找多少屏
# 小说频道顶部的横向福利卡片，只领取这三类已完成任务。
NOVEL_REWARD_CLAIM_TITLE_RID = \
    "com.kuaishou.nebula.growth_novel_plugin:id/task_item_title"
NOVEL_REWARD_CLAIM_BUTTON_RID = \
    "com.kuaishou.nebula.growth_novel_plugin:id/task_item_button"
NOVEL_REWARD_CLAIM_CARD_RID = \
    "com.kuaishou.nebula.growth_novel_plugin:id/task_item_root"
NOVEL_REWARD_CLAIM_BUTTON_TEXT = "立即领取"
NOVEL_REWARD_CLAIM_TARGETS = (
    ("今日签到", ("今日签到",)),
    ("已看120分钟", ("已看120分钟", "已阅读120分钟")),
    ("边看小说边赚金币", ("边看小说边赚金币",)),
)
# 小说频道锚点（必须够具体，避免把任务中心里的入口行当成小说页）
NOVEL_CHANNEL_HINTS = ("最近阅读", "推荐小说", "小说书城", "猜你喜欢")
NOVEL_CHANNEL_RIDS = (
    "com.kuaishou.nebula.growth_novel_plugin:id/book_name",
    "com.kuaishou.nebula.growth_novel_plugin:id/book_module_title",
)
NOVEL_RECENT_SECTIONS = ("最近阅读",)
NOVEL_RECOMMEND_SECTIONS = ("推荐小说", "猜你喜欢")
NOVEL_SECTION_SKIP_TEXTS = ("更多", "换一换", "查看全部", "全部", "分类",
                            "排行", "书架", "搜索", "最近阅读", "推荐小说",
                            "猜你喜欢", "连载", "完结", "免费", "会员",
                            "最新章节", "排行榜", "完整榜单", "热门榜",
                            "完结榜", "飙升榜", "连载榜", "榜单")
NOVEL_BOOK_NAME_RID = "com.kuaishou.nebula.growth_novel_plugin:id/book_name"
# 频道页里一本书的标题在区块下方的最大距离（占屏高比例）
NOVEL_BOOK_SECTION_MAX_GAP_RATIO = 0.45
NOVEL_CONTINUE_TEXTS = ("继续阅读", "开始阅读", "立即阅读", "免费阅读")
# 阅读页锚点：章节操作按钮比「第N章」更可靠，避免把目录里的章节名当成阅读页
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
# 从「推荐小说」点进去先落在书籍介绍页（同样有上一章/目录工具栏和金币控件，
# 但没有 pageTitleTv/pageContentTextView）。介绍页要左滑才进入正文。
NOVEL_INTRO_RIDS = (
    "com.kuaishou.nebula.growth_novel_plugin:id/tv_intro_text",
    "com.kuaishou.nebula.growth_novel_plugin:id/tv_intro",
)
# 正在阅读的正文/简介内容：判断「任务完成」「金币进度」时必须排除，
# 否则小说正文里出现「已领完」「明天再来」「金币」会被误判成界面提示。
NOVEL_CONTENT_RIDS = (
    "com.kuaishou.nebula.growth_novel_plugin:id/pageContentTextView",
    "com.kuaishou.nebula.growth_novel_plugin:id/tv_intro_text",
)
NOVEL_CHAPTER_RE = r"第\s*[0-9零一二三四五六七八九十百千万两]+\s*[章节]"
NOVEL_ACTIVITY_HINTS = ("NovelHomeActivity", "NovelActivity", "BookActivity",
                        "ReaderActivity", "NovelReaderActivity")
# 金币进度：优先读「已得 3/10 金币」这类分数，其次读紧挨「金币」的数字。
# 实测阅读页左上角 coin_text 文案形如「260金币」，约每 17 秒 +10。
NOVEL_COIN_HINTS = ("金币",)
NOVEL_COIN_FRACTION_RE = r"(\d+)\s*/\s*(\d+)"
NOVEL_COIN_NUMBER_RE = r"(\d+)\s*(?:金币|枚)|金币[^0-9]{0,8}(\d+)"
NOVEL_COIN_MISSING_WARN_PAGES = 10       # 连续读不到金币进度时，每 N 页提示一次
# 任务结束/完成提示。
# 注意频道页顶部有「今日签到 / 明天 / 3天」等签到卡片，领完后可能显示
# 「明日再来」；这不是阅读任务完成，必须排除这些卡片 RID。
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
# 翻页：实测正文页与书籍介绍页都用「左滑」翻下一页/进入正文。
# 注意不能点「下一章」——它一直在页面上，点它会直接跳章。
NOVEL_TURN_BUTTON_TEXTS = ("下一页",)
NOVEL_TURN_SWIPE_X1_RATIO = 0.85
NOVEL_TURN_SWIPE_X2_RATIO = 0.15
NOVEL_TURN_SWIPE_Y_RATIO = 0.55
NOVEL_TURN_SWIPE_DURATION = 0.45
NOVEL_INTRO_ATTEMPTS = 2                 # 介绍页左滑进入正文的最多尝试次数
# 连续 N 次读不到阅读页锚点才认为真的离开了阅读页（转场/加载中不按返回）
NOVEL_LEFT_CONFIRM = 3
# 阅读页广告覆盖层：中途插入的广告会盖住正文中间区域，滑动/翻页被拦截。
# 实测（2026-12）：广告是 pageAdPageView/fl_ad_container 卡片，整张卡片
# 可点击，真正的关闭 X 是卡片右上角 30×30 的匿名 ImageView。
# 因此先找「跳过/关闭广告」文字，再点右上角匿名 X；不能走 surprise
# 候选（会点到整张广告卡片中间，反而打开广告）。都没有时按返回，
# 仍不行再点广告右上角的固定坐标兜底。
NOVEL_AD_SKIP_HINTS = ("跳过广告", "跳过", "关闭广告")
NOVEL_AD_LABEL_HINTS = ("广告", "了解详情", "立即下载", "查看详情", "摇一摇")
NOVEL_AD_CLOSE_TEXTS = ("跳过广告", "关闭广告", "跳过", "关闭", "X", "×")
NOVEL_AD_OVERLAY_CLASSES = ("webview", "videoview", "surfaceview")
# 实测阅读中途广告（2026-12）：ReaderActivityV2 内的原生广告卡片，
# 容器 RID 明确，右上角是一个 30×30 的匿名 ImageView「X」。
NOVEL_AD_RIDS = (
    "com.kuaishou.nebula.growth_novel_plugin:id/pageAdPageView",
    "com.kuaishou.nebula.growth_novel_plugin:id/fl_ad_parent",
    "com.kuaishou.nebula:id/fl_ad_container",
)
NOVEL_AD_MIN_AREA_RATIO = 0.30           # 广告层至少占屏幕 30%
NOVEL_AD_CENTER_RATIO = 0.35             # 广告层需覆盖屏幕中间区域
NOVEL_AD_DISMISS_ATTEMPTS = 3
NOVEL_AD_MAX_FAILURES = 10               # 连续 N 次关不掉广告 → 结束任务
                                         # （广告倒计时常见 15~30s，留足重试时间）
# 找不到跳过/关闭控件时，点广告卡片正下方的空白区域继续翻页（用户实测
# 可以「跳过去」）。必须限制在广告下沿附近，不能点到屏幕最下方的进度
# 跳转条：实测 y≈90% 会直接把阅读进度跳到 51.87%，不是普通翻页。
NOVEL_AD_SKIP_TAP_OFFSET = 40            # 广告卡片下沿再往下多少像素
NOVEL_AD_SKIP_MAX_Y_RATIO = 0.88         # 兜底点击的最高位置（屏高比例）
# 正文内容连续 N 次翻页都没有变化 → 判定翻页被覆盖层拦截（广告可能没有
# 可读的「跳过/关闭」文字），先按广告处理，再按返回恢复。
NOVEL_PAGE_STALL_CONFIRM = 3
NOVEL_AD_DISMISS_WAIT = 1.2
NOVEL_AD_FALLBACK_CLOSE_X_RATIO = 0.95   # 找不到控件时点右上角
NOVEL_AD_FALLBACK_CLOSE_Y_RATIO = 0.06
# 退出阅读时的确认弹窗
NOVEL_EXIT_CONFIRM_HINTS = ("退出阅读", "确定要退出", "退出小说")
NOVEL_EXIT_CONFIRM_BUTTONS = ("确定", "退出", "狠心退出")
# 节奏与安全阀
NOVEL_ENTER_TIMEOUT = 15.0               # 点击去领取后等待小说页
NOVEL_READER_TIMEOUT = 12.0              # 点击一本书后等待阅读页
NOVEL_OPEN_SETTLE = 2.0                  # 点书后等待页面稳定（介绍页/正文页切换）
NOVEL_PAGE_INTERVAL_MIN = 5.0            # 翻页间隔（随机）
NOVEL_PAGE_INTERVAL_MAX = 10.0
NOVEL_MAX_MINUTES = 60.0                 # 累计阅读上限（分钟，0 = 不限）
NOVEL_NO_PROGRESS_PAGES = 22             # 连续 N 页金币无变化 → 换一本
NOVEL_MAX_DEAD_BOOKS = 3                 # 连续 N 次打不开/换不成书 → 结束
NOVEL_MAX_IDLE = 3                       # 连续 N 次不在小说页 → 尝试重进/结束

# ---- 搜索赚金币（2026-12 真机实测，1080×2310 / 1080×2340）----
# 入口：任务中心「日常任务」行「搜索赚金币」+ 右侧「去搜索」，行描述
# 形如「框内搜多得奖励 已完成1/2」。点击后进入 SearchActivity，搜索框里
# 已经预置了本次搜索词；点右上角「搜索」进入结果页，屏幕右侧出现放大镜
# 挂件（pendant_task_status，文案「倒计时 mm:ss」，实测约 15 秒），
# 倒计时结束挂件消失即完成一次；返回任务中心后行进度 +1，每天 2 次。
#
# 结果页一直在播放动效，`adb shell uiautomator dump` 会报
# 「could not get idle state」；Device.dump() 优先走 uiautomator2 的 HTTP
# dump，不受影响，所以倒计时期间仍可正常采样。
SEARCH_TASK_TITLE = "搜索赚金币"
SEARCH_CLAIM_TEXT = "去搜索"          # 入口按钮；完成后变成「已完成」
SEARCH_DONE_TEXT = "已完成"
SEARCH_ACTIVITY_HINT = "SearchActivity"
SEARCH_HISTORY_HINT = "历史搜索"      # 入口页锚点
SEARCH_DISCOVER_HINT = "搜索发现"     # 入口页锚点（历史为空时的兜底）
SEARCH_BUTTON_TEXT = "搜索"
SEARCH_BUTTON_RID = "com.kuaishou.nebula:id/right_tv"
SEARCH_QUERY_RID = "com.kuaishou.nebula:id/search_result_text"  # 结果页顶部
SEARCH_PENDANT_RID = "com.kuaishou.nebula:id/pendant_task_status"
SEARCH_COUNTDOWN_RE = r"(?:倒计时\s*)?(\d{1,2}):(\d{2})"
SEARCH_ENTRY_SCROLLS = 30             # 任务中心列表很长，最多下滑查找多少屏
SEARCH_ENTER_TIMEOUT = 15.0           # 点击去搜索后等待 SearchActivity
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

# ---- 领取宝箱任务 ----
# 宝箱挂件在任务中心右侧。可领取时文案为「点击领176」；部分版本把文案拆成
# 「点击」「领」「176」且节点不可点击。冷却时显示「19:55 领58」。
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
# 新版宝箱挂件是纯图片：文字不进入无障碍树，只能按浮动位置识别。
# 实测 1080x2340：容器 [836,1136][1044,1344]（右上、日常任务区块顶部），
# 内部有一个等大的 ImageView；冷却时截图显示「09:33领115」，但树里没有文本。
CHEST_WIDGET_MIN_X_RATIO = 0.70     # 容器左边缘至少到屏宽 70%
CHEST_WIDGET_MIN_X2_RATIO = 0.90    # 容器右边缘至少到屏宽 90%
CHEST_WIDGET_MIN_Y_RATIO = 0.42     # 容器顶边在屏高 42%~62% 之间
CHEST_WIDGET_MAX_Y_RATIO = 0.62
CHEST_WIDGET_MIN_WIDTH_RATIO = 0.12
CHEST_WIDGET_MAX_WIDTH_RATIO = 0.30
CHEST_WIDGET_MIN_HEIGHT_RATIO = 0.06
CHEST_WIDGET_MAX_HEIGHT_RATIO = 0.16

# 宝箱「看视频领更多」：选择后进入 HomeActivity 视频流，右侧任务挂件
# kem_activity_task_pendant 内的 pendant_task_status 显示「mm:ss」倒计时
# （实测「00:17」），倒计时结束变成「已完成」；点挂件回到任务中心，再次
# 点宝箱时不再出现奖励选择，直接弹「开宝箱奖励已到账」。
CHEST_VIDEO_PENDANT_RID = "com.kuaishou.nebula:id/pendant_task_status"
CHEST_VIDEO_PENDANT_CONTAINER_RID = (
    "com.kuaishou.nebula:id/kem_activity_task_pendant"
)
CHEST_VIDEO_COUNTDOWN_RE = r"(?:倒计时)?(\d{1,2}):(\d{2})"
CHEST_VIDEO_DONE_TEXTS = ("已完成", "已领取")
CHEST_VIDEO_ENTER_TIMEOUT = 15.0    # 选择视频奖励后等待挂件出现
CHEST_VIDEO_SAMPLE_INTERVAL = 2.0   # 倒计时采样间隔
# 连续 N 次采样倒计时不变就上滑，保证视频继续播放、计时继续走
# （真机行为待验证：部分视频停帧后倒计时会暂停）。
CHEST_VIDEO_STALL_POLLS = 3
CHEST_VIDEO_MAX_WAIT = 180.0        # 单个奖励视频的安全上限
CHEST_VIDEO_EXTRA_BUFFER = 60.0     # 首次倒计时之外额外等待的缓冲
CHEST_VIDEO_RETURN_TIMEOUT = 10.0   # 点「已完成」后等待回到任务中心

# ---- 到饭点领饭补（2026-12 真机实测，1080×2340 / 1080×2310）----
# 任务中心入口：日常任务行「到饭点领饭补」，描述「错过饭点也能领，点击立得！」，
# 有可补签时段时右侧按钮为「去补签」（全部处理完可能是「去查看」）。点击后进入
# KwaiYodaWebViewActivity 的 H5 活动页（与打卡页同 Activity，靠页面文案区分）。
# 活动页四个时段：早饭 05:00-09:00、午饭、晚饭、夜宵 21:00-24:00。
#   已过的时段未领显示 android.widget.Button「<时段>待补签」；
#   已补签显示「已补签」/「已领」；
#   未到时段只显示时段名，底部主按钮为可点击倒计时「mm:ss后领<时段>补贴」，
#   不能提前点击；到点后主按钮变为可领取文案。
# 点击「待补签」会打开奖励视频页 AwardVideoPlayActivity（与看广告任务同款），
# 看完广告返回 H5，该时段变为「已补签」，然后继续处理下一个可点时段。
MEAL_TASK_TITLE = "到饭点领饭补"
MEAL_ENTRY_TEXTS = ("去补签", "去领取", "去领", "去看看", "去查看")
MEAL_ACTIVITY_HINT = "KwaiYodaWebViewActivity"
MEAL_PAGE_HINTS = ("补贴", "饭补", "待补签", "已补签")
MEAL_BUTTON_CLASS = "android.widget.Button"
MEAL_SLOT_KEYWORDS = ("早饭", "午饭", "晚饭", "夜宵",
                      "早餐", "午餐", "晚餐", "宵夜")
MEAL_PENDING_HINTS = ("待补签", "待领取", "领取", "去领", "领补贴")
MEAL_DONE_HINTS = ("已补签", "已领取", "已领", "已完成", "已领完")
MEAL_CLAIM_HINT = "补贴"
MEAL_COUNTDOWN_RE = r"\d{1,2}:\d{2}"
MEAL_COUNTDOWN_HINT = "后"
MEAL_POPUP_OK_TEXTS = ("开心收下", "知道了", "好的", "确定", "完成")
MEAL_ENTRY_SCROLLS = 30               # 任务中心列表很长，最多下滑查找多少屏
MEAL_ENTER_TIMEOUT = 15.0             # 点击入口后等待 H5 页面出现
MEAL_CLICK_WAIT = 10.0                # 点击时段按钮后等待广告页/状态变化
MEAL_SLOT_UPDATE_TIMEOUT = 10.0       # 广告结束后等待时段变为已补签
MEAL_POLL_INTERVAL = 0.5
MEAL_MAX_ROUNDS = 8                   # 单次运行点击时段上限（安全阀）
MEAL_MAX_FAILURES = 3                 # 连续 N 次未确认完成 → 结束
MEAL_ROUND_DELAY_MIN = 1.0
MEAL_ROUND_DELAY_MAX = 3.0

# ---- 走路赚金币（2026-12 真机实测，1080×2340 / 1080×2310）----
# 任务中心入口：日常任务行「走路赚金币」，描述「走1步，即可获得奖励」
# （领取后变为「已领取X金币」），右侧按钮「去走路」。点击后进入
# KwaiYodaWebViewActivity 的 H5 活动页（与打卡/饭补同 Activity，靠「今日步数」
# 文案区分）。页面展示今日步数与 1 步/1 千步/3 千步/1 万步里程碑奖励。
# 达到步数里程碑后可点主按钮「领取X金币」（一次性领取已达标的全部奖励），
# 点击后**直接到账**（无广告），按钮变成「再走N步领X金币」，页面提示
# 「已领取X金币」，连续打卡天数 +1；未达到下一里程碑时没有可领按钮。
WALK_TASK_TITLE = "走路赚金币"
WALK_ENTRY_TEXTS = ("去走路", "去领取", "去查看")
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

# ---- 任务中心入口弹窗（2026-12 真机截图：1080x2310）----
# 进入任务中心时可能盖在页面上方的活动弹窗（自绘卡片 + 右上角圆形 X）：
#   限时邀1位好友立得现金 / 今日打卡待完成 / 连续签到14天得5.4元。
# 已知弹窗按「规则表」声明（见 overlays/task_center_popups.py）：
#   - XML 文案锚点优先（需用弹窗独有文案，避免命中背景任务行）；
#   - 无可读文案时用截图标题模板匹配（assets/popups/*.png）；
#   - 通用兜底识别右上角圆形 X；关闭候选链统一复用 CloseButtonOverlay。
# 注意：返回键关闭任务中心弹窗默认禁用（可能直接退出任务中心），
# 只有规则显式 back_safe=True 且前后校验通过才使用。
TASK_CENTER_POPUP_INVITE_HINTS = (
    "限时邀1位好友", "去微信邀请好友",
)
TASK_CENTER_POPUP_CHECKIN_HINTS = (
    "今日打卡待完成", "立即打卡",
)
TASK_CENTER_POPUP_SIGNIN_HINTS = (
    # 背景任务行也会出现「连续签到14天得5.4元」，这里用弹窗独有文案
    "断签将无法得到最终大奖", "明日签到可领",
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
TASK_CENTER_POPUP_MAX_ROUNDS = 5        # 连续关闭弹窗的个数上限（安全阀）
TASK_CENTER_POPUP_VISUAL_MIN_RATIO = 0.025  # 圆形 X 最小边长（占屏宽）
TASK_CENTER_POPUP_VISUAL_MAX_RATIO = 0.12   # 圆形 X 最大边长（占屏宽）
TASK_CENTER_POPUP_VISUAL_SCAN_X = 0.78      # 视觉扫描区域：右侧 22%
TASK_CENTER_POPUP_VISUAL_SCAN_Y = (0.06, 0.30)  # 视觉扫描区域：顶部
TASK_CENTER_POPUP_VISUAL_BRIGHT = (140, 235)   # 圆形底灰度范围
TASK_CENTER_POPUP_VISUAL_SATURATION = 40       # 中性灰容差（max-min）

# ---- 兜底 ----
# 1080x2310 实测的红包挂件 bounds；无障碍取不到时使用
DEFAULT_RED_PACKET_BOX = (60, 459, 210, 609)

__all__ = [name for name in globals() if name.isupper()]
