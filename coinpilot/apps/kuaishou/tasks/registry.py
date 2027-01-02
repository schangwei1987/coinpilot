# -*- coding: utf-8 -*-
"""快手极速版任务键、别名与任务规格。"""
from __future__ import annotations

from ....tasks.registry import build_aliases
from ....tasks.spec import TaskSpec
from .checkin_phone import CheckinPhoneTask
from .claim_chest import ClaimChestTask
from .coin_balance import CoinBalanceTask
from .coin_split import CoinSplitTask
from .continuous_signin import ContinuousSigninTask
from .gold_challenge import GoldChallengeTask
from .lucky_draw import LuckyDrawTask
from .meal_subsidy import MealSubsidyTask
from .open_app_8s import OpenApp8sTask
from .open_xifan import OpenXifanTask
from .search_coin import SearchCoinTask
from .walk_coin import WalkCoinTask
from .watch_ad import WatchAdTask
from .watch_ad_video import WatchAdVideoTask
from .watch_continuous_ad import WatchContinuousAdTask
from .watch_hot_drama import WatchHotDramaTask
from .watch_live import WatchLiveTask
from .watch_live_90s import WatchLive90sTask
from .watch_novel import WatchNovelTask
from .watch_short_drama import WatchShortDramaTask
from .watch_video import WatchVideoTask


TASK_SPECS: dict[str, TaskSpec] = {
    spec.key: spec for spec in (
        TaskSpec("watch-video", "看视频任务", WatchVideoTask,
                 aliases=("watch_video", "video", "看视频", "看视频任务"),
                 resume_policy="checkpoint"),
        TaskSpec("watch-ad", "看广告得金币", WatchAdTask,
                 aliases=("watch_ad", "ad", "看广告", "看广告得金币")),
        TaskSpec("watch-ad-video", "刷广告视频赚金币", WatchAdVideoTask,
                 aliases=("watch_ad_video", "ad-video", "刷广告视频",
                          "刷广告视频赚金币")),
        TaskSpec("watch-continuous-ad", "连续刷广告得金币",
                 WatchContinuousAdTask,
                 aliases=("watch_continuous_ad", "continuous-ad", "连续刷广告",
                          "连续刷广告得金币")),
        TaskSpec("watch-short-drama", "看短剧领金币", WatchShortDramaTask,
                 aliases=("watch_short_drama", "short-drama", "短剧",
                          "看短剧", "看短剧领金币")),
        TaskSpec("watch-hot-drama", "看热门短剧得海量金币",
                 WatchHotDramaTask,
                 aliases=("watch_hot_drama", "hot-drama", "热门短剧",
                          "看热门短剧", "看热门短剧得海量金币")),
        TaskSpec("watch-live", "观看直播赚海量金币", WatchLiveTask,
                 aliases=("watch_live", "watch-live-coin", "live",
                          "观看直播", "直播", "看直播",
                          "观看直播赚海量金币")),
        TaskSpec("watch-live-90s", "看直播90秒", WatchLive90sTask,
                 aliases=("watch_live_90s", "live-90s", "live90s",
                          "看直播90秒", "看精彩直播领金币", "直播90秒")),
        TaskSpec("checkin-phone", "连续打卡白拿好礼", CheckinPhoneTask,
                 aliases=("checkin_phone", "checkin", "打卡",
                          "连续打卡", "打卡白拿新款手机",
                          "连续打卡白拿新款手机",
                          # 界面行标题带半角空格，保留为别名；
                          # 「白拿好礼」等片段别名会和其它任务行撞车，不加
                          "连续打卡 白拿好礼")),
        TaskSpec("gold-challenge", "金币大挑战", GoldChallengeTask,
                 aliases=("gold_challenge", "金币大挑战报名",
                          "金币大挑战每日打开", "gold-challenge-signup",
                          "gold_challenge_signup", "challenge-signup",
                          "gold-challenge-daily-open",
                          "gold_challenge_daily_open", "challenge-daily-open"),
                 resume_policy="checkpoint",
                 # 报名/打卡/领奖不可重复执行：抛错只采证，不自动重启重试
                 max_recoveries=0),
        TaskSpec("coin-split", "投币瓜分百亿金币", CoinSplitTask,
                 aliases=("coin_split", "toubi-split", "toubi",
                          "投币瓜分", "投币瓜分百亿金币"),
                 # 投币报名不可重复执行：失败只采证，不自动重启重投
                 max_recoveries=0),
        TaskSpec("watch-novel", "看小说领金币", WatchNovelTask,
                 aliases=("watch_novel", "novel", "小说", "看小说",
                          "看小说领金币")),
        TaskSpec("search-coin", "搜索赚金币", SearchCoinTask,
                 aliases=("search_coin", "search", "搜索", "搜索赚金币",
                          "去搜索")),
        TaskSpec("claim-chest", "领取宝箱", ClaimChestTask,
                 aliases=("claim_chest", "chest", "宝箱", "领取宝箱"),
                 resume_policy="always"),
        TaskSpec("meal-subsidy", "到饭点领饭补", MealSubsidyTask,
                 aliases=("meal_subsidy", "meal", "饭补", "领饭补",
                          "到饭点领饭补", "到饭店领饭补")),
        TaskSpec("lucky-draw", "天天抽大奖", LuckyDrawTask,
                 aliases=("lucky_draw", "lucky-draw", "抽大奖",
                          "天天抽大奖", "转盘抽大奖", "开学季抽大奖"),
                 resume_policy="checkpoint",
                 max_recoveries=1),
        TaskSpec("walk-coin", "走路赚金币", WalkCoinTask,
                 aliases=("walk_coin", "walk", "走路", "走路赚金币",
                          "走路赚钱", "去走路")),
        TaskSpec("continuous-signin", "连续签到X天得X元",
                 ContinuousSigninTask,
                 aliases=("continuous_signin", "continuous-checkin",
                          "continuous_checkin", "signin-reward",
                          "连续签到", "连续签到任务", "连续签到得现金",
                          "连续签到X天得X元")),
        TaskSpec("open-xifan", "打开喜番看剧1分钟", OpenXifanTask,
                 aliases=("open_xifan", "xifan", "xifan-drama", "喜番",
                          "喜番看剧", "喜番短剧", "打开喜番看剧",
                          "打开喜番看剧1分钟", "看喜番短剧", "去看剧")),
        TaskSpec("open-app-8s", "打开xx8秒必得金币", OpenApp8sTask,
                 aliases=("open_app_8s", "open-app", "openapp",
                          "打开xx8秒必得金币", "打开xx8秒", "8秒必得金币",
                          "打开应用8秒得金币")),
        TaskSpec("coin-balance", "读取金币余额", CoinBalanceTask,
                 aliases=("coin_balance", "balance", "读取金币余额",
                          "金币余额"),
                 resume_policy="always",
                 max_recoveries=0,
                 capture_policy="on_blocked"),
    )
}

TASK_LABELS = {key: spec.label for key, spec in TASK_SPECS.items()}
TASK_ALIASES = build_aliases(TASK_SPECS)
