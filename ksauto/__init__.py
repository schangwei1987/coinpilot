# -*- coding: utf-8 -*-
"""快手极速版自动化框架（快手极速系列任务）。

模块结构：
    config.py     常量与可调参数
    device.py     uiautomator2 / adb 双后端设备层
    vision.py     截图视觉识别（起点页按钮、奖励弹窗、红包进度环）
    screen.py     统一界面快照 / 控件树解析
    timing.py     统一轮询与随机停顿
    sampler.py    进度环采样判定（两个视频类任务共用）
    plan.py       任务编排配置加载 + 随机参数表达式
    orchestrator.py 按编排配置循环执行任务列表
    recognizer.py 模块识别 + 叠加控件探测
    navigator.py  识别 → 按模块分发退出策略 → 重启兜底
    modules/      基础模块 + 页面门面（任务中心/视频流/广告/广告视频流…）
    overlays/     叠加控件（关闭按钮/倒计时/进度环/奖励弹窗/宝箱/日常任务入口）
    interact.py   随机互动（点赞/收藏/评论）
    tasks/        任务实现（base.py 契约；watch_video / watch_ad /
                  watch_ad_video / watch_continuous_ad / claim_chest）
    runner.py     任务调度
    cli.py        命令行入口（--tasks 选择任务，--inspect 查看识别结果）
"""
