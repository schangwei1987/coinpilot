# -*- coding: utf-8 -*-
"""河马剧场任务的命令行参数。"""
from __future__ import annotations

import argparse

from . import spec as config


# 构造函数参数名 -> argparse dest
TASK_PARAM_CLI: dict[str, dict[str, str]] = {
    "daily-signin": {
        "enter_timeout": "hema_signin_enter_timeout",
        "modal_timeout": "hema_signin_modal_timeout",
        "confirm_timeout": "hema_signin_confirm_timeout",
        "max_attempts": "hema_signin_attempts",
        "max_scrolls": "hema_signin_max_scrolls",
    },
    "split-coin": {
        "enter_timeout": "hema_split_enter_timeout",
        "page_timeout": "hema_split_page_timeout",
        "confirm_timeout": "hema_split_confirm_timeout",
        "close_timeout": "hema_split_close_timeout",
        "max_attempts": "hema_split_attempts",
        "max_scrolls": "hema_split_max_scrolls",
        "scroll_interval": "hema_split_scroll_interval",
    },
    "surprise-signin": {
        "enter_timeout": "hema_surprise_enter_timeout",
        "confirm_timeout": "hema_surprise_confirm_timeout",
        "close_timeout": "hema_surprise_close_timeout",
        "poll_interval": "hema_surprise_poll_interval",
        "max_attempts": "hema_surprise_attempts",
        "max_modals": "hema_surprise_max_modals",
        "max_scrolls": "hema_surprise_max_scrolls",
        "scroll_interval": "hema_surprise_scroll_interval",
        "max_ad_steps": "hema_surprise_max_ad_steps",
    },
    "flip-card": {
        "enter_timeout": "hema_flip_enter_timeout",
        "dialog_timeout": "hema_flip_dialog_timeout",
        "ad_enter_timeout": "hema_flip_ad_enter_timeout",
        "ad_wait_seconds": "hema_flip_ad_wait",
        "close_verify_timeout": "hema_flip_close_verify_timeout",
        "poll_interval": "hema_flip_poll_interval",
        "max_close_steps": "hema_flip_max_close_steps",
        "max_flips": "hema_flip_max_flips",
        "max_incomplete_retries": "hema_flip_max_incomplete_retries",
        "claim_timeout": "hema_flip_claim_timeout",
        "max_attempts": "hema_flip_attempts",
        "max_scrolls": "hema_flip_max_scrolls",
        "scroll_interval": "hema_flip_scroll_interval",
    },
    "daily-cash": {
        "enter_timeout": "hema_cash_enter_timeout",
        "page_timeout": "hema_cash_page_timeout",
        "action_timeout": "hema_cash_action_timeout",
        "close_timeout": "hema_cash_close_timeout",
        "poll_interval": "hema_cash_poll_interval",
        "max_attempts": "hema_cash_attempts",
        "max_rounds": "hema_cash_max_rounds",
        "max_scrolls": "hema_cash_max_scrolls",
        "scroll_interval": "hema_cash_scroll_interval",
    },
    "watch-drama": {
        "min_watch_seconds": "hema_watch_min",
        "max_watch_seconds": "hema_watch_max",
        "sample_interval_min": "hema_sample_min",
        "sample_interval_max": "hema_sample_max",
        "max_samples": "hema_max_samples",
        "max_dead_videos": "hema_max_dead",
        "max_missing_videos": "hema_max_missing",
        "missing_grace": "hema_missing_grace",
        "ad_wait": "hema_ad_wait",
        "max_app_jumps": "hema_max_jumps",
        "max_app_restarts": "hema_max_restarts",
        "full_ring_episodes": "hema_full_ring_episodes",
        "max_claim_steps": "hema_max_claim_steps",
        "epsilon": "hema_epsilon",
        "max_episodes": "hema_max_episodes",
        "max_minutes": "hema_max_minutes",
        "full_enter_timeout": "hema_full_enter_timeout",
    },
}


def add_arguments(parser: argparse.ArgumentParser) -> None:
    signin = parser.add_argument_group("河马剧场今日签到任务")
    signin.add_argument(
        "--hema-signin-enter-timeout", dest="hema_signin_enter_timeout",
        type=float, default=config.SIGNIN_ENTER_TIMEOUT, metavar="SEC",
        help=f"进入福利中心的等待秒数"
             f"（默认 {config.SIGNIN_ENTER_TIMEOUT:g}）")
    signin.add_argument(
        "--hema-signin-modal-timeout", dest="hema_signin_modal_timeout",
        type=float, default=config.SIGNIN_MODAL_TIMEOUT, metavar="SEC",
        help=f"点击「去签到」后等待签到浮层的秒数"
             f"（默认 {config.SIGNIN_MODAL_TIMEOUT:g}）")
    signin.add_argument(
        "--hema-signin-confirm-timeout", dest="hema_signin_confirm_timeout",
        type=float, default=config.SIGNIN_CONFIRM_TIMEOUT, metavar="SEC",
        help=f"点击「立即签到」后等待签到成功的秒数"
             f"（默认 {config.SIGNIN_CONFIRM_TIMEOUT:g}）")
    signin.add_argument(
        "--hema-signin-attempts", dest="hema_signin_attempts", type=int,
        default=config.SIGNIN_MAX_ATTEMPTS, metavar="N",
        help=f"整个签到流程最多尝试几次（默认 {config.SIGNIN_MAX_ATTEMPTS}）")
    signin.add_argument(
        "--hema-signin-max-scrolls", dest="hema_signin_max_scrolls",
        type=int, default=config.SIGNIN_MAX_SCROLLS, metavar="N",
        help=f"找不到签到行时最多回顶滑动几次"
             f"（默认 {config.SIGNIN_MAX_SCROLLS}）")

    split = parser.add_argument_group("河马剧场平分金币任务")
    split.add_argument(
        "--hema-split-enter-timeout", dest="hema_split_enter_timeout",
        type=float, default=config.SPLIT_COIN_ENTER_TIMEOUT, metavar="SEC",
        help=f"进入福利中心的等待秒数"
             f"（默认 {config.SPLIT_COIN_ENTER_TIMEOUT:g}）")
    split.add_argument(
        "--hema-split-page-timeout", dest="hema_split_page_timeout",
        type=float, default=config.SPLIT_COIN_PAGE_TIMEOUT, metavar="SEC",
        help=f"点击「去打卡」后等待活动页的秒数"
             f"（默认 {config.SPLIT_COIN_PAGE_TIMEOUT:g}）")
    split.add_argument(
        "--hema-split-confirm-timeout", dest="hema_split_confirm_timeout",
        type=float, default=config.SPLIT_COIN_CONFIRM_TIMEOUT, metavar="SEC",
        help=f"点击打卡按钮后等待成功浮层的秒数"
             f"（默认 {config.SPLIT_COIN_CONFIRM_TIMEOUT:g}）")
    split.add_argument(
        "--hema-split-close-timeout", dest="hema_split_close_timeout",
        type=float, default=config.SPLIT_COIN_CLOSE_TIMEOUT, metavar="SEC",
        help=f"关闭成功浮层的等待秒数"
             f"（默认 {config.SPLIT_COIN_CLOSE_TIMEOUT:g}）")
    split.add_argument(
        "--hema-split-attempts", dest="hema_split_attempts", type=int,
        default=config.SPLIT_COIN_MAX_ATTEMPTS, metavar="N",
        help=f"整个打卡流程最多尝试几次"
             f"（默认 {config.SPLIT_COIN_MAX_ATTEMPTS}）")
    split.add_argument(
        "--hema-split-max-scrolls", dest="hema_split_max_scrolls",
        type=int, default=config.SPLIT_COIN_MAX_SCROLLS, metavar="N",
        help=f"查找平分金币入口时最多回顶/扫描滑动几次"
             f"（默认 {config.SPLIT_COIN_MAX_SCROLLS}）")
    split.add_argument(
        "--hema-split-scroll-interval", dest="hema_split_scroll_interval",
        type=float, default=config.SPLIT_COIN_SCROLL_INTERVAL, metavar="SEC",
        help=f"扫描任务列表时每次滑动后的等待秒数"
             f"（默认 {config.SPLIT_COIN_SCROLL_INTERVAL:g}）")

    surprise = parser.add_argument_group("河马剧场惊喜签到额外领任务")
    surprise.add_argument(
        "--hema-surprise-enter-timeout",
        dest="hema_surprise_enter_timeout", type=float,
        default=config.SURPRISE_SIGNIN_ENTER_TIMEOUT, metavar="SEC",
        help=f"进入福利中心的等待秒数"
             f"（默认 {config.SURPRISE_SIGNIN_ENTER_TIMEOUT:g}）")
    surprise.add_argument(
        "--hema-surprise-confirm-timeout",
        dest="hema_surprise_confirm_timeout", type=float,
        default=config.SURPRISE_SIGNIN_CONFIRM_TIMEOUT, metavar="SEC",
        help=f"点击「去领取」后等待浮层/卡片变化的最长秒数"
             f"（默认 {config.SURPRISE_SIGNIN_CONFIRM_TIMEOUT:g}）")
    surprise.add_argument(
        "--hema-surprise-close-timeout",
        dest="hema_surprise_close_timeout", type=float,
        default=config.SURPRISE_SIGNIN_CLOSE_TIMEOUT, metavar="SEC",
        help=f"点击取消/X 后等待浮层消失的秒数"
             f"（默认 {config.SURPRISE_SIGNIN_CLOSE_TIMEOUT:g}）")
    surprise.add_argument(
        "--hema-surprise-poll-interval",
        dest="hema_surprise_poll_interval", type=float,
        default=config.SURPRISE_SIGNIN_POLL_INTERVAL, metavar="SEC",
        help=f"浮层/状态轮询间隔秒数"
             f"（默认 {config.SURPRISE_SIGNIN_POLL_INTERVAL:g}）")
    surprise.add_argument(
        "--hema-surprise-attempts", dest="hema_surprise_attempts",
        type=int, default=config.SURPRISE_SIGNIN_MAX_ATTEMPTS, metavar="N",
        help=f"整个领取流程最多尝试几次"
             f"（默认 {config.SURPRISE_SIGNIN_MAX_ATTEMPTS}）")
    surprise.add_argument(
        "--hema-surprise-max-modals", dest="hema_surprise_max_modals",
        type=int, default=config.SURPRISE_SIGNIN_MAX_MODALS, metavar="N",
        help=f"连续关闭追加视频/双倍金币浮层的上限"
             f"（默认 {config.SURPRISE_SIGNIN_MAX_MODALS}）")
    surprise.add_argument(
        "--hema-surprise-max-scrolls", dest="hema_surprise_max_scrolls",
        type=int, default=config.SURPRISE_SIGNIN_MAX_SCROLLS, metavar="N",
        help=f"找不到卡片时最多回顶拖拽几次"
             f"（默认 {config.SURPRISE_SIGNIN_MAX_SCROLLS}）")
    surprise.add_argument(
        "--hema-surprise-scroll-interval",
        dest="hema_surprise_scroll_interval", type=float,
        default=config.SURPRISE_SIGNIN_SCROLL_INTERVAL, metavar="SEC",
        help=f"每次回顶拖拽后的等待秒数"
             f"（默认 {config.SURPRISE_SIGNIN_SCROLL_INTERVAL:g}）")
    surprise.add_argument(
        "--hema-surprise-max-ad-steps", dest="hema_surprise_max_ad_steps",
        type=int, default=config.SURPRISE_SIGNIN_MAX_AD_STEPS, metavar="N",
        help=f"被自动带进广告后放弃奖励返回的最多步数"
             f"（默认 {config.SURPRISE_SIGNIN_MAX_AD_STEPS}）")

    flip = parser.add_argument_group("河马剧场翻卡领积分任务")
    flip.add_argument(
        "--hema-flip-enter-timeout", dest="hema_flip_enter_timeout",
        type=float, default=config.FLIP_CARD_ENTER_TIMEOUT, metavar="SEC",
        help=f"进入福利中心的等待秒数"
             f"（默认 {config.FLIP_CARD_ENTER_TIMEOUT:g}）")
    flip.add_argument(
        "--hema-flip-dialog-timeout", dest="hema_flip_dialog_timeout",
        type=float, default=config.FLIP_CARD_DIALOG_TIMEOUT, metavar="SEC",
        help=f"点击「领金币」后等待翻卡浮层的秒数"
             f"（默认 {config.FLIP_CARD_DIALOG_TIMEOUT:g}）")
    flip.add_argument(
        "--hema-flip-ad-enter-timeout",
        dest="hema_flip_ad_enter_timeout", type=float,
        default=config.FLIP_CARD_AD_ENTER_TIMEOUT, metavar="SEC",
        help=f"点击「继续看视频翻X位」后等待广告的秒数"
             f"（默认 {config.FLIP_CARD_AD_ENTER_TIMEOUT:g}）")
    flip.add_argument(
        "--hema-flip-ad-wait", dest="hema_flip_ad_wait", type=float,
        default=config.FLIP_CARD_AD_WAIT_SECONDS, metavar="SEC",
        help=f"进入广告后固定等待多少秒再关闭（不读进度）"
             f"（默认 {config.FLIP_CARD_AD_WAIT_SECONDS:g}）")
    flip.add_argument(
        "--hema-flip-close-verify-timeout",
        dest="hema_flip_close_verify_timeout", type=float,
        default=config.FLIP_CARD_CLOSE_VERIFY_TIMEOUT, metavar="SEC",
        help=f"关闭浮层后等待其消失的秒数"
             f"（默认 {config.FLIP_CARD_CLOSE_VERIFY_TIMEOUT:g}）")
    flip.add_argument(
        "--hema-flip-poll-interval", dest="hema_flip_poll_interval",
        type=float, default=config.FLIP_CARD_AD_POLL_INTERVAL, metavar="SEC",
        help=f"等待广告关闭/页面状态的轮询间隔"
             f"（默认 {config.FLIP_CARD_AD_POLL_INTERVAL:g}）")
    flip.add_argument(
        "--hema-flip-max-close-steps", dest="hema_flip_max_close_steps",
        type=int, default=config.FLIP_CARD_MAX_CLOSE_STEPS, metavar="N",
        help=f"关闭广告最多尝试的步数"
             f"（默认 {config.FLIP_CARD_MAX_CLOSE_STEPS}）")
    flip.add_argument(
        "--hema-flip-max-flips", dest="hema_flip_max_flips", type=int,
        default=config.FLIP_CARD_MAX_FLIPS, metavar="N",
        help=f"单次执行最多翻卡轮次"
             f"（默认 {config.FLIP_CARD_MAX_FLIPS}）")
    flip.add_argument(
        "--hema-flip-max-incomplete-retries",
        dest="hema_flip_max_incomplete_retries", type=int,
        default=config.FLIP_CARD_MAX_INCOMPLETE_RETRIES, metavar="N",
        help=f"「你未完成」浮层最多重试次数"
             f"（默认 {config.FLIP_CARD_MAX_INCOMPLETE_RETRIES}）")
    flip.add_argument(
        "--hema-flip-claim-timeout", dest="hema_flip_claim_timeout",
        type=float, default=config.FLIP_CARD_CLAIM_TIMEOUT, metavar="SEC",
        help=f"点击「立即领取」后等待浮层关闭/变化的秒数"
             f"（默认 {config.FLIP_CARD_CLAIM_TIMEOUT:g}）")
    flip.add_argument(
        "--hema-flip-attempts", dest="hema_flip_attempts", type=int,
        default=config.FLIP_CARD_MAX_ATTEMPTS, metavar="N",
        help=f"整个翻卡流程最多尝试几次"
             f"（默认 {config.FLIP_CARD_MAX_ATTEMPTS}）")
    flip.add_argument(
        "--hema-flip-max-scrolls", dest="hema_flip_max_scrolls",
        type=int, default=config.FLIP_CARD_MAX_SCROLLS, metavar="N",
        help=f"查找翻卡入口时最多回顶/扫描滑动几次"
             f"（默认 {config.FLIP_CARD_MAX_SCROLLS}）")
    flip.add_argument(
        "--hema-flip-scroll-interval", dest="hema_flip_scroll_interval",
        type=float, default=config.FLIP_CARD_SCROLL_INTERVAL, metavar="SEC",
        help=f"扫描任务列表时每次滑动后的等待秒数"
             f"（默认 {config.FLIP_CARD_SCROLL_INTERVAL:g}）")

    cash = parser.add_argument_group("河马剧场每天打卡白拿现金任务")
    cash.add_argument(
        "--hema-cash-enter-timeout", dest="hema_cash_enter_timeout",
        type=float, default=config.DAILY_CASH_ENTER_TIMEOUT, metavar="SEC",
        help=f"进入福利中心的等待秒数"
             f"（默认 {config.DAILY_CASH_ENTER_TIMEOUT:g}）")
    cash.add_argument(
        "--hema-cash-page-timeout", dest="hema_cash_page_timeout",
        type=float, default=config.DAILY_CASH_PAGE_TIMEOUT, metavar="SEC",
        help=f"点击「去领取」后等待打卡活动页的秒数"
             f"（默认 {config.DAILY_CASH_PAGE_TIMEOUT:g}）")
    cash.add_argument(
        "--hema-cash-action-timeout", dest="hema_cash_action_timeout",
        type=float, default=config.DAILY_CASH_ACTION_TIMEOUT, metavar="SEC",
        help=f"点击打卡子任务后等待该行变成已完成的秒数"
             f"（默认 {config.DAILY_CASH_ACTION_TIMEOUT:g}）")
    cash.add_argument(
        "--hema-cash-close-timeout", dest="hema_cash_close_timeout",
        type=float, default=config.DAILY_CASH_CLOSE_TIMEOUT, metavar="SEC",
        help=f"点击「取消」/关闭 X 后等待打卡浮层消失的秒数"
             f"（默认 {config.DAILY_CASH_CLOSE_TIMEOUT:g}）")
    cash.add_argument(
        "--hema-cash-poll-interval", dest="hema_cash_poll_interval",
        type=float, default=config.DAILY_CASH_POLL_INTERVAL, metavar="SEC",
        help=f"等待活动页/浮层/子任务状态的轮询间隔"
             f"（默认 {config.DAILY_CASH_POLL_INTERVAL:g}）")
    cash.add_argument(
        "--hema-cash-attempts", dest="hema_cash_attempts", type=int,
        default=config.DAILY_CASH_MAX_ATTEMPTS, metavar="N",
        help=f"单个打卡子任务最多尝试几次"
             f"（默认 {config.DAILY_CASH_MAX_ATTEMPTS}）")
    cash.add_argument(
        "--hema-cash-max-rounds", dest="hema_cash_max_rounds", type=int,
        default=config.DAILY_CASH_MAX_ROUNDS, metavar="N",
        help="调试：最多处理多少个子任务轮次；0 = 不限")
    cash.add_argument(
        "--hema-cash-max-scrolls", dest="hema_cash_max_scrolls",
        type=int, default=config.DAILY_CASH_MAX_SCROLLS, metavar="N",
        help=f"查找每天打卡白拿现金入口时最多回顶/扫描滑动几次"
             f"（默认 {config.DAILY_CASH_MAX_SCROLLS}）")
    cash.add_argument(
        "--hema-cash-scroll-interval", dest="hema_cash_scroll_interval",
        type=float, default=config.DAILY_CASH_SCROLL_INTERVAL, metavar="SEC",
        help=f"扫描任务列表时每次滑动后的等待秒数"
             f"（默认 {config.DAILY_CASH_SCROLL_INTERVAL:g}）")

    group = parser.add_argument_group("河马剧场看剧任务")
    group.add_argument(
        "--hema-watch-min", dest="hema_watch_min", type=float,
        default=config.WATCH_MIN_SECONDS, metavar="SEC",
        help=f"每集最少观看秒数（默认 {config.WATCH_MIN_SECONDS:g}）")
    group.add_argument(
        "--hema-watch-max", dest="hema_watch_max", type=float,
        default=config.WATCH_MAX_SECONDS, metavar="SEC",
        help=f"每集最多观看秒数（默认 {config.WATCH_MAX_SECONDS:g}）")
    group.add_argument(
        "--hema-sample-min", dest="hema_sample_min", type=float,
        default=config.SAMPLE_INTERVAL_MIN, metavar="SEC",
        help=f"观看窗口内环采样最小间隔（默认 {config.SAMPLE_INTERVAL_MIN:g}）")
    group.add_argument(
        "--hema-sample-max", dest="hema_sample_max", type=float,
        default=config.SAMPLE_INTERVAL_MAX, metavar="SEC",
        help=f"观看窗口内环采样最大间隔（默认 {config.SAMPLE_INTERVAL_MAX:g}）")
    group.add_argument(
        "--hema-max-samples", dest="hema_max_samples", type=int,
        default=config.MAX_SAMPLES, metavar="N",
        help=f"单集最多采样次数（默认 {config.MAX_SAMPLES}）")
    group.add_argument(
        "--hema-max-dead", dest="hema_max_dead", type=int,
        default=config.MAX_DEAD_VIDEOS, metavar="N",
        help=f"连续 N 集金币进度不变 → 结束（默认 {config.MAX_DEAD_VIDEOS}）")
    group.add_argument(
        "--hema-max-missing", dest="hema_max_missing", type=int,
        default=config.MAX_MISSING_VIDEOS, metavar="N",
        help=f"连续 N 次金币控件丢失 → 异常结束"
             f"（默认 {config.MAX_MISSING_VIDEOS}）")
    group.add_argument(
        "--hema-missing-grace", dest="hema_missing_grace", type=float,
        default=config.MISSING_GRACE, metavar="SEC",
        help=f"金币控件消失后先等待恢复的秒数，超时才计一次丢失"
             f"（默认 {config.MISSING_GRACE:g}）")
    group.add_argument(
        "--hema-ad-wait", dest="hema_ad_wait", type=float,
        default=config.AD_WAIT, metavar="SEC",
        help=f"广告/看视频页最长等待秒数，期间不滑不点"
             f"（默认 {config.AD_WAIT:g}）")
    group.add_argument(
        "--hema-max-jumps", dest="hema_max_jumps", type=int,
        default=config.MAX_APP_JUMPS, metavar="N",
        help=f"连续被切到其它应用 N 次后结束并保存现场（成功看剧后清零）"
             f"（默认 {config.MAX_APP_JUMPS}）")
    group.add_argument(
        "--hema-max-restarts", dest="hema_max_restarts", type=int,
        default=config.MAX_APP_RESTARTS, metavar="N",
        help=f"连续恢复失败时关闭并重启河马 N 次后仍失败才结束"
             f"（默认 {config.MAX_APP_RESTARTS}）")
    group.add_argument(
        "--hema-full-ring-episodes", dest="hema_full_ring_episodes",
        type=int, default=config.FULL_RING_EPISODES, metavar="N",
        help=f"连续 N 集满环视为奖励可领取（默认 {config.FULL_RING_EPISODES}）")
    group.add_argument(
        "--hema-max-claim-steps", dest="hema_max_claim_steps",
        type=int, default=config.MAX_CLAIM_STEPS, metavar="N",
        help=f"满环时最多连续领取「看剧领金币」几步"
             f"（默认 {config.MAX_CLAIM_STEPS}）")
    group.add_argument(
        "--hema-epsilon", dest="hema_epsilon", type=float,
        default=config.PROGRESS_EPSILON, metavar="DEG",
        help=f"进度增长判定阈值（默认 {config.PROGRESS_EPSILON:g}°）")
    group.add_argument(
        "--hema-max-episodes", dest="hema_max_episodes", type=int,
        default=config.MAX_EPISODES, metavar="N",
        help="调试：最多看 N 集；0 = 不限")
    group.add_argument(
        "--hema-max-minutes", dest="hema_max_minutes", type=float,
        default=config.MAX_MINUTES, metavar="MIN",
        help="调试：最多运行 N 分钟；0 = 不限")
    group.add_argument(
        "--hema-full-enter-timeout", dest="hema_full_enter_timeout",
        type=float, default=config.FULL_CHAPTER_ENTER_TIMEOUT,
        metavar="SEC",
        help=f"信息流点击「点击查看全集」后等待播放页的秒数"
             f"（默认 {config.FULL_CHAPTER_ENTER_TIMEOUT:g}）")
