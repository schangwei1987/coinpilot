# -*- coding: utf-8 -*-
"""应用会话：设备 + 应用档案 → 识别器 / 导航器 / 页面门面。"""
from __future__ import annotations

import logging

from ..navigator import Navigator
from ..runtime.recognizer import Recognizer
from ..tasks.base import TaskContext
from .base import AppProfile

log = logging.getLogger(__name__)


class AppSession:
    """一个应用在本次运行中的全部依赖。

    切换应用时由编排器停用旧会话（force-stop），再为新应用创建会话；
    任务始终通过该会话的 TaskContext 访问页面。
    """

    def __init__(self, device, profile: AppProfile):
        self.device = device
        self.profile = profile
        build_modules = profile.build_modules
        build_overlays = profile.build_overlays
        build_views = profile.build_views
        detect_overlays = profile.detect_overlays
        if (build_modules is None or build_overlays is None
                or build_views is None or detect_overlays is None):
            missing = [
                name for name, value in (
                    ("build_modules", build_modules),
                    ("build_overlays", build_overlays),
                    ("build_views", build_views),
                    ("detect_overlays", detect_overlays),
                )
                if value is None
            ]
            raise ValueError(
                f"应用 {profile.key!r} 未提供运行时组件: "
                f"{', '.join(missing)}")
        self.modules = list(build_modules())
        self.overlays = build_overlays(device)
        self.recognizer = Recognizer(
            device, self.modules, overlay_detector=detect_overlays,
            unknown_module=profile.unknown_module)
        self.nav = Navigator(device, app=profile, recognizer=self.recognizer,
                             modules=self.modules, overlays=self.overlays)
        self.center = self.nav.center

    @property
    def package(self) -> str:
        return self.profile.package

    def ensure_home(self, timeout: float = None) -> bool:
        if self.profile.webview_accessibility:
            hook = getattr(self.device, "ensure_webview_accessibility", None)
            if hook is not None:
                try:
                    hook(packages=(self.profile.package,))
                except Exception as e:
                    log.warning("确保 WebView 辅助功能失败（忽略）: %s", e)
        return self.nav.ensure(timeout=timeout)

    def restart(self, timeout: float = None) -> bool:
        return self.nav.restart(timeout=timeout)

    def deactivate(self) -> None:
        """停用当前应用，避免它在后台继续播放/弹通知影响下一个应用。"""
        try:
            self.device.force_stop(self.profile.package)
        except Exception:
            # 停用失败不阻断切换；下一次 ensure_home 会重新拉起目标应用
            pass

    def make_context(self, day_state=None) -> TaskContext:
        return TaskContext(device=self.device, nav=self.nav,
                           center=self.center, app=self.profile,
                           session=self, day_state=day_state)
