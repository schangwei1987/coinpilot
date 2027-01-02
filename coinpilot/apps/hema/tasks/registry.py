# -*- coding: utf-8 -*-
"""河马剧场任务键、别名与任务规格。"""
from __future__ import annotations

from ....tasks.registry import build_aliases
from ....tasks.spec import TaskSpec
from .coin_balance import CoinBalanceTask
from .daily_cash import DailyCashTask
from .daily_signin import DailySignInTask
from .flip_card import FlipCardTask
from .split_coin import SplitCoinTask
from .surprise_signin import SurpriseSignInTask
from .watch_drama import WatchDramaTask


TASK_SPECS: dict[str, TaskSpec] = {
    spec.key: spec for spec in (
        TaskSpec(
            "daily-signin",
            "今日签到",
            DailySignInTask,
            aliases=("daily_signin", "signin", "sign-in", "checkin",
                     "今日签到", "签到", "河马签到"),
            resume_policy="checkpoint",
            # 仅在 blocked/failed 时采证；成功/已签到证据随结果持久化。
            capture_policy="on_blocked",
        ),
        TaskSpec(
            "split-coin",
            "平分金币",
            SplitCoinTask,
            aliases=("split_coin", "pingfen", "pingfen-coin",
                     "平分金币", "河马平分金币"),
            resume_policy="checkpoint",
            # 成功/已打卡证据已随作业输出持久化，仅在 blocked/failed 时采证。
            capture_policy="on_blocked",
        ),
        TaskSpec(
            "surprise-signin",
            "惊喜签到额外领",
            SurpriseSignInTask,
            aliases=("surprise_signin", "surprise", "extra-signin",
                     "jingxi", "jx-signin",
                     "惊喜签到额外领", "惊喜签到",
                     "京喜签到额外领", "京喜签到"),
            resume_policy="checkpoint",
            # 点击「去领取」后奖励立即到账；只关浮层不点追加视频。
            capture_policy="on_blocked",
        ),
        TaskSpec(
            "flip-card",
            "翻卡领积分",
            FlipCardTask,
            aliases=("flip_card", "flipcard", "fanka", "flip",
                     "翻卡", "翻卡领积分", "翻卡领金币", "河马翻卡"),
            resume_policy="checkpoint",
            # 翻完并领取后结果随作业输出持久化；仅 blocked/failed 时采证。
            capture_policy="on_blocked",
        ),
        TaskSpec(
            "daily-cash",
            "每天打卡白拿现金",
            DailyCashTask,
            aliases=("daily_cash", "dailycash", "hema-daily-cash",
                     "daka-cash", "cash-checkin",
                     "每天打卡", "每天打卡白拿现金", "打卡白拿现金",
                     "河马每天打卡", "每日打卡"),
            resume_policy="checkpoint",
            # 成功/已打卡证据已随作业输出持久化，仅在 blocked/failed 时采证。
            capture_policy="on_blocked",
        ),
        TaskSpec(
            "watch-drama",
            "看剧任务",
            WatchDramaTask,
            aliases=("watch_drama", "drama", "hema-watch-drama",
                     "看剧", "看剧任务", "河马看剧"),
            resume_policy="always",
            # 恢复由任务内预算主导（max_app_restarts/max_app_jumps/
            # max_ad_backs）：BLOCKED 时框架只采证一次后终态结束，避免
            # 任务内 5 次重启耗尽后再叠加框架恢复。
            max_recoveries=0,
            capture_policy="on_blocked",
        ),
        TaskSpec(
            "coin-balance",
            "读取金币余额",
            CoinBalanceTask,
            aliases=("coin_balance", "balance", "读取金币余额",
                     "金币余额"),
            resume_policy="always",
            max_recoveries=0,
            capture_policy="on_blocked",
        ),
    )
}

TASK_LABELS = {key: spec.label for key, spec in TASK_SPECS.items()}
TASK_ALIASES = build_aliases(TASK_SPECS)
