# -*- coding: utf-8 -*-
"""应用会话：设备 + 应用档案 → 识别器 / 导航器 / 页面门面。"""
from __future__ import annotations

from ..navigator import Navigator
from ..runtime.recognizer import Recognizer
from ..tasks.base import TaskContext
from .base import AppProfile


class AppSession:
    """一个应用在本次运行中的全部依赖。

    切换应用时由编排器停用旧会话（force-stop），再为新应用创建会话；
    任务始终通过该会话的 TaskContext 访问页面。
    """

    def __init__(self, device, profile: AppProfile):
        self.device = device
        self.profile = profile
        if profile.detect_overlays is None:
            raise ValueError(
                f"应用 {profile.key!r} 未提供 detect_overlays 识别器")
        self.modules = list(profile.build_modules())
        self.overlays = profile.build_overlays(device)
        self.recognizer = Recognizer(
            device, self.modules, overlay_detector=profile.detect_overlays,
            unknown_module=profile.unknown_module)
        self.nav = Navigator(device, app=profile, recognizer=self.recognizer,
                             modules=self.modules, overlays=self.overlays)
        self.center = self.nav.center

    @property
    def package(self) -> str:
        return self.profile.package

    def ensure_home(self, timeout: float = None) -> bool:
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

    def make_context(self) -> TaskContext:
        return TaskContext(device=self.device, nav=self.nav,
                           center=self.center, app=self.profile,
                           session=self)
