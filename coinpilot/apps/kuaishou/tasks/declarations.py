# -*- coding: utf-8 -*-
"""快手极速版任务声明：展示信息、参数约束和执行策略。"""
from __future__ import annotations

from ....tasks.declaration import ParamSpec, TaskDeclaration


def _meta(type, label, description, *, minimum=None, maximum=None,
          advanced=False, unit="", widget=""):
    data = {
        "type": type,
        "label": label,
        "description": description,
        "advanced": advanced,
        "unit": unit,
        "widget": widget,
    }
    if minimum is not None:
        data["minimum"] = minimum
    if maximum is not None:
        data["maximum"] = maximum
    return data


_META = {
    "max_videos": _meta(
        "int", "最多视频数",
        "最多处理的视频数量；0 表示按任务完成条件持续执行。",
        minimum=0, unit="个"),
    "sample_interval": _meta(
        "float", "采样间隔", "读取进度或页面状态的间隔时间。",
        minimum=0, advanced=True, unit="秒"),
    "status_check_interval": _meta(
        "float", "状态确认间隔",
        "详情页内每隔多少秒回信息流确认红包控件；0 表示不检查。",
        minimum=0, advanced=True, unit="秒"),
    "status_check_episodes": _meta(
        "int", "状态确认集数",
        "每看多少集回信息流确认一次红包控件；0 表示不检查。",
        minimum=0, advanced=True, unit="集"),
    "epsilon": _meta(
        "float", "进度变化阈值", "进度角度变化小于该值时视为没有进展。",
        minimum=0, advanced=True, unit="度"),
    "max_dead": _meta(
        "int", "连续无进展上限", "连续多少次没有检测到进展后结束或切换下一个。",
        minimum=0, advanced=True, unit="次"),
    "stall_polls": _meta(
        "int", "停滞判定次数", "时间控件连续多少次读取不变判定为异常。",
        minimum=1, advanced=True, unit="次"),
    "recovery_attempts": _meta(
        "int", "异常恢复尝试次数", "单次异常后连续尝试重新进入直播间的最大次数。",
        minimum=1, advanced=True, unit="次"),
    "enter_timeout": _meta(
        "float", "进入页面超时", "点击任务入口后等待进入目标页面的最长秒数。",
        minimum=0, advanced=True, unit="秒"),
    "missing_grace": _meta(
        "float", "控件消失宽限", "时间控件单次未读到时的重读宽限秒数；宽限后仍读不到判定为异常。",
        minimum=0, advanced=True, unit="秒"),
    "max_reentries": _meta(
        "int", "重新进入次数上限",
        "连续没有短剧入口时，回任务中心入口重新进入短剧频道的最大次数。",
        minimum=0, advanced=True, unit="次"),
    "end_threshold": _meta(
        "int", "倒计时结束阈值",
        "倒计时剩余秒数不大于该值时判定本轮接近结束。",
        minimum=0, unit="秒"),
    "end_extra_wait": _meta(
        "float", "结束确认等待",
        "倒计时到达结束阈值后额外等待多少秒再判定本轮完成。",
        minimum=0, advanced=True, unit="秒"),
    "missing_confirm_wait": _meta(
        "float", "控件消失确认等待",
        "读到过倒计时后控件消失时，额外等待多少秒判定本轮完成。",
        minimum=0, advanced=True, unit="秒"),
    "timeout_buffer": _meta(
        "float", "超时缓冲",
        "兜底等待超时在预计直播时长基础上额外增加的秒数。",
        minimum=0, advanced=True, unit="秒"),
    "default_seconds": _meta(
        "int", "默认直播时长",
        "无法从任务标题提取秒数时使用的默认直播时长。",
        minimum=1, unit="秒"),
    "exit_timeout": _meta(
        "float", "退出直播间超时",
        "退出直播间时等待离开页面的最长秒数。",
        minimum=0, advanced=True, unit="秒"),
    "round_settle": _meta(
        "float", "轮间等待",
        "退出直播间后到下一轮开始前的等待秒数。",
        minimum=0, advanced=True, unit="秒"),
    "max_watch_per_video": _meta(
        "float", "单视频最长观看", "单个视频最长观看时间。",
        minimum=0, advanced=True, unit="秒"),
    "like_prob": _meta(
        "float", "点赞概率", "随机点赞的概率，0 表示关闭。",
        minimum=0, maximum=1, advanced=True),
    "comment_prob": _meta(
        "float", "评论概率", "随机评论的概率，0 表示关闭。",
        minimum=0, maximum=1, advanced=True),
    "favorite_prob": _meta(
        "float", "收藏概率", "随机收藏的概率，0 表示关闭。",
        minimum=0, maximum=1, advanced=True),
    "swipe_delay_min": _meta(
        "float", "最短上滑等待", "上滑切换下一条前的最短等待时间。",
        minimum=0, advanced=True, unit="秒"),
    "swipe_delay_max": _meta(
        "float", "最长上滑等待", "上滑切换下一条前的最长等待时间。",
        minimum=0, advanced=True, unit="秒"),
    "max_wait": _meta(
        "float", "单次广告最长等待", "单条广告最多等待的时间。",
        minimum=0, advanced=True, unit="秒"),
    "max_rounds": _meta(
        "int", "最大轮数", "最多执行多少轮；0 表示按任务完成条件持续执行。",
        minimum=0, unit="轮"),
    "max_failures": _meta(
        "int", "最大失败次数", "连续失败达到该次数后结束任务。",
        minimum=0, advanced=True, unit="次"),
    "probe_timeout": _meta(
        "float", "广告探测超时", "进入广告页后等待有效倒计时文案的时间。",
        minimum=0, advanced=True, unit="秒"),
    "probe_interval": _meta(
        "float", "广告探测间隔", "探测广告倒计时文案的间隔时间。",
        minimum=0, advanced=True, unit="秒"),
    "back_delay_min": _meta(
        "float", "返回前最短等待", "领取后返回任务中心前的最短等待时间。",
        minimum=0, advanced=True, unit="秒"),
    "back_delay_max": _meta(
        "float", "返回前最长等待", "领取后返回任务中心前的最长等待时间。",
        minimum=0, advanced=True, unit="秒"),
    "round_delay_min": _meta(
        "float", "轮间最短等待", "两轮任务之间的最短等待时间。",
        minimum=0, advanced=True, unit="秒"),
    "round_delay_max": _meta(
        "float", "轮间最长等待", "两轮任务之间的最长等待时间。",
        minimum=0, advanced=True, unit="秒"),
    "live_wait": _meta(
        "float", "直播广告等待", "直播形式广告无倒计时时的等待时间。",
        minimum=0, advanced=True, unit="秒"),
    "min_reward_coins": _meta(
        "int", "最低奖励金币", "广告奖励低于该值时结束当前广告组。",
        minimum=0, unit="金币"),
    "max_minutes": _meta(
        "float", "单次阅读上限", "本次阅读目标超过该分钟数时只读这么多；0 表示不限制。",
        minimum=0, unit="分钟"),
    "target_minutes": _meta(
        "float", "每日阅读目标", "服务端已读分钟达到该值即视为今日阅读完成。",
        minimum=1, unit="分钟"),
    "fallback_minutes": _meta(
        "float", "兜底阅读时长",
        "读不到服务端阅读进度时按该分钟数阅读一轮；仍读不到则结束；0 表示不限制。",
        minimum=0, advanced=True, unit="分钟"),
    "goal_buffer_minutes": _meta(
        "float", "阅读目标缓冲",
        "目标分钟之外的额外缓冲分钟数，未读满目标时按 目标-已读+缓冲 阅读。",
        minimum=0, advanced=True, unit="分钟"),
    "max_episodes": _meta(
        "int", "最多集数", "最多观看多少集；0 表示不按集数限制。",
        minimum=0, advanced=True, unit="集"),
    "max_dramas": _meta(
        "int", "最多短剧数", "最多切换多少部短剧；0 表示不限制。",
        minimum=0, advanced=True, unit="部"),
    "episode_seconds_min": _meta(
        "float", "每集最短观看", "每集至少观看的时间。",
        minimum=0, advanced=True, unit="秒"),
    "episode_seconds_max": _meta(
        "float", "每集最长观看", "每集最多观看的时间。",
        minimum=0, advanced=True, unit="秒"),
    "rotate_minutes_min": _meta(
        "float", "最短换剧时间", "同一部短剧至少观看的时间。",
        minimum=0, advanced=True, unit="分钟"),
    "rotate_minutes_max": _meta(
        "float", "最长换剧时间", "同一部短剧最多观看的时间。",
        minimum=0, advanced=True, unit="分钟"),
    "ad_skip_wait": _meta(
        "float", "广告跳过等待", "遇到广告时等待多久再尝试跳过。",
        minimum=0, advanced=True, unit="秒"),
    "max_points": _meta(
        "int", "最多进度点数", "调试用：最多完成多少次进度点；0 表示不限制。",
        minimum=0, advanced=True, unit="次"),
    "stall_seconds": _meta(
        "float", "进度停滞时间", "倒计时或进度长时间不变时判定为停滞。",
        minimum=0, advanced=True, unit="秒"),
    "entry_scrolls": _meta(
        "int", "入口滑动次数", "查找任务入口时最多上滑多少次。",
        minimum=0, advanced=True, unit="次"),
    "entry_attempts": _meta(
        "int", "入口尝试次数", "尝试进入任务入口的最大次数。",
        minimum=1, advanced=True, unit="次"),
    "minutes_per_point": _meta(
        "float", "每点所需分钟", "每累计多少分钟观看时长增加一个任务进度。",
        minimum=0, advanced=True, unit="分钟"),
    "action_timeout": _meta(
        "float", "操作超时", "等待单个页面操作完成的最长时间。",
        minimum=0, advanced=True, unit="秒"),
    "max_attempts": _meta(
        "int", "最大尝试次数", "单个动作最多尝试的次数。",
        minimum=1, advanced=True, unit="次"),
    "nav_max_attempts": _meta(
        "int", "导航尝试次数", "页面跳转或返回的最大尝试次数。",
        minimum=1, advanced=True, unit="次"),
    "ad_max_ads": _meta(
        "int", "最多广告数", "子任务中最多观看的广告数量。",
        minimum=0, advanced=True, unit="个"),
    "ad_max_failures": _meta(
        "int", "广告最大失败次数", "广告连续失败多少次后结束。",
        minimum=0, advanced=True, unit="次"),
    "max_ad_failures": _meta(
        "int", "广告最大失败次数", "广告连续失败多少次后结束。",
        minimum=0, advanced=True, unit="次"),
    "ad_progress_timeout": _meta(
        "float", "广告进度超时", "等待广告进度变化的最长时间。",
        minimum=0, advanced=True, unit="秒"),
    "video_poll_interval": _meta(
        "float", "视频进度轮询间隔", "轮询视频进度的时间间隔。",
        minimum=0, advanced=True, unit="秒"),
    "video_stall_polls": _meta(
        "int", "视频停滞轮询次数", "连续多少次轮询无变化视为停滞。",
        minimum=0, advanced=True, unit="次"),
    "video_max_seconds": _meta(
        "float", "视频最长观看", "子任务中单个视频的固定最长观看时间；0 表示不限制。",
        minimum=0, advanced=True, unit="秒"),
    "video_default_seconds": _meta(
        "float", "看视频兜底时长",
        "读不到任务行「已观看X分钟/Y分钟」进度时，按该秒数估算还需观看的时长。",
        minimum=0, unit="秒"),
    "video_per_entry_seconds": _meta(
        "float", "单次观看时长",
        "单次进入视频页最多等待的观看秒数；0 表示按剩余时长。",
        minimum=0, unit="秒"),
    "video_extra_buffer": _meta(
        "float", "单次观看缓冲",
        "单次观看在计划时长之外额外等待的缓冲秒数。",
        minimum=0, advanced=True, unit="秒"),
    "video_max_wait": _meta(
        "float", "单次最大等待",
        "单次进入视频页的绝对等待上限（秒）。",
        minimum=0, advanced=True, unit="秒"),
    "video_swipe_min": _meta(
        "float", "无倒计时上滑下限",
        "读不到视频倒计时时，两次上滑换视频之间的随机等待下限（秒）。",
        minimum=0, unit="秒"),
    "video_swipe_max": _meta(
        "float", "无倒计时上滑上限",
        "读不到视频倒计时时，两次上滑换视频之间的随机等待上限（秒）。",
        minimum=0, unit="秒"),
    "download_wait": _meta(
        "float", "下载等待时间", "跳转到应用商店后等待多久再拉回快手。",
        minimum=0, advanced=True, unit="秒"),
    "launch_timeout": _meta(
        "float", "跳转等待", "点击任务入口后等待跳转到外部应用的时间。",
        minimum=0, advanced=True, unit="秒"),
    "fallback_seconds": _meta(
        "float", "兜底等待", "读不到外部应用倒计时时的兜底等待时间。",
        minimum=0, unit="秒"),
    "stay_seconds_min": _meta(
        "float", "最短停留时间", "跳转到外部应用后最短停留多少秒再拉回快手。",
        minimum=0, unit="秒"),
    "stay_seconds_max": _meta(
        "float", "最长停留时间", "跳转到外部应用后最长停留多少秒再拉回快手。",
        minimum=0, unit="秒"),
    "max_pages": _meta(
        "int", "最多页数", "最多翻阅多少页；0 表示不限制。",
        minimum=0, advanced=True, unit="页"),
    "max_books": _meta(
        "int", "最多书籍数", "最多切换多少本书；0 表示不限制。",
        minimum=0, advanced=True, unit="本"),
    "page_interval_min": _meta(
        "float", "翻页最短间隔", "相邻两次翻页之间的最短等待时间。",
        minimum=0, advanced=True, unit="秒"),
    "page_interval_max": _meta(
        "float", "翻页最长间隔", "相邻两次翻页之间的最长等待时间。",
        minimum=0, advanced=True, unit="秒"),
    "max_idle": _meta(
        "int", "最大空闲次数", "连续多少次检查没有可执行动作后结束。",
        minimum=0, advanced=True, unit="次"),
    "swipe_interval": _meta(
        "float", "浏览上滑间隔", "搜索结果页连续上滑浏览的间隔时间。",
        minimum=0, advanced=True, unit="秒"),
    "click_wait": _meta(
        "float", "点击后等待", "点击时段后等待页面响应的时间。",
        minimum=0, advanced=True, unit="秒"),
    "poll_interval": _meta(
        "float", "轮询间隔", "等待页面或任务行状态更新的轮询间隔。",
        minimum=0, advanced=True, unit="秒"),
    "state_retries": _meta(
        "int", "状态重试次数", "任务行状态无法识别时重抓快照的次数。",
        minimum=0, advanced=True, unit="次"),
    "slot_update_timeout": _meta(
        "float", "时段状态超时", "等待时段按钮状态更新的最长时间。",
        minimum=0, advanced=True, unit="秒"),
    "signup_next": _meta(
        "bool", "报名下一期", "今日打卡完成后是否报名下一期（选最高档位投币）。"),
    "max_bet_coins": _meta(
        "int", "投币金额上限",
        "报名下期单次投币上限；0 表示不限制，直接选择页面最高档位。",
        minimum=0, unit="金币"),
    "min_bet_coins": _meta(
        "int", "投币金额下限",
        "报名下期最低可投档位；默认 20 万，页面没有不低于该金额的档位时跳过投币（不降级投小额）；0 表示不设下限。",
        minimum=0, unit="金币"),
    "require_balance_enough": _meta(
        "bool", "余额不足跳过投币",
        "投币前检查未提现金币余额，不足目标档位时跳过投币（防止扣账户现金）。"),
    "handle_milestones": _meta(
        "bool", "领取累计里程碑", "是否尝试领取「累计参与额外得金币」里程碑奖励。"),
    "targets": _meta(
        "string", "设备好友配置",
        "每台设备需要助力/分享的好友，格式：设备标识=好友1,好友2;设备标识=好友3"
        "（例如 43.122=兔子201;43.1=兔子202）。",
        widget="device_targets"),
    "keyword": _meta(
        "string", "搜索关键字",
        "在朋友消息搜索中输入的聊天记录关键字。"),
    "card_title_keyword": _meta(
        "string", "卡片标题关键字",
        "聊天页中用于定位抽奖卡片的标题关键字。"),
    "max_assist_passes": _meta(
        "int", "助力轮次",
        "分享前后各执行一轮助力，兼容多台设备并发；默认 2。",
        minimum=1, unit="轮"),
    "max_draws": _meta(
        "int", "最多抽奖次数",
        "单次运行最多抽奖次数（安全阀）。",
        minimum=1, unit="次"),
}


def P(name, default, **overrides):
    meta = dict(_META[name])
    meta.update(overrides)
    return ParamSpec(name=name, default=default, **meta)


TASK_DECLARATIONS = {
    "watch-video": TaskDeclaration(
        key="watch-video",
        label="看视频任务",
        description="在首页视频流连续观看视频并跟踪金币进度，按任务进度或配置上限结束。",
        resume_policy="checkpoint",
        params=(
            P("max_videos", 0),
            P("sample_interval", 5.0),
            P("epsilon", 1.0),
            P("max_dead", 5),
            P("max_watch_per_video", 120.0),
            P("like_prob", 0.3),
            P("comment_prob", 0.05),
            P("favorite_prob", 0.15),
            P("swipe_delay_min", 1.0),
            P("swipe_delay_max", 5.0),
        ),
    ),
    "watch-ad": TaskDeclaration(
        key="watch-ad",
        label="看广告得金币",
        description="进入任务中心「看广告得金币」，观看奖励视频并在完成后领取，按轮数或失败上限结束。",
        resume_policy="auto",
        estimate_minutes=(5, 30),
        params=(
            P("sample_interval", 5.0),
            P("max_wait", 180.0),
            P("max_rounds", 0),
            P("max_failures", 5),
            P("probe_timeout", 10.0),
            P("probe_interval", 1.0),
            P("back_delay_min", 1.0),
            P("back_delay_max", 5.0),
            P("round_delay_min", 1.0),
            P("round_delay_max", 4.0),
            P("live_wait", 30.0),
            P("min_reward_coins", 50),
        ),
    ),
    "watch-ad-video": TaskDeclaration(
        key="watch-ad-video",
        label="刷广告视频赚金币",
        description="进入「刷广告视频赚金币」活动页，连续观看广告视频并跟踪进度环和完成计数。",
        resume_policy="auto",
        estimate_minutes=(5, 60),
        params=(
            P("max_videos", 0),
            P("sample_interval", 5.0),
            P("epsilon", 1.0),
            P("max_dead", 5),
            P("max_watch_per_video", 120.0),
            P("like_prob", 0.3),
            P("comment_prob", 0.05),
            P("favorite_prob", 0.15),
            P("swipe_delay_min", 1.0),
            P("swipe_delay_max", 5.0),
        ),
    ),
    "watch-continuous-ad": TaskDeclaration(
        key="watch-continuous-ad",
        label="连续刷广告得金币",
        description="进入「连续刷广告得金币」，跟随底部倒计时观看并上滑下一条。",
        resume_policy="auto",
        estimate_minutes=(5, 60),
        params=(
            P("max_videos", 0),
            P("swipe_delay_min", 1.0),
            P("swipe_delay_max", 5.0),
        ),
    ),
    "watch-short-drama": TaskDeclaration(
        key="watch-short-drama",
        label="看短剧领金币",
        description="进入短剧频道观看短剧，按集上滑并在观看一段时间后换剧，直到任务完成。",
        resume_policy="auto",
        params=(
            P("max_minutes", 0.0),
            P("max_episodes", 0),
            P("max_dramas", 0),
            P("sample_interval", 5.0),
            P("max_dead", 5),
            P("max_reentries", 2),
            P("episode_seconds_min", 30.0,
              label="每集最短观看", description="每集至少观看的时间。"),
            P("episode_seconds_max", 45.0,
              label="每集最长观看", description="每集最多观看的时间。"),
            P("rotate_minutes_min", 30.0,
              label="最短换剧时间", description="同一部短剧至少观看的时间。"),
            P("rotate_minutes_max", 40.0,
              label="最长换剧时间", description="同一部短剧最多观看的时间。"),
            P("ad_skip_wait", 10.0),
            P("entry_scrolls", 30),
            P("swipe_delay_min", 1.0),
            P("swipe_delay_max", 5.0),
            P("status_check_interval", 180.0),
            P("status_check_episodes", 5),
        ),
    ),
    "watch-hot-drama": TaskDeclaration(
        key="watch-hot-drama",
        label="看热门短剧得海量金币",
        description="观看热门短剧累计有效观看时长，按每轮所需时间逐步完成任务进度。",
        resume_policy="auto",
        estimate_minutes=(100, 110),
        params=(
            P("max_minutes", 0.0),
            P("max_points", 0),
            P("sample_interval", 5.0),
            P("stall_seconds", 90.0),
            P("max_dead", 5),
            P("entry_scrolls", 30),
            P("entry_attempts", 3),
            P("minutes_per_point", 20.0),
            P("ad_skip_wait", 10.0),
        ),
    ),
    "watch-live": TaskDeclaration(
        key="watch-live",
        label="观看直播赚海量金币",
        description="精确匹配标题进入直播间，每 30 秒读取一次任务挂件倒计时直到「已完成」；"
                    "时间控件消失或连续 3 次不变时退出直播间并重新进入。",
        resume_policy="auto",
        estimate_minutes=(15, 20),
        params=(
            P("sample_interval", 30.0,
              label="挂件读取间隔", description="读取直播间时间控件（倒计时/已完成）的间隔秒数。"),
            P("stall_polls", 3),
            P("max_reentries", 0,
              label="异常重进总上限",
              description="整场任务因异常重新进入直播间的总次数上限；0 表示不限制。",
              minimum=0, advanced=True, unit="次"),
            P("max_minutes", 0.0),
            P("entry_scrolls", 30),
            P("enter_timeout", 12.0),
            P("recovery_attempts", 5),
            P("missing_grace", 10.0,
              label="挂件挂载宽限",
              description="刚进入直播间尚未读到倒计时时，等待时间控件挂载的宽限秒数；读到倒计时后再消失会立即退出重进。",
              minimum=0, advanced=True, unit="秒"),
        ),
    ),
    "watch-live-90s": TaskDeclaration(
        key="watch-live-90s",
        label="看直播90秒",
        description="任务中心「看直播90秒」行点击「看精彩直播领金币」进入直播间，"
                    "每 5 秒读取挂件倒计时，剩余 ≤5 秒后再等 3 秒判定本轮完成并退出直播间；"
                    "默认最多执行 3 轮。",
        resume_policy="auto",
        estimate_minutes=(2, 8),
        params=(
            P("max_rounds", 3,
              label="最大轮数",
              description="最多执行多少轮；0 表示直到任务行完成或入口消失。",
              minimum=0, unit="轮"),
            P("sample_interval", 5.0,
              label="倒计时读取间隔",
              description="读取直播间挂件倒计时的间隔秒数。",
              minimum=0, unit="秒"),
            P("end_threshold", 5,
              label="倒计时结束阈值",
              description="倒计时剩余秒数不大于该值时判定本轮接近结束。",
              minimum=0, unit="秒"),
            P("end_extra_wait", 3.0,
              label="结束确认等待",
              description="倒计时到达结束阈值后额外等待多少秒再判定本轮完成。",
              minimum=0, advanced=True, unit="秒"),
            P("missing_confirm_wait", 2.0,
              label="控件消失确认等待",
              description="读到过倒计时后控件消失时，额外等待多少秒判定本轮完成。",
              minimum=0, advanced=True, unit="秒"),
            P("timeout_buffer", 30.0,
              label="超时缓冲",
              description="兜底等待超时在预计直播时长基础上额外增加的秒数。",
              minimum=0, advanced=True, unit="秒"),
            P("default_seconds", 90,
              label="默认直播时长",
              description="无法从任务标题提取秒数时使用的默认直播时长。",
              minimum=1, unit="秒"),
            P("entry_scrolls", 15),
            P("enter_timeout", 12.0),
            P("exit_timeout", 3.0),
            P("round_settle", 1.5),
        ),
    ),
    "checkin-phone": TaskDeclaration(
        key="checkin-phone",
        label="连续打卡白拿好礼",
        description="进入连续打卡活动，完成今日打卡中的签到、观看视频和广告子任务。",
        resume_policy="auto",
        estimate_minutes=(10, 30),
        params=(
            P("max_rounds", 20),
            P("action_timeout", 15.0),
            P("max_attempts", 2),
            P("nav_max_attempts", 3),
            P("ad_max_ads", 15),
            P("ad_max_failures", 3),
            P("ad_progress_timeout", 10.0),
            P("video_poll_interval", 3.0),
            P("video_stall_polls", 2),
            P("video_max_seconds", 0.0),
            P("download_wait", 30.0),
            P("round_delay_min", 1.0),
            P("round_delay_max", 3.0),
        ),
    ),
    "gold-challenge": TaskDeclaration(
        key="gold-challenge",
        label="金币大挑战",
        description="进入金币大挑战，根据活动页识别报名、每日任务子任务（看视频打卡/"
                    "看1个广告/打卡任务）或领奖阶段并执行对应操作。",
        resume_policy="checkpoint",
        estimate_minutes=(1, 5),
        params=(
            P("video_default_seconds", 120.0),
            P("video_per_entry_seconds", 60.0),
            P("video_extra_buffer", 30.0),
            P("video_max_wait", 360.0),
            P("video_swipe_min", 20.0),
            P("video_swipe_max", 30.0),
            P("video_stall_polls", 3),
        ),
    ),
    "watch-novel": TaskDeclaration(
        key="watch-novel",
        label="看小说领金币",
        description="进入小说频道读取卡片上的服务端已读分钟，未读满 120 分钟就补"
                    "剩余+缓冲继续阅读，读满后横向滑动三张福利卡片领取奖励直到都领完。",
        resume_policy="auto",
        estimate_minutes=(60, 70),
        params=(
            P("max_minutes", 0.0),
            P("max_pages", 0),
            P("max_books", 0),
            P("page_interval_min", 5.0),
            P("page_interval_max", 10.0),
            P("max_ad_failures", 10),
            P("entry_scrolls", 30),
            P("max_idle", 3),
            P("fallback_minutes", 120.0),
            P("goal_buffer_minutes", 3.0),
            P("target_minutes", 120),
        ),
    ),
    "search-coin": TaskDeclaration(
        key="search-coin",
        label="搜索赚金币",
        description="完成搜索赚金币任务，搜索预置词并浏览结果直到完成当日次数。",
        resume_policy="auto",
        estimate_minutes=(3, 10),
        params=(
            P("max_rounds", 6),
            P("max_failures", 3),
            P("entry_scrolls", 30),
            P("swipe_interval", 3.0),
            P("round_delay_min", 1.0),
            P("round_delay_max", 3.0),
        ),
    ),
    "claim-chest": TaskDeclaration(
        key="claim-chest",
        label="领取宝箱",
        description="领取视频宝箱，跟随挂件倒计时观看奖励视频并回到任务中心继续领箱。",
        resume_policy="always",
        estimate_minutes=(5, 30),
        params=(),
    ),
    "meal-subsidy": TaskDeclaration(
        key="meal-subsidy",
        label="到饭点领饭补",
        description="进入饭补活动页，依次领取当前可补签或可领时段的补贴并观看奖励广告。",
        resume_policy="auto",
        estimate_minutes=(5, 20),
        params=(
            P("max_rounds", 8),
            P("max_failures", 3),
            P("entry_scrolls", 30),
            P("click_wait", 10.0),
            P("slot_update_timeout", 10.0),
            P("round_delay_min", 1.0),
            P("round_delay_max", 3.0),
        ),
    ),
    "walk-coin": TaskDeclaration(
        key="walk-coin",
        label="走路赚金币",
        description="进入走路赚金币活动页，按今日步数里程碑领取可直接到账的金币。",
        resume_policy="auto",
        estimate_minutes=(1, 5),
        params=(
            P("max_rounds", 5),
            P("max_failures", 3),
            P("entry_scrolls", 30),
            P("action_timeout", 10.0),
            P("round_delay_min", 1.0),
            P("round_delay_max", 3.0),
        ),
    ),
    "continuous-signin": TaskDeclaration(
        key="continuous-signin",
        label="连续签到X天得X元",
        description="在任务中心按标题格式与右侧按钮识别连续签到任务行：待签到点击标题完成，"
                    "「去看视频」则观看视频后回任务中心确认签到完成。",
        resume_policy="auto",
        estimate_minutes=(1, 3),
        params=(
            P("entry_scrolls", 30),
            P("action_timeout", 10.0),
            P("max_attempts", 2),
            P("poll_interval", 0.5),
            P("state_retries", 2),
        ),
    ),
    "open-xifan": TaskDeclaration(
        key="open-xifan",
        label="打开喜番看剧1分钟",
        description="进入任务中心「打开喜番看剧1分钟」，点击「去看剧」跳转喜番短剧，"
                    "等待外部应用倒计时结束后拉回快手；读不到倒计时时兜底等待"
                    " 90 秒后拉回并校验任务完成。",
        resume_policy="auto",
        estimate_minutes=(1, 3),
        params=(
            P("entry_scrolls", 30),
            P("launch_timeout", 12.0),
            P("fallback_seconds", 90.0),
            P("sample_interval", 2.0),
            P("action_timeout", 10.0),
            P("poll_interval", 0.5),
        ),
    ),
    "open-app-8s": TaskDeclaration(
        key="open-app-8s",
        label="打开xx8秒必得金币",
        description="任务中心查找「打开xx8秒必得金币」任务行（xx 可为京东、美团、千问等），"
                    "点击跳转外部应用后停留 9~10 秒凑足任务时长，再拉回快手任务中心"
                    "继续滑动查找下一条待执行行，直到没有待执行行。",
        resume_policy="auto",
        estimate_minutes=(1, 8),
        params=(
            P("max_rounds", 10,
              label="最大轮数",
              description="最多执行多少轮；0 表示直到找不到待执行任务行。",
              minimum=0, unit="轮"),
            P("entry_scrolls", 30),
            P("launch_timeout", 12.0),
            P("stay_seconds_min", 9.0,
              label="最短停留时间",
              description="跳转到外部应用后最短停留多少秒再拉回快手。",
              minimum=0, unit="秒"),
            P("stay_seconds_max", 10.0,
              label="最长停留时间",
              description="跳转到外部应用后最长停留多少秒再拉回快手。",
              minimum=0, unit="秒"),
            P("round_settle", 1.0),
        ),
    ),
    "coin-split": TaskDeclaration(
        key="coin-split",
        label="投币瓜分百亿金币",
        description="精确匹配入口进入投币瓜分活动，关闭上一期收益弹窗后完成今日签到，"
                    "并在报名下一期时选择最高金额档位投币（余额不足自动跳过）。",
        resume_policy="auto",
        estimate_minutes=(1, 3),
        params=(
            P("signup_next", True),
            P("max_bet_coins", 0),
            P("min_bet_coins", 200000),
            P("require_balance_enough", True),
            P("handle_milestones", True),
            P("entry_scrolls", 30),
            P("action_timeout", 12.0),
            P("poll_interval", 1.0),
        ),
    ),
    "lucky-draw": TaskDeclaration(
        key="lucky-draw",
        label="天天抽大奖",
        description="从朋友消息搜索进入好友的今日抽奖卡片完成助力，"
                    "活动页为「抽奖800金币/次」时通过私信好友获取抽奖机会，"
                    "中心显示「抽奖可抽N次」时点击抽奖；至少获奖一次即完成。",
        resume_policy="checkpoint",
        estimate_minutes=(2, 10),
        params=(
            P("targets", ""),
            P("keyword", "抽大奖"),
            P("card_title_keyword", "抽大奖"),
            P("max_assist_passes", 2),
            P("max_draws", 20),
            P("enter_timeout", 15.0),
            P("action_timeout", 12.0),
            P("poll_interval", 0.5),
        ),
    ),
    "coin-balance": TaskDeclaration(
        key="coin-balance",
        label="读取金币余额",
        description="读取当前账户金币余额快照，供收益统计使用。",
        resume_policy="always",
        estimate_minutes=(0, 1),
        params=(),
    ),
}
