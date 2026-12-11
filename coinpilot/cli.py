# -*- coding: utf-8 -*-
"""命令行入口。"""
import argparse
import json
import logging
import sys
import time
import unicodedata
from pathlib import Path

from . import config
from .apps.registry import UnknownAppError, format_app_list, get_app
from .apps.session import AppSession
from .device import Device, DeviceError
from .orchestrator import PlanRunner
from .plan import PlanError, format_plan, load_plan, plan_fingerprint
from .recognizer import Recognizer
from .runner import TaskRunner
from .runtime.checkpoint import RunState
from .runtime.context import bind_context, update_context
from .runtime.incident import IncidentRecorder
from .runtime.logging import setup_logging
from .runtime.recovery import RecoverySettings
from .runtime.state import (DeviceLockError, StateStore, device_lock,
                            safe_name, state_date)
from .tasks.registry import TASK_SPECS, build_task, parse_task_list

log = logging.getLogger(__name__)


# 任务构造参数名 -> argparse dest。
#
# 这份表是「--list-tasks 显示什么」和「--tasks 模式怎么取值」的唯一来源：
# 列表里写出的选项一定真的能传，能传的选项也一定会在列表里出现。
# 没有列在表里的构造参数只能在 --config 的 [tasks.params] 里设置。
TASK_PARAM_CLI: dict[str, dict[str, str]] = {
    "watch-video": {
        "max_videos": "max_videos",
        "sample_interval": "sample_interval",
        "epsilon": "epsilon",
        "max_dead": "max_dead",
        "max_watch_per_video": "max_watch",
        "like_prob": "like_prob",
        "comment_prob": "comment_prob",
        "favorite_prob": "favorite_prob",
        "swipe_delay_min": "swipe_delay_min",
        "swipe_delay_max": "swipe_delay_max",
    },
    "watch-ad": {
        "sample_interval": "ad_interval",
        "max_wait": "ad_max_wait",
        "max_rounds": "max_ads",
        "max_failures": "ad_max_failures",
        "probe_timeout": "ad_probe_timeout",
        "probe_interval": "ad_probe_interval",
        "back_delay_min": "ad_back_delay_min",
        "back_delay_max": "ad_back_delay_max",
        "live_wait": "ad_live_wait",
    },
    "watch-ad-video": {
        "max_videos": "max_ad_videos",
        "sample_interval": "sample_interval",
        "epsilon": "epsilon",
        "max_dead": "max_dead",
        "max_watch_per_video": "max_watch",
        "like_prob": "like_prob",
        "comment_prob": "comment_prob",
        "favorite_prob": "favorite_prob",
        "swipe_delay_min": "swipe_delay_min",
        "swipe_delay_max": "swipe_delay_max",
    },
    "watch-continuous-ad": {
        "max_videos": "max_ad_videos",
        "swipe_delay_min": "swipe_delay_min",
        "swipe_delay_max": "swipe_delay_max",
    },
    "watch-short-drama": {
        "max_minutes": "short_drama_minutes",
        "max_episodes": "max_episodes",
        "max_dramas": "max_dramas",
        "sample_interval": "drama_interval",
        "max_dead": "drama_max_dead",
        "episode_seconds_min": "drama_episode_min",
        "episode_seconds_max": "drama_episode_max",
        "rotate_minutes_min": "drama_rotate_min",
        "rotate_minutes_max": "drama_rotate_max",
        "swipe_delay_min": "swipe_delay_min",
        "swipe_delay_max": "swipe_delay_max",
    },
    "watch-hot-drama": {
        "max_minutes": "hot_drama_minutes",
        "max_points": "max_hot_points",
        "sample_interval": "hot_drama_interval",
        "stall_seconds": "hot_drama_stall",
        "max_dead": "hot_drama_max_dead",
        "minutes_per_point": "hot_drama_per_point",
    },
    "checkin-phone": {
        "max_rounds": "max_checkin",
    },
    "watch-novel": {
        "max_minutes": "novel_minutes",
        "max_pages": "max_novel_pages",
        "max_books": "max_novel_books",
        "page_interval_min": "novel_page_interval_min",
        "page_interval_max": "novel_page_interval_max",
    },
    "claim-chest": {},
}

_INTERACTION_PARAMS = ("like_prob", "comment_prob", "favorite_prob")


def _fix_console_encoding():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def _option_map(parser: argparse.ArgumentParser) -> dict[str, str]:
    """argparse dest -> 首选长选项（如 ``novel_minutes`` -> ``--novel-minutes``）。"""
    options: dict[str, str] = {}
    for action in parser._actions:
        longs = [s for s in action.option_strings if s.startswith("--")]
        if longs:
            options[action.dest] = longs[0]
    return options


def _display_width(text: str) -> int:
    """终端显示宽度：中日韩全角字符算 2 列。"""
    return sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
               for ch in text)


def _wrap_items(prefix: str, items: list[str], indent: str,
                width: int = 108) -> list[str]:
    """把逗号分隔的条目按显示宽度折行，保持续行对齐。"""
    head = indent + prefix
    cont = indent + " " * _display_width(prefix)
    lines: list[str] = []
    line = head
    for item in items:
        sep = "" if line in (head, cont) else ", "
        candidate = line + sep + item
        if line not in (head, cont) and _display_width(candidate) > width:
            lines.append(line + ",")
            line = cont + item
        else:
            line = candidate
    lines.append(line)
    return lines


def format_task_list(parser: argparse.ArgumentParser, app=None) -> str:
    """渲染 ``--list-tasks``：命令行选项 + 仅配置文件参数。"""
    options = _option_map(parser)
    specs = TASK_SPECS if app is None else app.tasks
    lines = ["可用任务："] if app is None else [
        f"应用：{app.label}（{app.key}）", "", "可用任务："]
    for key, spec in specs.items():
        lines.append(f"  {key:<20} {spec.label}")
        if spec.resume_policy != "auto":
            lines.append(f"  {'':<20} 断点: {spec.resume_policy}")
        params = spec.param_names()
        if not params:
            lines.append(f"  {'':<20} 参数: （无）")
            continue

        mapping = (TASK_PARAM_CLI.get(key, {})
                   if (app is None or app.key == "kuaishou") else {})
        cli_items: list[str] = []
        config_only: list[str] = []
        for name in params:
            dest = mapping.get(name)
            flag = options.get(dest) if dest else None
            if flag:
                cli_items.append(f"{flag} ({name})")
            else:
                config_only.append(name)

        indent = " " * 23
        if cli_items:
            lines.extend(_wrap_items("命令行: ", cli_items, indent))
        if config_only:
            lines.extend(_wrap_items("仅配置: ", config_only, indent))

    lines.append(f"  {'all':<20} 全部任务")
    lines.append("")
    lines.append("命令行 = --tasks 模式可传的选项（括号内为配置文件参数名）；"
                 "仅配置 = 只能在 --config 的 [tasks.params] 里设置。")
    if app is not None:
        lines.append(f"当前应用：{app.label}（{app.key}）")
    lines.append("批量/循环执行：python main.py --config configs/daily.toml")
    return "\n".join(lines)


def build_task_params(args: argparse.Namespace, app=None) -> dict[str, dict]:
    """按 ``TASK_PARAM_CLI`` 从命令行参数生成每个任务的构造参数。

    指定 app 时只生成该应用的任务；非快手应用暂时没有专用命令行选项，
    返回空参数表（只能走 --config 的 [tasks.params]）。
    """
    specs = TASK_SPECS if app is None else app.tasks
    params: dict[str, dict] = {}
    for key in specs:
        mapping = (TASK_PARAM_CLI.get(key, {})
                   if (app is None or app.key == "kuaishou") else {})
        values = {name: getattr(args, dest) for name, dest in mapping.items()}
        if args.no_interact:
            for name in _INTERACTION_PARAMS:
                if name in values:
                    values[name] = 0.0
        params[key] = values
    return params


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="main.py",
        description="连接 Android 手机，打开快手极速版，在「去赚钱」页执行任务"
                    "（--tasks 临时选择，或用 --config 按编排配置循环执行）",
    )
    p.add_argument("-s", "--serial", help="设备 serial，如 46HDU19105006732 或 192.168.110.97:5555")
    p.add_argument("--open-only", action="store_true",
                   help="只打开应用并停在「去赚钱」页，不执行任务")
    p.add_argument("-c", "--config", metavar="FILE",
                   help="任务编排配置文件（.toml / .json），按配置逐项执行并循环；"
                        "示例见 configs/daily.toml")
    p.add_argument("--rounds", type=int, default=None, metavar="N",
                   help="覆盖配置文件的循环轮数（0 = 无限循环）")
    p.add_argument("--dry-run", action="store_true",
                   help="只解析 --config 并打印每轮任务/参数（含随机抽样），不连接设备")
    p.add_argument("--status", action="store_true",
                   help="查看当天任务级断点状态后退出（需要 --config）")
    p.add_argument("--fresh", action="store_true",
                   help="归档当天断点状态并重新开始（需要 --config）")
    p.add_argument("--fleet", metavar="FILE",
                   help="多设备清单（.toml），每台设备一个 worker 进程")
    p.add_argument("--devices", metavar="LIST",
                   help="多设备 serial，逗号分隔；无线地址需带端口")
    p.add_argument("--all-devices", action="store_true",
                   help="对 adb 当前所有设备并行执行")
    p.add_argument("--sync-start", dest="sync_start", action="store_true",
                   default=None, help="多设备同时开始（默认开启）")
    p.add_argument("--no-sync-start", dest="sync_start", action="store_false",
                   help="多设备各自开始，不做同步 barrier")
    p.add_argument("--start-lead", type=float, default=15.0, metavar="SEC",
                   help="同步启动前的准备时间，默认 15 秒")
    p.add_argument("--require-all", action="store_true",
                   help="任一设备预连接失败则整体退出")
    p.add_argument("--only-apps", metavar="LIST",
                   help="只执行指定应用（逗号分隔）")
    p.add_argument("--start-at", type=float, default=None,
                   help=argparse.SUPPRESS)
    p.add_argument("--tasks", default=None, metavar="LIST",
                   help="要执行的任务，逗号分隔：watch-video, watch-ad, "
                        "watch-ad-video, watch-continuous-ad, "
                        "watch-short-drama, watch-hot-drama, checkin-phone, "
                        "watch-novel, claim-chest, all；"
                        "也接受中文名（默认 all；与 --config 二选一）")
    p.add_argument("--list-tasks", action="store_true", help="列出可用任务后退出")
    p.add_argument("--app", default=None, metavar="APP",
                   help="应用键或别名（默认 kuaishou）；只能与 --tasks 一起使用")
    p.add_argument("--list-apps", action="store_true",
                   help="列出可用应用后退出")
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

    d = p.add_argument_group("看短剧领金币")
    d.add_argument("--short-drama-minutes", type=float,
                   default=config.SHORT_DRAMA_MAX_MINUTES,
                   help=f"调试用累计观看上限分钟数（0 = 不限，默认按「查看收益」"
                        f"结束），默认 {config.SHORT_DRAMA_MAX_MINUTES:g}")
    d.add_argument("--max-episodes", type=int, default=0,
                   help="调试用：最多看 N 集后结束（0 = 按结束条件）")
    d.add_argument("--max-dramas", type=int, default=0,
                   help="调试用：最多看 N 部短剧后结束（0 = 按结束条件）")
    d.add_argument("--drama-interval", type=float,
                   default=config.SHORT_DRAMA_SAMPLE_INTERVAL,
                   help=f"集数/完成状态轮询间隔秒数，"
                        f"默认 {config.SHORT_DRAMA_SAMPLE_INTERVAL:g}")
    d.add_argument("--drama-episode-min", type=float,
                   default=config.SHORT_DRAMA_EPISODE_SECONDS_MIN,
                   help=f"每集最少看多少秒后上滑下一集，"
                        f"默认 {config.SHORT_DRAMA_EPISODE_SECONDS_MIN:g}")
    d.add_argument("--drama-episode-max", type=float,
                   default=config.SHORT_DRAMA_EPISODE_SECONDS_MAX,
                   help=f"每集最多看多少秒后上滑下一集，"
                        f"默认 {config.SHORT_DRAMA_EPISODE_SECONDS_MAX:g}")
    d.add_argument("--drama-rotate-min", type=float,
                   default=config.SHORT_DRAMA_ROTATE_MINUTES_MIN,
                   help=f"一部短剧最少看多少分钟后换下一部，"
                        f"默认 {config.SHORT_DRAMA_ROTATE_MINUTES_MIN:g}")
    d.add_argument("--drama-rotate-max", type=float,
                   default=config.SHORT_DRAMA_ROTATE_MINUTES_MAX,
                   help=f"一部短剧最多看多少分钟后换下一部，"
                        f"默认 {config.SHORT_DRAMA_ROTATE_MINUTES_MAX:g}")
    d.add_argument("--drama-max-dead", type=int,
                   default=config.SHORT_DRAMA_MAX_DEAD,
                   help=f"连续多少条信息流没有短剧入口后结束，"
                        f"默认 {config.SHORT_DRAMA_MAX_DEAD}")

    h = p.add_argument_group("看热门短剧得海量金币")
    h.add_argument("--hot-drama-minutes", type=float,
                   default=config.HOT_DRAMA_MAX_MINUTES,
                   help=f"调试用累计观看上限分钟数（0 = 直到任务行 X/5 满），"
                        f"默认 {config.HOT_DRAMA_MAX_MINUTES:g}")
    h.add_argument("--max-hot-points", type=int, default=0,
                   help="调试用：最多完成 N 次 20 分钟进度后结束（0 = 按结束条件）")
    h.add_argument("--hot-drama-per-point", type=float,
                   default=config.HOT_DRAMA_MINUTES_PER_POINT,
                   help=f"每累计观看多少分钟计 1 次进度，"
                        f"默认 {config.HOT_DRAMA_MINUTES_PER_POINT:g}")
    h.add_argument("--hot-drama-interval", type=float,
                   default=config.HOT_DRAMA_SAMPLE_INTERVAL,
                   help=f"倒计时采样间隔秒数，"
                        f"默认 {config.HOT_DRAMA_SAMPLE_INTERVAL:g}")
    h.add_argument("--hot-drama-stall", type=float,
                   default=config.HOT_DRAMA_STALL_SECONDS,
                   help=f"倒计时多少秒不动判定停帧并上滑，"
                        f"默认 {config.HOT_DRAMA_STALL_SECONDS:g}")
    h.add_argument("--hot-drama-max-dead", type=int,
                   default=config.HOT_DRAMA_MAX_DEAD,
                   help=f"连续停帧/恢复失败多少次后结束，"
                        f"默认 {config.HOT_DRAMA_MAX_DEAD}")

    c = p.add_argument_group("连续打卡白拿新款手机")
    c.add_argument("--max-checkin", type=int,
                   default=config.CHECKIN_MAX_ROUNDS,
                   help=f"调试用：最多点击多少次打卡子任务后结束，"
                        f"默认 {config.CHECKIN_MAX_ROUNDS}")

    n = p.add_argument_group("看小说领金币")
    n.add_argument("--novel-minutes", type=float,
                   default=config.NOVEL_MAX_MINUTES,
                   help=f"累计阅读多少分钟后结束（0 = 不限），"
                        f"默认 {config.NOVEL_MAX_MINUTES:g}")
    n.add_argument("--max-novel-pages", type=int, default=0,
                   help="调试用：最多翻 N 页后结束（0 = 按结束条件）")
    n.add_argument("--max-novel-books", type=int, default=0,
                   help="调试用：最多打开 N 本小说后结束（0 = 按结束条件）")
    n.add_argument("--novel-page-interval-min", type=float,
                   default=config.NOVEL_PAGE_INTERVAL_MIN,
                   help=f"两次翻页之间最短随机间隔，"
                        f"默认 {config.NOVEL_PAGE_INTERVAL_MIN:g}s")
    n.add_argument("--novel-page-interval-max", type=float,
                   default=config.NOVEL_PAGE_INTERVAL_MAX,
                   help=f"两次翻页之间最长随机间隔，"
                        f"默认 {config.NOVEL_PAGE_INTERVAL_MAX:g}s")

    p.add_argument("--log-dir", default=None, metavar="DIR",
                   help="日志根目录；默认取配置 [logging].dir，未配置时为 logs")
    p.add_argument("--log-level", default=None,
                   choices=("DEBUG", "INFO", "WARNING", "ERROR"),
                   help="日志级别；默认取配置 [logging].level，未配置时为 INFO")
    p.add_argument("--no-log-file", action="store_true",
                   help="只输出到控制台，不写 run.log / events.jsonl")
    p.add_argument("--inspect", action="store_true",
                   help="打印当前界面的模块识别结果后退出（调试用）")
    p.add_argument("--watch", action="store_true",
                   help="配合 --inspect 使用：每 2 秒刷新一次识别结果")
    p.add_argument("--dump-ui", metavar="DIR",
                   help="把当前界面的截图和控件树保存到 DIR 后退出（调试定位用）")
    p.add_argument("-v", "--verbose", action="store_true", help="输出调试日志")
    return p


def _execute(args, plan, selected, app, run_log) -> int:
    """连接设备并执行任务；日志初始化在 main() 里完成。"""
    try:
        device = Device(args.serial)
    except DeviceError as e:
        log.error("设备连接失败: %s", e)
        return 2
    update_context(device=device.serial, app=app.key)

    session = AppSession(device, app)

    if args.inspect:
        recognizer = session.recognizer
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

    if plan is not None and args.only_apps and not plan.enabled_items():
        log.info("应用过滤后没有可执行任务，退出")
        return 0

    if not session.ensure_home():
        log.error("无法进入「%s」起点页", app.label)
        return 1

    if args.open_only:
        log.info("已打开%s并进入起点页", app.label)
        return 0

    if args.start_at is not None:
        delay = float(args.start_at) - time.time()
        if delay > 0:
            log.info("同步启动：等待 %.1f 秒", delay)
            time.sleep(delay)

    recovery = plan.recovery if plan is not None else RecoverySettings()
    incident = IncidentRecorder(
        device, root=recovery.incident_dir,
        device_label=device.serial, app=app.key,
        log_tail=run_log.recent)
    removed = incident.cleanup(recovery.keep_days)
    if removed:
        log.info("已清理 %d 个过期事故目录", removed)

    ctx = session.make_context()
    ctx.recovery = recovery
    ctx.incident = incident

    if plan is not None:
        log.info("按配置文件执行：%s", plan.source)
        try:
            if plan.resume.enabled:
                store = StateStore(
                    root=plan.resume.state_dir,
                    device=device.serial,
                    plan_key=plan.state_key,
                    date=state_date(reset_hour=plan.day_reset_hour),
                )
                plan_hash = plan_fingerprint(plan.source)
                if args.fresh:
                    backup = store.reset()
                    if backup is not None:
                        log.info("已归档旧断点状态: %s", backup)
                else:
                    existing = store.load()
                    old_hash = (existing.get("plan") or {}).get("sha256")
                    if old_hash and old_hash != plan_hash:
                        log.warning("配置文件内容已变化；断点仍按 id 续跑，"
                                    "如需重新开始请用 --fresh")
                try:
                    with device_lock(root=plan.resume.state_dir,
                                     device=device.serial, timeout=0):
                        state = RunState(
                            store, plan, device=device.serial,
                            run_id=run_log.run_id,
                            plan_hash=plan_hash,
                            resumable=True,
                        )
                        ok = PlanRunner(
                            ctx, plan,
                            session_factory=lambda profile: AppSession(
                                device, profile),
                            state=state,
                            recovery=recovery,
                            incident=incident,
                        ).run()
                except DeviceLockError as e:
                    log.error("断点锁冲突: %s", e)
                    return 1
            else:
                if args.fresh:
                    log.info("断点续跑已关闭，--fresh 不生效")
                ok = PlanRunner(
                    ctx, plan,
                    session_factory=lambda profile: AppSession(device, profile),
                    recovery=recovery,
                    incident=incident,
                ).run()
        except KeyboardInterrupt:
            log.info("已停止。")
            return 130
        return 0 if ok else 1

    params_for = build_task_params(args, app)
    tasks = [build_task(key, params_for.get(key, {}), specs=app.tasks)
             for key in selected]

    log_names = "、".join(t.name for t in tasks)
    log.info("本次执行任务：%s", log_names)

    try:
        ok = TaskRunner(ctx, tasks, recovery=recovery,
                        incident=incident).run()
    except KeyboardInterrupt:
        log.info("已停止。")
        return 130
    return 0 if ok else 1


def _print_status(plan, serial: str = None) -> int:
    """打印当天任务级断点状态，不连接设备。"""
    if not plan.resume.enabled:
        print("该方案已关闭断点续跑（[resume].enabled = false）")
        return 0

    root = Path(plan.resume.state_dir)
    plan_key = safe_name(plan.state_key)
    date = state_date(reset_hour=plan.day_reset_hour)

    if serial:
        paths = [root / safe_name(serial) / plan_key / f"{date}.json"]
    else:
        paths = StateStore.find(root, plan.state_key, date)
    paths = [path for path in paths if path.exists()]

    if not paths:
        print(f"没有找到 {date} 的断点状态"
              f"（方案 {plan.state_key}，目录 {plan.resume.state_dir}）")
        return 0

    for path in paths:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            print(f"{path}: 读取失败: {e}")
            continue

        device = data.get("device") or path.parent.parent.name
        print(f"设备: {device}  日期: {data.get('date', date)}  "
              f"方案: {plan.state_key}")

        rounds = data.get("rounds", {})
        keys = sorted(rounds, key=lambda k: int(k) if str(k).isdigit() else 0)
        for round_key in keys:
            round_data = rounds[round_key]
            print(f"  第 {round_key} 轮: {round_data.get('status', '?')}")
            for item_id, item in round_data.get("items", {}).items():
                extra = (f" attempts={item.get('attempts', 0)}"
                         f" duration={item.get('duration_s', 0)}s")
                if item.get("error"):
                    extra += f" error={item['error']}"
                print(f"    {item_id:<28} [{item.get('status', '?')}]{extra}")
        print()
    return 0


def main(argv=None) -> int:
    _fix_console_encoding()
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.fleet or args.devices or args.all_devices:
        from .fleet import run_fleet
        return run_fleet(args)

    if args.list_apps:
        print(format_app_list())
        return 0

    if args.list_tasks:
        try:
            list_app = get_app(args.app)
        except UnknownAppError as e:
            print(e, file=sys.stderr)
            return 2
        print(format_task_list(parser, list_app))
        return 0

    plan = None
    selected = None
    app = None
    if args.config:
        if args.tasks is not None:
            print("--config 与 --tasks 不能同时使用（配置里已指定任务列表）",
                  file=sys.stderr)
            return 2
        if args.app:
            print("--app 只能与 --tasks 一起使用；"
                  "配置里用 default_app / app 指定应用", file=sys.stderr)
            return 2
        try:
            plan = load_plan(args.config)
            if args.rounds is not None:
                if args.rounds < 0:
                    raise PlanError("--rounds 不能为负数")
                plan.rounds = args.rounds
        except PlanError as e:
            print(f"配置文件错误: {e}", file=sys.stderr)
            return 2

        if args.only_apps:
            try:
                allowed = {
                    get_app(part.strip()).key
                    for part in str(args.only_apps).replace("，", ",").split(",")
                    if part.strip()
                }
            except UnknownAppError as e:
                print(f"--only-apps: {e}", file=sys.stderr)
                return 2
            if not allowed:
                print("--only-apps 不能为空", file=sys.stderr)
                return 2
            plan.filter_apps(allowed)

        try:
            enabled_items = plan.enabled_items()
            initial_key = (enabled_items[0].app if enabled_items
                           else plan.default_app)
            app = get_app(initial_key)
        except UnknownAppError as e:
            print(f"配置文件错误: {e}", file=sys.stderr)
            return 2

        if args.status:
            if args.fresh:
                print("--status 与 --fresh 不能同时使用", file=sys.stderr)
                return 2
            return _print_status(plan, args.serial)

        if args.dry_run:
            print(format_plan(plan))
            return 0
    else:
        if args.rounds is not None:
            print("--rounds 只能与 --config 一起使用", file=sys.stderr)
            return 2
        if args.dry_run:
            print("--dry-run 需要与 --config 一起使用", file=sys.stderr)
            return 2
        if args.status:
            print("--status 需要与 --config 一起使用", file=sys.stderr)
            return 2
        if args.fresh:
            print("--fresh 需要与 --config 一起使用", file=sys.stderr)
            return 2
        if args.only_apps:
            print("--only-apps 需要与 --config 一起使用", file=sys.stderr)
            return 2
        if args.start_at is not None:
            print("--start-at 只能由 worker 使用", file=sys.stderr)
            return 2
        try:
            app = get_app(args.app)
        except UnknownAppError as e:
            print(e, file=sys.stderr)
            return 2
        try:
            selected = parse_task_list(args.tasks, specs=app.tasks)
        except ValueError as e:
            print(e, file=sys.stderr)
            return 2

    log_dir = args.log_dir or (plan.logging.dir if plan is not None else "logs")
    level_name = args.log_level or (
        plan.logging.level if plan is not None else "INFO")
    level = logging.DEBUG if args.verbose else getattr(
        logging, level_name.upper(), logging.INFO)
    file_enabled = ((plan.logging.file if plan is not None else True)
                    and not args.no_log_file)
    jsonl_enabled = ((plan.logging.jsonl if plan is not None else True)
                     and not args.no_log_file)
    console_enabled = (plan.logging.console if plan is not None else True)
    ring_size = (plan.logging.log_tail_lines if plan is not None else 500)
    max_bytes = (plan.logging.max_bytes if plan is not None else 10_000_000)
    backup_count = (plan.logging.backup_count if plan is not None else 10)
    plan_key = (plan.name or plan.source) if plan is not None else "tasks"
    run_log = setup_logging(
        device=args.serial or "auto",
        root_dir=log_dir,
        plan_key=plan_key,
        level=level,
        console=console_enabled,
        file=file_enabled,
        jsonl=jsonl_enabled,
        ring_size=ring_size,
        max_bytes=max_bytes,
        backup_count=backup_count,
    )
    bind_context(device=args.serial or "auto", app=app.key)

    exit_code = 1
    try:
        exit_code = _execute(args, plan, selected, app, run_log)
    finally:
        run_log.finish(exit_code)
    return exit_code
