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
    "watch-ad": {
        "enter_timeout": "douyin_watch_ad_enter_timeout",
        "ad_timeout": "douyin_watch_ad_timeout",
        "close_timeout": "douyin_watch_ad_close_timeout",
        "popup_timeout": "douyin_watch_ad_popup_timeout",
        "retention_threshold": "douyin_watch_ad_retention_threshold",
        "max_rounds": "douyin_watch_ad_max_rounds",
        "scan_swipes": "douyin_watch_ad_scan_swipes",
    },
    "watch-video": {
        "enter_timeout": "douyin_watch_video_enter_timeout",
        "sample_interval": "douyin_watch_video_sample_interval",
        "epsilon": "douyin_watch_video_epsilon",
        "stall_samples": "douyin_watch_video_stall_samples",
        "grace": "douyin_watch_video_grace",
        "max_watch_per_video": "douyin_watch_video_max_watch",
        "max_videos": "douyin_watch_video_max_videos",
        "max_minutes": "douyin_watch_video_max_minutes",
        "max_dead_videos": "douyin_watch_video_max_dead",
        "claim_every_videos": "douyin_watch_video_claim_every",
        "claim_max_empty": "douyin_watch_video_claim_max_empty",
        "scan_swipes": "douyin_watch_video_scan_swipes",
        "swipe_delay_min": "douyin_watch_video_swipe_delay_min",
        "swipe_delay_max": "douyin_watch_video_swipe_delay_max",
    },
    # 内部只读任务（余额快照）：没有可调参数
    "coin-balance": {},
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

    group = parser.add_argument_group("抖音极速版看广告赚金币任务")
    group.add_argument(
        "--douyin-watch-ad-enter-timeout",
        dest="douyin_watch_ad_enter_timeout",
        type=float, default=config.EARN_PANEL_ENTER_TIMEOUT, metavar="SEC",
        help=f"点击「去观看」后等待激励广告页的秒数"
             f"（默认 {config.EARN_PANEL_ENTER_TIMEOUT:g}）")
    group.add_argument(
        "--douyin-watch-ad-timeout",
        dest="douyin_watch_ad_timeout",
        type=float, default=config.AD_TIMEOUT, metavar="SEC",
        help=f"等待广告播完的秒数（默认 {config.AD_TIMEOUT:g}）")
    group.add_argument(
        "--douyin-watch-ad-close-timeout",
        dest="douyin_watch_ad_close_timeout",
        type=float, default=config.AD_CLOSE_TIMEOUT, metavar="SEC",
        help=f"点广告关闭后等挽留弹窗/回面板的秒数"
             f"（默认 {config.AD_CLOSE_TIMEOUT:g}）")
    group.add_argument(
        "--douyin-watch-ad-popup-timeout",
        dest="douyin_watch_ad_popup_timeout",
        type=float, default=config.AD_POPUP_TIMEOUT, metavar="SEC",
        help=f"回面板后等奖励弹窗出现的秒数"
             f"（默认 {config.AD_POPUP_TIMEOUT:g}）")
    group.add_argument(
        "--douyin-watch-ad-retention-threshold",
        dest="douyin_watch_ad_retention_threshold",
        type=int, default=config.AD_RETENTION_THRESHOLD, metavar="COINS",
        help=f"挽留弹窗「再看一个视频额外获得 +N金币」金额大于该值时点"
             f"「领取奖励」继续看，否则点「坚持退出」"
             f"（默认 {config.AD_RETENTION_THRESHOLD}）")
    group.add_argument(
        "--douyin-watch-ad-max-rounds",
        dest="douyin_watch_ad_max_rounds",
        type=int, default=config.AD_MAX_ROUNDS, metavar="N",
        help=f"单次任务最多连续看几条广告（默认 {config.AD_MAX_ROUNDS}）")
    group.add_argument(
        "--douyin-watch-ad-scan-swipes",
        dest="douyin_watch_ad_scan_swipes",
        type=int, default=config.EARN_PANEL_SCAN_SWIPES, metavar="N",
        help=f"面板里找不到看广告行时最多下滑几屏"
             f"（默认 {config.EARN_PANEL_SCAN_SWIPES}）")

    group = parser.add_argument_group("抖音极速版看视频赚金币任务")
    group.add_argument(
        "--douyin-watch-video-enter-timeout",
        dest="douyin_watch_video_enter_timeout",
        type=float, default=config.EARN_PANEL_ENTER_TIMEOUT, metavar="SEC",
        help=f"回首页信息流/打开赚钱任务面板/领取后复核的秒数"
             f"（默认 {config.EARN_PANEL_ENTER_TIMEOUT:g}）")
    group.add_argument(
        "--douyin-watch-video-sample-interval",
        dest="douyin_watch_video_sample_interval",
        type=float, default=config.WATCH_SAMPLE_INTERVAL, metavar="SEC",
        help=f"读取右上角金币控件的间隔秒数"
             f"（默认 {config.WATCH_SAMPLE_INTERVAL:g}）")
    group.add_argument(
        "--douyin-watch-video-epsilon",
        dest="douyin_watch_video_epsilon",
        type=int, default=config.WATCH_PROGRESS_EPSILON, metavar="COINS",
        help=f"两次采样金币累计值差小于该值即无产出"
             f"（默认 {config.WATCH_PROGRESS_EPSILON}）")
    group.add_argument(
        "--douyin-watch-video-stall-samples",
        dest="douyin_watch_video_stall_samples",
        type=int, default=config.WATCH_STALL_SAMPLES, metavar="N",
        help=f"连续多少次无产出才上滑（默认 {config.WATCH_STALL_SAMPLES}）")
    group.add_argument(
        "--douyin-watch-video-grace",
        dest="douyin_watch_video_grace",
        type=float, default=config.WATCH_VIDEO_GRACE, metavar="SEC",
        help=f"上滑后等新视频开始计费的秒数"
             f"（默认 {config.WATCH_VIDEO_GRACE:g}）")
    group.add_argument(
        "--douyin-watch-video-max-watch",
        dest="douyin_watch_video_max_watch",
        type=float, default=config.WATCH_MAX_WATCH_PER_VIDEO, metavar="SEC",
        help=f"单个视频最长观看秒数（安全阀）"
             f"（默认 {config.WATCH_MAX_WATCH_PER_VIDEO:g}）")
    group.add_argument(
        "--douyin-watch-video-max-videos",
        dest="douyin_watch_video_max_videos",
        type=int, default=config.WATCH_MAX_VIDEOS, metavar="N",
        help=f"调试上限：最多看多少个视频（0 = 不限制，默认"
             f" {config.WATCH_MAX_VIDEOS}）")
    group.add_argument(
        "--douyin-watch-video-max-minutes",
        dest="douyin_watch_video_max_minutes",
        type=float, default=config.WATCH_MAX_MINUTES, metavar="MIN",
        help=f"本次任务最长观看分钟数（0 = 不限制，默认"
             f" {config.WATCH_MAX_MINUTES:g}）")
    group.add_argument(
        "--douyin-watch-video-max-dead",
        dest="douyin_watch_video_max_dead",
        type=int, default=config.WATCH_MAX_DEAD_VIDEOS, metavar="N",
        help=f"连续多少个视频无产出后结束"
             f"（默认 {config.WATCH_MAX_DEAD_VIDEOS}）")
    group.add_argument(
        "--douyin-watch-video-claim-every",
        dest="douyin_watch_video_claim_every",
        type=int, default=config.WATCH_CLAIM_EVERY_VIDEOS, metavar="N",
        help=f"每看多少个视频回面板看一次「立即领取」"
             f"（0 = 不检查，默认 {config.WATCH_CLAIM_EVERY_VIDEOS}）")
    group.add_argument(
        "--douyin-watch-video-claim-max-empty",
        dest="douyin_watch_video_claim_max_empty",
        type=int, default=config.WATCH_CLAIM_MAX_EMPTY, metavar="N",
        help=f"连续多少次没有可领奖励后不再检查面板"
             f"（默认 {config.WATCH_CLAIM_MAX_EMPTY}）")
    group.add_argument(
        "--douyin-watch-video-scan-swipes",
        dest="douyin_watch_video_scan_swipes",
        type=int, default=config.EARN_PANEL_SCAN_SWIPES, metavar="N",
        help=f"面板里找不到看视频卡片时最多下滑几屏"
             f"（默认 {config.EARN_PANEL_SCAN_SWIPES}）")
    group.add_argument(
        "--douyin-watch-video-swipe-delay-min",
        dest="douyin_watch_video_swipe_delay_min",
        type=float, default=config.WATCH_SWIPE_DELAY_MIN, metavar="SEC",
        help=f"判定无产出到上滑之间的最小随机延时"
             f"（默认 {config.WATCH_SWIPE_DELAY_MIN:g}）")
    group.add_argument(
        "--douyin-watch-video-swipe-delay-max",
        dest="douyin_watch_video_swipe_delay_max",
        type=float, default=config.WATCH_SWIPE_DELAY_MAX, metavar="SEC",
        help=f"判定无产出到上滑之间的最大随机延时"
             f"（默认 {config.WATCH_SWIPE_DELAY_MAX:g}）")
