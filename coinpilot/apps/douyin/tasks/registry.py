# -*- coding: utf-8 -*-
"""抖音极速版任务键、别名与任务规格。"""
from __future__ import annotations

from ....tasks.registry import build_aliases
from ....tasks.spec import TaskSpec
from .coin_balance import CoinBalanceTask
from .reserve import ReserveTask
from .signin import SigninTask
from .watch_ad import WatchAdTask
from .watch_video import WatchVideoTask

TASK_SPECS: dict[str, TaskSpec] = {
    spec.key: spec for spec in (
        TaskSpec(
            "signin",
            "新人签到领金币",
            SigninTask,
            aliases=("sign-in", "signin", "checkin", "新人签到",
                     "新人签到领金币", "抖音签到"),
            resume_policy="checkpoint",
            # 点「去签到」即到账，不可逆：不允许框架重启后重试。
            max_recoveries=0,
            # 成功/已签到证据随作业输出持久化，仅 blocked/failed 采证。
            capture_policy="on_blocked",
        ),
        TaskSpec(
            "reserve",
            "预约领金币",
            ReserveTask,
            aliases=("reserve", "reserve-coin", "claim-coin", "预约",
                     "预约领金币", "领金币", "天天预约领金币", "抖音预约"),
            resume_policy="checkpoint",
            # 领奖/预约不可逆：不允许框架重启后重试。
            max_recoveries=0,
            # 成功/已预约证据随作业输出持久化，仅 blocked/failed 采证。
            capture_policy="on_blocked",
        ),
        TaskSpec(
            "watch-ad",
            "看广告赚金币",
            WatchAdTask,
            aliases=("watch-ad", "watch-ad-coin", "ad-coin", "看广告",
                     "看广告赚金币", "看广告得金币", "抖音看广告"),
            resume_policy="checkpoint",
            # 看完广告即计入 20 分钟冷却：不允许框架重启后重投。
            max_recoveries=0,
            # 成功/冷却证据随作业输出持久化，仅 blocked/failed 采证。
            capture_policy="on_blocked",
        ),
        TaskSpec(
            "watch-video",
            "看视频赚金币",
            WatchVideoTask,
            aliases=("watch_video", "video", "看视频", "看视频赚金币",
                     "连续看视频"),
            # 没有完成态（当日随时可看）：每次必跑。
            resume_policy="always",
            # 点了「立即领取」就是当日发放：只允许一次重启（限瞬态），
            # 未确认到账按 failed.side_effect_unconfirmed 绝不重投。
            max_recoveries=1,
            # 成功/进度证据随作业输出持久化，仅 blocked/failed 采证。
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
