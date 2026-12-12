# -*- coding: utf-8 -*-
"""命令行入口。"""
import argparse
import json
import logging
import sys
import time
import unicodedata
from pathlib import Path

from .apps.registry import (DEFAULT_APP_KEY, UnknownAppError, format_app_list,
                            get_app)
from .apps.session import AppSession
from .device import Device, DeviceError
from .orchestrator import PlanRunner
from .plan import PlanError, format_plan, load_plan, plan_fingerprint
from .runner import TaskRunner
from .runtime.checkpoint import RunState
from .runtime.context import bind_context, update_context
from .runtime.incident import IncidentRecorder
from .runtime.logging import setup_logging
from .runtime.recovery import RecoverySettings
from .runtime.state import (DeviceLockError, StateStore, device_lock,
                            safe_name, state_date)
from .tasks.registry import build_task, parse_task_list

log = logging.getLogger(__name__)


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
    task_app = get_app() if app is None else app
    specs = task_app.tasks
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

        mapping = task_app.cli_task_params.get(key, {})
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
    """按应用提供的映射从命令行参数生成任务构造参数。"""
    task_app = get_app() if app is None else app
    specs = task_app.tasks
    params: dict[str, dict] = {}
    for key in specs:
        mapping = task_app.cli_task_params.get(key, {})
        values = {name: getattr(args, dest) for name, dest in mapping.items()}
        disable_dest = task_app.cli_interaction_disable_dest
        if disable_dest and getattr(args, disable_dest, False):
            for name in task_app.cli_interaction_params:
                if name in values:
                    values[name] = 0.0
        params[key] = values
    return params


def build_parser(app=None) -> argparse.ArgumentParser:
    app = get_app() if app is None else app
    p = argparse.ArgumentParser(
        prog="main.py",
        description=f"连接 Android 手机，打开{app.label}并进入应用起点页执行任务"
                    "（--tasks 临时选择，或用 --config 按编排配置循环执行）",
    )
    p.add_argument("-s", "--serial", help="设备 serial，如 46HDU19105006732 或 192.168.110.97:5555")
    p.add_argument("--open-only", action="store_true",
                   help="只打开应用并停在起点页，不执行任务")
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
                   help="任务键、别名或中文名，逗号分隔（默认 all；与 --config 二选一）")
    p.add_argument("--list-tasks", action="store_true", help="列出可用任务后退出")
    p.add_argument("--app", default=None, metavar="APP",
                   help=f"应用键或别名（默认 {DEFAULT_APP_KEY}）；只能与 --tasks 一起使用")
    p.add_argument("--list-apps", action="store_true",
                   help="列出可用应用后退出")
    if app.cli_arguments is not None:
        app.cli_arguments(p)
    cli_dests = {action.dest for action in p._actions}
    mapped_dests = {
        dest for mapping in app.cli_task_params.values()
        for dest in mapping.values()
    }
    if app.cli_interaction_disable_dest is not None:
        mapped_dests.add(app.cli_interaction_disable_dest)
    missing_dests = sorted(mapped_dests - cli_dests)
    if missing_dests:
        raise ValueError(
            f"应用 {app.key!r} 的 CLI 参数映射缺少选项: "
            f"{', '.join(missing_dests)}")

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
    arguments = sys.argv[1:] if argv is None else list(argv)
    selector = argparse.ArgumentParser(add_help=False)
    selector.add_argument("--app")
    selected, _ = selector.parse_known_args(arguments)
    try:
        parser_app = get_app(selected.app)
    except UnknownAppError as e:
        print(e, file=sys.stderr)
        return 2
    parser = build_parser(parser_app)
    args = parser.parse_args(arguments)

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
