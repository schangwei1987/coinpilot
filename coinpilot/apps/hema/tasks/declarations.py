# -*- coding: utf-8 -*-
"""河马剧场任务声明：展示信息、参数约束和执行策略。"""
from __future__ import annotations

from ....tasks.declaration import ParamSpec, TaskDeclaration


def _p(name, type, default, label, description, *, minimum=None,
       maximum=None, advanced=False, unit=""):
    data = {
        "name": name,
        "type": type,
        "default": default,
        "label": label,
        "description": description,
        "advanced": advanced,
        "unit": unit,
    }
    if minimum is not None:
        data["minimum"] = minimum
    if maximum is not None:
        data["maximum"] = maximum
    return ParamSpec(**data)


_DAILY_SIGNIN = (
    _p("enter_timeout", "float", 8.0, "进入超时",
       "等待进入福利中心的最长时间。", minimum=0, advanced=True, unit="秒"),
    _p("modal_timeout", "float", 6.0, "弹窗超时",
       "等待福利中心弹窗出现或消失的最长时间。",
       minimum=0, advanced=True, unit="秒"),
    _p("confirm_timeout", "float", 10.0, "签到确认超时",
       "点击签到后等待确认结果的最长时间。",
       minimum=0, advanced=True, unit="秒"),
    _p("close_timeout", "float", 3.0, "关闭超时",
       "关闭弹窗或浮层时的等待时间。",
       minimum=0, advanced=True, unit="秒"),
    _p("max_attempts", "int", 2, "最大尝试次数",
       "单个动作最多尝试的次数。", minimum=1, unit="次"),
    _p("max_scrolls", "int", 30, "最多滑动次数",
       "查找签到入口时最多上滑多少次。",
       minimum=0, advanced=True, unit="次"),
    _p("scroll_interval", "float", 0.8, "滑动间隔",
       "连续上滑查找入口的间隔时间。",
       minimum=0, advanced=True, unit="秒"),
)


_SPLIT_COIN = (
    _p("enter_timeout", "float", 8.0, "进入超时",
       "等待进入福利中心的最长时间。", minimum=0, advanced=True, unit="秒"),
    _p("page_timeout", "float", 8.0, "活动页超时",
       "点击「去打卡」后等待活动页出现的最长时间。",
       minimum=0, unit="秒"),
    _p("confirm_timeout", "float", 6.0, "打卡确认超时",
       "点击打卡按钮后等待成功浮层的最长时间。",
       minimum=0, unit="秒"),
    _p("close_timeout", "float", 3.0, "关闭超时",
       "关闭成功浮层时的等待时间。",
       minimum=0, advanced=True, unit="秒"),
    _p("max_attempts", "int", 2, "最大尝试次数",
       "整个打卡流程最多尝试的次数。", minimum=1, unit="次"),
    _p("max_scrolls", "int", 30, "最多滑动次数",
       "查找任务入口时最多回顶/扫描多少次。",
       minimum=0, advanced=True, unit="次"),
    _p("scroll_interval", "float", 0.8, "滑动间隔",
       "扫描任务列表时每次滑动后的等待时间。",
       minimum=0, advanced=True, unit="秒"),
)


_WATCH_DRAMA = (
    _p("min_watch_seconds", "float", 30.0, "每集最短观看",
       "每一集至少观看的时间。", minimum=0, unit="秒"),
    _p("max_watch_seconds", "float", 45.0, "每集最长观看",
       "每一集最多观看的时间。", minimum=0, unit="秒"),
    _p("sample_interval_min", "float", 3.5, "最短采样间隔",
       "采样金币控件动画的最短间隔。",
       minimum=0, advanced=True, unit="秒"),
    _p("sample_interval_max", "float", 5.0, "最长采样间隔",
       "采样金币控件动画的最长间隔。",
       minimum=0, advanced=True, unit="秒"),
    _p("min_samples", "int", 2, "最少采样次数",
       "每集至少采样多少次来判断进度。",
       minimum=2, advanced=True, unit="次"),
    _p("max_samples", "int", 20, "最多采样次数",
       "每集最多采样多少次。",
       minimum=2, advanced=True, unit="次"),
    _p("max_dead_videos", "int", 5, "连续停滞集数",
       "连续多少集采样无变化后结束任务。",
       minimum=1, advanced=True, unit="集"),
    _p("max_missing_videos", "int", 5, "连续控件丢失集数",
       "连续多少集找不到金币控件后结束任务。",
       minimum=1, advanced=True, unit="集"),
    _p("epsilon", "float", 3.0, "角度变化阈值",
       "金币环角度变化小于该值时视为没有进展。",
       minimum=0, advanced=True, unit="度"),
    _p("max_episodes", "int", 0, "最多集数",
       "最多观看多少集；0 表示不限制。",
       minimum=0, advanced=True, unit="集"),
    _p("max_minutes", "float", 0.0, "最长执行时间",
       "最多执行多少分钟；0 表示不限制。", minimum=0, unit="分钟"),
    _p("post_swipe_min", "float", 1.5, "上滑后最短等待",
       "上滑切换下一集后的最短等待时间。",
       minimum=0, advanced=True, unit="秒"),
    _p("post_swipe_max", "float", 3.0, "上滑后最长等待",
       "上滑切换下一集后的最长等待时间。",
       minimum=0, advanced=True, unit="秒"),
    _p("outside_wait", "float", 10.0, "离页等待",
       "离开看剧页后等待恢复的时间。",
       minimum=0, advanced=True, unit="秒"),
    _p("settle_seconds", "float", 1.5, "页面稳定等待",
       "进入新剧集后等待页面稳定的时间。",
       minimum=0, advanced=True, unit="秒"),
    _p("missing_grace", "float", 6.0, "控件丢失宽限",
       "金币控件暂时消失时的宽限时间。",
       minimum=0, advanced=True, unit="秒"),
    _p("ad_wait", "float", 45.0, "广告等待时间",
       "遇到广告时等待跳过或关闭的时间。",
       minimum=0, advanced=True, unit="秒"),
    _p("max_app_jumps", "int", 5, "最大连续离页次数",
       "连续被切换到其他应用的最大次数；成功看完一集后清零。",
       minimum=1, advanced=True, unit="次"),
    _p("max_app_restarts", "int", 5, "最大连续重启次数",
       "无法恢复时连续重启应用的最大次数；成功看完一集后清零。",
       minimum=0, advanced=True, unit="次"),
    _p("full_ring_episodes", "int", 2, "满环连续集数",
       "金币环满环后继续确认的连续集数。",
       minimum=1, advanced=True, unit="集"),
    _p("max_claim_steps", "int", 30, "最大领取步骤数",
       "尝试领取看剧福利时允许的最大步骤数。",
       minimum=1, advanced=True, unit="步"),
    _p("grace_interval", "float", 0.5, "宽限采样间隔",
       "控件丢失宽限期间的采样间隔。",
       minimum=0, advanced=True, unit="秒"),
    _p("ad_settle", "float", 1.5, "广告页稳定等待",
       "跳过或关闭广告后等待页面稳定的时间。",
       minimum=0, advanced=True, unit="秒"),
    _p("ad_back_interval", "float", 1.5, "广告返回间隔",
       "从广告返回看剧页时的等待间隔。",
       minimum=0, advanced=True, unit="秒"),
    _p("max_ad_backs", "int", 8, "最大广告返回次数",
       "单次广告中尝试返回看剧页的最大次数；广告落地页可能需要多次返回。",
       minimum=1, advanced=True, unit="次"),
)


TASK_DECLARATIONS = {
    "daily-signin": TaskDeclaration(
        key="daily-signin",
        label="今日签到",
        description="在福利中心完成今日签到；已经签到过时直接跳过。",
        resume_policy="checkpoint",
        estimate_minutes=(1, 3),
        params=_DAILY_SIGNIN,
    ),
    "split-coin": TaskDeclaration(
        key="split-coin",
        label="平分金币",
        description="在福利中心完成平分金币每日打卡；已经打卡过时直接跳过。",
        resume_policy="checkpoint",
        estimate_minutes=(1, 3),
        params=_SPLIT_COIN,
    ),
    "watch-drama": TaskDeclaration(
        key="watch-drama",
        label="看剧任务",
        description="在首页或播放页观看短剧，按集上滑并采样金币环动画，只读监测、不点击金币控件。",
        resume_policy="always",
        params=_WATCH_DRAMA,
    ),
}
