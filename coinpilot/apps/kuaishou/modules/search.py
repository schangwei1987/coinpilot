# -*- coding: utf-8 -*-
"""搜索赚金币：搜索入口页 / 结果页识别与驱动。

流程
    任务中心「搜索赚金币」→「去搜索」后进入 ``SearchActivity``，搜索框
    里已经预置了本次要搜的词：

    - **入口页**：顶部预置词 + 右上角「搜索」按钮，下面是「历史搜索 /
      搜索发现」；点右上角「搜索」进入结果页。
    - **结果页**：顶部 ``search_result_text`` + 综合/商品/视频 tab，屏幕
      右侧出现放大镜挂件 ``pendant_task_status``，文案
      「倒计时 mm:ss」（实测约 15 秒）。倒计时归零后挂件消失，本次搜索
      完成；返回任务中心后任务行进度 +1。

注意
    结果页一直在播放动效（倒计时/「继续提问」浮动按钮），
    ``adb shell uiautomator dump`` 会报 ``could not get idle state``。
    本仓库 ``Device.dump()`` 优先走 uiautomator2 的 HTTP dump，倒计时期间
    仍能正常拿到控件树；任务不要直接用 ``adbutils.dump_hierarchy()``。

退出
    结果页 →（返回）入口页 →（返回）任务中心；键盘展开时第一次返回只收
    键盘。``leave_step`` 每次只按一次返回，由 Navigator 循环直到出页。
"""
from __future__ import annotations

import logging
import re
import time

from .. import spec as config
from .... import timing
from ....screen import Screen
from ....modules.base import BaseModule, ModuleMatch
from .ids import ModuleId

log = logging.getLogger(__name__)


def _screen_height(screen: Screen) -> int:
    """从控件树估算屏幕高度；残缺时用 1080×2340 实机分辨率兜底。"""
    height = 0
    for node in screen.nodes:
        if node.bounds:
            height = max(height, node.bounds[3])
    return height if height >= 1280 else 2340


def is_search_screen(screen: Screen) -> bool:
    """是否是搜索页（入口页或结果页）。"""
    return (screen.pkg == config.APP_PACKAGE
            and config.SEARCH_ACTIVITY_HINT in screen.activity)


def is_search_result(screen: Screen) -> bool:
    """是否是搜索结果页（顶部结果搜索框或放大镜挂件）。"""
    if not is_search_screen(screen):
        return False
    return (screen.find_rid(config.SEARCH_QUERY_RID) is not None
            or screen.find_rid(config.SEARCH_PENDANT_RID) is not None)


def find_search_button(screen: Screen):
    """右上角的「搜索」按钮；只认顶部区域，避开输入法自带的「搜索」键。"""
    height = _screen_height(screen)
    for node in screen.nodes:
        if not node.bounds or not node.clickable:
            continue
        if node.text.strip() != config.SEARCH_BUTTON_TEXT:
            continue
        if node.bounds[1] >= height * 0.2:
            continue
        return node
    return None


def is_search_home(screen: Screen) -> bool:
    """是否是搜索入口页（预置词 + 历史搜索/搜索发现 + 右上角搜索）。"""
    if not is_search_screen(screen) or is_search_result(screen):
        return False
    if screen.contains_text(config.SEARCH_HISTORY_HINT,
                            config.SEARCH_DISCOVER_HINT):
        return True
    return find_search_button(screen) is not None


def find_pendant(screen: Screen):
    """结果页右侧的放大镜倒计时挂件；没有返回 None。"""
    return screen.find_rid(config.SEARCH_PENDANT_RID)


def parse_countdown(text: str):
    """把「倒计时 00:15」/「00:09」解析成剩余秒数；格式不对返回 None。"""
    m = re.fullmatch(config.SEARCH_COUNTDOWN_RE, (text or "").strip())
    if not m:
        return None
    return int(m.group(1)) * 60 + int(m.group(2))


class SearchModule(BaseModule):
    id = ModuleId.SEARCH
    priority = 57

    def detect(self, screen: Screen) -> ModuleMatch | None:
        if not is_search_screen(screen):
            return None

        if is_search_result(screen):
            signals = []
            if screen.find_rid(config.SEARCH_QUERY_RID) is not None:
                signals.append(f"rid:{config.SEARCH_QUERY_RID}")
            if screen.find_rid(config.SEARCH_PENDANT_RID) is not None:
                signals.append(f"rid:{config.SEARCH_PENDANT_RID}")
            return ModuleMatch(self.id, 66, signals or ["search_result"])
        if is_search_home(screen):
            return ModuleMatch(self.id, 62,
                               [f"text:{config.SEARCH_HISTORY_HINT}"])
        # SearchActivity 本身也是强锚点（结果页转场、入口页变体）
        return ModuleMatch(self.id, 60,
                           [f"activity:{config.SEARCH_ACTIVITY_HINT}"])

    def leave_step(self, nav) -> bool:
        """结果页先回入口页，入口页再退回任务中心；键盘展开时先收键盘。"""
        log.info("从搜索页返回一步")
        nav.device.press_back()
        time.sleep(1.2)
        return True


class SearchView:
    """搜索页操作门面：点搜索、等结果、跟倒计时、退出回任务中心。"""

    def __init__(self, device, nav):
        self.device = device
        self.nav = nav

    def snapshot(self) -> Screen:
        return Screen.capture(self.device)

    # ---------- 识别 ----------
    def is_visible(self, screen: Screen = None) -> bool:
        return is_search_screen(screen or self.snapshot())

    def is_home(self, screen: Screen = None) -> bool:
        return is_search_home(screen or self.snapshot())

    def is_result(self, screen: Screen = None) -> bool:
        return is_search_result(screen or self.snapshot())

    def wait_visible(self, timeout: float = None) -> bool:
        timeout = (config.SEARCH_ENTER_TIMEOUT
                   if timeout is None else timeout)
        return timing.wait_until(self.is_visible, timeout, interval=0.5,
                                 desc="等待搜索页")

    def wait_result(self, timeout: float = None) -> bool:
        timeout = (config.SEARCH_RESULT_TIMEOUT
                   if timeout is None else timeout)
        return timing.wait_until(self.is_result, timeout, interval=0.5,
                                 desc="等待搜索结果页")

    # ---------- 操作 ----------
    def query_text(self, screen: Screen = None) -> str:
        """结果页顶部的搜索词；入口页预置词没有稳定 rid，返回空串。"""
        node = (screen or self.snapshot()).find_rid(config.SEARCH_QUERY_RID)
        return (node.text or "").strip() if node is not None else ""

    def tap_search(self, screen: Screen = None) -> bool:
        """点右上角「搜索」，用搜索框里预置的词发起搜索。"""
        node = find_search_button(screen or self.snapshot())
        if node is None:
            log.warning("未找到右上角「搜索」按钮")
            return False
        log.info("点击「搜索」@ %s", node.bounds)
        self.device.click_bounds(node.bounds)
        time.sleep(0.8)
        return True

    def countdown_seconds(self, screen: Screen = None):
        """放大镜挂件剩余秒数；挂件不在或格式不对返回 None。

        个别版本倒计时结束后把挂件文案改成「已完成」而不是隐藏，按 0 处理。
        """
        node = find_pendant(screen or self.snapshot())
        if node is None:
            return None
        text = (node.text or "").strip()
        if text == config.SEARCH_DONE_TEXT:
            return 0
        return parse_countdown(text)

    def swipe_results(self) -> None:
        """上滑浏览下一条结果/商品，保证页面处于浏览状态。"""
        self.device.swipe_up()

    def browse_until_done(self, swipe_interval: float = None,
                          wait_timeout: float = None,
                          max_wait: float = None) -> bool:
        """在结果页浏览，直到放大镜倒计时结束。

        - 先等挂件出现（最多 ``wait_timeout`` 秒）；
        - 挂件出现后按 ``swipe_interval`` 上滑浏览；
        - 连续 ``SEARCH_MISSING_CONFIRM`` 次读不到挂件即判定完成；
        - 超过 ``max_wait`` 仍未完成返回 False（由任务决定是否重试）。

        挂件消失比倒计时归零更早的转场（例如页面跳转）也会被当成完成；
        任务返回任务中心后会再核对任务行进度。
        """
        swipe_interval = (config.SEARCH_SWIPE_INTERVAL
                          if swipe_interval is None else swipe_interval)
        wait_timeout = (config.SEARCH_COUNTDOWN_WAIT
                        if wait_timeout is None else wait_timeout)
        max_wait = (config.SEARCH_COUNTDOWN_MAX
                    if max_wait is None else max_wait)
        started = time.monotonic()
        appeared = False
        missing = 0
        last_swipe = started

        while True:
            now = time.monotonic()
            if now - started >= max_wait:
                log.warning("搜索倒计时等待超过 %.0fs，仍未确认完成", max_wait)
                return False

            screen = self.snapshot()
            seconds = self.countdown_seconds(screen)
            if seconds is None:
                if not appeared:
                    if now - started >= wait_timeout:
                        log.warning("结果页未出现放大镜倒计时挂件")
                        return False
                    if now - last_swipe >= swipe_interval:
                        # 个别版本挂件要浏览一下才渲染，顺便满足「下滑浏览」
                        self.swipe_results()
                        last_swipe = now
                    time.sleep(config.SEARCH_POLL_INTERVAL)
                    continue
                missing += 1
                if missing >= config.SEARCH_MISSING_CONFIRM:
                    log.info("放大镜倒计时挂件已消失，本次搜索完成")
                    return True
                time.sleep(config.SEARCH_POLL_INTERVAL)
                continue

            missing = 0
            if not appeared:
                appeared = True
                last_swipe = now
                log.info("出现放大镜倒计时：%d 秒", seconds)
            if seconds <= 0:
                log.info("放大镜倒计时归零")
                return True
            if now - last_swipe >= swipe_interval:
                self.swipe_results()
                last_swipe = time.monotonic()
            time.sleep(config.SEARCH_POLL_INTERVAL)

    # ---------- 退出 ----------
    def leave_to_task_center(self, timeout: float = None) -> bool:
        """返回任务中心；Navigator 按模块逐步返回，失败时按返回键兜底。"""
        if self.nav.leave(ModuleId.TASK_CENTER, timeout=timeout):
            return True
        log.warning("自动返回任务中心失败，按返回键兜底")
        for _ in range(4):
            self.device.press_back()
            time.sleep(1.5)
            if self.nav.at(ModuleId.TASK_CENTER):
                return True
        return False
