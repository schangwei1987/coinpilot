# -*- coding: utf-8 -*-
"""
抖音极速版首页（推荐信息流）模块与页面门面。

首页与赚钱任务面板、签到浮层共用 ``SplashActivity``，只看 Activity 区分
不了页面，所以：

- 首页 = 底部导航 + 顶部 tab 同时存在，且没有覆盖层；
- 覆盖层（面板 / 浮层）用「全屏可点击 root_view」或面板特有的
  「距N月N日签到结束还剩N天」描述（201）只读判定，不需要 OCR，成本低；
- 202 底部导航 tab 文案不进无障碍树，首页判定用底部导航几何
  （``bottom_tab_bounds``）或底部「赚钱」浮标兜底；右上红包控件 202 实测
  会镜像到左上，不参与判定；
- 首页的 ``scroll_to_top`` 语义是「关掉覆盖层、回到首页 tab」：
  信息流本身没有传统滚动容器，不能上滑。
"""
from __future__ import annotations

import logging
import re
import time

from .. import spec as config
from .... import timing
from ....modules.base import BaseModule, ModuleMatch
from ....ocr import default_ocr_engine
from ....screen import Screen
from .ids import ModuleId

log = logging.getLogger(__name__)

_WATCH_COINS_RE = re.compile(r"^[+＋]?\d{1,7}$")


def _nodes(screen: Screen):
    return getattr(screen, "nodes", ()) or ()


def screen_size(screen: Screen) -> tuple[int, int]:
    """从可见节点推算屏幕尺寸（避免额外 window_size 查询）。"""
    width = height = 0
    for node in _nodes(screen):
        bounds = node.bounds or (0, 0, 0, 0)
        width = max(width, int(bounds[2]))
        height = max(height, int(bounds[3]))
    return width, height


def labels_of(screen: Screen) -> set[str]:
    """当前快照里所有节点 text / content-desc 的集合（已去空白）。"""
    labels: set[str] = set()
    for node in _nodes(screen):
        for value in (node.text, node.desc):
            text = (value or "").strip()
            if text:
                labels.add(text)
    return labels


def is_home_screen(screen: Screen) -> bool:
    """是否停在首页（顶部 tab + 底部导航/浮标，且没有覆盖层）。

    43.1 实测：赚钱任务面板打开时底部导航与顶部 tab 仍然在无障碍树里，
    只看锚点会把面板误判成首页，所以必须排除覆盖层。
    202（PCT-AL10，Android 10）实测：底部导航 tab 文案不进无障碍树，只有
    4 个无文案可点击节点；此时用底部导航几何（≥3 个贴底的无文案可点 tab）
    或底部「赚钱」浮标兜底。右上红包控件会镜像到左上（202 实测），不参与判定。
    """
    if screen.pkg != config.APP_PACKAGE:
        return False
    if panel_visible(screen):
        return False
    labels = labels_of(screen)
    if not any(label in labels for label in config.HOME_TOP_TAB_LABELS):
        return False
    if any(label in labels for label in config.HOME_TAB_LABELS):
        return True
    return (bottom_tab_bounds(screen) is not None
            or float_bounds(screen) is not None)


def panel_overlay_bounds(screen: Screen):
    """覆盖层（赚钱任务面板 / 签到浮层）的全屏可点击 root_view。"""
    if screen.pkg != config.APP_PACKAGE:
        return None
    width, height = screen_size(screen)
    if not width or not height:
        return None
    for node in _nodes(screen):
        rid = (node.rid or "").rsplit("/", 1)[-1]
        if rid != config.EARN_PANEL_ROOT_RID or not node.clickable:
            continue
        x1, y1, x2, y2 = node.bounds
        if x2 - x1 >= width * 0.9 and y2 - y1 >= height * 0.9:
            return node.bounds
    return None


def panel_at_top(screen: Screen) -> bool:
    """面板是否停在第一屏（顶部）：限时任务首行（新人签到）的倒计时描述可见。

    面板是自绘 View，无障碍树里只有任务描述；「距N月N日签到结束还剩N天」
    是限时任务首行描述，只在面板第一屏出现（201 实测；202 实测没有这条
    描述，由 ``EarnView.at_top`` 用 OCR 标题「赚钱任务」兜底）。
    所有任务的起点和终点都是这一屏。
    """
    if screen.pkg != config.APP_PACKAGE:
        return False
    pattern = re.compile(config.EARN_PANEL_DESC_PATTERN)
    return any(pattern.match((node.desc or "").strip())
               for node in _nodes(screen))


def panel_visible(screen: Screen) -> bool:
    """赚钱任务面板（或盖在上面的签到浮层）是否可见。"""
    if screen.pkg != config.APP_PACKAGE:
        return False
    if panel_overlay_bounds(screen) is not None:
        return True
    return panel_at_top(screen)


def float_bounds(screen: Screen):
    """底部「赚钱」浮标的可点击 bounds；取区域内面积最小的无文案可点击节点。"""
    width, height = screen_size(screen)
    if not width or not height:
        return None
    x_min, x_max = config.EARN_FLOAT_X_RANGE
    y_min, y_max = config.EARN_FLOAT_Y_RANGE
    best = None
    for node in _nodes(screen):
        if not node.clickable:
            continue
        if (node.text or node.desc or "").strip():
            continue
        x1, y1, x2, y2 = node.bounds
        cx = (x1 + x2) / 2 / width
        cy = (y1 + y2) / 2 / height
        if not (x_min <= cx <= x_max and y_min <= cy <= y_max):
            continue
        if best is None or node.area < best[0]:
            best = (node.area, node.bounds)
    return best[1] if best else None


def red_packet_bounds(screen: Screen):
    """右上「红包」控件的可点击 bounds；取区域内面积最小的无文案可点击节点。

    201 实测在右上（内层图标 e5q 面积最小），点它打开赚钱任务面板；202
    实测会镜像到左上，所以只作备选入口（``open_earn_panel`` 的第二候选）。
    """
    width, height = screen_size(screen)
    if not width or not height:
        return None
    x_min, x_max = config.EARN_PACKET_X_RANGE
    y_min, y_max = config.EARN_PACKET_Y_RANGE
    best = None
    for node in _nodes(screen):
        if not node.clickable:
            continue
        if (node.text or node.desc or "").strip():
            continue
        x1, y1, x2, y2 = node.bounds
        cx = (x1 + x2) / 2 / width
        cy = (y1 + y2) / 2 / height
        if not (x_min <= cx <= x_max and y_min <= cy <= y_max):
            continue
        if best is None or node.area < best[0]:
            best = (node.area, node.bounds)
    return best[1] if best else None


def watch_widget_bounds(screen: Screen):
    """首页右上角「今日看视频已赚金币」控件的 bounds；控件不存在返回 None。

    202 实测（1080×2310）：外层是可点击容器 [840,328][1080,568]（rid 是混淆
    短名），内层进度环 rid 是真名 ``...:id/progress`` [876,364][1044,532]，
    两者中心都落在右上角区域。点击取中心（实测 (960,448) 能打开赚钱任务
    面板），OCR 取环内中间区域；控件消失（广告/直播/详情页）返回 None。
    """
    if screen.pkg != config.APP_PACKAGE:
        return None
    width, height = screen_size(screen)
    if not width or not height:
        return None
    x_min, x_max = config.WATCH_WIDGET_X_RANGE
    y_min, y_max = config.WATCH_WIDGET_Y_RANGE
    best = None
    for node in _nodes(screen):
        if not node.bounds:
            continue
        x1, y1, x2, y2 = node.bounds
        cx = (x1 + x2) / 2 / width
        cy = (y1 + y2) / 2 / height
        if not (x_min <= cx <= x_max and y_min <= cy <= y_max):
            continue
        tail = (node.rid or "").rsplit("/", 1)[-1]
        if tail == config.WATCH_WIDGET_RID_TAIL:
            return node.bounds
        if not node.clickable:
            continue
        if (node.text or node.desc or "").strip():
            continue
        if best is None or node.area < best[0]:
            best = (node.area, node.bounds)
    return best[1] if best else None


def bottom_tab_bounds(screen: Screen):
    """底部导航几何兜底：最左侧的无文案可点击 tab（202 文案不进无障碍树）。

    只在底部区域至少有 3 个无文案可点击节点（导航栏）时生效，避免把浮标
    或其它控件当成「首页」tab。
    """
    width, height = screen_size(screen)
    if not width or not height:
        return None
    tabs = []
    for node in _nodes(screen):
        if not node.clickable:
            continue
        if (node.text or node.desc or "").strip():
            continue
        x1, y1, x2, y2 = node.bounds
        if y1 < height * 0.9:
            continue
        if y2 - y1 < height * 0.03:
            continue
        tabs.append(node)
    if len(tabs) < 3:
        return None
    tabs.sort(key=lambda node: (node.bounds[0], node.bounds[1]))
    return tabs[0].bounds


def tab_bounds(screen: Screen, label: str):
    """底部 tab 的可点击区域：包住文字中心的最小可点击节点。

    文案不在无障碍树时（202 实测），「首页」tab 按底部几何兜底（最左侧 tab）。
    """
    target = None
    for node in _nodes(screen):
        if (node.text or "").strip() == label:
            target = node
            break
    if target is None:
        if label == config.HOME_TAB_TEXT:
            return bottom_tab_bounds(screen)
        return None
    x1, y1, x2, y2 = target.bounds
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    best = None
    for node in _nodes(screen):
        if not node.clickable:
            continue
        bx1, by1, bx2, by2 = node.bounds
        if not (bx1 <= cx <= bx2 and by1 <= cy <= by2):
            continue
        if best is None or node.area < best[0]:
            best = (node.area, node.bounds)
    return best[1] if best else target.bounds


class HomeModule(BaseModule):
    id = ModuleId.HOME
    priority = 50

    def __init__(self):
        # 点入口后未进入面板时的点击冷却，避免导航循环里连续误点。
        self._last_enter_click = 0.0

    def detect(self, screen: Screen) -> ModuleMatch | None:
        if not is_home_screen(screen):
            return None
        labels = labels_of(screen)
        score = 40
        signals = [f"activity:{screen.activity}"]
        if any(label in labels for label in config.HOME_TOP_TAB_LABELS):
            score = 55
            signals.append("tab:recommend")
        return ModuleMatch(self.id, score, signals)

    def leave_step(self, nav) -> bool:
        """离开首页：点底部「赚钱」浮标（失败再点右上红包控件）打开赚钱任务面板。

        起点页是赚钱任务面板第一屏（``home_module = EARN``）；首页信息流
        按返回会退出应用，只能通过入口打开面板。
        """
        device = getattr(nav, "device", None)
        if device is None:
            return False
        try:
            screen = nav.snapshot()
        except Exception:
            return False
        if screen.pkg != config.APP_PACKAGE:
            return False
        identify = getattr(nav, "identify_screen", None)
        try:
            match = (identify(screen) if identify is not None
                     else self.detect(screen))
        except Exception:
            match = None
        if match is None or match.module is not ModuleId.HOME:
            log.debug("当前页面已不是首页，不点击入口")
            return False
        now = time.monotonic()
        if (self._last_enter_click
                and now - self._last_enter_click
                < config.EARN_ENTER_CLICK_COOLDOWN):
            log.debug("入口点击冷却中，跳过本次点击")
            return False
        self._last_enter_click = now
        view = HomeView(device, nav)
        if view.open_earn_panel():
            self._last_enter_click = 0.0
            log.info("已从首页进入赚钱任务面板")
            return True
        log.warning("点击首页入口后未进入赚钱任务面板，冷却 %.1fs",
                    config.EARN_ENTER_CLICK_COOLDOWN)
        return False


class HomeView:
    """首页页面门面：回首页 / 关闭覆盖层 / 打开赚钱任务面板。"""

    def __init__(self, device, nav, overlays=None):
        self.device = device
        self.nav = nav
        self.overlays = overlays
        self._engine = None
        self._engine_loaded = False

    def snapshot(self) -> Screen:
        return self.nav.snapshot()

    # ---------- 右上角金币控件（看视频任务）----------
    def capture(self) -> Screen:
        return Screen.capture(self.device, image=True)

    def ocr_engine(self):
        """懒加载 OCR 引擎；未安装依赖时返回 None（由任务判 failed.env）。"""
        if not self._engine_loaded:
            self._engine = default_ocr_engine()
            self._engine_loaded = True
        return self._engine

    def watch_widget_bounds(self, screen: Screen = None):
        """右上角金币控件的 bounds；控件不存在返回 None。"""
        return watch_widget_bounds(screen or self.snapshot())

    def has_watch_widget(self, screen: Screen = None) -> bool:
        return self.watch_widget_bounds(screen) is not None

    def wait_watch_widget(self, timeout: float = None) -> bool:
        total = (config.WATCH_WIDGET_WAIT if timeout is None
                 else max(0.0, timeout))
        return timing.wait_until(self.has_watch_widget, total, interval=0.5,
                                 desc="等待右上角金币控件")

    def watch_probe(self, screen: Screen = None):
        """读一次右上角控件：返回 ``(控件是否存在, 今日看视频金币累计值)``。

        控件在但读不到数字时值为 None（OCR 漏读/字幕干扰），调用方按 0 处理。
        """
        screen = screen or self.capture()
        bounds = watch_widget_bounds(screen)
        if bounds is None:
            return False, None
        return True, self.read_watch_coins(bounds, screen)

    def read_watch_coins(self, bounds, screen: Screen):
        """控件环内区域的纯数字行（金币累计值）；读不到返回 None。"""
        engine = self.ocr_engine()
        if engine is None:
            return None
        image = screen.image
        if image is None:
            try:
                image = screen.ensure_image(self.device)
            except Exception as e:  # 截图失败按「读不到」处理
                log.warning("截图失败，无法读取右上角金币控件: %s", e)
                return None
        x1, y1, x2, y2 = bounds
        ratio = config.WATCH_WIDGET_INNER_RATIO
        cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
        half_w = (x2 - x1) * ratio / 2
        half_h = (y2 - y1) * ratio / 2
        box = (max(0, int(cx - half_w)), max(0, int(cy - half_h)),
               int(cx + half_w), int(cy + half_h))
        if box[2] <= box[0] or box[3] <= box[1]:
            return None
        crop = image.crop(box)
        try:
            lines = list(engine.recognize(crop) or ())
        except Exception as e:  # 引擎异常按「读不到」处理
            log.warning("OCR 识别右上角金币控件失败: %s", e)
            return None
        best = None
        for line in lines:
            text = (getattr(line, "text", "") or "").strip()
            if not _WATCH_COINS_RE.fullmatch(text):
                continue
            lx1, ly1, lx2, ly2 = line.bounds
            if lx1 < 0 or ly1 < 0 or lx2 > crop.width or ly2 > crop.height:
                continue
            area = (lx2 - lx1) * (ly2 - ly1)
            if best is None or area > best[0]:
                best = (area, int(re.sub(r"\D", "", text)))
        return best[1] if best else None

    def is_visible(self, screen: Screen = None) -> bool:
        return is_home_screen(screen or self.snapshot())

    def ensure(self, timeout: float = None, restarts: int = None) -> bool:
        if not self.nav.ensure(ModuleId.HOME, timeout=timeout,
                               restarts=restarts):
            return False
        return self.ensure_home_tab()

    def restart(self, timeout: float = None) -> bool:
        return self.nav.restart(ModuleId.HOME, timeout=timeout)

    def ensure_home_tab(self) -> bool:
        """关掉覆盖层并停在「首页」tab。"""
        for _ in range(3):
            screen = self.snapshot()
            if panel_visible(screen):
                log.info("关闭赚钱任务覆盖层（返回键）")
                self.device.press_back()
                time.sleep(1.2)
                continue
            if is_home_screen(screen):
                return True
            bounds = tab_bounds(screen, config.HOME_TAB_TEXT)
            if bounds is None:
                return False
            log.info("点击底部「%s」tab @ %s", config.HOME_TAB_TEXT, bounds)
            self.device.click_bounds(bounds)
            time.sleep(1.2)
        return is_home_screen(self.snapshot())

    def scroll_to_top(self, times: int = None) -> None:
        """首页没有滚动容器：回顶 = 关掉覆盖层 + 回首页 tab。"""
        self.ensure_home_tab()

    def open_earn_panel(self, timeout: float = None) -> bool:
        """打开赚钱任务面板：优先点底部「赚钱」浮标，失败再点右上红包控件。

        底部浮标是底部导航的固定槽位（201/202 都在 0.35~0.65w × 0.90~1.00h），
        两台机器实测都能打开面板；右上红包控件 202 会镜像到左上，只作备选。
        面板打开后浮标仍在无障碍树里（面板覆盖层已由 panel_visible 识别）。
        """
        screen = self.snapshot()
        if panel_visible(screen):
            return True
        total = config.EARN_PANEL_ENTER_TIMEOUT if timeout is None else timeout
        deadline = time.time() + total
        candidates = (
            ("底部「赚钱」浮标", float_bounds),
            ("右上红包控件", red_packet_bounds),
        )
        tried = 0
        for index, (label, finder) in enumerate(candidates):
            bounds = finder(self.snapshot())
            if bounds is None:
                continue
            tried += 1
            log.info("点击「%s」@ %s", label, bounds)
            self.device.click_bounds(bounds)
            remaining = max(0.0, deadline - time.time())
            slice_timeout = remaining / (len(candidates) - index)
            if timing.wait_until(
                    lambda: panel_visible(self.snapshot()),
                    slice_timeout,
                    interval=config.EARN_PANEL_ENTER_POLL,
                    desc="打开赚钱任务面板"):
                return True
        if tried == 0:
            width, height = screen_size(screen)
            if not width or not height:
                log.warning("未识别屏幕尺寸，无法定位底部「赚钱」浮标")
                return False
            point = (int(width * config.EARN_FLOAT_POINT[0]),
                     int(height * config.EARN_FLOAT_POINT[1]))
            log.info("未找到浮标节点，按几何位置点击 %s", point)
            self.device.tap(*point)
            return timing.wait_until(
                lambda: panel_visible(self.snapshot()),
                max(0.0, deadline - time.time()),
                interval=config.EARN_PANEL_ENTER_POLL,
                desc="打开赚钱任务面板")
        return False

    def open_panel_by_widget(self, timeout: float = None) -> bool:
        """点右上角金币控件打开赚钱任务面板；取不到控件时走底部浮标兜底。

        看视频任务每看几个视频就回面板看一次「立即领取」，走右上角控件比点
        底部浮标更贴近用户操作（实测两者打开同一面板）。
        """
        screen = self.snapshot()
        if panel_visible(screen):
            return True
        total = (config.EARN_PANEL_ENTER_TIMEOUT if timeout is None
                 else max(0.0, timeout))
        bounds = watch_widget_bounds(screen)
        if bounds is not None:
            x1, y1, x2, y2 = bounds
            point = ((x1 + x2) // 2, (y1 + y2) // 2)
            log.info("点击右上角金币控件 @ %s", point)
            self.device.tap(*point)
            if timing.wait_until(
                    lambda: panel_visible(self.snapshot()), total,
                    interval=config.EARN_PANEL_ENTER_POLL,
                    desc="打开赚钱任务面板"):
                return True
            log.warning("点右上角金币控件未进入赚钱任务面板，改用底部浮标")
        return self.open_earn_panel(timeout)
