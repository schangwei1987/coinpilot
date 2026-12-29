# -*- coding: utf-8 -*-
"""河马剧场「惊喜签到额外领」：福利中心顶部惊喜奖励卡片 → 去领取。

入口
    福利中心（3.17+ 内嵌在 ``MainActivity`` 的「赚钱」tab）顶部「惊喜奖励」
    区域第一行：标题「惊喜签到额外领」+ 描述「12/14-12/20，每日签到领金币」
    + 右侧按钮「去领取」。入口身份由
    ``spec.TASK_TITLE_RULES["surprise-signin"]`` 声明；卡片位于福利中心
    最顶部（「金币余额 / 积分余额」下方、「日常任务」上方），定位时只在
    顶部区域查找，不在当前屏时先小步向下拖拽回顶。

流程
    1. 找到「惊喜签到额外领」行并确认按钮是「去领取」；
    2. 点击「去领取」→ 基础奖励立即到账，弹出「恭喜你获得 N金币」浮层
       （含「看视频最高再领 M金币」和「3s自动领金币 | 取消」）；该浮层约
       3 秒不处理会自动进入激励广告，因此点击后必须尽快关闭浮层；
    3. 关闭方式只点「取消」或右上角匿名 X，绝不点「看视频最高再领 /
       再看一个视频 / 领取」；关闭后若又弹出「再看一个视频即可获得双倍金币」
       浮层，同样迅速关闭；
    4. 若仍超过 3 秒被带进广告，尝试「跳过 → 确认放弃奖励 / 按返回」回到
       福利中心后继续关闭后续浮层；
    5. 浮层关闭后福利中心顶部整块「惊喜奖励」卡片消失（或按钮不再为
       「去领取」）即视为今日已领取成功。

结束条件与结果语义
    - 领取成功 → ``TaskResult.done("惊喜签到成功")``（``done.completed``）；
    - 顶部可见余额区（「金币余额」或新版「积分余额」）但没有该卡片，
      或行按钮已不是「去领取」→ ``TaskResult.done("今日已领取", code="done.already_done")``，不点击；
    - 无法进入/离开福利中心、扫描后未确认是否在顶部、同屏多行歧义、
      只有标题没有配对按钮、浮层无法关闭、自动广告无法关闭 → ``BLOCKED``
      + 证据（含 title/description/button/state、浮层轮次与关闭方式）；
    - 点击后既无浮层也无状态变化且尝试耗尽 → ``BLOCKED``。
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field

from .. import spec as config
from ..modules import ad, welfare
from ..modules.ids import ModuleId
from .base import (can_start_from_home, entry_evidence,
                   evidence as _evidence, row_evidence, set_task_entry,
                   welfare_view)
from .... import timing
from ....screen import Screen, parse_nodes
from ....tasks.base import (BaseTask, TaskResult, task_progress)

log = logging.getLogger(__name__)

_UNSET = object()


@dataclass(frozen=True)
class SurpriseLookup:
    """惊喜签到入口定位结果。

    state：``pending`` / ``done`` / ``absent`` / ``unconfirmed`` / ``left``。
    """

    state: str
    target: object | None = None
    row: object | None = None
    evidence: dict = field(default_factory=dict)


class SurpriseSignInTask(BaseTask):
    """福利中心顶部「惊喜签到额外领」每日领取。"""

    name = "惊喜签到额外领"

    def __init__(self,
                 enter_timeout: float = config.SURPRISE_SIGNIN_ENTER_TIMEOUT,
                 confirm_timeout: float = config.SURPRISE_SIGNIN_CONFIRM_TIMEOUT,
                 close_timeout: float = config.SURPRISE_SIGNIN_CLOSE_TIMEOUT,
                 poll_interval: float = config.SURPRISE_SIGNIN_POLL_INTERVAL,
                 max_attempts: int = config.SURPRISE_SIGNIN_MAX_ATTEMPTS,
                 max_modals: int = config.SURPRISE_SIGNIN_MAX_MODALS,
                 max_scrolls: int = config.SURPRISE_SIGNIN_MAX_SCROLLS,
                 scroll_interval: float = (
                     config.SURPRISE_SIGNIN_SCROLL_INTERVAL),
                 max_ad_steps: int = config.SURPRISE_SIGNIN_MAX_AD_STEPS):
        if enter_timeout < 0 or confirm_timeout < 0 or close_timeout < 0:
            raise ValueError("惊喜签到超时参数不能为负数")
        if scroll_interval < 0:
            raise ValueError("scroll_interval 不能为负数")
        if poll_interval <= 0:
            raise ValueError("poll_interval 必须大于 0")
        if max_attempts < 1:
            raise ValueError("max_attempts 必须 >= 1")
        if max_modals < 1:
            raise ValueError("max_modals 必须 >= 1")
        if max_scrolls < 0:
            raise ValueError("max_scrolls 不能为负数")
        if max_ad_steps < 1:
            raise ValueError("max_ad_steps 必须 >= 1")

        self.enter_timeout = enter_timeout
        self.confirm_timeout = confirm_timeout
        self.close_timeout = close_timeout
        self.poll_interval = poll_interval
        self.max_attempts = max_attempts
        self.max_modals = max_modals
        self.max_scrolls = max_scrolls
        self.scroll_interval = scroll_interval
        self.max_ad_steps = max_ad_steps
        self._ocr_engine = _UNSET

    # ---------- 生命周期 ----------
    def can_start(self, ctx) -> bool:
        """在河马剧场里就可尝试；领取状态由 run 进入福利中心后判断。"""
        return can_start_from_home(ctx)

    def is_done(self, ctx) -> bool | None:
        """只读探测：当前屏能看到该行时给结论，否则 None 交给 run 回顶查找。"""
        screen = ctx.nav.snapshot()
        if not welfare.in_welfare_center_screen(screen):
            return None
        locator = welfare.WelfareTaskLocator(
            ctx.device, snapshot=lambda: screen, use_ocr=False)
        state, _ = welfare.surprise_signin_state_with_locator(locator, screen)
        if state == "pending":
            return False
        if state == "done":
            return True
        return None

    def start(self, ctx) -> bool:
        """进入福利中心；失败返回 False（瞬态 BLOCKED，可由框架恢复）。"""
        if welfare_view(ctx, self.enter_timeout) is None:
            log.warning("无法进入福利中心，无法执行惊喜签到额外领")
            return False
        log.info("已进入福利中心")
        return True

    def run(self, ctx) -> TaskResult:
        view = self._view(ctx)
        if view is None:
            return TaskResult.blocked(
                "福利中心页面门面缺失", **_evidence(state="no_view"))
        if not view.is_visible() and not self.start(ctx):
            return TaskResult.blocked(
                "无法进入福利中心", **_evidence(state="enter_failed"))

        last_evidence = _evidence(state="init")
        claimed = False
        for attempt in range(1, self.max_attempts + 1):
            task_progress(ctx, "惊喜签到额外领")
            if not view.is_visible():
                log.warning("惊喜签到过程中离开福利中心，尝试重新进入")
                if not self.start(ctx):
                    return TaskResult.blocked(
                        "过程中离开福利中心且无法重新进入",
                        **_evidence(state="left", attempt=attempt))

            lookup = self._locate_entry(ctx, view)
            if lookup.state == "left":
                return TaskResult.blocked(
                    "定位惊喜签到入口时离开福利中心", **lookup.evidence)
            if lookup.state == "unconfirmed":
                return TaskResult.blocked(
                    "无法确认惊喜签到入口状态", **lookup.evidence)
            if lookup.state == "done":
                if claimed:
                    return TaskResult.done("惊喜签到成功", **lookup.evidence)
                log.info("惊喜签到按钮已不是「%s」，今日已领取，不重复点击",
                         config.SURPRISE_SIGNIN_ENTRY_TEXT)
                return TaskResult.done("今日已领取",
                                       code="done.already_done",
                                       **lookup.evidence)
            if lookup.state == "absent":
                if claimed:
                    return TaskResult.done("惊喜签到成功", **lookup.evidence)
                log.info("福利中心顶部未发现「%s」卡片，今日已领取或未开启",
                         config.SURPRISE_SIGNIN_ROW_TEXT)
                return TaskResult.done("今日已领取",
                                       code="done.already_done",
                                       **lookup.evidence)

            row = lookup.row
            entry = lookup.target
            set_task_entry(ctx, entry)
            last_evidence = dict(lookup.evidence)
            if not self._click_entry(ctx, view, row):
                return TaskResult.blocked(
                    "惊喜签到入口不在安全点击区或被遮挡", **last_evidence)
            claimed = True
            outcome, detail = self._watch_claim(ctx, view, attempt,
                                                last_evidence)
            if outcome == "done":
                return TaskResult.done("惊喜签到成功", **detail)
            if outcome == "unavailable":
                return TaskResult.done("今日已领取",
                                       code="done.already_done", **detail)
            if outcome == "blocked":
                reason = detail.pop("reason", "确认惊喜签到结果失败")
                return TaskResult.blocked(reason, **detail)
            last_evidence = detail
            time.sleep(1.0)

        log.warning("惊喜签到尝试 %d 次仍未确认领取结果", self.max_attempts)
        return TaskResult.blocked(
            f"惊喜签到尝试 {self.max_attempts} 次仍未确认", **last_evidence)

    def finish(self, ctx) -> None:
        """收尾前尝试关掉残留浮层，再由基类导航回起点页。"""
        try:
            view = self._view(ctx)
            if view is not None:
                screen = view.snapshot()
                if (screen.pkg == config.APP_PACKAGE
                        and welfare.surprise_signin_modal_signature(screen)):
                    target = welfare.find_surprise_signin_modal_dismiss(
                        screen, ctx.device.window_size())
                    if target is not None:
                        ctx.device.click_bounds(target[0])
                        time.sleep(0.3)
        except Exception:
            log.debug("收尾关闭惊喜签到浮层失败（忽略）", exc_info=True)
        super().finish(ctx)

    # ---------- 入口定位 ----------
    def _locate_entry(self, ctx, view) -> SurpriseLookup:
        locator = welfare.WelfareTaskLocator(ctx.device, view=view)
        screen = view.snapshot()
        if welfare.in_welfare_center_screen(screen):
            screen = locator.wait_ready(
                timeout=config.WELFARE_CONTENT_WAIT,
                poll=config.WELFARE_CONTENT_POLL, screen=screen)
        if not welfare.in_welfare_center_screen(screen):
            log.warning("已离开福利中心，停止定位惊喜签到入口")
            return SurpriseLookup("left", evidence=_evidence(state="left"))

        window_size = ctx.device.window_size()
        for step in range(self.max_scrolls + 1):
            state, row = welfare.surprise_signin_state_with_locator(
                locator, screen)
            if state == "ambiguous":
                return SurpriseLookup(
                    "unconfirmed",
                    evidence=_evidence(title=config.SURPRISE_SIGNIN_ROW_TEXT,
                                       state="ambiguous"))
            if state == "pending":
                entry = welfare._row_to_entry(
                    row, welfare.SURPRISE_SIGNIN_TASK_KEY,
                    config.SURPRISE_SIGNIN_ROW_TEXT)
                return SurpriseLookup(
                    "pending", entry, row,
                    entry_evidence(entry, "pending"))
            if state == "done":
                log.info("「%s」行按钮为「%s」，今日已领取",
                         row.title, row.button_text)
                return SurpriseLookup(
                    "done", row=row, evidence=row_evidence(row, "done"))

            # 只有标题没有配对按钮：过渡态，重抓快照有限次再判断。
            if welfare.surprise_signin_title_seen(screen):
                for _ in range(2):
                    time.sleep(self.poll_interval)
                    screen = view.snapshot()
                    state, row = welfare.surprise_signin_state_with_locator(
                        locator, screen)
                    if state == "pending":
                        entry = welfare._row_to_entry(
                            row, welfare.SURPRISE_SIGNIN_TASK_KEY,
                            config.SURPRISE_SIGNIN_ROW_TEXT)
                        return SurpriseLookup(
                            "pending", entry, row,
                            entry_evidence(entry, "pending"))
                    if state == "done":
                        return SurpriseLookup(
                            "done", row=row,
                            evidence=row_evidence(row, "done"))
                    if state == "ambiguous":
                        return SurpriseLookup(
                            "unconfirmed",
                            evidence=_evidence(
                                title=config.SURPRISE_SIGNIN_ROW_TEXT,
                                state="ambiguous"))
                return SurpriseLookup(
                    "unconfirmed",
                    evidence=_evidence(title=config.SURPRISE_SIGNIN_ROW_TEXT,
                                       state="incomplete_row"))

            if welfare.welfare_top_visible(screen, window_size):
                return SurpriseLookup(
                    "absent",
                    evidence=_evidence(title=config.SURPRISE_SIGNIN_ROW_TEXT,
                                       state="absent"))
            if step >= self.max_scrolls:
                break

            # 卡片在顶部余额区（金币余额 / 积分余额）下方：内容回顶（手指下拉）。
            width, height = window_size
            ctx.device.swipe(width // 2, int(height * 0.35),
                             width // 2, int(height * 0.70), duration=0.4)
            if self.scroll_interval > 0:
                time.sleep(self.scroll_interval)
            screen = view.snapshot()
            if not welfare.in_welfare_center_screen(screen):
                return SurpriseLookup("left", evidence=_evidence(state="left"))

        return SurpriseLookup(
            "unconfirmed",
            evidence=_evidence(title=config.SURPRISE_SIGNIN_ROW_TEXT,
                               state="not_at_top"))

    def _click_entry(self, ctx, view, row) -> bool:
        log.info("点击「%s」的「%s」@ %s", config.SURPRISE_SIGNIN_ROW_TEXT,
                 row.button_text or config.SURPRISE_SIGNIN_ENTRY_TEXT,
                 row.button_bounds)
        locator = welfare.WelfareTaskLocator(ctx.device, view=view)
        return bool(locator.click(
            row, query=welfare.SURPRISE_SIGNIN_QUERY,
            screen=view.snapshot()))

    # ---------- 领取确认与浮层关闭 ----------
    def _watch_claim(self, ctx, view, attempt: int,
                     entry_evidence_data: dict):
        deadline = time.monotonic() + self.confirm_timeout
        modal_rounds = 0
        modal_texts: list[str] = []
        modal_methods: list[str] = []
        ad_escapes = 0
        saw_modal = False
        time.sleep(self.poll_interval)

        while time.monotonic() < deadline:
            task_progress(ctx, "确认惊喜签到结果")
            # 浮层有 3 秒自动进广告倒计时：先只取控件树（约 0.7s），不取
            # app_current（u2 约 1.5s），否则还没识别到浮层倒计时就结束了。
            screen = self._fast_screen(ctx, view)
            signature, texts, ocr_bounds = self._modal_info(ctx, screen)
            if (not signature
                    and not self._welfare_like_nodes(
                        screen, ctx.device.window_size())):
                full = view.snapshot()
                if (full.pkg != config.APP_PACKAGE
                        or self._is_ad_screen(full)):
                    log.warning(
                        "惊喜签到自动进入广告（%s/%s），尝试放弃奖励返回",
                        full.pkg, full.activity)
                    if not self._escape_ad(ctx, view):
                        return self._blocked(
                            entry_evidence_data, "自动弹出的广告无法关闭",
                            state="ad_stuck", attempt=attempt,
                            modal_rounds=modal_rounds,
                            modal_methods=modal_methods,
                            ad_escapes=ad_escapes)
                    ad_escapes += 1
                    continue
                screen = full
                signature, texts, ocr_bounds = self._modal_info(ctx, screen)

            if signature:
                saw_modal = True
                for text in texts:
                    if text not in modal_texts:
                        modal_texts.append(text)
                if modal_rounds >= self.max_modals:
                    return self._blocked(
                        entry_evidence_data, "惊喜签到浮层超过上限",
                        state="too_many_modals", attempt=attempt,
                        modal_rounds=modal_rounds, modal_methods=modal_methods,
                        modals=modal_texts, ad_escapes=ad_escapes)
                method = self._dismiss_modal(ctx, view, screen, signature,
                                             ocr_bounds)
                if method is None:
                    return self._blocked(
                        entry_evidence_data, "惊喜签到浮层无法关闭",
                        state="modal_unclosed", attempt=attempt,
                        modal_rounds=modal_rounds, modal_methods=modal_methods,
                        modals=modal_texts, ad_escapes=ad_escapes)
                modal_rounds += 1
                modal_methods.append(method)
                log.info("已关闭惊喜签到浮层（第 %d 个，方式 %s）",
                         modal_rounds, method)
                continue

            if (welfare.in_welfare_center_screen(screen)
                    or self._welfare_like_nodes(
                        screen, ctx.device.window_size())):
                state, row = self._center_row_state(ctx, screen)
                if state == "done":
                    return self._claimed(
                        entry_evidence_data, "row_done", attempt,
                        modal_rounds, modal_methods, modal_texts, ad_escapes,
                        button=row.button_text, description=row.description)
                if (state == "unknown"
                        and welfare.welfare_top_visible(
                            screen, ctx.device.window_size())):
                    return self._claimed(
                        entry_evidence_data, "card_removed", attempt,
                        modal_rounds, modal_methods, modal_texts, ad_escapes)
            time.sleep(self.poll_interval)

        # 超时后再取一次当前状态做最终判定。
        screen = view.snapshot()
        if welfare.in_welfare_center_screen(screen):
            state, row = self._center_row_state(ctx, screen)
            if state == "done":
                return self._claimed(
                    entry_evidence_data, "row_done", attempt, modal_rounds,
                    modal_methods, modal_texts, ad_escapes,
                    button=row.button_text, description=row.description)
            if (state == "unknown"
                    and welfare.welfare_top_visible(
                        screen, ctx.device.window_size())):
                return self._claimed(
                    entry_evidence_data, "card_removed", attempt,
                    modal_rounds, modal_methods, modal_texts, ad_escapes)
        if saw_modal:
            # 「恭喜你获得 N金币」浮层出现即代表基础奖励已到账（实测点击
            # 后余额立即增加），卡片刷新慢时仍按成功处理并标注 verified。
            log.info("惊喜签到奖励浮层已出现并关闭，按成功处理")
            return self._claimed(
                entry_evidence_data, "modal_seen", attempt, modal_rounds,
                modal_methods, modal_texts, ad_escapes, verified=False)
        return ("not_confirmed",
                {**_evidence_from(entry_evidence_data),
                 "state": "not_confirmed", "attempt": attempt,
                 "modal_rounds": modal_rounds, "ad_escapes": ad_escapes})

    def _dismiss_modal(self, ctx, view, screen, signature, ocr_bounds=None):
        """关闭当前浮层；返回关闭方式或 None（未确认关闭）。"""
        window_size = ctx.device.window_size()
        for index, prefer in enumerate(("cancel", "close_x")):
            if index > 0:
                screen = self._fast_screen(ctx, view)
                if not welfare.surprise_signin_modal_signature(screen):
                    return "closed"
            target = welfare.find_surprise_signin_modal_dismiss(
                screen, window_size, prefer=prefer)
            if target is None and ocr_bounds is not None and prefer == "cancel":
                target = (ocr_bounds, "ocr_cancel")
            if target is None:
                continue
            bounds, method = target
            log.info("点击惊喜签到浮层关闭控件（%s / %s）@ %s",
                     method, prefer, bounds)
            ctx.device.click_bounds(bounds)
            changed = timing.wait_until(
                lambda: self._modal_changed(ctx, view, signature),
                self.close_timeout, interval=self.poll_interval,
                desc="等待惊喜签到浮层关闭")
            if changed:
                return method
        return None

    @staticmethod
    def _modal_changed(ctx, view, signature) -> bool:
        screen = SurpriseSignInTask._fast_screen(ctx, view)
        if screen.pkg != config.APP_PACKAGE:
            return True
        current = welfare.surprise_signin_modal_signature(screen)
        if not current:
            return True
        return current != signature

    @staticmethod
    def _fast_screen(ctx, view) -> Screen:
        """只取控件树快速解析（跳过 app_current），用于 3 秒倒计时路径。"""
        device = ctx.device
        dump = getattr(device, "dump", None)
        if callable(dump):
            try:
                xml = dump()
            except Exception:
                log.debug("快速获取控件树失败，回退完整快照", exc_info=True)
                xml = ""
            if xml and "</hierarchy>" in xml and "<node" in xml:
                return Screen(config.APP_PACKAGE, "", xml,
                              parse_nodes(xml))
        return view.snapshot()

    @staticmethod
    def _welfare_like_nodes(screen, window_size) -> bool:
        """仅凭节点判断仍在福利中心（不依赖 app_current 的慢速快照）。"""
        if welfare.welfare_top_visible(screen, window_size):
            return True
        hints = ("福利中心", config.DAILY_TASKS_HEADER,
                 config.SURPRISE_SIGNIN_ROW_TEXT)
        for node in (getattr(screen, "nodes", ()) or ()):
            if not node.bounds or node.area <= 0:
                continue
            label = ((node.text or "") + " " + (node.desc or "")).strip()
            if any(hint in label for hint in hints):
                return True
        return False

    def _modal_info(self, ctx, screen):
        signature = welfare.surprise_signin_modal_signature(screen)
        texts = welfare.surprise_signin_modal_texts(screen)
        if signature or self._has_visible_text(screen):
            return signature, texts, None
        # 无障碍树退化为 WebView 外壳时用 OCR 兜底。
        return self._ocr_modal(ctx, screen)

    def _ocr_modal(self, ctx, screen):
        engine = self._get_ocr_engine()
        if engine is None:
            return (), [], None
        try:
            image = screen.ensure_image(ctx.device)
            lines = engine.recognize(image)
        except Exception as e:
            log.debug("惊喜签到浮层 OCR 识别失败（忽略）: %s", e)
            return (), [], None
        opened, cancel_bounds = welfare.surprise_signin_modal_from_ocr(lines)
        if not opened:
            return (), [], None
        raw_texts = [getattr(line, "text", "") or "" for line in lines]
        signature = welfare.surprise_signin_modal_signature_from_texts(
            raw_texts)
        if not signature:
            signature = ("ocr",)
        cancel = config.SURPRISE_SIGNIN_MODAL_CANCEL_TEXT
        texts = [
            text for text in raw_texts
            if cancel in text or any(
                hint in text for hint in config.SURPRISE_SIGNIN_MODAL_HINTS)
        ][:8]
        return signature, texts, cancel_bounds

    def _get_ocr_engine(self):
        if self._ocr_engine is _UNSET:
            self._ocr_engine = welfare.default_ocr_engine()
        return self._ocr_engine

    @staticmethod
    def _center_row_state(ctx, screen):
        locator = welfare.WelfareTaskLocator(
            ctx.device, snapshot=lambda: screen, use_ocr=False)
        return welfare.surprise_signin_state_with_locator(locator, screen)

    # ---------- 自动广告兜底 ----------
    @staticmethod
    def _is_ad_screen(screen) -> bool:
        if screen.pkg != config.APP_PACKAGE:
            return True
        activity = (screen.activity or "").lower()
        if any(hint in activity for hint in config.AD_ACTIVITY_HINTS):
            return True
        try:
            return ad.looks_like_ad_screen(screen)
        except Exception:
            return False

    def _escape_ad(self, ctx, view) -> bool:
        """放弃奖励离开广告页（Sigmob / 腾讯等），回到福利中心继续收尾。"""
        for _ in range(self.max_ad_steps):
            task_progress(ctx, "放弃自动弹出的广告")
            screen = view.snapshot()
            if (screen.pkg == config.APP_PACKAGE
                    and not self._is_ad_screen(screen)):
                log.info("广告已关闭（%s/%s）",
                         screen.pkg, screen.activity)
                return True
            action = self._ad_abandon_action(screen)
            if action is not None:
                label, bounds = action
                log.info("广告页点击「%s」@ %s", label, bounds)
                ctx.device.click_bounds(bounds)
            else:
                log.info("广告页按返回键（%s/%s）",
                         screen.pkg, screen.activity)
                ctx.device.press_back()
            time.sleep(config.SURPRISE_SIGNIN_AD_WAIT)
        return False

    @staticmethod
    def _ad_abandon_action(screen):
        nodes = [node for node in (getattr(screen, "nodes", ()) or ())
                 if node.bounds and node.area > 0]
        labels = [((node.text or node.desc or "").strip()) for node in nodes]
        prompt = any(("是否放弃领奖" in label or "确认要离开" in label
                      or "放弃奖励" in label) for label in labels)

        def find_exact(text):
            for node in nodes:
                label = (node.text or node.desc or "").strip()
                if node.clickable and label == text:
                    return node
            return None

        if prompt:
            for text in ("放弃奖励离开", "是"):
                node = find_exact(text)
                if node is not None:
                    return text, node.bounds
        for text in ("跳过", "关闭广告", "关闭"):
            for node in nodes:
                label = (node.text or node.desc or "").strip()
                if node.clickable and text in label and len(label) <= 12:
                    return label, node.bounds
        return None

    # ---------- 证据 ----------
    @staticmethod
    def _has_visible_text(screen) -> bool:
        for node in (getattr(screen, "nodes", ()) or ()):
            if not node.bounds or node.area <= 0:
                continue
            if (node.text or "").strip() or (node.desc or "").strip():
                return True
        return False

    @staticmethod
    def _claimed(entry_data, state, attempt, modal_rounds, modal_methods,
                 modal_texts, ad_escapes, **extra):
        data = _evidence_from(entry_data)
        data.update({
            "state": state,
            "attempt": attempt,
            "modal_rounds": modal_rounds,
            "modal_methods": list(modal_methods),
            "modals": list(modal_texts),
            "ad_escapes": ad_escapes,
        })
        data.update(extra)
        return "done", data

    @staticmethod
    def _blocked(entry_data, reason, state, attempt, modal_rounds,
                 modal_methods, **extra):
        data = _evidence_from(entry_data)
        data.update({
            "reason": reason,
            "state": state,
            "attempt": attempt,
            "modal_rounds": modal_rounds,
            "modal_methods": list(modal_methods),
        })
        data.update(extra)
        return "blocked", data

    @staticmethod
    def _view(ctx):
        try:
            return ctx.nav.view(ModuleId.WELFARE)
        except Exception:
            log.debug("获取福利中心页面门面失败", exc_info=True)
            return None


def _evidence_from(entry_data: dict) -> dict:
    data = _evidence(
        title=entry_data.get("title", config.SURPRISE_SIGNIN_ROW_TEXT),
        description=entry_data.get("description", ""),
        button=entry_data.get("button", ""),
        state=entry_data.get("state", ""),
    )
    for key, value in (entry_data or {}).items():
        if key not in data:
            data[key] = value
    return data
