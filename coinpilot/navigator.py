# -*- coding: utf-8 -*-
"""导航器：识别 → 按模块分发退出策略 → 重启兜底。

所有流程的公共内核。任务只表达「我要到哪里」和「我要消费什么控件」，
不再自己写「按返回 → 等 → 判断 → 再按返回 → 重启」。
"""
from __future__ import annotations

import logging
import time
from typing import Hashable

from . import runtime_defaults as defaults, timing
from .modules import BaseModule
from .runtime.recognizer import Recognizer
from .screen import Screen

log = logging.getLogger(__name__)


class Navigator:
    def __init__(self, device, app=None, recognizer: Recognizer = None,
                 modules: list[BaseModule] = None, overlays=None):
        self.device = device
        if app is None:
            # 延迟导入，避免 apps.session → navigator → apps 的循环导入
            from .apps.registry import get_app
            app = get_app()
        self.app = app
        self.home_module = getattr(self.app, "home_module", None)
        if self.home_module is None:
            raise ValueError(
                f"应用 {self.app.key!r} 未提供 home_module")
        self.modules = (list(modules) if modules is not None
                        else self.app.build_modules())
        if recognizer is None:
            overlay_detector = getattr(self.app, "detect_overlays", None)
            if overlay_detector is None:
                raise ValueError(
                    f"应用 {self.app.key!r} 未提供 detect_overlays 识别器")
            recognizer = Recognizer(
                device, self.modules, overlay_detector=overlay_detector,
                unknown_module=self.app.unknown_module)
        self.recognizer = recognizer
        self.overlays = (overlays if overlays is not None
                         else self.app.build_overlays(device))
        self._by_id = {m.id: m for m in self.modules}

        # 页面门面属于应用实现，由 Profile 构造并注入，避免调度器依赖快手页面。
        if self.app.build_views is None:
            raise ValueError(
                f"应用 {self.app.key!r} 未提供 build_views 页面门面工厂")
        self._views = dict(
            self.app.build_views(device, self, self.overlays))
        self.incident = None  # Optional[IncidentRecorder]，由任务执行器挂载
        # 最近一次 swipe_up_in_app 检测到的外部应用 (package, activity)；
        # 未离开本应用时为 None，供任务准确记录「被切走」而不是依赖拉回后
        # 的快照（拉回后快照已经是本应用）。
        self.last_swipe_jump = None
        self.center = self._views.get(self.home_module)
        if self.center is None:
            raise ValueError(
                f"应用 {self.app.key!r} 的 build_views "
                f"未提供 home_module={self.home_module!r} 对应的页面门面")

    # ---------- 识别 ----------
    def identify(self, image: bool = False):
        return self.recognizer.identify(image=image)

    def identify_screen(self, screen: Screen):
        return self.recognizer.identify_screen(screen)

    def snapshot(self) -> Screen:
        return Screen.capture(self.device)

    def overlay(self, key: str):
        """按 key 取叠加控件（countdown / close_button / reward_modal / ...）。"""
        return self.overlays[key]

    def view(self, module_id: Hashable):
        """按模块取页面门面（任务中心/视频流/广告/广告视频流）。"""
        return self._views.get(module_id)

    def step_out(self, module_id: Hashable) -> bool:
        """对当前模块执行一步「退出/关闭」动作（复用模块的 leave_step）。

        与 ``leave()`` 不同：只退一步、不等待目标模块。用于短剧详情页
        这类「先退出详情、再决定下一步去哪」的场景。
        """
        module = self._by_id.get(module_id)
        if module is None:
            return False
        return module.leave_step(self)

    def at(self, target: Hashable, screen: Screen = None, match=None) -> bool:
        """当前界面是否已经是目标模块。"""
        screen = screen or self.snapshot()
        if match is None:
            match = self.identify_screen(screen)
        if match.module == target:
            if (target == self.home_module
                    and self._home_popup_xml_present(screen)):
                return False
            return True
        if (target == self.home_module
                and self._visual_start_ok(screen)):
            try:
                is_start_page = getattr(self.center, "is_start_page", None)
                return bool(is_start_page is not None and is_start_page())
            except Exception as e:  # 视觉识别失败按未到达处理
                log.debug("起点页视觉识别失败（忽略）: %s", e)
        return False

    def _visual_start_ok(self, screen: Screen) -> bool:
        """广告页 / 打卡活动页不跑起点页视觉识别：既没必要，也避免误判。"""
        hints = getattr(self.app, "visual_skip_activity_hints", ())
        return not any(hint in screen.activity for hint in hints)

    def wait_module(self, *ids: Hashable, timeout: float = 15.0):
        """等待识别结果命中任一模块；超时返回 None。"""
        def step():
            match = self.identify()
            return match if match.module in ids else None

        return timing.poll(step, timeout, interval=0.5, desc="等待模块")

    def wait_target(self, target: Hashable = None,
                    timeout: float = 15.0) -> bool:
        target = self.home_module if target is None else target
        return timing.wait_until(lambda: self.at(target), timeout,
                                 interval=0.5,
                                 desc=f"等待模块 {self._module_label(target)}")

    # ---------- 导航 ----------
    def ensure(self, target: Hashable = None,
               timeout: float = None, restarts: int = None) -> bool:
        """把界面恢复到目标模块；多次导航失败时重启应用兜底。"""
        target = self.home_module if target is None else target
        timeout = defaults.START_PAGE_TIMEOUT if timeout is None else timeout
        restarts = (defaults.START_RESTART_ATTEMPTS
                    if restarts is None else restarts)

        if self._navigate(target, timeout):
            return True

        # 起点页可能被滚动到下方，锚点和「日常任务」都不在屏幕内：
        # 先一直回顶到顶部再重试一次，仍失败才重启应用。
        if target == self.home_module:
            log.info("导航超时，尝试回到页面顶部后重试")
            try:
                self.center.scroll_to_top()
            except Exception as e:
                log.debug("回到页面顶部失败（忽略）: %s", e)
            if self._navigate(target, min(timeout, 8.0)):
                return True

        for attempt in range(1, restarts + 1):
            log.warning("多次导航后仍未到达 %s，重启应用（第 %d/%d 次）",
                        self._module_label(target), attempt, restarts)
            if self.restart(target, timeout=timeout):
                log.info("重启应用后已到达 %s",
                         self._module_label(target))
                return True

        if restarts:
            log.error("重启应用 %d 次后仍未到达 %s", restarts,
                      self._module_label(target))
        else:
            log.warning("未能到达 %s", self._module_label(target))
        return False

    def restart(self, target: Hashable = None,
                timeout: float = None) -> bool:
        """重启应用并恢复到目标模块。"""
        target = self.home_module if target is None else target
        if not self.device.restart_app(self.app.package, name=self.app.label):
            return False
        return self._navigate(target,
                              defaults.START_PAGE_TIMEOUT
                              if timeout is None else timeout)

    def leave(self, target: Hashable = None,
              timeout: float = None) -> bool:
        """通过模块退出策略离开当前页面，直到到达目标模块。

        ``target`` 不是任务中心时，如果中途到达任务中心会立即返回 False：
        退出流程不负责「进入某个任务」，由上层决定是否重新进入。
        """
        target = self.home_module if target is None else target
        return self._navigate(
            target, defaults.NAV_LEAVE_TIMEOUT
            if timeout is None else timeout)

    def _navigate(self, target: Hashable, timeout: float) -> bool:
        wake = getattr(self.device, "wake_and_unlock", None)
        if callable(wake):
            try:
                if not wake():
                    log.error("设备处于锁屏状态，无法导航到 %s",
                              self._module_label(target))
                    return False
            except Exception as e:
                log.debug("唤醒/解锁设备检查失败（忽略）: %s", e)

        deadline = time.time() + timeout
        launched = False
        screen = None
        match = None

        while time.time() < deadline:
            if not self.device.is_foreground(self.app.package):
                if not launched:
                    log.info("启动 %s ...", self.app.label)
                    self.device.launch(self.app.package, name=self.app.label)
                    launched = True
                time.sleep(1.0)
                continue

            screen = self.snapshot()

            # 弹窗优先：宝箱奖励弹窗会压暗并挡住下面的任务中心
            started = time.time()
            dismissed = self.overlays.dismiss_blocking(screen)
            if dismissed:
                deadline += time.time() - started
                time.sleep(0.5)
                continue

            match = self.recognizer.identify_screen(screen)

            # 弹窗盖住起点页锚点时识别结果会退化成未知模块：先按入口弹窗
            # 处理（XML 文案锚点；识别为未知时才跑视觉找关闭圆 X），清理
            # 耗时不计入导航超时预算，避免刚关完弹窗就被判超时。
            if (target == self.home_module
                    and match.module != target
                    and self._is_home(screen)
                    and self._home_popup_detected(screen, match)):
                started = time.time()
                ok, cleared = self._clear_home_popups(screen)
                deadline += time.time() - started
                if not ok:
                    log.warning("%s起点页入口弹窗未能清除", self.app.label)
                    return False
                if cleared:
                    continue

            if match.module == target:
                if target == self.home_module:
                    started = time.time()
                    ok, cleared = self._clear_home_popups(screen)
                    deadline += time.time() - started
                    if not ok:
                        log.warning("%s起点页入口弹窗未能清除",
                                    self.app.label)
                        return False
                    if cleared:
                        # 关闭弹窗后确认没有连带离开目标页
                        screen = self.snapshot()
                        match = self.recognizer.identify_screen(screen)
                        if (match.module != target
                                and not self.at(target, screen, match)):
                            time.sleep(0.5)
                            continue
                return True
            if target == self.home_module and self.at(target, screen, match):
                started = time.time()
                ok, cleared = self._clear_home_popups(screen)
                deadline += time.time() - started
                if not ok:
                    log.warning("%s起点页入口弹窗未能清除", self.app.label)
                    return False
                if cleared:
                    screen = self.snapshot()
                    match = self.recognizer.identify_screen(screen)
                    if (match.module != target
                            and not self.at(target, screen, match)):
                        time.sleep(0.5)
                        continue
                log.info("已回到%s起点页", self.app.label)
                return True

            if (match.module == self.home_module
                    and target != self.home_module):
                # 离开起点页交给 home 模块自己的退出策略：快手任务中心
                # leave_step 返回 False（再按返回会退出应用），河马福利中心
                # 按一次返回回到看剧页。
                home = self._by_id.get(self.home_module)
                if home is None or not home.leave_step(self):
                    return False
                time.sleep(0.5)
                continue

            # 首页转场期间识别不到视频流时先等稳定，避免返回键退出应用
            if (self._is_home(screen)
                    and match.module in self.app.transitional_modules):
                time.sleep(2.0)
                continue

            module = self._by_id.get(match.module)
            if module is not None and module.leave_step(self):
                time.sleep(0.5)
                continue

            time.sleep(0.5)

        log.info("导航超时，暂未到达 %s%s",
                 self._module_label(target), self._timeout_detail(screen, match))
        return False

    def _timeout_detail(self, screen, match) -> str:
        """导航超时诊断：当前包名/Activity、识别结果、是否有入口弹窗。"""
        if screen is None:
            return ""
        module = (self._module_label(match.module)
                  if match is not None else "?")
        popup = "出口弹窗"
        try:
            popup = "入口弹窗" if self._home_popup_xml_present(screen) else "无弹窗"
        except Exception:
            popup = "?"
        return "（当前 %s/%s，识别=%s，%s）" % (
            screen.pkg or "?", screen.activity or "?", module, popup)

    # ---------- 手势 ----------
    def swipe_up_in_app(self, settle: float = 0.8,
                        start_ratio=None, end_ratio=None,
                        x_range=None, duration_range=None) -> bool:
        """在应用前台上滑；若上滑前/后离开本应用，先拉回并返回 False。

        广告页上的上滑有时会被广告当成「点击查看详情」，直接跳到抖音、
        浏览器等其它应用。任务不应该在别的应用里继续滑，所以上滑前先
        确认前台，上滑后再确认一次：任何一次发现离开本应用，就用
        ``launch`` 把应用拉回前台（不在这里等页面识别，具体页面由任务
        自己判断）。

        ``start_ratio`` / ``end_ratio`` / ``x_range`` / ``duration_range``
        原样传给 ``Device.swipe_up``，支持传入区间做手势随机化。

        返回 True 表示这次上滑确实发生在本应用内；False 表示没有滑或
        滑完后跳出应用（已尝试拉回）。真正切到其它应用时，
        ``last_swipe_jump`` 记录 ``(package, activity)``，任务据此准确计数；
        同包名的站内落地页（如 BeiZiLandingPageActivity）不算切走。
        """
        self.last_swipe_jump = None
        if not self.device.is_foreground(self.app.package):
            pkg, activity = self.device.app_current()
            if pkg != self.app.package:
                log.warning("上滑前 %s 不在前台（当前 %s/%s），"
                            "跳过上滑并拉回前台",
                            self.app.label, pkg or "?", activity or "?")
                self.last_swipe_jump = (pkg or "?", activity or "?")
                self.device.launch(self.app.package, name=self.app.label)
                return False
            # 两次查询不一致（页面切换瞬间）：仍在本应用，继续上滑。

        self.device.swipe_up(start_ratio=start_ratio, end_ratio=end_ratio,
                             x_range=x_range, duration_range=duration_range)
        if settle > 0:
            time.sleep(settle)

        if not self.device.is_foreground(self.app.package):
            pkg, activity = self.device.app_current()
            if pkg == self.app.package:
                # is_foreground 误判：app_current 确认仍在本应用（例如刚切到
                # 同包的广告落地页），不拉回、不计为跳转。
                log.debug("上滑后前台查询瞬时不一致，当前仍在本应用（%s/%s）",
                          pkg, activity)
                return True
            if not pkg and self.device.is_foreground(self.app.package):
                return True
            jpkg, jactivity = pkg or "?", activity or "?"
            log.warning("上滑后跳到其它应用（%s/%s），拉回 %s ...",
                        jpkg, jactivity, self.app.label)
            self.last_swipe_jump = (jpkg, jactivity)
            self.device.launch(self.app.package, name=self.app.label)
            return False
        return True

    @staticmethod
    def _module_label(module_id) -> str:
        return str(getattr(module_id, "value", module_id))

    def _is_home(self, screen: Screen) -> bool:
        home_hint = getattr(self.app, "home_activity_hint", "HomeActivity")
        return screen.pkg == self.app.package and home_hint in screen.activity

    # ---------- 起点页入口弹窗 ----------
    def _home_popup_hooks(self):
        """取起点页入口弹窗钩子：优先通用命名，兼容快手旧命名。"""
        clear = getattr(self.overlays, "clear_home_popups", None)
        if clear is None:
            clear = getattr(self.overlays, "clear_task_center_popups", None)
        guard = getattr(self.overlays, "home_popups", None)
        if guard is None:
            guard = getattr(self.overlays, "task_center_popups", None)
        return clear, guard

    def _home_popup_xml_present(self, screen: Screen) -> bool:
        """只读判断起点页上是否有 XML 可读的入口弹窗。"""
        clear, guard = self._home_popup_hooks()
        if clear is None or guard is None:
            return False
        try:
            return guard.detect(screen, visual=False) is not None
        except Exception:
            return False

    def _home_popup_detected(self, screen: Screen, match=None) -> bool:
        """只读判断是否有入口弹窗：XML 锚点优先；页面识别为未知模块时
        再跑视觉检测（要截图，开销大），用于没有文案锚点的新弹窗。"""
        if self._home_popup_xml_present(screen):
            return True
        _, guard = self._home_popup_hooks()
        if guard is None:
            return False
        unknown = getattr(self.app, "unknown_module", None)
        if (unknown is None or match is None
                or match.module != unknown):
            return False
        try:
            return guard.detect(screen, visual=True) is not None
        except Exception:
            return False

    def _clear_home_popups(self, screen: Screen):
        """清空起点页入口弹窗，返回 ``(是否已无阻塞弹窗, 关闭个数)``。"""
        clear, guard = self._home_popup_hooks()
        if clear is None:
            return True, 0
        try:
            ok = bool(clear(screen=screen, incident=self.incident))
        except Exception as e:
            log.warning("清理%s入口弹窗异常: %s", self.app.label, e)
            return False, 0
        cleared = (getattr(guard, "last_cleared_count", 0)
                   if guard is not None else 0)
        return ok, int(cleared or 0)
