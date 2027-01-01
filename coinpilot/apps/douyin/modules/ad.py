# -*- coding: utf-8 -*-
"""
抖音极速版激励广告页（ExcitingVideoActivity）门面。

入口
    赚钱任务面板「看广告赚金币」行的右侧「去观看」按钮点开本页
    （``com.ss.android.excitingvideo.ExcitingVideoActivity``，仍是抖音包内）。

定位口径（2027-01-01 201/202 实测，41.7.0）
    - 播放中：右上角是倒计时「N秒后可领奖励」，没有「跳过」，只能等播完；
    - 广告结束：右上角变成奖励状态胶囊「领取成功 ×」（201）/「已领取 ×」
      （202），只在 OCR 里（无障碍树里是广告素材文案）；点胶囊右端的 ×
      触发挽留弹窗；
    - 挽留弹窗（自绘）：「再看一个视频额外获得 +N金币」+「领取奖励」/
      「坚持退出」；只点「坚持退出」回赚钱任务面板（「领取奖励」会再看
      一条广告，不点）；
    - 回面板可能弹「恭喜累计获得奖励 +N金币」+「评价并收下金币」（201
      实测，独立窗口：此时无障碍树只有弹窗窗口，面板描述看不到）→ 点
      弹窗右上角 X 关闭（弹窗窗口里唯一的小方 ImageView，取不到按标题行
      几何推算）。

所有判断只读快照 + OCR；点击一律按 OCR / 节点坐标，不依赖无障碍可点击。
"""
from __future__ import annotations

import logging
import re
import time

from .. import spec as config
from ..task_matching import normalize_match_text
from .ids import ModuleId
from ....modules.base import BaseModule, ModuleMatch
from ....ocr import default_ocr_engine
from ....screen import Screen

log = logging.getLogger(__name__)

_EMPTY_SIZE = (1080, 2310)
_AMOUNT_RE = re.compile(r"[+＋]?[\d,]+")


def is_ad_page(screen: Screen) -> bool:
    """是否停在激励广告页（只读，只看包名与 Activity）。

    视频广告是 ``ExcitingVideoActivity``；直播形式广告是 ``LivePlayActivity``
    （202 实测：点「去观看」先短暂进 ExcitingVideoActivity，再切直播广告）。
    """
    if screen.pkg != config.APP_PACKAGE:
        return False
    activity = screen.activity or ""
    return any(hint in activity for hint in config.AD_PAGE_ACTIVITY_HINTS)


def _is_live_ad_activity(screen: Screen) -> bool:
    return (screen.pkg == config.APP_PACKAGE
            and config.AD_LIVE_ACTIVITY_HINT in (screen.activity or ""))


def _is_home_activity(screen: Screen) -> bool:
    """是否回到抖音首页/赚钱任务面板所在的 SplashActivity。"""
    if screen.pkg != config.APP_PACKAGE:
        return False
    return config.HOME_ACTIVITY_HINT in (screen.activity or "")


class AdModule(BaseModule):
    id = ModuleId.AD
    priority = 65

    def detect(self, screen: Screen) -> ModuleMatch | None:
        if not is_ad_page(screen):
            return None
        return ModuleMatch(self.id, 75, [f"activity:{screen.activity}"])

    def leave_step(self, nav) -> bool:
        """离开广告页：挽留弹窗点「坚持退出」，否则按返回键。

        202 实测：挽留弹窗压着广告页时按返回键无效（导航超时重启应用），
        所以先 OCR 找「坚持退出」点掉；找不到再按返回。
        """
        try:
            view = AdView(nav.device, nav, getattr(nav, "overlays", None))
            if view.leave_to_panel(timeout=min(config.AD_CLOSE_TIMEOUT, 3.0)):
                return True
        except Exception:
            log.debug("广告页退出失败，回退返回键", exc_info=True)
        time.sleep(0.5)
        return True


class AdView:
    """激励广告页门面：等广告结束、点关闭、过挽留弹窗、关奖励弹窗。"""

    def __init__(self, device, nav, overlays=None):
        self.device = device
        self.nav = nav
        self.overlays = overlays
        self._engine = None
        self._engine_loaded = False

    # ---------- OCR ----------
    def ocr_engine(self):
        """懒加载 OCR 引擎；未安装依赖时返回 None（由任务判 failed.env）。"""
        if not self._engine_loaded:
            self._engine = default_ocr_engine()
            self._engine_loaded = True
        return self._engine

    def capture(self) -> Screen:
        return Screen.capture(self.device, image=True)

    def ocr_lines(self, screen: Screen = None):
        """返回 OCR 行；OCR 不可用时返回 None（区别于「读到 0 行」）。"""
        engine = self.ocr_engine()
        if engine is None:
            return None
        screen = screen or self.capture()
        image = screen.image
        if image is None:
            image = screen.ensure_image(self.device)
        try:
            return list(engine.recognize(image) or ())
        except Exception as e:  # 引擎异常按「读不到」处理
            log.warning("OCR 识别失败: %s", e)
            return []

    def _window_size(self, screen: Screen = None):
        try:
            return self.device.window_size()
        except Exception:
            if screen is not None:
                width = max((n.bounds[2] for n in screen.nodes
                             if n.bounds), default=0)
                height = max((n.bounds[3] for n in screen.nodes
                              if n.bounds), default=0)
                if width and height:
                    return width, height
            return _EMPTY_SIZE

    # ---------- 页面 ----------
    def snapshot(self) -> Screen:
        return self.nav.snapshot()

    def is_visible(self, screen: Screen = None) -> bool:
        return is_ad_page(screen or self.snapshot())

    def wait_visible(self, timeout: float = None) -> bool:
        """等激励广告页出现（点「去观看」后）。"""
        timeout = (config.EARN_PANEL_ENTER_TIMEOUT if timeout is None
                   else max(0.0, timeout))
        deadline = time.time() + timeout
        while True:
            if is_ad_page(self.snapshot()):
                return True
            if time.time() >= deadline:
                return False
            time.sleep(0.5)

    def wait_panel(self, timeout: float = None) -> bool:
        """等回到 SplashActivity（赚钱任务面板或盖在上面的奖励弹窗）。"""
        timeout = (config.AD_CLOSE_TIMEOUT if timeout is None
                   else max(0.0, timeout))
        deadline = time.time() + timeout
        while True:
            if _is_home_activity(self.snapshot()):
                return True
            if time.time() >= deadline:
                return False
            time.sleep(0.5)

    # ---------- 广告结束胶囊 ----------
    def end_pill(self, screen: Screen = None, lines=None):
        """右上角奖励状态胶囊（「领取成功 ×」/「已领取 ×」）的 OCR 行。"""
        screen = screen or self.capture()
        lines = self.ocr_lines(screen) if lines is None else lines
        width, height = self._window_size(screen)
        best = None
        for line in lines or ():
            text = normalize_match_text(line.text or "")
            if not any(normalize_match_text(t) in text
                       for t in config.AD_END_PILL_TEXTS):
                continue
            x1, y1, x2, y2 = line.bounds
            cy = (y1 + y2) / 2
            cx = (x1 + x2) / 2
            if cy > height * config.AD_END_PILL_MAX_Y_RATIO:
                continue
            if cx < width * config.AD_END_PILL_MIN_X_RATIO:
                continue
            key = (y1, -x2)
            if best is None or key < best[0]:
                best = (key, line)
        return best[1] if best else None

    def pill_close_point(self, pill, lines=None):
        """胶囊右端 × 的点击点。

        OCR 常把「领取成功 ×」读成一行（× 在行尾）；若 × 被拆成单独一行，
        取同一行带里最靠右的 × 行的中心；若 × 整个被 OCR 漏掉（只读到
        「领取成功」，201 实测），× 在文字右侧 ``x2 + 0.85 * 行高``
        （201：「领取成功」(801,166,948,203) → × 中心约 (980,183)）。
        """
        x1, y1, x2, y2 = pill.bounds
        height = max(1, y2 - y1)
        cy = (y1 + y2) // 2
        if not any(ch in (pill.text or "") for ch in "×✕xX"):
            for line in lines or ():
                text = (line.text or "").strip()
                if text not in ("×", "✕", "x", "X"):
                    continue
                lx1, ly1, lx2, ly2 = line.bounds
                if abs((ly1 + ly2) / 2 - cy) > height:
                    continue
                if lx1 < x1:
                    continue
                return (lx1 + lx2) // 2, (ly1 + ly2) // 2
            return int(x2 + height * config.AD_PILL_CLOSE_X_RIGHT_OFFSET_RATIO), cy
        return int(x2 - height * config.AD_PILL_CLOSE_X_OFFSET_RATIO), cy

    def tap_pill_close(self, pill, lines=None) -> tuple:
        point = self.pill_close_point(pill, lines)
        log.info("点击广告奖励胶囊「%s」的 × @ %s", pill.text, point)
        self.device.tap(*point)
        return point

    # ---------- 挽留弹窗 ----------
    def retention_exit_line(self, lines=None):
        """挽留弹窗里的「坚持退出」OCR 行（整行精确匹配）。"""
        wanted = normalize_match_text(config.AD_RETENTION_EXIT_TEXT)
        for line in lines or ():
            if normalize_match_text(line.text or "") == wanted:
                return line
        return None

    def retention_reward_line(self, lines=None):
        """挽留弹窗里的「领取奖励」OCR 行（整行精确匹配）。"""
        wanted = normalize_match_text(config.AD_RETENTION_REWARD_TEXT)
        for line in lines or ():
            if normalize_match_text(line.text or "") == wanted:
                return line
        return None

    def retention_continue_line(self, lines=None):
        """广告中途挽留弹窗的「继续观看 / 继续互动」OCR 行。"""
        wanted = {normalize_match_text(t)
                  for t in config.AD_RETENTION_CONTINUE_TEXTS}
        for line in lines or ():
            if normalize_match_text(line.text or "") in wanted:
                return line
        return None

    def retention_text(self, lines=None) -> str:
        """挽留弹窗证据：命中「再看一个视频额外获得」的整行文案。"""
        for line in lines or ():
            text = (line.text or "").strip()
            if any(hint in text for hint in config.AD_RETENTION_HINTS):
                return text
        return ""

    def has_retention_hint(self, lines=None) -> bool:
        return bool(self.retention_text(lines))

    def retention_amount(self, screen: Screen = None, lines=None):
        """挽留弹窗的额外奖励金额：无障碍数字节点优先，OCR 数字行兜底。

        返回 ``(amount | None, source)``，source 为 ``"a11y"`` / ``"ocr"`` /
        ``""``（读不到）。
        """
        screen = screen or self.capture()
        lines = self.ocr_lines(screen) if lines is None else lines
        hint = normalize_match_text(config.AD_RETENTION_HINTS[0])
        # 1) 无障碍：锚点 desc 下方的纯数字 desc（202 实测：'+' 与 '1018' 分开）
        anchor = None
        for node in getattr(screen, "nodes", ()) or ():
            desc = normalize_match_text(node.desc or "")
            if hint in desc and node.bounds:
                anchor = node
                break
        if anchor is not None:
            ay2 = anchor.bounds[3]
            candidates = []
            for node in screen.nodes:
                if not node.bounds:
                    continue
                desc = (node.desc or "").strip()
                if not re.fullmatch(r"[+＋]?[\d,]+", desc):
                    continue
                if node.bounds[1] < ay2 - 10:
                    continue
                candidates.append((node.bounds[1], desc))
            if candidates:
                candidates.sort()
                amount = int(re.sub(r"[^0-9]", "", candidates[0][1]))
                return amount, "a11y"
        # 2) OCR：锚点行下方、横向居中附近的数字行
        anchor_line = None
        for line in lines or ():
            if hint in normalize_match_text(line.text or ""):
                anchor_line = line
                break
        if anchor_line is None:
            return None, ""
        y2 = anchor_line.bounds[3]
        cx = (anchor_line.bounds[0] + anchor_line.bounds[2]) / 2
        candidates = []
        for line in lines or ():
            text = (line.text or "").strip().replace(" ", "")
            if not _AMOUNT_RE.fullmatch(text):
                continue
            if line.bounds[1] < y2 - 10:
                continue
            if line.bounds[1] > y2 + config.AD_RETENTION_AMOUNT_MAX_DY:
                continue
            lcx = (line.bounds[0] + line.bounds[2]) / 2
            if abs(lcx - cx) > config.AD_RETENTION_AMOUNT_MAX_DX:
                continue
            candidates.append((line.bounds[1], text))
        if candidates:
            candidates.sort()
            amount = int(re.sub(r"[^0-9]", "", candidates[0][1]))
            return amount, "ocr"
        return None, ""

    def tap_retention_exit(self, line) -> tuple:
        point = line.center
        log.info("点击挽留弹窗「%s」@ %s", line.text, point)
        self.device.tap(*point)
        return point

    def tap_retention_reward(self, line) -> tuple:
        point = line.center
        log.info("点击挽留弹窗「%s」@ %s（继续看广告）", line.text, point)
        self.device.tap(*point)
        return point

    def tap_retention_continue(self, line) -> tuple:
        point = line.center
        log.info("点击广告中途弹窗「%s」@ %s（继续观看）", line.text, point)
        self.device.tap(*point)
        return point

    def wait_retention_dialog(self, timeout: float = None) -> dict:
        """等挽留弹窗稳定并读金额（「坚持退出」可点 + 金额可读即返回）。

        返回 ``{"state": "dialog"|"timeout"|"no_ocr", "amount": int|None,
        "amount_source": str, "text": str, "exit_line": OcrLine | None,
        "reward_line": OcrLine | None, "lines": [...]}``。
        """
        timeout = (config.AD_RETENTION_DIALOG_TIMEOUT if timeout is None
                   else max(0.0, timeout))
        deadline = time.time() + timeout
        polls = 0
        last = {"state": "timeout", "amount": None, "amount_source": "",
                "text": "", "exit_line": None, "reward_line": None,
                "lines": []}
        while True:
            polls += 1
            screen = self.capture()
            lines = self.ocr_lines(screen)
            if lines is None:
                return {**last, "state": "no_ocr"}
            exit_line = self.retention_exit_line(lines)
            if exit_line is not None or self.has_retention_hint(lines):
                amount, source = self.retention_amount(screen, lines)
                last = {
                    "state": "dialog",
                    "amount": amount,
                    "amount_source": source,
                    "text": self.retention_text(lines),
                    "exit_line": exit_line,
                    "reward_line": self.retention_reward_line(lines),
                    "lines": lines,
                }
                # 「坚持退出」可点即弹窗已稳定；金额连读 3 次都没有就按读不到处理
                if exit_line is not None and (amount is not None or polls >= 3):
                    return last
            if time.time() >= deadline:
                return last
            time.sleep(config.AD_CLOSE_POLL)

    def wait_retention_gone(self, timeout: float = None) -> bool:
        """点「领取奖励」后等挽留弹窗消失（进入下一条广告）。"""
        timeout = (config.AD_NEXT_AD_TIMEOUT if timeout is None
                   else max(0.0, timeout))
        deadline = time.time() + timeout
        while True:
            screen = self.capture()
            lines = self.ocr_lines(screen)
            if lines is None:
                return False
            if (self.retention_exit_line(lines) is None
                    and not self.has_retention_hint(lines)):
                return True
            if time.time() >= deadline:
                return False
            time.sleep(config.AD_CLOSE_POLL)

    def wait_next_ad(self, timeout: float = None) -> bool:
        """点「领取奖励」后等下一条广告就绪：挽留弹窗和上一条的奖励胶囊都消失。"""
        timeout = (config.AD_NEXT_AD_TIMEOUT if timeout is None
                   else max(0.0, timeout))
        deadline = time.time() + timeout
        while True:
            screen = self.capture()
            if _is_home_activity(screen):
                return False
            lines = self.ocr_lines(screen)
            if lines is None:
                return False
            if (self.retention_exit_line(lines) is None
                    and not self.has_retention_hint(lines)
                    and self.end_pill(screen, lines) is None):
                return True
            if time.time() >= deadline:
                return False
            time.sleep(config.AD_CLOSE_POLL)

    # ---------- 等待广告结束 ----------
    def top_right_lines(self, screen: Screen, lines):
        """屏幕右上角区域的 OCR 行（广告倒计时 / 奖励胶囊都在这里）。"""
        width, height = self._window_size(screen)
        result = []
        for line in lines or ():
            x1, y1, x2, y2 = line.bounds
            if x1 < width * config.AD_TOP_RIGHT_MIN_X_RATIO:
                continue
            if y2 > height * config.AD_TOP_RIGHT_MAX_Y_RATIO:
                continue
            result.append(line)
        return result

    def ad_countdown_visible(self, screen: Screen, lines) -> bool:
        """右上角是否还在显示播放中倒计时（「N秒后可领奖励」/「12s ×」）。"""
        for line in self.top_right_lines(screen, lines):
            text = (line.text or "").strip()
            if any(re.search(pattern, text)
                   for pattern in config.AD_COUNTDOWN_PATTERNS):
                return True
        return False

    def live_close_bounds(self, screen: Screen):
        """直播形式广告（LivePlayActivity）右上角的无障碍可点「关闭」。"""
        if not _is_live_ad_activity(screen):
            return None
        width, height = self._window_size(screen)
        best = None
        for node in getattr(screen, "nodes", ()) or ():
            if not node.clickable or not node.bounds:
                continue
            label = (node.desc or node.text or "").strip()
            if not any(text in label for text in config.AD_LIVE_CLOSE_TEXTS):
                continue
            x1, y1, x2, y2 = node.bounds
            if x1 < width * config.AD_LIVE_CLOSE_MIN_X_RATIO:
                continue
            if y2 > height * config.AD_LIVE_CLOSE_MAX_Y_RATIO:
                continue
            key = (y1, node.area)
            if best is None or key < best[0]:
                best = (key, node.bounds)
        return best[1] if best else None

    def wait_ad_end(self, timeout: float = None, progress=None) -> dict:
        """等广告播完：右上角出现奖励胶囊，或已弹挽留弹窗，或已回面板。

        直播形式广告（LivePlayActivity）没有奖励胶囊：右上角倒计时
        （「12s ×」）结束后无障碍树出现可点「关闭」，点它才切回
        ExcitingVideoActivity 结束卡「已领取 ×」。倒计时结束前不点「关闭」
        （避免提前退出白看）；没读到倒计时时至少等 AD_LIVE_CLOSE_WAIT 秒。

        返回 ``{"state": "ended"|"retention"|"panel"|"left"|"no_ocr"|"timeout",
        "text": str, "line": OcrLine | None}``。
        """
        timeout = config.AD_TIMEOUT if timeout is None else max(0.0, timeout)
        deadline = time.time() + timeout
        started = time.time()
        saw_countdown = False
        while True:
            screen = self.capture()
            if _is_home_activity(screen):
                return {"state": "panel", "text": "", "line": None}
            if screen.pkg != config.APP_PACKAGE:
                return {"state": "left", "text": screen.pkg or "",
                        "line": None}
            lines = self.ocr_lines(screen)
            if lines is None:
                return {"state": "no_ocr", "text": "", "line": None}
            continue_line = self.retention_continue_line(lines)
            if continue_line is not None:
                # 广告中途弹「继续观看 / 继续互动」：点继续，别白看
                self.tap_retention_continue(continue_line)
                time.sleep(1.0)
                continue
            exit_line = self.retention_exit_line(lines)
            if exit_line is not None:
                return {"state": "retention",
                        "text": self.retention_text(lines), "line": exit_line}
            pill = self.end_pill(screen, lines)
            if pill is not None:
                return {"state": "ended", "text": pill.text.strip(),
                        "line": pill, "lines": lines}
            countdown = self.ad_countdown_visible(screen, lines)
            saw_countdown = saw_countdown or countdown
            if not countdown and (saw_countdown
                                  or time.time() - started >= config.AD_LIVE_CLOSE_WAIT):
                close = self.live_close_bounds(screen)
                if close is not None:
                    log.info("直播形式广告倒计时结束，点击右上角「关闭」@ %s",
                             close)
                    self.device.click_bounds(close)
                    time.sleep(config.AD_CLOSE_POLL)
                    continue
            if time.time() >= deadline:
                return {"state": "timeout", "text": "", "line": None}
            if callable(progress):
                progress("等待广告结束")
            time.sleep(config.AD_POLL)

    def wait_retention_or_panel(self, timeout: float = None) -> dict:
        """点胶囊 × 后：等挽留弹窗的「坚持退出」或直接回到面板。"""
        timeout = (config.AD_CLOSE_TIMEOUT if timeout is None
                   else max(0.0, timeout))
        deadline = time.time() + timeout
        while True:
            screen = self.capture()
            if _is_home_activity(screen):
                return {"state": "panel", "text": "", "line": None}
            lines = self.ocr_lines(screen)
            if lines is None:
                return {"state": "no_ocr", "text": "", "line": None}
            exit_line = self.retention_exit_line(lines)
            if exit_line is not None:
                return {"state": "retention",
                        "text": self.retention_text(lines), "line": exit_line}
            if time.time() >= deadline:
                return {"state": "timeout",
                        "text": self.retention_text(lines), "line": None}
            time.sleep(config.AD_CLOSE_POLL)

    # ---------- 奖励弹窗（回面板后） ----------
    def reward_popup(self, screen: Screen = None, lines=None):
        """「恭喜累计获得奖励 / 评价并收下金币」弹窗；没有返回 None。

        返回 ``{"text": 命中文案, "title_line": 标题 OCR 行}``。
        """
        screen = screen or self.capture()
        lines = self.ocr_lines(screen) if lines is None else lines
        hints = [normalize_match_text(t)
                 for t in config.AD_REWARD_POPUP_HINTS]
        hits = [line for line in lines or ()
                if any(hint in normalize_match_text(line.text or "")
                       for hint in hints)]
        if not hits:
            return None
        title = normalize_match_text(config.AD_REWARD_POPUP_TITLE)
        title_line = next(
            (line for line in hits
             if title in normalize_match_text(line.text or "")), hits[0])
        return {"text": hits[0].text.strip(), "title_line": title_line}

    def popup_close_point(self, screen: Screen, popup) -> tuple:
        """奖励弹窗右上角 X：优先无障碍树里的小方 ImageView，兜底按几何推算。

        无障碍 dump 有时抓到的是弹窗背后的面板/首页窗口（201 实测 dump 到的是
        首页信息流，里面有右上角搜索图标等小方 ImageView），所以 ImageView
        候选必须落在标题行推算点附近（±0.10 屏宽 / ±0.08 屏高）才采用。
        """
        width, height = self._window_size(screen)
        tx1, ty1, tx2, ty2 = popup["title_line"].bounds
        fallback = (int(tx2 + width * config.AD_REWARD_POPUP_X_FALLBACK_DX),
                    int(ty1 - height * config.AD_REWARD_POPUP_X_FALLBACK_DY))
        tol_x = width * config.AD_REWARD_POPUP_X_TOLERANCE_DX
        tol_y = height * config.AD_REWARD_POPUP_X_TOLERANCE_DY
        best = None
        for node in getattr(screen, "nodes", ()) or ():
            if not node.bounds:
                continue
            if "ImageView" not in (node.cls or ""):
                continue
            x1, y1, x2, y2 = node.bounds
            w, h = x2 - x1, y2 - y1
            if w <= 0 or h <= 0:
                continue
            if w > width * config.AD_REWARD_POPUP_X_MAX_W_RATIO:
                continue
            if h > height * config.AD_REWARD_POPUP_X_MAX_H_RATIO:
                continue
            if not (0.6 <= w / h <= 1.6):
                continue
            cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
            if cy > height * 0.7:
                continue
            if abs(cx - fallback[0]) > tol_x or abs(cy - fallback[1]) > tol_y:
                continue
            key = (x2, -cy)   # 取最靠右上的小方图
            if best is None or key > best[0]:
                best = (key, (int(cx), int(cy)))
        if best is not None:
            return best[1]
        return fallback

    def dismiss_reward_popup(self, timeout: float = None) -> bool:
        """关掉回面板后的「恭喜累计获得奖励」弹窗；没有弹窗返回 False。"""
        timeout = (config.AD_POPUP_TIMEOUT if timeout is None
                   else max(0.0, timeout))
        deadline = time.time() + timeout
        while True:
            screen = self.capture()
            lines = self.ocr_lines(screen)
            if lines is None:
                return False
            popup = self.reward_popup(screen, lines)
            if popup is not None:
                point = self.popup_close_point(screen, popup)
                log.info("点击奖励弹窗「%s」关闭 X @ %s",
                         popup["text"], point)
                self.device.tap(*point)
                time.sleep(config.AD_POPUP_CLOSE_SETTLE)
                return True
            if time.time() >= deadline:
                return False
            time.sleep(config.AD_POPUP_POLL)

    # ---------- 收尾 ----------
    def leave_to_panel(self, timeout: float = None) -> bool:
        """收尾从广告页/挽留弹窗回到面板：能点「坚持退出」就点，否则按返回。"""
        if _is_home_activity(self.snapshot()):
            return True
        try:
            lines = self.ocr_lines(self.capture())
            exit_line = self.retention_exit_line(lines)
        except Exception:
            exit_line = None
        if exit_line is not None:
            self.tap_retention_exit(exit_line)
            time.sleep(1.0)
        else:
            self.device.press_back()
            time.sleep(1.2)
        return self.wait_panel(timeout)
