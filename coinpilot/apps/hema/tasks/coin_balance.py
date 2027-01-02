# -*- coding: utf-8 -*-
"""读取河马剧场账户金币余额（内部任务，供收益统计快照使用）。

只读任务：停在福利中心顶部，读取顶部「金币余额(币)」/新版「积分余额」
并写入 ``evidence.coins``。开始读取前先回顶，保证不是从列表中部开始；
不点击、不领取；**绝不读取现金余额**（现金与金币是独立余额）。

读取来源（按优先级）：
1. 旧版无障碍文本 ``N金币`` / 新版 ``N积分``（顶部纯文本节点）；
2. 新版自定义滚动数字控件：无障碍 ``text`` 恒为「0123456789」重复 N 次
   （N = 余额位数），真实数字只在画布上。按该节点 bounds 裁剪截图，分割
   白色字形并与 ``assets/balance_digits/`` 的 0~9 模板比对（纯 Pillow，
   无需 OCR 依赖）。模板来自 2026-12 实测截图（1080×2310/2340），归一化
   为 40×40 灰度；置信度不足时重试，绝不猜测。
"""
from __future__ import annotations

import logging
import re
import time
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageChops, ImageStat

from .. import spec as config
from ..modules import welfare
from ..modules.ids import ModuleId
from .base import can_start_from_home
from ....tasks.base import BaseTask, TaskResult, task_progress

log = logging.getLogger(__name__)

# 福利中心顶部余额文案实测为「21056金币」；新版（2026-12-29）改名为
# 「16067积分」/「积分余额」。排除「今日还可领取 N 金币」等带前缀的文案，
# 要求整段就是「数字+金币/积分」。
_BALANCE_RE = re.compile(
    r"^([\d,]+)\s*(?:%s)$" % "|".join(config.BALANCE_UNITS))
# 新版自定义滚动数字控件：text 是「0123456789」重复 N 次（每列 10 个字符）。
_DIGIT_STRIP_RE = re.compile(r"^(?:0123456789)+$")
_WELFARE_TAB_RID = "com.dz.hmjc:id/lv_welfare_bottom"

_ASSET_DIR = (Path(__file__).resolve().parent.parent
              / config.BALANCE_DIGIT_DIR)
_BALANCE_TITLE = "金币余额"


def _balance_evidence(state: str, **extra) -> dict:
    """统一证据字段：title/description/button/state + 业务字段。"""
    data = {
        "title": _BALANCE_TITLE,
        "description": "",
        "button": "",
        "state": state,
    }
    data.update(extra)
    return data


def _welfare_tab_bounds(screen):
    """新版本首页底部「福利」tab 的图标节点（点击其中心进入福利中心）。"""
    return welfare.welfare_tab_bounds(screen)


def find_coin_strip_node(screen, window_size=None):
    """定位「金币余额/积分余额」下方自定义滚动数字节点；没有返回 None。"""
    if screen is None:
        return None
    _, height = window_size if window_size else (0, 0)
    header = None
    for node in screen.nodes:
        labels = ((node.text or "").strip(), (node.desc or "").strip())
        if not any(hint in label for label in labels
                   for hint in config.BALANCE_LABELS):
            continue
        if (window_size is not None and node.bounds
                and node.bounds[1] > height * config.BALANCE_TOP_Y_RATIO):
            continue
        if node.bounds:
            header = node
            break
    if header is None:
        return None
    hb = header.bounds
    candidates = []
    for node in screen.nodes:
        if node is header or not node.bounds:
            continue
        text = (node.text or "").strip()
        if not _DIGIT_STRIP_RE.match(text):
            continue
        nb = node.bounds
        if nb[2] <= hb[0] or nb[0] >= hb[2]:
            continue
        if nb[1] < hb[3] - 4 or nb[1] > hb[3] + 200:
            continue
        candidates.append((abs(nb[1] - hb[3]), node))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0])
    return candidates[0][1]


def parse_coin_balance(screen, window_size=None):
    """从福利中心快照解析金币余额，返回 (coins, 原始文案) 或 (None, "")。"""
    if screen is None:
        return None, ""
    _, height = window_size if window_size else (0, 0)
    candidates = []
    for node in screen.nodes:
        text = (node.text or "").strip()
        if not text:
            continue
        match = _BALANCE_RE.match(text)
        if not match:
            continue
        digits = match.group(1).replace(",", "")
        if not digits.isdigit():
            continue
        if (window_size is not None and node.bounds
                and node.bounds[1] > height * config.BALANCE_TOP_Y_RATIO):
            # 列表里的「0积分」等不是顶部余额，滚到中部时不能误读。
            continue
        y = node.bounds[1] if node.bounds else 10 ** 9
        candidates.append((y, int(digits), text))
    if not candidates:
        return None, ""
    candidates.sort(key=lambda item: item[0])
    _, coins, raw = candidates[0]
    return coins, raw


# ---------- 截图数字识别（自定义滚动数字控件） ----------
@lru_cache(maxsize=1)
def _load_digit_templates():
    """加载 assets/balance_digits 下的 0~9 模板（每字可有多张变体）。"""
    templates = {}
    for digit in "0123456789":
        items = []
        for path in sorted(_ASSET_DIR.glob(f"{digit}*.png")):
            try:
                items.append(Image.open(path).convert("L"))
            except Exception as e:
                log.warning("加载金币数字模板失败（%s）: %s", path.name, e)
        if items:
            templates[digit] = tuple(items)
    return templates


def _otsu_threshold(histogram, total):
    """Otsu 阈值（白色文字 vs 红/粉背景，含暗遮罩时也能自适应）。"""
    if total <= 0:
        return 255
    sum_all = sum(i * histogram[i] for i in range(256))
    sum_bg = 0
    weight_bg = 0
    best_var = -1
    best_t = 127
    for t in range(256):
        weight_bg += histogram[t]
        if weight_bg == 0:
            continue
        weight_fg = total - weight_bg
        if weight_fg == 0:
            break
        sum_bg += t * histogram[t]
        mean_bg = sum_bg / weight_bg
        mean_fg = (sum_all - sum_bg) / weight_fg
        var = weight_bg * weight_fg * (mean_bg - mean_fg) ** 2
        if var > best_var:
            best_var = var
            best_t = t
    return best_t


def _extract_digit_glyphs(image, bounds):
    """按列投影从 ROI 分割白色数字字形，返回 PIL 灰度图列表。"""
    if image is None or not bounds:
        return []
    width, height = image.size
    x1, y1, x2, y2 = bounds
    x1, y1 = max(0, x1), max(0, y1)
    x2, y2 = min(width, x2), min(height, y2)
    if x2 - x1 < 2 or y2 - y1 < 2:
        return []
    roi = image.crop((x1, y1, x2, y2)).convert("RGB")
    rw, rh = roi.size
    px = roi.load()
    histogram = [0] * 256
    for x in range(rw):
        for y in range(rh):
            histogram[min(px[x, y])] += 1
    threshold = _otsu_threshold(histogram, rw * rh)
    columns = [sum(1 for y in range(rh) if min(px[x, y]) > threshold)
               for x in range(rw)]
    runs = []
    start = None
    for x, count in enumerate(columns):
        if count > 0 and start is None:
            start = x
        elif count == 0 and start is not None:
            runs.append((start, x - 1))
            start = None
    if start is not None:
        runs.append((start, rw - 1))
    merged = []
    for run in runs:
        if merged and run[0] - merged[-1][1] <= 2:
            merged[-1] = (merged[-1][0], run[1])
        else:
            merged.append(run)
    merged = [run for run in merged if run[1] - run[0] + 1 >= 5]
    glyphs = []
    for gx1, gx2 in merged:
        ys = [y for x in range(gx1, gx2 + 1) for y in range(rh)
              if min(px[x, y]) > threshold]
        if not ys:
            continue
        gy1, gy2 = min(ys), max(ys)
        glyph = Image.new("L", (gx2 - gx1 + 1, gy2 - gy1 + 1), 0)
        gp = glyph.load()
        for x in range(gx1, gx2 + 1):
            for y in range(gy1, gy2 + 1):
                if min(px[x, y]) > threshold:
                    gp[x - gx1, y - gy1] = 255
        glyphs.append(glyph)
    return glyphs


def _normalize_glyph(glyph):
    """把字形等比缩放到固定高度并居中到固定画布，消除位数/位置差异。"""
    canvas_w, canvas_h = config.BALANCE_DIGIT_SIZE
    gw, gh = glyph.size
    if gh <= 0:
        return Image.new("L", (canvas_w, canvas_h), 0)
    new_w = max(1, round(gw * canvas_h / gh))
    new_w = min(canvas_w, new_w)
    resized = glyph.resize((new_w, canvas_h), Image.BILINEAR)
    canvas = Image.new("L", (canvas_w, canvas_h), 0)
    canvas.paste(resized, ((canvas_w - new_w) // 2, 0))
    return canvas


def _diff_score(a, b):
    """两张灰度图的平均像素绝对差（0~1）。"""
    stat = ImageStat.Stat(ImageChops.difference(a, b))
    return stat.mean[0] / 255.0


def _match_digit(glyph, templates):
    """匹配单个字形；返回 (digit, best_diff, margin)，低置信返回 None。"""
    scores = []
    for digit in "0123456789":
        items = templates.get(digit) or ()
        if not items:
            continue
        scores.append((min(_diff_score(glyph, t) for t in items), digit))
    if len(scores) < 2:
        return None, None, None
    scores.sort(key=lambda item: (item[0], item[1]))
    best_diff, best_digit = scores[0]
    margin = scores[1][0] - best_diff
    if (best_diff > config.BALANCE_DIGIT_MAX_DIFF
            or margin < config.BALANCE_DIGIT_MIN_MARGIN):
        return None, best_diff, margin
    return best_digit, best_diff, margin


def parse_coin_balance_image(screen, image, window_size=None):
    """从福利中心截图识别金币余额，返回 (coins, 原始数字串) 或 (None, "")。

    ``image`` 为整屏截图（与节点 bounds 同一像素坐标系）。仅在找到
    「金币余额 / 积分余额」下方自定义滚动数字节点时尝试；位数由节点 text
    长度推出，每个字形都必须通过置信度门槛，否则返回 (None, "") 由调用方重试。
    """
    strip = find_coin_strip_node(screen, window_size)
    if strip is None or image is None:
        return None, ""
    text = (strip.text or "").strip()
    expected = len(text) // 10
    if expected <= 0:
        return None, ""
    glyphs = _extract_digit_glyphs(image, strip.bounds)
    if len(glyphs) != expected:
        log.debug("金币余额字形数不符：期望 %d，实际 %d",
                  expected, len(glyphs))
        return None, ""
    templates = _load_digit_templates()
    if len(templates) < 10:
        log.warning("金币数字模板不完整（%d/10）", len(templates))
        return None, ""
    digits = []
    for glyph in glyphs:
        digit, best_diff, margin = _match_digit(
            _normalize_glyph(glyph), templates)
        if digit is None:
            log.debug("金币余额字形置信度不足（diff=%s, margin=%s）",
                      best_diff, margin)
            return None, ""
        digits.append(digit)
    raw = "".join(digits)
    if not raw.isdigit():
        return None, ""
    return int(raw), raw


def _window_size(ctx):
    """取设备窗口尺寸；测试桩缺失时返回 None（不启用顶部区域约束）。"""
    try:
        size = ctx.device.window_size()
        if size and len(size) == 2 and size[0] > 0 and size[1] > 0:
            return int(size[0]), int(size[1])
    except Exception:
        pass
    return None


class CoinBalanceTask(BaseTask):
    name = "读取金币余额"

    def can_start(self, ctx) -> bool:
        return can_start_from_home(ctx)

    def start(self, ctx) -> bool:
        view = ctx.nav.view(ModuleId.WELFARE)
        if view is not None and view.is_visible():
            return True
        # 先走既有入口：看剧页点击右上角金币控件。
        if view is not None and view.enter(timeout=8.0):
            log.info("已进入福利中心")
            return True
        # 新版本首页可能没有金币控件，底部有「福利」tab（lv_welfare_bottom）。
        screen = ctx.nav.snapshot()
        tab_bounds = _welfare_tab_bounds(screen)
        if tab_bounds is not None:
            log.info("点击底部「福利」tab 进入福利中心 @ %s", tab_bounds)
            ctx.device.click_bounds(tab_bounds)
            if welfare.wait_welfare(ctx.device, timeout=8.0):
                log.info("已进入福利中心")
                return True
        log.warning("未找到福利中心入口")
        return False

    def _read_from_image(self, ctx, screen, window_size=None):
        """截图识别自定义滚动数字控件；低置信/失败返回 (None, "")。"""
        if find_coin_strip_node(screen, window_size) is None:
            return None, ""
        try:
            image = screen.ensure_image(ctx.device)
        except Exception as e:
            log.debug("金币余额截图失败: %s", e)
            return None, ""
        return parse_coin_balance_image(screen, image, window_size)

    @staticmethod
    def _scroll_to_top(ctx, view, screen):
        """余额区不在当前屏时回顶：福利中心是长列表，余额只在最顶部。

        其他河马任务都会先 ``ensure_top`` 再扫描；若任务从列表中部开始
        （例如上一个任务滚到底），直接读当前屏必然找不到余额。
        """
        locator = welfare.WelfareTaskLocator(ctx.device, view=view)
        locator.scroll_to_top(screen=screen)
        return locator.last_screen or screen

    def _read_loop(self, ctx, view, window_size, screen):
        """按尝试上限读取余额；读不到返回 ``(None, saw_strip)``。"""
        pending_coins = None
        pending_raw = ""
        saw_strip = False
        scrolled = False
        for attempt in range(config.BALANCE_READ_ATTEMPTS):
            if attempt > 0:
                screen = ctx.nav.snapshot()
                if not welfare.in_welfare_screen(screen):
                    return (TaskResult.blocked(
                        "当前不在福利中心",
                        **_balance_evidence("left")), saw_strip)
            coins, raw = parse_coin_balance(screen, window_size)
            if coins is not None:
                log.info("读取到金币余额：%d（%s）", coins, raw)
                return (TaskResult.done(
                    "已读取金币余额",
                    **_balance_evidence("read", coins=coins, source=raw)),
                    saw_strip)
            strip = find_coin_strip_node(screen, window_size)
            if strip is not None:
                saw_strip = True
                coins, raw = self._read_from_image(ctx, screen, window_size)
            if coins is not None:
                if pending_coins == coins:
                    log.info("读取到金币余额：%d（%s）", coins, raw)
                    return (TaskResult.done(
                        "已读取金币余额",
                        **_balance_evidence("read", coins=coins, source=raw)),
                        saw_strip)
                pending_coins, pending_raw = coins, raw
            else:
                pending_coins = None
            if coins is None and not scrolled and attempt > 0:
                # 先给页面一屏渲染时间；仍未找到余额区说明不在顶部，回顶重读。
                scrolled = True
                screen = self._scroll_to_top(ctx, view, screen)
                if not welfare.in_welfare_screen(screen):
                    return (TaskResult.blocked(
                        "当前不在福利中心",
                        **_balance_evidence("left")), saw_strip)
                continue
            if attempt < config.BALANCE_READ_ATTEMPTS - 1:
                time.sleep(config.BALANCE_READ_INTERVAL)
                task_progress(ctx, "等待金币余额渲染")
        if pending_coins is not None:
            log.info("读取到金币余额：%d（%s）", pending_coins, pending_raw)
            return (TaskResult.done(
                "已读取金币余额",
                **_balance_evidence("read", coins=pending_coins,
                                    source=pending_raw)), saw_strip)
        return None, saw_strip

    @staticmethod
    def _reveal_sticky_balance(ctx, window_size):
        """小滑一段露出 H5 吸顶栏的「N积分」文本，返回新快照（失败返回 None）。

        0.202 的 WebView 99 在新连接接入已加载的福利中心时，无障碍树常缺
        顶部余额标签或数字条；但向下轻滑约 0.07 屏后，吸顶栏的纯文本
        ``N积分`` 会出现在树里（真机实测 ``14225积分``），可直接解析。
        位移不能大：滑太远（一屏）时吸顶文本反而会丢。
        """
        w, h = window_size
        try:
            ctx.device.swipe(
                w // 2, int(h * config.BALANCE_STICKY_FROM_RATIO),
                w // 2, int(h * config.BALANCE_STICKY_TO_RATIO),
                duration=0.3)
        except Exception as e:
            log.debug("小滑露出吸顶余额失败（忽略）: %s", e)
            return None
        time.sleep(config.BALANCE_STICKY_WAIT)
        screen = ctx.nav.snapshot()
        return screen if welfare.in_welfare_screen(screen) else None

    def _read_sticky_balance(self, ctx, window_size):
        """顶部余额节点缺失时，小滑露出吸顶「N积分」文本再读。"""
        screen = self._reveal_sticky_balance(ctx, window_size)
        if screen is None:
            return None
        for attempt in range(max(1, config.BALANCE_STICKY_ATTEMPTS)):
            if attempt > 0:
                time.sleep(config.BALANCE_STICKY_INTERVAL)
                screen = ctx.nav.snapshot()
                if not welfare.in_welfare_screen(screen):
                    return None
            coins, raw = parse_coin_balance(screen, window_size)
            if coins is not None:
                log.info("从吸顶余额读取到金币余额：%d（%s）", coins, raw)
                return TaskResult.done(
                    "已读取金币余额",
                    **_balance_evidence("read", coins=coins, source=raw))
        return None

    def _reload_welfare(self, ctx, view) -> bool:
        """重载福利中心页面：离开再重新进入（残缺 H5 无障碍树兜底）。

        0.202 实测：页面在 uiautomator2 连接存活期间重新加载时，WebView
        返回的 H5 无障碍树是完整的（余额标签 + 数字条 + 任务行齐全）；
        新连接接入已加载页面则可能是残缺树。
        """
        try:
            welfare.leave_welfare(ctx)
        except Exception as e:
            log.debug("离开福利中心失败（忽略）: %s", e)
            return False
        if welfare.in_welfare_screen(ctx.nav.snapshot()):
            log.debug("未能离开福利中心，跳过页面重载")
            return False
        if not self.start(ctx):
            log.warning("重载福利中心失败")
            return False
        if not welfare.in_welfare_screen(ctx.nav.snapshot()):
            log.warning("重载后不在福利中心")
            return False
        log.info("已重载福利中心页面，重新读取金币余额")
        return True

    def run(self, ctx) -> TaskResult:
        task_progress(ctx, "读取金币余额")
        view = ctx.nav.view(ModuleId.WELFARE)
        if view is None:
            return TaskResult.blocked(
                "福利中心页面门面缺失",
                **_balance_evidence("no_view"))
        if not view.is_visible():
            if not self.start(ctx):
                return TaskResult.blocked(
                    "无法进入福利中心",
                    **_balance_evidence("enter_failed"))
        window_size = _window_size(ctx)
        screen = ctx.nav.snapshot()
        if not welfare.in_welfare_screen(screen):
            return TaskResult.blocked(
                "当前不在福利中心",
                **_balance_evidence("left"))
        result, saw_strip = self._read_loop(ctx, view, window_size, screen)
        if result is not None:
            return result
        # 残缺 H5 树兜底 1：小滑露出吸顶「N积分」文本再读。
        result = self._read_sticky_balance(ctx, window_size)
        if result is not None:
            return result
        # 兜底 2：重载福利中心页面（连接存活时加载的页面无障碍树完整）。
        for _ in range(max(0, config.BALANCE_RELOAD_ATTEMPTS)):
            if not self._reload_welfare(ctx, view):
                break
            screen = ctx.nav.snapshot()
            result, saw_strip2 = self._read_loop(
                ctx, view, window_size, screen)
            saw_strip = saw_strip or saw_strip2
            if result is not None:
                return result
            # 重载后仍无余额节点时再试一次吸顶文本。
            result = self._read_sticky_balance(ctx, window_size)
            if result is not None:
                return result
        if saw_strip:
            log.warning("金币余额识别失败（置信度不足或字形不完整）")
            return TaskResult.blocked(
                "金币余额识别失败",
                **_balance_evidence("unreadable"))
        log.warning("未找到金币余额文案")
        return TaskResult.blocked(
            "未找到金币余额", **_balance_evidence("missing"))

    def finish(self, ctx) -> None:
        super().finish(ctx)
