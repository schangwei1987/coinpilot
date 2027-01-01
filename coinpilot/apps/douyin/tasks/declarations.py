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
}
