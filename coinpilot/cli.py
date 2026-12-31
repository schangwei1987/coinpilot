# -*- coding: utf-8 -*-
"""命令行入口。"""
import argparse
import json
import logging
import sys
import unicodedata
from pathlib import Path

from .apps.registry import (DEFAULT_APP_KEY, UnknownAppError, format_app_list,
                            get_app, list_apps)
from .execution import (DeviceTarget, ExecutionRequest, LogOptions,
                        ResumeMode, RunPaths, TaskRequest, run_execution)
from .plan import PlanError, format_plan, load_plan
from .runtime.recovery import RecoverySettings
from .runtime.state import StateStore, safe_name, state_date
from .tasks.registry import parse_task_list
from .version import VERSION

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


def _format_app_task_list(parser: argparse.ArgumentParser, task_app) -> list[str]:
    options = _option_map(parser)
    specs = task_app.tasks
    lines = [f"应用：{task_app.label}（{task_app.key}）", "", "可用任务："]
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
    return lines


def format_task_list(parser: argparse.ArgumentParser, app=None) -> str:
    """渲染 ``--list-tasks``：命令行选项 + 仅配置文件参数。

    ``app`` 为 None 时列出所有已注册应用。
    """
    apps = list_apps() if app is None else [app]
    lines: list[str] = []
    for index, task_app in enumerate(apps):
        if index:
            lines.append("")
        lines.extend(_format_app_task_list(parser, task_app))

    lines.append("")
    lines.append("命令行 = --tasks 模式可传的选项（括号内为配置文件参数名）；"
                 "仅配置 = 只能在 --config 的 [tasks.params] 里设置。")
    if app is not None:
        lines.append(f"当前应用：{app.label}（{app.key}）")
    else:
        keys = "、".join(f"{profile.key}（{profile.label}）" for profile in apps)
        lines.append(f"应用：{keys}；用 --app <key> 切换")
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
    """构建命令行解析器。

    ``app`` 为 None 时包含所有已注册应用的命令行参数（默认执行应用仍为
    ``DEFAULT_APP_KEY``）；传入具体应用时只包含该应用的参数。
    """
    if app is None:
        apps = list_apps()
        default_app = get_app(DEFAULT_APP_KEY)
        app_list = "、".join(f"{p.key}（{p.label}）" for p in apps)
        description = (
            f"连接 Android 手机，打开{default_app.label}（默认应用）并进入应用"
            "起点页执行任务（--tasks 临时选择，或用 --config 按编排配置循环"
            f"执行）；--app 可切换应用：{app_list}")
    else:
        apps = [app]
        default_app = app
        description = (
            f"连接 Android 手机，打开{app.label}并进入应用起点页执行任务"
            "（--tasks 临时选择，或用 --config 按编排配置循环执行）")
    p = argparse.ArgumentParser(prog="main.py", description=description)
    p.add_argument("-s", "--serial", help="设备 serial，如 46HDU19105006732 或 192.168.110.97:5555")
    p.add_argument("--open-only", action="store_true",
                   help="只打开应用并停在起点页（快手：去赚钱；河马：福利中心），"
                        "不执行任务")
    p.add_argument("-c", "--config", metavar="FILE",
                   help="任务编排配置文件（.toml / .json），按配置逐项执行并循环；"
                        "示例见 configs/daily.toml")
    p.add_argument("--job-file", metavar="FILE",
                   help="执行机器生成的作业文件；结果和日志写入作业文件所在目录")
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
    all_app_keys = ", ".join(a.key for a in list_apps())
    p.add_argument("--app", default=None, metavar="APP",
                   help=f"应用键或别名（默认 {DEFAULT_APP_KEY}；"
                        f"可用：{all_app_keys}）；"
                        "只能与 --tasks 一起使用")
    p.add_argument("--list-apps", action="store_true",
                   help="列出可用应用后退出")
    p.add_argument("--device-apps", action="store_true",
                   help="只连接设备并打印已支持应用的安装状态与版本后退出")
    for profile in apps:
        if profile.cli_arguments is not None:
            profile.cli_arguments(p)
    cli_dests = {action.dest for action in p._actions}
    for profile in apps:
        mapped_dests = {
            dest for mapping in profile.cli_task_params.values()
            for dest in mapping.values()
        }
        if profile.cli_interaction_disable_dest is not None:
            mapped_dests.add(profile.cli_interaction_disable_dest)
        missing_dests = sorted(mapped_dests - cli_dests)
        if missing_dests:
            raise ValueError(
                f"应用 {profile.key!r} 的 CLI 参数映射缺少选项: "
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
    p.add_argument("-V", "--version", action="store_true",
                   help="显示版本号后退出")
    return p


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


def _print_device_apps(serial: str | None) -> int:
    """连接设备并打印已支持应用的安装状态与版本，不执行任务。"""
    from .apps.inventory import collect
    from .device import Device, DeviceError

    try:
        device = Device(serial)
    except DeviceError as e:
        print(f"设备连接失败: {e}", file=sys.stderr)
        return 2
    try:
        apps = collect(lambda command: device.shell(command, timeout=30.0))
    except Exception as e:
        print(f"读取应用版本失败: {e}", file=sys.stderr)
        return 1

    print(f"设备 {device.serial} 应用版本：")
    for app in apps:
        if not app.get("installed"):
            print(f"  {app['label']}  {app['package']}  未安装")
            continue
        version = app.get("version_name") or "-"
        code = app.get("version_code")
        detail = f"{version} ({code})" if code else version
        updated = app.get("updated_at") or "-"
        print(f"  {app['label']}  {app['package']}  {detail}  "
              f"更新 {updated}")
    return 0


def _job_file_conflict(args) -> str:
    checks = (
        ("--config", args.config is not None),
        ("--tasks", args.tasks is not None),
        ("--app", args.app is not None),
        ("-s/--serial", args.serial is not None),
        ("--open-only", args.open_only),
        ("--rounds", args.rounds is not None),
        ("--dry-run", args.dry_run),
        ("--status", args.status),
        ("--fresh", args.fresh),
        ("--fleet/--devices/--all-devices",
         bool(args.fleet or args.devices or args.all_devices)),
        ("--sync-start/--no-sync-start", args.sync_start is not None),
        ("--require-all", args.require_all),
        ("--only-apps", args.only_apps is not None),
        ("--start-lead", args.start_lead != 15.0),
        ("--start-at", args.start_at is not None),
        ("--log-dir", args.log_dir is not None),
        ("--log-level", args.log_level is not None),
        ("--no-log-file", args.no_log_file),
        ("--inspect", args.inspect),
        ("--watch", args.watch),
        ("--dump-ui", args.dump_ui is not None),
        ("-v/--verbose", args.verbose),
        ("--list-tasks", args.list_tasks),
        ("--list-apps", args.list_apps),
        ("--device-apps", args.device_apps),
    )
    for name, present in checks:
        if present:
            return name
    return ""


def main(argv=None) -> int:
    _fix_console_encoding()
    arguments = sys.argv[1:] if argv is None else list(argv)
    selector = argparse.ArgumentParser(add_help=False)
    selector.add_argument("--app")
    selected, _ = selector.parse_known_args(arguments)
    try:
        parser_app = get_app(selected.app) if selected.app is not None else None
    except UnknownAppError as e:
        print(e, file=sys.stderr)
        return 2
    parser = build_parser(parser_app)
    args = parser.parse_args(arguments)

    if args.version:
        print(f"CoinPilot {VERSION}")
        return 0

    if args.job_file:
        conflict = _job_file_conflict(args)
        if conflict:
            print(f"--job-file 不能与 {conflict} 同时使用", file=sys.stderr)
            return 2
        from .job_mode import JobFileError, run_job_file
        try:
            return run_job_file(args.job_file)
        except JobFileError as e:
            print(f"作业文件错误: {e}", file=sys.stderr)
            return 2

    if args.fleet or args.devices or args.all_devices:
        from .fleet import run_fleet
        return run_fleet(args)

    if args.list_apps:
        print(format_app_list())
        return 0

    if args.list_tasks:
        list_app = None
        if args.app is not None:
            try:
                list_app = get_app(args.app)
            except UnknownAppError as e:
                print(e, file=sys.stderr)
                return 2
        print(format_task_list(parser, list_app))
        return 0

    if args.device_apps:
        return _print_device_apps(args.serial)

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

    log_root = args.log_dir or (
        plan.logging.dir if plan is not None else "logs")
    state_root = (plan.resume.state_dir if plan is not None else "state")
    incident_root = (plan.recovery.incident_dir if plan is not None
                     else RecoverySettings().incident_dir)
    paths = RunPaths(
        log_root=Path(log_root),
        state_root=Path(state_root),
        incident_root=Path(incident_root),
    )

    level_name = args.log_level or (
        plan.logging.level if plan is not None else "INFO")
    level = logging.DEBUG if args.verbose else getattr(
        logging, level_name.upper(), logging.INFO)
    log_options = LogOptions(
        level=level,
        console=(plan.logging.console if plan is not None else True),
        file=((plan.logging.file if plan is not None else True)
              and not args.no_log_file),
        jsonl=((plan.logging.jsonl if plan is not None else True)
               and not args.no_log_file),
        ring_size=(plan.logging.log_tail_lines if plan is not None else 500),
        max_bytes=(plan.logging.max_bytes if plan is not None else 10_000_000),
        backup_count=(plan.logging.backup_count if plan is not None else 10),
    )

    task_requests: tuple[TaskRequest, ...] = ()
    if plan is None:
        params_for = build_task_params(args, app)
        task_requests = tuple(
            TaskRequest(app=app.key, key=key,
                        params=params_for.get(key, {}))
            for key in selected
        )

    request = ExecutionRequest(
        device=DeviceTarget(address=args.serial),
        paths=paths,
        log=log_options,
        app=app.key,
        plan=plan,
        tasks=task_requests,
        resume=ResumeMode.FRESH if args.fresh else ResumeMode.CONTINUE,
        open_only=args.open_only,
        start_at=args.start_at,
        skip_empty_plan=bool(args.only_apps),
        inspect=args.inspect,
        watch=args.watch,
        dump_ui=args.dump_ui,
    )
    return run_execution(request)
