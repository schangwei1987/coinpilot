# -*- coding: utf-8 -*-
"""命令行入口。"""
import argparse
import logging
import sys
import time

from . import config
from .device import Device, DeviceError
from .modules import build_modules
from .navigator import Navigator
from .pages import AdPage, AdVideoPage, ChestPage, StartPage, WatchFeed
from .recognizer import Recognizer
from .runner import TaskRunner
from .tasks.base import TaskContext
from .tasks.claim_chest import ClaimChestTask
from .tasks.watch_ad import WatchAdTask
from .tasks.watch_ad_video import WatchAdVideoTask
from .tasks.watch_continuous_ad import WatchContinuousAdTask
from .tasks.watch_video import WatchVideoTask

# 任务键 → 名称；--tasks 接受逗号分隔的键或中文名
TASK_LABELS = {
    "watch-video": "看视频任务",
    "watch-ad": "看广告得金币",
    "watch-ad-video": "刷广告视频赚金币",
    "watch-continuous-ad": "连续刷广告得金币",
    "claim-chest": "领取宝箱",
}
TASK_ALIASES = {
    "watch-video": "watch-video",
    "watch_video": "watch-video",
    "video": "watch-video",
    "看视频": "watch-video",
    "看视频任务": "watch-video",
    "watch-ad": "watch-ad",
    "watch_ad": "watch-ad",
    "ad": "watch-ad",
    "看广告": "watch-ad",
    "看广告得金币": "watch-ad",
    "watch-ad-video": "watch-ad-video",
    "watch_ad_video": "watch-ad-video",
    "ad-video": "watch-ad-video",
    "刷广告视频": "watch-ad-video",
    "刷广告视频赚金币": "watch-ad-video",
    "watch-continuous-ad": "watch-continuous-ad",
    "watch_continuous_ad": "watch-continuous-ad",
    "continuous-ad": "watch-continuous-ad",
    "连续刷广告": "watch-continuous-ad",
    "连续刷广告得金币": "watch-continuous-ad",
    "claim-chest": "claim-chest",
    "claim_chest": "claim-chest",
    "chest": "claim-chest",
    "宝箱": "claim-chest",
    "领取宝箱": "claim-chest",
}


def parse_tasks(spec: str):
    """解析 --tasks：返回按选择顺序排列的任务键列表。"""
    spec = (spec or "").strip()
    if not spec or spec.lower() == "all":
        return list(TASK_LABELS)

    selected = []
    for part in spec.replace("，", ",").split(","):
        key = part.strip()
        if not key:
            continue
        norm = TASK_ALIASES.get(key.lower()) or TASK_ALIASES.get(key)
        if norm is None:
            raise ValueError(
                f"未知任务: {key}\n可用任务: {', '.join(TASK_LABELS)}（或 all）")
        if norm not in selected:
            selected.append(norm)
    return selected


def _fix_console_encoding():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="main.py",
        description="连接 Android 手机，打开快手极速版，在「去赚钱」页执行任务"
                    "（看视频 / 看广告得金币，可用 --tasks 选择）",
    )
    p.add_argument("-s", "--serial", help="设备 serial，如 46HDU19105006732 或 192.168.110.97:5555")
    p.add_argument("--open-only", action="store_true",
                   help="只打开应用并停在「去赚钱」页，不执行任务")
    p.add_argument("--tasks", default="all", metavar="LIST",
                   help="要执行的任务，逗号分隔：watch-video, watch-ad, "
                        "watch-ad-video, watch-continuous-ad, claim-chest, all；"
                        "也接受中文名（默认 all）")
    p.add_argument("--list-tasks", action="store_true", help="列出可用任务后退出")
    p.add_argument("--max-videos", type=int, default=0,
                   help="调试用：最多看多少个视频后结束（0 = 按任务结束条件）")
    p.add_argument("--sample-interval", type=float, default=config.SAMPLE_INTERVAL,
                   help=f"进度采样间隔秒数，默认 {config.SAMPLE_INTERVAL}")
    p.add_argument("--epsilon", type=float, default=config.PROGRESS_EPSILON,
                   help=f"判定视频无产出的进度差阈值（度），越小看得越久，"
                        f"默认 {config.PROGRESS_EPSILON}")
    p.add_argument("--max-dead", type=int, default=config.MAX_DEAD_VIDEOS,
                   help=f"连续多少个无产出视频后结束任务，默认 {config.MAX_DEAD_VIDEOS}")
    p.add_argument("--max-watch", type=float, default=config.MAX_WATCH_PER_VIDEO,
                   help=f"单个视频最长观看秒数，默认 {config.MAX_WATCH_PER_VIDEO}")

    g = p.add_argument_group("随机互动")
    g.add_argument("--like-prob", type=float, default=config.LIKE_PROBABILITY,
                   help=f"每个视频点赞概率，默认 {config.LIKE_PROBABILITY}")
    g.add_argument("--favorite-prob", type=float, default=config.FAVORITE_PROBABILITY,
                   help=f"每个视频收藏概率，默认 {config.FAVORITE_PROBABILITY}")
    g.add_argument("--comment-prob", type=float, default=config.COMMENT_PROBABILITY,
                   help=f"每个视频评论概率，默认 {config.COMMENT_PROBABILITY}")
    g.add_argument("--no-interact", action="store_true", help="关闭点赞/评论/收藏")
    g.add_argument("--swipe-delay-min", type=float, default=config.SWIPE_DELAY_MIN,
                   help=f"切换视频前最短随机延时，默认 {config.SWIPE_DELAY_MIN}s")
    g.add_argument("--swipe-delay-max", type=float, default=config.SWIPE_DELAY_MAX,
                   help=f"切换视频前最长随机延时，默认 {config.SWIPE_DELAY_MAX}s")

    a = p.add_argument_group("看广告得金币")
    a.add_argument("--ad-interval", type=float, default=config.AD_SAMPLE_INTERVAL,
                   help=f"读取倒计时文案的间隔秒数，默认 {config.AD_SAMPLE_INTERVAL}")
    a.add_argument("--ad-max-wait", type=float, default=config.AD_MAX_WAIT,
                   help=f"单次广告最长等待秒数，默认 {config.AD_MAX_WAIT}")
    a.add_argument("--ad-probe-timeout", type=float, default=config.AD_PROBE_TIMEOUT,
                   help=f"进入广告页后抓取有效倒计时的等待秒数，默认 {config.AD_PROBE_TIMEOUT}")
    a.add_argument("--ad-probe-interval", type=float, default=config.AD_PROBE_INTERVAL,
                   help=f"抓取有效倒计时的轮询间隔秒数，默认 {config.AD_PROBE_INTERVAL}")
    a.add_argument("--max-ads", type=int, default=config.AD_MAX_ROUNDS,
                   help="调试用：最多执行 N 轮广告尝试后结束（含无效广告；0 = 直到入口消失）")
    a.add_argument("--ad-max-failures", type=int, default=config.AD_MAX_FAILURES,
                   help=f"连续多少次没抓到有效广告后结束，默认 {config.AD_MAX_FAILURES}")
    a.add_argument("--ad-back-delay-min", type=float, default=config.AD_BACK_DELAY_MIN,
                   help=f"领取完成后到按返回键的最短随机延时，默认 {config.AD_BACK_DELAY_MIN}s")
    a.add_argument("--ad-back-delay-max", type=float, default=config.AD_BACK_DELAY_MAX,
                   help=f"领取完成后到按返回键的最长随机延时，默认 {config.AD_BACK_DELAY_MAX}s")
    a.add_argument("--ad-live-wait", type=float, default=config.AD_LIVE_WAIT,
                   help=f"直播形式广告（无倒计时）等待右上角关闭按钮出现的秒数，"
                        f"默认 {config.AD_LIVE_WAIT}")

    v = p.add_argument_group("刷广告视频赚金币")
    v.add_argument("--max-ad-videos", type=int, default=0,
                   help="调试用：最多看 N 个广告视频后结束（0 = 按结束条件）")

    p.add_argument("--inspect", action="store_true",
                   help="打印当前界面的模块识别结果后退出（调试用）")
    p.add_argument("--watch", action="store_true",
                   help="配合 --inspect 使用：每 2 秒刷新一次识别结果")
    p.add_argument("--dump-ui", metavar="DIR",
                   help="把当前界面的截图和控件树保存到 DIR 后退出（调试定位用）")
    p.add_argument("-v", "--verbose", action="store_true", help="输出调试日志")
    return p


def main(argv=None) -> int:
    _fix_console_encoding()
    args = build_parser().parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
    )

    if args.list_tasks:
        print("可用任务：")
        for key, label in TASK_LABELS.items():
            print(f"  {key:<20} {label}")
        print(f"  {'all':<20} 全部任务")
        return 0

    try:
        selected = parse_tasks(args.tasks)
    except ValueError as e:
        print(e, file=sys.stderr)
        return 2

    try:
        device = Device(args.serial)
    except DeviceError as e:
        print(f"设备连接失败: {e}", file=sys.stderr)
        return 2

    if args.inspect:
        recognizer = Recognizer(device, build_modules())
        while True:
            match = recognizer.identify()
            pkg, activity = device.app_current()
            print(f"module={match.module.value} score={match.score} "
                  f"pkg={pkg} activity={activity}")
            print(f"signals={match.signals}")
            print(f"overlays={sorted(match.overlays)}")
            if not args.watch:
                break
            print("-" * 48)
            time.sleep(2.0)
        return 0

    if args.dump_ui:
        import os
        os.makedirs(args.dump_ui, exist_ok=True)
        png = os.path.join(args.dump_ui, "screen.png")
        xml = os.path.join(args.dump_ui, "ui.xml")
        device.screenshot().save(png)
        with open(xml, "w", encoding="utf-8") as f:
            f.write(device.dump())
        print(f"已保存: {png}")
        print(f"已保存: {xml}")
        return 0

    nav = Navigator(device)
    start_page = StartPage(device, nav)
    nav.start_page = start_page

    if not start_page.ensure():
        print("无法进入「去赚钱」起点页", file=sys.stderr)
        return 1

    if args.open_only:
        print("已打开快手极速版并进入「去赚钱」页面")
        return 0

    like_prob = 0.0 if args.no_interact else args.like_prob
    comment_prob = 0.0 if args.no_interact else args.comment_prob
    favorite_prob = 0.0 if args.no_interact else args.favorite_prob

    ctx = TaskContext(
        device=device,
        start_page=start_page,
        feed=WatchFeed(device),
        nav=nav,
        ad_page=AdPage(device),
        chest_page=ChestPage(device),
        ad_video_page=AdVideoPage(device),
    )

    tasks = []
    for key in selected:
        if key == "watch-video":
            tasks.append(WatchVideoTask(
                max_videos=args.max_videos,
                sample_interval=args.sample_interval,
                epsilon=args.epsilon,
                max_dead=args.max_dead,
                max_watch_per_video=args.max_watch,
                like_prob=like_prob,
                comment_prob=comment_prob,
                favorite_prob=favorite_prob,
                swipe_delay_min=args.swipe_delay_min,
                swipe_delay_max=args.swipe_delay_max,
            ))
        elif key == "watch-ad":
            tasks.append(WatchAdTask(
                sample_interval=args.ad_interval,
                max_wait=args.ad_max_wait,
                max_rounds=args.max_ads,
                max_failures=args.ad_max_failures,
                probe_timeout=args.ad_probe_timeout,
                probe_interval=args.ad_probe_interval,
                back_delay_min=args.ad_back_delay_min,
                back_delay_max=args.ad_back_delay_max,
                live_wait=args.ad_live_wait,
            ))
        elif key == "watch-ad-video":
            tasks.append(WatchAdVideoTask(
                max_videos=args.max_ad_videos,
                like_prob=like_prob,
                comment_prob=comment_prob,
                favorite_prob=favorite_prob,
                swipe_delay_min=args.swipe_delay_min,
                swipe_delay_max=args.swipe_delay_max,
            ))
        elif key == "watch-continuous-ad":
            tasks.append(WatchContinuousAdTask(
                max_videos=args.max_ad_videos,
                swipe_delay_min=args.swipe_delay_min,
                swipe_delay_max=args.swipe_delay_max,
            ))
        elif key == "claim-chest":
            tasks.append(ClaimChestTask())

    log_names = "、".join(t.name for t in tasks)
    print(f"本次执行任务：{log_names}")

    try:
        ok = TaskRunner(ctx, tasks).run()
    except KeyboardInterrupt:
        print("\n已停止。")
        return 130
    return 0 if ok else 1
