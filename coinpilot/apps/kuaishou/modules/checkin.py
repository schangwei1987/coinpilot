# -*- coding: utf-8 -*-
"""打卡活动页（连续打卡白拿新款手机）。

入口
    任务中心列表任务行 → 右侧按钮，点击后在
    ``KwaiYodaWebViewActivity`` 里打开 H5 打卡活动页（标题
    「完成365天打卡任务 白拿好礼」）。任务行 2026-12 起改名为
    「连续打卡 白拿好礼」（按钮「去打卡」），旧版为「连续打卡白拿新款手机」
    （按钮「去领取」）；本模块只关心进入后的活动页。

与任务中心顶部自绘区块不同，这个 H5 的文案**会进入无障碍树**，所以不需要
OCR / 视觉标定：

    「今日打卡任务」 + 「X/Y」        → 今日打卡子任务进度
    class=android.widget.Button       → 每个子任务行右侧的按钮
        待完成 text="去签到"（实测）/「去观看」……（以「去」开头）
        完成后 text="已完成"

组合任务
    每日签到只是第一个子任务；看广告、看视频等后续按需补进来时，仍然复用
    ``find_pending_buttons`` / ``CheckinView``，任务层只增加「点击后怎么
    驱动」的分支。

结束条件
    ``X == Y``（今日所有打卡子任务都已完成）。
"""
from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass

from .. import spec as config
from .... import timing
from ....screen import Screen
from ....modules.base import BaseModule, ModuleMatch
from .ids import ModuleId

log = logging.getLogger(__name__)


def is_checkin_page(screen: Screen) -> bool:
    """是否是打卡活动页（H5 文案锚点）。"""
    if screen.pkg != config.APP_PACKAGE:
        return False
    return screen.contains_text(config.CHECKIN_PAGE_HINT,
                                config.CHECKIN_PAGE_TITLE_HINT)


def find_progress_node(screen: Screen):
    """「今日打卡任务」同一行右侧的「X/Y」节点；没有返回 None。"""
    pattern = re.compile(config.CHECKIN_PROGRESS_RE)
    anchor = screen.find_text(config.CHECKIN_PAGE_HINT)
    if anchor is not None and anchor.bounds:
        ay1, ay2 = anchor.bounds[1], anchor.bounds[3]
        for node in screen.nodes:
            if not node.bounds or not pattern.fullmatch(node.text.strip()):
                continue
            overlap = min(ay2, node.bounds[3]) - max(ay1, node.bounds[1])
            if overlap > 0:
                return node
    # 锚点不在屏幕内（页面滚动后）时退回第一个 X/Y
    for node in screen.nodes:
        if pattern.fullmatch(node.text.strip()):
            return node
    return None


def parse_progress(text: str):
    """把「1/1」解析成 ``(1, 1)``；格式不对返回 None。"""
    m = re.fullmatch(config.CHECKIN_PROGRESS_RE, (text or "").strip())
    if not m:
        return None
    return int(m.group(1)), int(m.group(2))


def find_pending_buttons(screen: Screen):
    """当前页所有待完成的打卡子任务按钮（按从上到下排序）。

    只认 ``android.widget.Button`` 且文案以「去」开头：页面上其他可点击
    元素（「更多」「更换好礼」「查看」）都不属于子任务。
    """
    result = []
    for node in screen.nodes:
        if node.cls != config.CHECKIN_BUTTON_CLASS or not node.bounds:
            continue
        text = node.text.strip()
        if not text.startswith(config.CHECKIN_PENDING_PREFIX):
            continue
        result.append(node)
    result.sort(key=lambda n: n.bounds[1])
    return result


def _row_overlap(a, b) -> int:
    """两个 bounds 在 y 轴上的重叠像素数（同一行判定）。"""
    if not a or not b:
        return 0
    return min(a[3], b[3]) - max(a[1], b[1])


def parse_subtask_progress(text: str):
    """解析行标题里的子任务进度，如「观看广告（2/10）」→ ``(2, 10)``。"""
    m = re.search(config.CHECKIN_SUBTASK_PROGRESS_RE, text or "")
    if not m:
        return None
    return int(m.group(1)), int(m.group(2))


@dataclass(frozen=True)
class Subtask:
    """一个打卡子任务行：左侧标题（含进度）+ 右侧按钮。"""

    title: str
    hint: str
    button: object
    progress: tuple[int, int] | None = None

    @property
    def key(self) -> str:
        """去掉「（n/m）」后的标题，用作重试计数的稳定 key。"""
        return re.sub(config.CHECKIN_SUBTASK_PROGRESS_RE, "", self.title).strip()

    @property
    def button_text(self) -> str:
        return (self.button.text or "").strip()

    @property
    def is_pending(self) -> bool:
        return self.button_text.startswith(config.CHECKIN_PENDING_PREFIX)

    @property
    def is_done(self) -> bool:
        return not self.is_pending


def _row_texts(screen: Screen, button):
    """按钮左侧、与按钮同一行（y 轴有重叠）的文字节点，从上到下排序。"""
    if not button.bounds:
        return []
    bx1, by1, bx2, by2 = button.bounds
    result = []
    for node in screen.nodes:
        if node is button or not node.bounds or not node.text.strip():
            continue
        x1, y1, x2, y2 = node.bounds
        if x2 > bx1:  # 只要按钮左侧的文字
            continue
        if _row_overlap(node.bounds, button.bounds) <= 0:
            continue
        result.append(node)
    result.sort(key=lambda n: (n.bounds[1], n.bounds[0]))
    return result


def _subtask_from_button(screen: Screen, button):
    """把一个子任务按钮和它左侧的标题配成 ``Subtask``；配不上返回 None。"""
    texts = [n for n in _row_texts(screen, button)
             if re.search(config.CHECKIN_SUBTASK_TITLE_RE, n.text)]
    if not texts:
        # 弹窗底部的「去看视频/去看广告」也是 Button，但左侧只有日历数字
        # （1~29 等），不含中文；这里直接排除，避免被当成子任务。
        return None
    title = min(texts, key=lambda n: abs(n.bounds[1] - button.bounds[1]))
    hint = next((n for n in texts if n.bounds[1] > title.bounds[1]), None)
    title_text = title.text.strip()
    return Subtask(
        title=title_text,
        hint=hint.text.strip() if hint is not None else "",
        button=button,
        progress=parse_subtask_progress(title_text),
    )


def _all_subtasks(screen: Screen):
    """当前页所有子任务行（含已完成），按从上到下排序。"""
    result = []
    for node in screen.nodes:
        if node.cls != config.CHECKIN_BUTTON_CLASS or not node.bounds:
            continue
        if not node.text.strip():
            continue
        subtask = _subtask_from_button(screen, node)
        if subtask is not None:
            result.append(subtask)
    result.sort(key=lambda s: s.button.bounds[1])
    return result


def find_pending_subtasks(screen: Screen):
    """当前页所有待完成的子任务行（按从上到下排序）。

    与 ``find_pending_buttons`` 的区别：只返回**左侧有同一行标题**的按钮，
    因此两个「去观看」可以靠标题区分，弹窗底部按钮也不会混进来。
    """
    return [s for s in _all_subtasks(screen) if s.is_pending]


def find_subtask(screen: Screen, title_hint: str):
    """按标题片段找子任务行（待完成/已完成都算）；没有返回 None。"""
    for subtask in _all_subtasks(screen):
        if title_hint in subtask.title:
            return subtask
    return None


class CheckinModule(BaseModule):
    id = ModuleId.CHECKIN
    priority = 62

    def detect(self, screen: Screen) -> ModuleMatch | None:
        if screen.pkg != config.APP_PACKAGE:
            return None

        if screen.contains_text(config.CHECKIN_PAGE_HINT):
            match = ModuleMatch(self.id, 66,
                                [f"text:{config.CHECKIN_PAGE_HINT}"])
        elif screen.contains_text(config.CHECKIN_PAGE_TITLE_HINT):
            # H5 还在渲染、子任务区没出来时的兜底
            match = ModuleMatch(self.id, 64,
                                [f"text:{config.CHECKIN_PAGE_TITLE_HINT}"])
        else:
            return None

        if find_pending_buttons(screen):
            match.add_signal("checkin_pending")
        return match

    def leave_step(self, nav) -> bool:
        """退出打卡 H5：返回一次即回到任务中心。"""
        log.info("从打卡活动页返回任务中心")
        nav.device.press_back()
        time.sleep(1.5)
        return True


class CheckinView:
    """打卡活动页操作门面：进度、待完成子任务、点击与完成等待。"""

    def __init__(self, device, nav):
        self.device = device
        self.nav = nav

    def snapshot(self) -> Screen:
        return Screen.capture(self.device)

    # ---------- 识别 ----------
    def is_checkin_page(self, screen: Screen = None) -> bool:
        return is_checkin_page(screen or self.snapshot())

    def wait_visible(self, timeout: float = None) -> bool:
        timeout = (config.CHECKIN_ENTER_TIMEOUT
                   if timeout is None else timeout)
        return timing.wait_until(self.is_checkin_page, timeout, interval=0.5,
                                 desc="等待打卡活动页")

    # ---------- 进度 ----------
    def progress(self, screen: Screen = None):
        """今日打卡任务进度 ``(done, total)``；读不到返回 None。"""
        node = find_progress_node(screen or self.snapshot())
        return parse_progress(node.text) if node is not None else None

    def is_finished(self, screen: Screen = None) -> bool:
        """今日所有打卡子任务都已完成（X == Y）。"""
        progress = self.progress(screen)
        if progress is None:
            return False
        done, total = progress
        return total > 0 and done >= total

    # ---------- 子任务 ----------
    def pending(self, screen: Screen = None):
        """待完成的子任务按钮列表（原始 Button，兼容旧调用）。"""
        return find_pending_buttons(screen or self.snapshot())

    def pending_subtasks(self, screen: Screen = None):
        """待完成的子任务行（标题 + 按钮），按从上到下排序。"""
        return find_pending_subtasks(screen or self.snapshot())

    def subtask(self, title_hint: str, screen: Screen = None):
        """按标题片段找子任务行（待完成/已完成都算）。"""
        return find_subtask(screen or self.snapshot(), title_hint)

    def pending_at(self, bounds, screen: Screen = None):
        """与给定按钮同一行、仍在待完成的按钮；没有返回 None。"""
        for node in self.pending(screen):
            if _row_overlap(node.bounds, bounds) > 0:
                return node
        return None

    def tap(self, node) -> bool:
        """点击子任务按钮（如「去签到」），兼容旧的 Node 参数。"""
        if node is None or not node.bounds:
            return False
        log.info("  点击打卡子任务「%s」@ %s", node.text, node.bounds)
        self.device.click_bounds(node.bounds)
        time.sleep(0.8)
        return True

    def tap_subtask(self, subtask: Subtask) -> bool:
        """点击子任务按钮的下部中心。

        每行右上角有「快速通」图标，和按钮顶部重叠；``click_bounds`` 的
        随机抖动可能点到它。这里固定点左右下部，避开快速通。
        """
        if subtask is None or not subtask.button.bounds:
            return False
        x1, y1, x2, y2 = subtask.button.bounds
        x = (x1 + x2) // 2
        y = y1 + int((y2 - y1) * config.CHECKIN_SUBTASK_TAP_Y_RATIO)
        log.info("  点击打卡子任务「%s」@ (%d, %d)", subtask.title, x, y)
        self.device.tap(x, y)
        time.sleep(0.8)
        return True

    def wait_action_done(self, bounds, timeout: float = None) -> bool:
        """等待刚才点击的子任务变成已完成（同一行不再有待完成按钮）。"""
        timeout = (config.CHECKIN_ACTION_TIMEOUT
                   if timeout is None else timeout)
        return timing.wait_until(lambda: self.pending_at(bounds) is None,
                                 timeout, interval=0.5,
                                 desc="等待打卡子任务完成")

    def wait_subtask_done(self, title_hint: str, timeout: float = None) -> bool:
        """按行标题等待子任务变成「已完成」（或行内进度达到总数）。"""
        timeout = (config.CHECKIN_ACTION_TIMEOUT
                   if timeout is None else timeout)

        def done():
            subtask = self.subtask(title_hint)
            if subtask is None:
                return False
            if subtask.is_done:
                return True
            progress = subtask.progress
            return bool(progress and progress[1] > 0
                        and progress[0] >= progress[1])

        return timing.wait_until(done, timeout, interval=0.5,
                                 desc=f"等待子任务「{title_hint}」完成")

    def wait_subtask_progress(self, title_hint: str, before,
                              timeout: float = None) -> bool:
        """等待行内进度相对 ``before`` 发生变化（观看广告用）。"""
        timeout = (config.CHECKIN_AD_PROGRESS_TIMEOUT
                   if timeout is None else timeout)

        def changed():
            subtask = self.subtask(title_hint)
            if subtask is None:
                return False
            if subtask.is_done:
                return True
            if subtask.progress is None:
                return False
            return subtask.progress != before

        return timing.wait_until(changed, timeout, interval=0.5,
                                 desc=f"等待子任务「{title_hint}」进度增加")

    # ---------- 子任务弹窗 ----------
    def popup_action(self, screen: Screen = None):
        """弹窗底部的「去看视频/去看广告/去下载」按钮；没有返回 None。"""
        screen = screen or self.snapshot()
        _, h = self._screen_size()
        for text in (config.CHECKIN_POPUP_ACTION_VIDEO,
                     config.CHECKIN_POPUP_ACTION_AD,
                     config.CHECKIN_POPUP_ACTION_DOWNLOAD):
            for node in screen.nodes:
                label = node.text.strip() or node.desc.strip()
                if (label == text and node.bounds
                        and node.bounds[1] >= h * 0.75):
                    return node
        return None

    def popup_action_text(self, screen: Screen = None) -> str:
        node = self.popup_action(screen)
        if node is None:
            return ""
        return (node.text or node.desc or "").strip()

    def popup_open(self, screen: Screen = None) -> bool:
        """H5 底部子任务弹窗是否打开。"""
        screen = screen or self.snapshot()
        if screen.contains_text(config.CHECKIN_POPUP_HINT):
            return True
        if self.popup_action(screen) is not None:
            return True
        return self._popup_button_dark()

    def wait_popup(self, timeout: float = None) -> bool:
        timeout = (config.CHECKIN_POPUP_OPEN_TIMEOUT
                   if timeout is None else timeout)
        return timing.wait_until(self.popup_open, timeout, interval=0.5,
                                 desc="等待打卡子任务弹窗")

    def tap_popup_action(self) -> bool:
        """点击弹窗底部「去看视频/去看广告」（默认选项已选中）。"""
        node = self.popup_action()
        if node is not None:
            log.info("  点击弹窗按钮「%s」@ %s",
                     node.text or node.desc, node.bounds)
            self.device.click_bounds(node.bounds)
        else:
            # 弹窗内容有时不进无障碍树，按布局点底部大按钮中心。
            w, h = self._screen_size()
            x, y = w // 2, int(h * config.CHECKIN_POPUP_BUTTON_Y_RATIO)
            log.info("  点击弹窗底部按钮 @ (%d, %d)", x, y)
            self.device.tap(x, y)
        time.sleep(0.8)
        return True

    def close_popup(self, timeout: float = None) -> bool:
        """关闭子任务弹窗（点右上角 X）；已经关闭返回 True。"""
        if not self.popup_open():
            return True
        bounds = self._popup_close_bounds()
        if bounds is not None:
            log.info("  关闭子任务弹窗 @ %s", bounds)
            self.device.click_bounds(bounds)
        else:
            w, h = self._screen_size()
            x = int(w * config.CHECKIN_POPUP_CLOSE_X_RATIO)
            y = int(h * config.CHECKIN_POPUP_CLOSE_Y_RATIO)
            log.info("  关闭子任务弹窗 @ (%d, %d)", x, y)
            self.device.tap(x, y)
        return timing.wait_until(lambda: not self.popup_open(),
                                 timeout or config.CHECKIN_POPUP_CLOSE_TIMEOUT,
                                 interval=0.5,
                                 desc="关闭打卡子任务弹窗")

    # ---------- 视频倒计时 ----------
    def video_countdown_text(self, screen: Screen = None) -> str:
        screen = screen or self.snapshot()
        node = screen.find_rid(config.CHECKIN_VIDEO_COUNTDOWN_RID)
        return (node.text or "").strip() if node is not None else ""

    def video_countdown_seconds(self, screen: Screen = None):
        """读挂件「倒计时 mm:ss」→ 剩余秒数；读不到返回 None。"""
        text = self.video_countdown_text(screen)
        m = re.search(config.CHECKIN_VIDEO_COUNTDOWN_RE, text)
        if not m:
            return None
        return int(m.group(1)) * 60 + int(m.group(2))

    # ---------- 工具 ----------
    def _screen_size(self):
        try:
            return self.device.window_size()
        except Exception:
            return 1080, 2310

    def _popup_button_dark(self) -> bool:
        """无障碍树没暴露弹窗时，用底部按钮中心像素做兜底判断。"""
        if self.device is None:
            return False
        try:
            image = self.device.screenshot()
        except Exception:
            return False
        w, h = image.size
        cx, cy = w // 2, int(h * config.CHECKIN_POPUP_BUTTON_Y_RATIO)
        total = count = 0
        for x in range(max(0, cx - 3), min(w, cx + 4)):
            for y in range(max(0, cy - 3), min(h, cy + 4)):
                r, g, b = image.getpixel((x, y))[:3]
                total += (r + g + b) / 3
                count += 1
        return count > 0 and (total / count) <= config.CHECKIN_POPUP_BUTTON_DARK_MAX

    def _popup_close_bounds(self, screen: Screen = None):
        """弹窗右上角的匿名可点击 X（android.view.View）。"""
        screen = screen or self.snapshot()
        w, h = self._screen_size()
        best = None
        for node in screen.nodes:
            if not node.clickable or not node.bounds:
                continue
            if node.text or node.desc or node.rid:
                continue
            x1, y1, x2, y2 = node.bounds
            bw, bh = x2 - x1, y2 - y1
            if not (config.CHECKIN_POPUP_CLOSE_MIN_PX <= bw
                    <= config.CHECKIN_POPUP_CLOSE_MAX_PX):
                continue
            if not (config.CHECKIN_POPUP_CLOSE_MIN_PX <= bh
                    <= config.CHECKIN_POPUP_CLOSE_MAX_PX):
                continue
            if x1 < w * 0.85:
                continue
            if not (h * 0.30 <= y1 <= h * 0.55):
                continue
            if best is None or x1 > best[0]:
                best = node.bounds
        return best
