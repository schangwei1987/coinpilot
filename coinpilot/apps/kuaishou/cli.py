# -*- coding: utf-8 -*-
"""快手任务的命令行参数。"""
import argparse

from . import spec as config


# Constructor parameter names mapped to argparse namespace attributes.
TASK_PARAM_CLI: dict[str, dict[str, str]] = {
    "watch-video": {
        "max_videos": "max_videos",
        "sample_interval": "sample_interval",
        "epsilon": "epsilon",
        "max_dead": "max_dead",
        "max_watch_per_video": "max_watch",
        "like_prob": "like_prob",
        "comment_prob": "comment_prob",
        "favorite_prob": "favorite_prob",
        "swipe_delay_min": "swipe_delay_min",
        "swipe_delay_max": "swipe_delay_max",
    },
    "watch-ad": {
        "sample_interval": "ad_interval",
        "max_wait": "ad_max_wait",
        "max_rounds": "max_ads",
        "max_failures": "ad_max_failures",
        "min_reward_coins": "ad_min_reward_coins",
        "probe_timeout": "ad_probe_timeout",
        "probe_interval": "ad_probe_interval",
        "back_delay_min": "ad_back_delay_min",
        "back_delay_max": "ad_back_delay_max",
        "live_wait": "ad_live_wait",
    },
    "watch-ad-video": {
        "max_videos": "max_ad_videos",
        "sample_interval": "sample_interval",
        "epsilon": "epsilon",
        "max_dead": "max_dead",
        "max_watch_per_video": "max_watch",
        "like_prob": "like_prob",
        "comment_prob": "comment_prob",
        "favorite_prob": "favorite_prob",
        "swipe_delay_min": "swipe_delay_min",
        "swipe_delay_max": "swipe_delay_max",
    },
    "watch-continuous-ad": {
        "max_videos": "max_ad_videos",
        "swipe_delay_min": "swipe_delay_min",
        "swipe_delay_max": "swipe_delay_max",
    },
    "watch-short-drama": {
        "max_minutes": "short_drama_minutes",
        "max_episodes": "max_episodes",
        "max_dramas": "max_dramas",
        "sample_interval": "drama_interval",
        "max_dead": "drama_max_dead",
        "max_reentries": "drama_max_reentries",
        "episode_seconds_min": "drama_episode_min",
        "episode_seconds_max": "drama_episode_max",
        "rotate_minutes_min": "drama_rotate_min",
        "rotate_minutes_max": "drama_rotate_max",
        "swipe_delay_min": "swipe_delay_min",
        "swipe_delay_max": "swipe_delay_max",
    },
    "watch-hot-drama": {
        "max_minutes": "hot_drama_minutes",
        "max_points": "max_hot_points",
        "sample_interval": "hot_drama_interval",
        "stall_seconds": "hot_drama_stall",
        "max_dead": "hot_drama_max_dead",
        "minutes_per_point": "hot_drama_per_point",
    },
    "watch-live": {
        "sample_interval": "live_sample_interval",
        "stall_polls": "live_stall_polls",
        "max_reentries": "live_max_reentries",
        "max_minutes": "live_max_minutes",
        "entry_scrolls": "live_entry_scrolls",
        "enter_timeout": "live_enter_timeout",
        "recovery_attempts": "live_recovery_attempts",
        "missing_grace": "live_missing_grace",
    },
    "watch-live-90s": {
        "max_rounds": "live90_max_rounds",
        "sample_interval": "live90_sample_interval",
        "end_threshold": "live90_end_threshold",
        "end_extra_wait": "live90_end_extra_wait",
        "missing_confirm_wait": "live90_missing_confirm_wait",
        "timeout_buffer": "live90_timeout_buffer",
        "default_seconds": "live90_default_seconds",
        "entry_scrolls": "live90_entry_scrolls",
        "enter_timeout": "live90_enter_timeout",
        "exit_timeout": "live90_exit_timeout",
        "round_settle": "live90_round_settle",
    },
    "checkin-phone": {
        "max_rounds": "max_checkin",
    },
    "watch-novel": {
        "max_minutes": "novel_minutes",
        "max_pages": "max_novel_pages",
        "max_books": "max_novel_books",
        "page_interval_min": "novel_page_interval_min",
        "page_interval_max": "novel_page_interval_max",
    },
    "search-coin": {},
    "claim-chest": {},
    "gold-challenge": {},
    "coin-split": {
        "signup_next": "coin_split_signup_next",
        "max_bet_coins": "coin_split_max_bet_coins",
        "min_bet_coins": "coin_split_min_bet_coins",
        "require_balance_enough": "coin_split_require_balance_enough",
        "handle_milestones": "coin_split_handle_milestones",
    },
    "meal-subsidy": {},
    "lucky-draw": {
        "targets": "lucky_draw_targets",
        "keyword": "lucky_draw_keyword",
        "card_title_keyword": "lucky_draw_card_title_keyword",
        "max_assist_passes": "lucky_draw_max_assist_passes",
        "max_draws": "lucky_draw_max_draws",
        "enter_timeout": "lucky_draw_enter_timeout",
        "action_timeout": "lucky_draw_action_timeout",
        "poll_interval": "lucky_draw_poll_interval",
    },
    "walk-coin": {},
    "continuous-signin": {},
    "open-xifan": {
        "fallback_seconds": "xifan_fallback_seconds",
        "sample_interval": "xifan_sample_interval",
        "entry_scrolls": "xifan_entry_scrolls",
        "launch_timeout": "xifan_launch_timeout",
    },
    "open-app-8s": {
        "max_rounds": "open_app_max_rounds",
        "entry_scrolls": "open_app_entry_scrolls",
        "launch_timeout": "open_app_launch_timeout",
        "stay_seconds_min": "open_app_stay_min",
        "stay_seconds_max": "open_app_stay_max",
        "round_settle": "open_app_round_settle",
    },
    "coin-balance": {},
}

INTERACTION_PARAMS = ("like_prob", "comment_prob", "favorite_prob")



def add_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("--max-videos", type=int, default=0,
                   help="调试用：最多看多少个视频后结束（0 = 按任务结束条件）")
    p.add_argument("--sample-interval", type=float, default=config.SAMPLE_INTERVAL,
                   help=f"进度采样间隔秒数，默认 {config.SAMPLE_INTERVAL}")
    p.add_argument("--epsilon", type=float, default=config.PROGRESS_EPSILON,
                   help=f"判定视频无产出的进度差阈值（度），越小看得越久，"
                        f"默认 {config.PROGRESS_EPSILON}")
    p.add_argument("--max-dead", type=int, default=config.MAX_DEAD_VIDEOS,
                   help=f"连续多少个无产出视频后结束任务，默认 {config.MAX_DEAD_VIDEOS}")
    p.add_argument("--max-watch", type=float, default=config.MAX_WATCH_PER_VIDEO,
                   help=f"单个视频最长观看秒数，默认 {config.MAX_WATCH_PER_VIDEO}")

    g = p.add_argument_group("随机互动")
    g.add_argument("--like-prob", type=float, default=config.LIKE_PROBABILITY,
                   help=f"每个视频点赞概率，默认 {config.LIKE_PROBABILITY}")
    g.add_argument("--favorite-prob", type=float, default=config.FAVORITE_PROBABILITY,
                   help=f"每个视频收藏概率，默认 {config.FAVORITE_PROBABILITY}")
    g.add_argument("--comment-prob", type=float, default=config.COMMENT_PROBABILITY,
                   help=f"每个视频评论概率，默认 {config.COMMENT_PROBABILITY}")
    g.add_argument("--no-interact", action="store_true", help="关闭点赞/评论/收藏")
    g.add_argument("--swipe-delay-min", type=float, default=config.SWIPE_DELAY_MIN,
                   help=f"切换视频前最短随机延时，默认 {config.SWIPE_DELAY_MIN}s")
    g.add_argument("--swipe-delay-max", type=float, default=config.SWIPE_DELAY_MAX,
                   help=f"切换视频前最长随机延时，默认 {config.SWIPE_DELAY_MAX}s")

    a = p.add_argument_group("看广告得金币")
    a.add_argument("--ad-interval", type=float, default=config.AD_SAMPLE_INTERVAL,
                   help=f"读取倒计时文案的间隔秒数，默认 {config.AD_SAMPLE_INTERVAL}")
    a.add_argument("--ad-max-wait", type=float, default=config.AD_MAX_WAIT,
                   help=f"单次广告最长等待秒数，默认 {config.AD_MAX_WAIT}")
    a.add_argument("--ad-min-reward-coins", type=int,
                   default=config.AD_MIN_REWARD_COINS,
                   help=f"低于该金币奖励时结束广告组，默认 {config.AD_MIN_REWARD_COINS}")
    a.add_argument("--ad-probe-timeout", type=float, default=config.AD_PROBE_TIMEOUT,
                   help=f"进入广告页后抓取有效倒计时的等待秒数，默认 {config.AD_PROBE_TIMEOUT}")
    a.add_argument("--ad-probe-interval", type=float, default=config.AD_PROBE_INTERVAL,
                   help=f"抓取有效倒计时的轮询间隔秒数，默认 {config.AD_PROBE_INTERVAL}")
    a.add_argument("--max-ads", type=int, default=config.AD_MAX_ROUNDS,
                   help="调试用：最多执行 N 轮广告尝试后结束（含无效广告；0 = 直到入口消失）")
    a.add_argument("--ad-max-failures", type=int, default=config.AD_MAX_FAILURES,
                   help=f"连续多少次没抓到有效广告后结束，默认 {config.AD_MAX_FAILURES}")
    a.add_argument("--ad-back-delay-min", type=float, default=config.AD_BACK_DELAY_MIN,
                   help=f"领取完成后到按返回键的最短随机延时，默认 {config.AD_BACK_DELAY_MIN}s")
    a.add_argument("--ad-back-delay-max", type=float, default=config.AD_BACK_DELAY_MAX,
                   help=f"领取完成后到按返回键的最长随机延时，默认 {config.AD_BACK_DELAY_MAX}s")
    a.add_argument("--ad-live-wait", type=float, default=config.AD_LIVE_WAIT,
                   help=f"直播形式广告（无倒计时）等待右上角关闭按钮出现的秒数，"
                        f"默认 {config.AD_LIVE_WAIT}")

    v = p.add_argument_group("刷广告视频赚金币")
    v.add_argument("--max-ad-videos", type=int, default=0,
                   help="调试用：最多看 N 个广告视频后结束（0 = 按结束条件）")

    d = p.add_argument_group("看短剧领金币")
    d.add_argument("--short-drama-minutes", type=float,
                   default=config.SHORT_DRAMA_MAX_MINUTES,
                   help=f"调试用累计观看上限分钟数（0 = 不限，默认按「查看收益」"
                        f"结束），默认 {config.SHORT_DRAMA_MAX_MINUTES:g}")
    d.add_argument("--max-episodes", type=int, default=0,
                   help="调试用：最多看 N 集后结束（0 = 按结束条件）")
    d.add_argument("--max-dramas", type=int, default=0,
                   help="调试用：最多看 N 部短剧后结束（0 = 按结束条件）")
    d.add_argument("--drama-interval", type=float,
                   default=config.SHORT_DRAMA_SAMPLE_INTERVAL,
                   help=f"集数/完成状态轮询间隔秒数，"
                        f"默认 {config.SHORT_DRAMA_SAMPLE_INTERVAL:g}")
    d.add_argument("--drama-episode-min", type=float,
                   default=config.SHORT_DRAMA_EPISODE_SECONDS_MIN,
                   help=f"每集最少看多少秒后上滑下一集，"
                        f"默认 {config.SHORT_DRAMA_EPISODE_SECONDS_MIN:g}")
    d.add_argument("--drama-episode-max", type=float,
                   default=config.SHORT_DRAMA_EPISODE_SECONDS_MAX,
                   help=f"每集最多看多少秒后上滑下一集，"
                        f"默认 {config.SHORT_DRAMA_EPISODE_SECONDS_MAX:g}")
    d.add_argument("--drama-rotate-min", type=float,
                   default=config.SHORT_DRAMA_ROTATE_MINUTES_MIN,
                   help=f"一部短剧最少看多少分钟后换下一部，"
                        f"默认 {config.SHORT_DRAMA_ROTATE_MINUTES_MIN:g}")
    d.add_argument("--drama-rotate-max", type=float,
                   default=config.SHORT_DRAMA_ROTATE_MINUTES_MAX,
                   help=f"一部短剧最多看多少分钟后换下一部，"
                        f"默认 {config.SHORT_DRAMA_ROTATE_MINUTES_MAX:g}")
    d.add_argument("--drama-max-dead", type=int,
                   default=config.SHORT_DRAMA_MAX_DEAD,
                   help=f"连续多少条信息流没有短剧入口后结束，"
                        f"默认 {config.SHORT_DRAMA_MAX_DEAD}")
    d.add_argument("--drama-max-reentries", type=int,
                   default=config.SHORT_DRAMA_MAX_REENTRIES,
                   help=f"连续没有短剧入口时回任务中心入口重新进入短剧频道"
                        f"的最大次数，默认 {config.SHORT_DRAMA_MAX_REENTRIES}")

    h = p.add_argument_group("看热门短剧得海量金币")
    h.add_argument("--hot-drama-minutes", type=float,
                   default=config.HOT_DRAMA_MAX_MINUTES,
                   help=f"调试用累计观看上限分钟数（0 = 直到任务行 X/5 满），"
                        f"默认 {config.HOT_DRAMA_MAX_MINUTES:g}")
    h.add_argument("--max-hot-points", type=int, default=0,
                   help="调试用：最多完成 N 次 20 分钟进度后结束（0 = 按结束条件）")
    h.add_argument("--hot-drama-per-point", type=float,
                   default=config.HOT_DRAMA_MINUTES_PER_POINT,
                   help=f"每累计观看多少分钟计 1 次进度，"
                        f"默认 {config.HOT_DRAMA_MINUTES_PER_POINT:g}")
    h.add_argument("--hot-drama-interval", type=float,
                   default=config.HOT_DRAMA_SAMPLE_INTERVAL,
                   help=f"倒计时采样间隔秒数，"
                        f"默认 {config.HOT_DRAMA_SAMPLE_INTERVAL:g}")
    h.add_argument("--hot-drama-stall", type=float,
                   default=config.HOT_DRAMA_STALL_SECONDS,
                   help=f"倒计时多少秒不动判定停帧并上滑，"
                        f"默认 {config.HOT_DRAMA_STALL_SECONDS:g}")
    h.add_argument("--hot-drama-max-dead", type=int,
                   default=config.HOT_DRAMA_MAX_DEAD,
                   help=f"连续停帧/恢复失败多少次后结束，"
                        f"默认 {config.HOT_DRAMA_MAX_DEAD}")

    lv = p.add_argument_group("观看直播赚海量金币")
    lv.add_argument("--live-sample-interval", type=float, default=30.0,
                    help="直播间时间控件读取间隔秒数，默认 30")
    lv.add_argument("--live-stall-polls", type=int, default=3,
                    help="倒计时连续多少次不变判定异常并重进直播间，默认 3")
    lv.add_argument("--live-max-reentries", type=int, default=0,
                    help="整场任务异常重进直播间的总次数上限（0 = 不限），默认 0")
    lv.add_argument("--live-max-minutes", type=float, default=0.0,
                    help="调试用最长观看分钟数（0 = 直到挂件已完成），默认 0")
    lv.add_argument("--live-entry-scrolls", type=int,
                    default=config.LIVE_ENTRY_SCROLLS,
                    help=f"查找直播入口最多下滑屏数，默认 {config.LIVE_ENTRY_SCROLLS}")
    lv.add_argument("--live-enter-timeout", type=float,
                    default=config.LIVE_ENTER_TIMEOUT,
                    help=f"点击入口后等待进入直播间的秒数，默认 {config.LIVE_ENTER_TIMEOUT:g}")
    lv.add_argument("--live-recovery-attempts", type=int, default=5,
                    help="单次异常恢复连续尝试重进直播间的最大次数，默认 5")
    lv.add_argument("--live-missing-grace", type=float,
                    default=config.LIVE_MISSING_GRACE,
                    help=f"刚进直播间等待时间控件挂载的宽限秒数，默认 {config.LIVE_MISSING_GRACE:g}")

    l9 = p.add_argument_group("看直播90秒")
    l9.add_argument("--live90-max-rounds", type=int,
                    default=config.LIVE_90S_MAX_ROUNDS,
                    help=f"最多执行轮数（0 = 直到任务行完成/入口消失），"
                         f"默认 {config.LIVE_90S_MAX_ROUNDS}")
    l9.add_argument("--live90-sample-interval", type=float,
                    default=config.LIVE_90S_SAMPLE_INTERVAL,
                    help=f"倒计时读取间隔秒数，默认 {config.LIVE_90S_SAMPLE_INTERVAL:g}")
    l9.add_argument("--live90-end-threshold", type=int,
                    default=config.LIVE_90S_END_THRESHOLD,
                    help=f"倒计时剩余秒数不大于该值判定接近结束，"
                         f"默认 {config.LIVE_90S_END_THRESHOLD}")
    l9.add_argument("--live90-end-extra-wait", type=float,
                    default=config.LIVE_90S_END_EXTRA_WAIT,
                    help=f"到达结束阈值后的额外等待秒数，"
                         f"默认 {config.LIVE_90S_END_EXTRA_WAIT:g}")
    l9.add_argument("--live90-missing-confirm-wait", type=float,
                    default=config.LIVE_90S_MISSING_CONFIRM_WAIT,
                    help=f"读到过倒计时后控件消失时的确认等待秒数，"
                         f"默认 {config.LIVE_90S_MISSING_CONFIRM_WAIT:g}")
    l9.add_argument("--live90-timeout-buffer", type=float,
                    default=config.LIVE_90S_TIMEOUT_BUFFER,
                    help=f"兜底超时在预计时长基础上额外增加的秒数，"
                         f"默认 {config.LIVE_90S_TIMEOUT_BUFFER:g}")
    l9.add_argument("--live90-default-seconds", type=int,
                    default=config.LIVE_90S_DEFAULT_SECONDS,
                    help=f"无法从标题提取秒数时的默认直播时长，"
                         f"默认 {config.LIVE_90S_DEFAULT_SECONDS}")
    l9.add_argument("--live90-entry-scrolls", type=int,
                    default=config.LIVE_90S_ENTRY_SCROLLS,
                    help=f"查找任务入口最多下滑屏数，"
                         f"默认 {config.LIVE_90S_ENTRY_SCROLLS}")
    l9.add_argument("--live90-enter-timeout", type=float,
                    default=config.LIVE_90S_ENTER_TIMEOUT,
                    help=f"点击入口后等待进入直播间的秒数，"
                         f"默认 {config.LIVE_90S_ENTER_TIMEOUT:g}")
    l9.add_argument("--live90-exit-timeout", type=float,
                    default=config.LIVE_90S_EXIT_TIMEOUT,
                    help=f"退出直播间时等待离开页面的秒数，"
                         f"默认 {config.LIVE_90S_EXIT_TIMEOUT:g}")
    l9.add_argument("--live90-round-settle", type=float,
                    default=config.LIVE_90S_ROUND_SETTLE,
                    help=f"退出直播间后到下一轮开始前的等待秒数，"
                         f"默认 {config.LIVE_90S_ROUND_SETTLE:g}")

    cs = p.add_argument_group("投币瓜分百亿金币")
    cs.add_argument("--coin-split-signup-next", dest="coin_split_signup_next",
                    action="store_true", default=True,
                    help="今日打卡完成后报名下一期（默认开启，选最高档位投币）")
    cs.add_argument("--no-coin-split-signup-next", dest="coin_split_signup_next",
                    action="store_false",
                    help="只完成今日打卡签到，不报名下一期")
    cs.add_argument("--coin-split-max-bet-coins", type=int, default=0,
                    help="下期报名投币上限（金币），0 = 不限直接选最高档，默认 0")
    cs.add_argument("--coin-split-min-bet-coins", type=int, default=200000,
                    help="下期报名投币下限（金币），无达标档位时跳过投币；0 = 不设下限，默认 200000")
    cs.add_argument("--no-coin-split-balance-guard",
                    dest="coin_split_require_balance_enough",
                    action="store_false", default=True,
                    help="关闭余额保护（不推荐：金币不足时平台会从现金余额扣款）")
    cs.add_argument("--no-coin-split-milestones",
                    dest="coin_split_handle_milestones",
                    action="store_false", default=True,
                    help="不领取累计参与额外得金币里程碑奖励")

    c = p.add_argument_group("连续打卡白拿好礼")
    c.add_argument("--max-checkin", type=int,
                   default=config.CHECKIN_MAX_ROUNDS,
                   help=f"调试用：最多点击多少次打卡子任务后结束，"
                        f"默认 {config.CHECKIN_MAX_ROUNDS}")

    n = p.add_argument_group("看小说领金币")
    n.add_argument("--novel-minutes", type=float,
                   default=config.NOVEL_MAX_MINUTES,
                   help=f"单次阅读最大分钟数：本次目标超过它时只读这么多"
                        f"（0 = 不限），"
                        f"默认 {config.NOVEL_MAX_MINUTES:g}")
    n.add_argument("--max-novel-pages", type=int, default=0,
                   help="调试用：最多翻 N 页后结束（0 = 按结束条件）")
    n.add_argument("--max-novel-books", type=int, default=0,
                   help="调试用：最多打开 N 本小说后结束（0 = 按结束条件）")
    n.add_argument("--novel-page-interval-min", type=float,
                   default=config.NOVEL_PAGE_INTERVAL_MIN,
                   help=f"两次翻页之间最短随机间隔，"
                        f"默认 {config.NOVEL_PAGE_INTERVAL_MIN:g}s")
    n.add_argument("--novel-page-interval-max", type=float,
                   default=config.NOVEL_PAGE_INTERVAL_MAX,
                   help=f"两次翻页之间最长随机间隔，"
                        f"默认 {config.NOVEL_PAGE_INTERVAL_MAX:g}s")

    x = p.add_argument_group("打开喜番看剧1分钟")
    x.add_argument("--xifan-fallback-seconds", type=float,
                   default=config.XIFAN_FALLBACK_SECONDS,
                   help=f"读不到喜番倒计时时的兜底等待秒数，"
                        f"默认 {config.XIFAN_FALLBACK_SECONDS:g}")
    x.add_argument("--xifan-sample-interval", type=float,
                   default=config.XIFAN_SAMPLE_INTERVAL,
                   help=f"外部应用倒计时采样间隔秒数，"
                        f"默认 {config.XIFAN_SAMPLE_INTERVAL:g}")
    x.add_argument("--xifan-entry-scrolls", type=int,
                   default=config.XIFAN_ENTRY_SCROLLS,
                   help=f"查找任务入口最多下滑屏数，"
                        f"默认 {config.XIFAN_ENTRY_SCROLLS}")
    x.add_argument("--xifan-launch-timeout", type=float,
                   default=config.XIFAN_LAUNCH_TIMEOUT,
                   help=f"点击后等待跳转外部应用的秒数，"
                        f"默认 {config.XIFAN_LAUNCH_TIMEOUT:g}")

    oa = p.add_argument_group("打开xx8秒必得金币")
    oa.add_argument("--open-app-max-rounds", type=int,
                    default=config.OPEN_APP_MAX_ROUNDS,
                    help=f"最多执行轮数（0 = 直到找不到待执行行），"
                         f"默认 {config.OPEN_APP_MAX_ROUNDS}")
    oa.add_argument("--open-app-entry-scrolls", type=int,
                    default=config.OPEN_APP_ENTRY_SCROLLS,
                    help=f"查找任务入口最多下滑屏数，"
                         f"默认 {config.OPEN_APP_ENTRY_SCROLLS}")
    oa.add_argument("--open-app-launch-timeout", type=float,
                    default=config.OPEN_APP_LAUNCH_TIMEOUT,
                    help=f"点击后等待跳转外部应用的秒数，"
                         f"默认 {config.OPEN_APP_LAUNCH_TIMEOUT:g}")
    oa.add_argument("--open-app-stay-min", type=float,
                    default=config.OPEN_APP_STAY_SECONDS_MIN,
                    help=f"外部应用最短停留秒数，"
                         f"默认 {config.OPEN_APP_STAY_SECONDS_MIN:g}")
    oa.add_argument("--open-app-stay-max", type=float,
                    default=config.OPEN_APP_STAY_SECONDS_MAX,
                    help=f"外部应用最长停留秒数，"
                         f"默认 {config.OPEN_APP_STAY_SECONDS_MAX:g}")
    oa.add_argument("--open-app-round-settle", type=float,
                    default=config.OPEN_APP_ROUND_SETTLE,
                    help=f"拉回任务中心后到下一轮查找前的等待秒数，"
                         f"默认 {config.OPEN_APP_ROUND_SETTLE:g}")

    ld = p.add_argument_group("天天抽大奖")
    ld.add_argument("--lucky-draw-targets",
                    default=config.LUCKY_DRAW_TARGETS_DEFAULT,
                    help="设备好友配置，格式 43.122=兔子201;43.1=兔子202")
    ld.add_argument("--lucky-draw-keyword",
                    default=config.LUCKY_DRAW_KEYWORD,
                    help=f"消息搜索关键字，默认 {config.LUCKY_DRAW_KEYWORD}")
    ld.add_argument("--lucky-draw-card-title-keyword",
                    default=config.LUCKY_DRAW_CARD_TITLE_KEYWORD,
                    help=f"聊天卡片标题关键字，默认 {config.LUCKY_DRAW_CARD_TITLE_KEYWORD}")
    ld.add_argument("--lucky-draw-max-assist-passes", type=int,
                    default=config.LUCKY_DRAW_MAX_ASSIST_PASSES,
                    help=f"助力轮次，默认 {config.LUCKY_DRAW_MAX_ASSIST_PASSES}")
    ld.add_argument("--lucky-draw-max-draws", type=int,
                    default=config.LUCKY_DRAW_MAX_DRAWS,
                    help=f"单次运行最多抽奖次数，默认 {config.LUCKY_DRAW_MAX_DRAWS}")
    ld.add_argument("--lucky-draw-enter-timeout", type=float,
                    default=config.LUCKY_DRAW_ENTER_TIMEOUT,
                    help=f"进入页面/面板等待秒数，默认 {config.LUCKY_DRAW_ENTER_TIMEOUT:g}")
    ld.add_argument("--lucky-draw-action-timeout", type=float,
                    default=config.LUCKY_DRAW_ACTION_TIMEOUT,
                    help=f"搜索/分享/抽奖弹窗等待秒数，默认 {config.LUCKY_DRAW_ACTION_TIMEOUT:g}")
    ld.add_argument("--lucky-draw-poll-interval", type=float,
                    default=config.LUCKY_DRAW_POLL_INTERVAL,
                    help=f"轮询间隔秒数，默认 {config.LUCKY_DRAW_POLL_INTERVAL:g}")

