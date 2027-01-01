# -*- coding: utf-8 -*-
"""抖音极速版任务声明：展示信息、参数约束和执行策略。"""
from __future__ import annotations

from ....tasks.declaration import ParamSpec, TaskDeclaration


_SIGNIN = (
    ParamSpec("enter_timeout", "float", "打开面板超时",
              "点击「开宝箱」浮标后等待赚钱任务面板出现的最长时间。",
              default=8.0, minimum=0, advanced=True, unit="秒"),
    ParamSpec("popup_timeout", "float", "签到确认超时",
              "点击「去签到」后等待签到浮层（明日签到/签到奖励）的最长时间。",
              default=8.0, minimum=0, unit="秒"),
    ParamSpec("close_timeout", "float", "关闭浮层超时",
              "关闭签到浮层时的等待时间。",
              default=4.0, minimum=0, advanced=True, unit="秒"),
    ParamSpec("scan_swipes", "int", "最多下滑屏数",
              "在赚钱任务面板里找不到签到行时最多下滑几屏。",
              default=4, minimum=0, advanced=True, unit="屏"),
    ParamSpec("scroll_interval", "float", "下滑间隔",
              "面板每滑一屏后的等待时间。",
              default=0.8, minimum=0, advanced=True, unit="秒"),
)


_RESERVE = (
    ParamSpec("enter_timeout", "float", "打开面板超时",
              "点击任务行按钮后等待「天天预约领金币」页出现的最长时间。",
              default=8.0, minimum=0, advanced=True, unit="秒"),
    ParamSpec("popup_timeout", "float", "确认弹窗超时",
              "点击「立即预约领取」或「继续预约明日金币」后等待预约/领奖"
              "确认（弹窗或倒计时）的最长时间。",
              default=8.0, minimum=0, unit="秒"),
    ParamSpec("close_timeout", "float", "关闭弹窗超时",
              "关闭「恭喜预约成功」弹窗时的等待时间。",
              default=4.0, minimum=0, advanced=True, unit="秒"),
    ParamSpec("scan_swipes", "int", "最多下滑屏数",
              "在赚钱任务面板里找不到预约行时最多下滑几屏。",
              default=4, minimum=0, advanced=True, unit="屏"),
    ParamSpec("scroll_interval", "float", "下滑间隔",
              "面板每滑一屏后的等待时间。",
              default=0.8, minimum=0, advanced=True, unit="秒"),
    ParamSpec("claim_mode", "string", "领取方式",
              "第二天领金币的方式：video=看视频10秒领（收益最大，默认），"
              "direct=直接领（降级）。",
              default="video", choices=("video", "direct"), unit=""),
    ParamSpec("video_timeout", "float", "视频领取超时",
              "看视频领取后等待奖励确认的最长秒数。",
              default=30.0, minimum=0, advanced=True, unit="秒"),
)


TASK_DECLARATIONS = {
    "signin": TaskDeclaration(
        key="signin",
        label="新人签到领金币",
        description="在赚钱任务面板完成「新人签到领金币」：点「去签到」后签到"
                    "奖励立即到账，只点一次；已签到（按钮变为「去查看」）时"
                    "直接跳过。",
        resume_policy="checkpoint",
        estimate_minutes=(1, 2),
        params=_SIGNIN,
    ),
    "reserve": TaskDeclaration(
        key="reserve",
        label="预约领金币",
        description="在赚钱任务面板完成「预约领金币 / 领金币」两天循环：第一天"
                    "点「去预约」→「立即预约领取」完成预约；第二天点「去领取」"
                    "按看视频领取（默认，收益最大）或直接领拿到金币后，点"
                    "「继续预约明日金币」直接完成明日预约；已预约（按钮为"
                    "「已预约」）时直接跳过。",
        resume_policy="checkpoint",
        estimate_minutes=(1, 3),
        params=_RESERVE,
    ),
}
