# -*- coding: utf-8 -*-
"""抖音极速版任务的命令行参数。"""
from __future__ import annotations

import argparse

from . import spec as config


# 构造函数参数名 -> argparse dest（带应用前缀，避免冲突）
TASK_PARAM_CLI: dict[str, dict[str, str]] = {
    "signin": {
        "enter_timeout": "douyin_signin_enter_timeout",
        "popup_timeout": "douyin_signin_popup_timeout",
        "close_timeout": "douyin_signin_close_timeout",
        "scan_swipes": "douyin_signin_scan_swipes",
    },
    "reserve": {
        "enter_timeout": "douyin_reserve_enter_timeout",
        "popup_timeout": "douyin_reserve_popup_timeout",
        "close_timeout": "douyin_reserve_close_timeout",
        "scan_swipes": "douyin_reserve_scan_swipes",
        "claim_mode": "douyin_reserve_claim_mode",
        "video_timeout": "douyin_reserve_video_timeout",
    },
}


def add_arguments(parser: argparse.ArgumentParser) -> None:
    group = parser.add_argument_group("抖音极速版新人签到任务")
    group.add_argument(
        "--douyin-signin-enter-timeout", dest="douyin_signin_enter_timeout",
        type=float, default=config.EARN_PANEL_ENTER_TIMEOUT, metavar="SEC",
        help=f"点击「开宝箱」后等待赚钱任务面板的秒数"
             f"（默认 {config.EARN_PANEL_ENTER_TIMEOUT:g}）")
    group.add_argument(
        "--douyin-signin-popup-timeout", dest="douyin_signin_popup_timeout",
        type=float, default=config.SIGNIN_POPUP_TIMEOUT, metavar="SEC",
        help=f"点击「去签到」后等待签到浮层的秒数"
             f"（默认 {config.SIGNIN_POPUP_TIMEOUT:g}）")
    group.add_argument(
        "--douyin-signin-close-timeout", dest="douyin_signin_close_timeout",
        type=float, default=config.SIGNIN_POPUP_CLOSE_TIMEOUT, metavar="SEC",
        help=f"关闭签到浮层后的等待秒数"
             f"（默认 {config.SIGNIN_POPUP_CLOSE_TIMEOUT:g}）")
    group.add_argument(
        "--douyin-signin-scan-swipes", dest="douyin_signin_scan_swipes",
        type=int, default=config.EARN_PANEL_SCAN_SWIPES, metavar="N",
        help=f"面板里找不到签到行时最多下滑几屏"
             f"（默认 {config.EARN_PANEL_SCAN_SWIPES}）")

    group = parser.add_argument_group("抖音极速版预约领金币任务")
    group.add_argument(
        "--douyin-reserve-enter-timeout",
        dest="douyin_reserve_enter_timeout",
        type=float, default=config.EARN_PANEL_ENTER_TIMEOUT, metavar="SEC",
        help=f"点击任务行按钮后等待「天天预约领金币」页的秒数"
             f"（默认 {config.EARN_PANEL_ENTER_TIMEOUT:g}）")
    group.add_argument(
        "--douyin-reserve-popup-timeout",
        dest="douyin_reserve_popup_timeout",
        type=float, default=config.RESERVE_POPUP_TIMEOUT, metavar="SEC",
        help=f"等待预约/领奖确认弹窗的秒数"
             f"（默认 {config.RESERVE_POPUP_TIMEOUT:g}）")
    group.add_argument(
        "--douyin-reserve-close-timeout",
        dest="douyin_reserve_close_timeout",
        type=float, default=config.RESERVE_CLOSE_TIMEOUT, metavar="SEC",
        help=f"关闭预约弹窗后的等待秒数"
             f"（默认 {config.RESERVE_CLOSE_TIMEOUT:g}）")
    group.add_argument(
        "--douyin-reserve-scan-swipes",
        dest="douyin_reserve_scan_swipes",
        type=int, default=config.EARN_PANEL_SCAN_SWIPES, metavar="N",
        help=f"面板里找不到预约行时最多下滑几屏"
             f"（默认 {config.EARN_PANEL_SCAN_SWIPES}）")
    group.add_argument(
        "--douyin-reserve-claim-mode",
        dest="douyin_reserve_claim_mode",
        choices=config.CLAIM_MODES, default=config.CLAIM_MODE_VIDEO,
        help=f"领金币方式：video=看视频10秒领（默认，收益最大），"
             f"direct=直接领")
    group.add_argument(
        "--douyin-reserve-video-timeout",
        dest="douyin_reserve_video_timeout",
        type=float, default=config.RESERVE_VIDEO_TIMEOUT, metavar="SEC",
        help=f"看视频领取后等待奖励确认的秒数"
             f"（默认 {config.RESERVE_VIDEO_TIMEOUT:g}）")
