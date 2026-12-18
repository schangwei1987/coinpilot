# -*- coding: utf-8 -*-
"""启动控制面：Web 接口、代理连接、派发循环和本地 SQLite。"""
from __future__ import annotations

import argparse
import logging
import os
import signal
import ssl
import sys
import threading
from datetime import datetime
from pathlib import Path

from .agent_server import AgentServer
from .attachment_store import AttachmentStore
from .db import (LATEST_SCHEMA_VERSION, backup_database, connect,
                 current_schema_version)
from .dispatcher import ControlDispatcher
from .income import IncomeCollector
from .log_store import LogStore
from .retention import RetentionManager
from .scheduling import ScheduleScheduler
from .screen_hub import ScreenHub
from .store import ControlError, ControlStore
from .web_server import WebApp, create_http_server


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m coinpilot.control.server",
        description="coinpilot 控制面服务")
    parser.add_argument("--db", default="data/control.db",
                        help="SQLite 主库文件")
    parser.add_argument("--host", default="127.0.0.1", help="Web 监听地址")
    parser.add_argument("--port", type=int, default=8080, help="Web 端口")
    parser.add_argument("--agent-host", default="127.0.0.1",
                        help="代理连接监听地址")
    parser.add_argument("--agent-port", type=int, default=8765,
                        help="代理连接端口")
    parser.add_argument("--agent-tls-cert", default=None,
                        help="代理连接 TLS 证书文件（启用代理连接 TLS）")
    parser.add_argument("--agent-tls-key", default=None,
                        help="代理连接 TLS 私钥文件")
    parser.add_argument("--log-root", default="data/logs",
                        help="日志文件卷目录")
    parser.add_argument("--web-root", default=None, help="静态网页目录")
    parser.add_argument("--session-ttl", type=float, default=43200,
                        help="登录会话有效秒数")
    parser.add_argument("--secure-cookies", action="store_true",
                        help="HTTPS 部署时给会话 Cookie 加 Secure")
    parser.add_argument("--lease-seconds", type=float, default=30.0,
                        help="代理租约时长（秒）")
    parser.add_argument("--startup-grace", type=float, default=2.0,
                        help="启动后等待代理续租的核对窗口（秒）")
    parser.add_argument("--scheduler-interval", type=float, default=0.5,
                        help="定时调度检查间隔（秒）")
    parser.add_argument("--backup-dir", default=None,
                        help="结构迁移前的备份目录，默认数据库旁的 backups")
    parser.add_argument("--retention-days", type=float, default=14.0,
                        help="已结束尝试的日志保留天数")
    parser.add_argument("--events-retention-days", type=float, default=90.0,
                        help="事件记录保留天数")
    parser.add_argument("--retention-interval", type=float, default=3600.0,
                        help="保留清理间隔（秒）")
    parser.add_argument("--task-record-retention-days", type=float,
                        default=180.0, help="任务状态记录保留天数")
    parser.add_argument("--coin-snapshot-retention-days", type=float,
                        default=180.0, help="金币余额快照保留天数")
    parser.add_argument("--day-timezone", default="Asia/Shanghai",
                        help="任务统计自然日时区")
    parser.add_argument("--day-reset-hour", type=int, default=0,
                        help="自然日重置小时（0~23）")
    parser.add_argument("--income-cron", default="50 * * * *",
                        help="余额快照定时采集规则（cron，默认每小时第 50 分钟）；"
                             "留空或 0 表示关闭")
    parser.add_argument("--income-timezone", default="Asia/Shanghai",
                        help="余额快照定时规则使用的时区")
    parser.add_argument("--verbose", action="store_true")
    return parser


def _backup_before_migration(db_path: str | Path,
                             backup_dir: str | Path | None):
    path = Path(db_path)
    if not path.exists():
        return None
    try:
        conn = connect(path)
        try:
            version = current_schema_version(conn)
        finally:
            conn.close()
    except Exception:
        return None
    if version <= 0 or version >= LATEST_SCHEMA_VERSION:
        return None
    target_dir = (Path(backup_dir) if backup_dir is not None
                  else path.parent / "backups")
    target_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    destination = target_dir / (
        f"{path.stem}-before-v{LATEST_SCHEMA_VERSION}-{stamp}.db")
    backup_database(path, destination)
    return destination


def _agent_ssl_context(cert_file: str | None,
                       key_file: str | None) -> ssl.SSLContext | None:
    if not cert_file and not key_file:
        return None
    if not cert_file or not key_file:
        raise ValueError("代理连接 TLS 需要同时配置证书和私钥")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(certfile=cert_file, keyfile=key_file)
    return context


def _bootstrap_admin(store: ControlStore) -> None:
    if store.user_count() > 0:
        return
    username = os.environ.get("COINPILOT_ADMIN_USER", "").strip()
    password = os.environ.get("COINPILOT_ADMIN_PASSWORD", "")
    if not username or not password:
        logging.getLogger(__name__).warning(
            "尚未创建 Web 登录用户；请用 user_admin 设置或提供 "
            "COINPILOT_ADMIN_USER / COINPILOT_ADMIN_PASSWORD")
        return
    try:
        store.create_user(username, password)
        logging.getLogger(__name__).info("已创建初始登录用户 %s", username)
    except ControlError as e:
        logging.getLogger(__name__).warning("创建初始用户失败: %s", e)


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S")
    log = logging.getLogger("coinpilot.server")
    backup = _backup_before_migration(args.db, args.backup_dir)
    if backup is not None:
        log.info("数据库迁移前已备份: %s", backup)
    store = ControlStore(args.db, day_timezone=args.day_timezone,
                         day_reset_hour=args.day_reset_hour)
    _bootstrap_admin(store)
    log_store = LogStore(args.log_root)
    attachment_store = AttachmentStore(args.log_root, store)
    retention = RetentionManager(
        store, log_store, retention_days=args.retention_days,
        event_retention_days=args.events_retention_days,
        task_record_retention_days=args.task_record_retention_days,
        coin_snapshot_retention_days=args.coin_snapshot_retention_days,
        interval=args.retention_interval).start()
    try:
        agent_ssl = _agent_ssl_context(
            args.agent_tls_cert, args.agent_tls_key)
    except (ValueError, OSError, ssl.SSLError) as e:
        log.error("代理连接 TLS 配置失败: %s", e)
        return 2
    agent_server = AgentServer(
        store, args.agent_host, args.agent_port,
        ssl_context=agent_ssl,
        log_store=log_store, attachment_store=attachment_store).start()
    dispatcher = ControlDispatcher(
        store, agent_server, lease_seconds=args.lease_seconds,
        startup_grace=args.startup_grace).start()
    scheduler = ScheduleScheduler(
        store, dispatcher=dispatcher,
        tick_interval=args.scheduler_interval).start()
    income_collector = IncomeCollector(
        store, cron=args.income_cron,
        timezone_name=args.income_timezone).start()
    screen_hub = ScreenHub(store, agent_server)
    stop_event = threading.Event()
    app = WebApp(
        store, dispatcher=dispatcher, log_store=log_store,
        web_root=args.web_root, session_ttl=args.session_ttl,
        secure_cookies=args.secure_cookies, stop_event=stop_event,
        screenshot_provider=dispatcher.capture_screenshot,
        screen_hub=screen_hub, agent_server=agent_server,
        attachment_store=attachment_store,
        backup_dir=args.backup_dir,
        retention_config={
            "log_days": args.retention_days,
            "event_days": args.events_retention_days,
            "task_record_days": args.task_record_retention_days,
            "coin_snapshot_days": args.coin_snapshot_retention_days,
            "interval_seconds": args.retention_interval,
        })
    httpd = create_http_server(app, args.host, args.port)
    httpd.timeout = 0.5

    def _stop(signum, frame):
        stop_event.set()

    # Windows 上本机开发由 scripts/dev.py 用 CTRL_BREAK_EVENT 优雅停止。
    for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        sig = getattr(signal, name, None)
        if sig is not None:
            try:
                signal.signal(sig, _stop)
            except (ValueError, OSError):
                pass

    log.info("Web 地址: http://%s:%d", args.host, httpd.server_address[1])
    log.info("代理连接地址: %s:%d", args.agent_host, agent_server.port)
    try:
        while not stop_event.is_set():
            httpd.handle_request()
    finally:
        stop_event.set()
        retention.stop()
        income_collector.stop()
        screen_hub.shutdown()
        scheduler.stop()
        dispatcher.stop()
        httpd.server_close()
        agent_server.stop()
        store.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
