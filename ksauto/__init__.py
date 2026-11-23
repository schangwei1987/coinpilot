# -*- coding: utf-8 -*-
"""快手极速版自动化框架（快手极速系列任务）。

模块结构：
    config.py   常量与可调参数
    device.py   uiautomator2 / adb 双后端设备层
    vision.py   截图视觉识别（起点页按钮、奖励弹窗、红包进度环）
    pages.py    页面对象（起点页、看视频页、广告页、广告视频页、宝箱弹窗）
    tasks/      任务实现（base.py 契约，watch_video / watch_ad / watch_ad_video / claim_chest）
    runner.py   任务调度
    cli.py      命令行入口（--tasks 选择任务）
"""
