# -*- coding: utf-8 -*-
"""河马剧场「翻卡领积分」：福利中心 → 领金币 → 继续看视频翻X位 → 关闭广告 → 翻完领取。

入口
    福利中心（``WelfareActivity``，本应用起点页）「日常任务」列表里的
    「翻卡领积分 最高9999」行 + 右侧「领金币」按钮；行下方是 4 张卡
    「翻千位 / 翻百位 / 翻十位 / 个位」，未翻显示「开」，已翻显示数字。
    入口身份由 ``spec.TASK_TITLE_RULES["flip-card"]`` 声明（只认标题，
    兼容旧版「翻卡领金币」），统一走 ``WelfareTaskLocator``。

流程
    1. 找到入口行后先把行滚到屏幕中部（避开右下角宝箱浮窗的热区），
       再点「领金币」；
    2. 等待原生浮层 ``dlContinueDialog``，点右侧「继续看视频翻X位」；
    3. 广告出现后不读进度，默认等待 32 秒，再走通用关闭流程：
       「跳过」→ 挽留弹窗「残忍离开」，回到福利中心；
    4. 回到浮层后：
       - 结果浮层（含「放弃翻卡」/「运气爆棚…」）→ 本次翻卡成功，继续点
         「继续看视频翻X位」翻下一位；
       - 「你未完成」浮层 → 不结束，继续点「继续看视频翻X位」重试；
       - 浮层没有「继续看视频翻X位」→ 已翻完/无机会，点「立即领取」领取；
         若最后一位的结果浮层没有领取按钮，先「放弃翻卡」关闭，再重新点
         入口「领金币」打开带「立即领取」的浮层领取；
    5. 收尾关闭残留翻卡浮层（放弃翻卡 / 右上角 X），返回起点页继续其他任务。

广告关闭约束（2026-12-29 0.201 真机）
    - 只点白名单控件：顶部「跳过」、挽留弹窗「残忍离开 / 放弃奖励离开 /
      确认离开 / 放弃奖励」、「是否放弃领奖」的「是」、关闭文案、
      Octopus 插屏的「继续播放视频内容」（仅 Octopus Activity 生效）；
    - 绝不点「继续试玩 / 继续浏览 / 继续观看 / 领取 / 立即前往 / 免费下载 /
      立即下载 / 重玩 / 反馈」或广告正文；
    - 节点树找不到「跳过」时用 OCR 兜底（跳过 / 顶部角落关闭 X /
      「放弃福利」直接放弃按钮）；再不行按返回键；
    - 同一关闭控件（相同文案 + 相同 bounds）连点后画面指纹不变达到
      ``AD_CLICK_ESCALATE_AFTER`` 次即判无效，记入已尝试集合换下一个关闭方式；
    - 连续 2 次返回键无效（按次数计数，不比对画面指纹——动画广告页指纹
      每步都变）时升级：兜底点顶部角落关闭 X（右上、左上各一次），仍无效
      则提前结束关闭循环，交框架重启恢复；
    - 广告跳出河马应用（应用商店 / 外部 App）时先按返回，再经 Navigator
      拉回福利中心；拉不回则返回 BLOCKED 交框架恢复；
    - 摇一摇 offer 落地页（``sdm_myoffer_*``，无任何关闭控件）不再点广告
      控件，直接经 Navigator 拉回福利中心，拉不回提前结束交框架恢复。

结束条件与结果语义
    - 翻完并领取成功 → ``TaskResult.done("翻卡领取成功")``（``done.completed``）；
    - 行按钮已是完成类文案 / 扫描到冷却卡片（``done_hints``）→
      ``TaskResult.done("今日已翻卡", code="done.already_done")``；
    - 本次 run 内已翻出 ≥1 位后入口行消失（冷却文案也可能读不到）→
      ``TaskResult.done("翻卡完成", code="done.completed")``；
    - 扫描到底但未见到该任务行（一位未翻）→ 抛 ``TaskUnavailableError``
      （``unavailable.entry_missing``）；
    - 多次「未完成」仍未翻出、或达到翻卡轮次上限 → ``TaskResult.limited``
      （``limit.incomplete`` / ``limit.cap``）；
    - 翻满 4 位后浮层仍给「继续看视频翻X位」→ 不再盲点，直接领取/收尾；
    - 入口按钮未定义 → ``TaskResult.failed(..., code="failed.unsupported")``；
    - 无法进入/离开福利中心、浮层/广告未出现、广告无法关闭、领取未确认
      → ``TaskResult.blocked(...)`` + 证据。
"""
from __future__ import annotations

import hashlib
import logging
import re
import time
from contextlib import nullcontext

from .. import spec as config
from ..modules import ad, welfare
from ..modules.ids import ModuleId
from ..overlays.welfare_popups import WelfarePopupGuard
from .base import (can_start_from_home, evidence as _evidence,
                   set_task_entry, welfare_view)
from .... import timing
from ....screen import Screen, parse_nodes
from ....tasks.base import (BaseTask, TaskResult, TaskUnavailableError,
                            task_progress)

log = logging.getLogger(__name__)

_UNSET = object()
_DIGITS_RE = re.compile(r"\d+")
# 广告结束卡里图片节点的 text 是内容哈希（每次渲染/动画都变），画面指纹
# 必须忽略，否则返回键无效升级永远不会触发。
_HEX_RE = re.compile(r"[0-9a-fA-F]{16,}")
# 广告页画面指纹只留短控件文案（「跳过」「坚持退出」等）；更长的都是素材
# 正文，会随信息流轮播变化。bounds 按 8px 量化，吸收素材卡片 1px 抖动。
_AD_SIG_LABEL_MAX_LEN = 8
_AD_SIG_BOUNDS_GRID = 8


def _adb_dump_mode(device):
    """福利中心长 H5 列表定位期间临时切到 adb dump（不支持时为空操作）。"""
    fn = getattr(device, "adb_dump_mode", None)
    return fn() if callable(fn) else nullcontext()


def _skeleton(bounds, grid: int) -> tuple:
    """节点 bounds 的粗粒度骨架：中心点与宽高按 ``grid`` 量化。

    素材卡片 1px 的抖动（如 ``[807,2117][1013,2160]`` 与
    ``[808,2117][1012,2160]``）量化后相同，而弹窗出现/消失这类真实
    画面变化仍然能区分。
    """
    if not bounds or len(bounds) != 4:
        return ()
    x1, y1, x2, y2 = (int(v) for v in bounds)
    return ((x1 + x2) // 2 // grid, (y1 + y2) // 2 // grid,
            (x2 - x1) // grid, (y2 - y1) // grid)


def _lookup_evidence(lookup, state: str, **extra) -> dict:
    data = _evidence(state=state)
    if lookup is not None:
        ev = lookup.evidence()
        for key in ("title", "description", "button", "source",
                    "row_bounds", "pages", "readable_pages",
                    "unreadable_pages", "reached_bottom", "stuck",
                    "dom_present", "done_hint"):
            if key in ev:
                data[key] = ev[key]
    data["task_key"] = welfare.FLIP_CARD_TASK_KEY
    data.update(extra)
    return data


class FlipCardTask(BaseTask):
    """福利中心「翻卡领积分」：翻完剩余卡片并领取。"""

    name = "翻卡领积分"

    def __init__(self,
                 enter_timeout: float = config.FLIP_CARD_ENTER_TIMEOUT,
                 dialog_timeout: float = config.FLIP_CARD_DIALOG_TIMEOUT,
                 ad_enter_timeout: float = config.FLIP_CARD_AD_ENTER_TIMEOUT,
                 ad_wait_seconds: float = config.FLIP_CARD_AD_WAIT_SECONDS,
                 close_verify_timeout: float = (
                     config.FLIP_CARD_CLOSE_VERIFY_TIMEOUT),
                 poll_interval: float = config.FLIP_CARD_AD_POLL_INTERVAL,
                 max_close_steps: int = config.FLIP_CARD_MAX_CLOSE_STEPS,
                 max_flips: int = config.FLIP_CARD_MAX_FLIPS,
                 max_incomplete_retries: int = (
                     config.FLIP_CARD_MAX_INCOMPLETE_RETRIES),
                 claim_timeout: float = config.FLIP_CARD_CLAIM_TIMEOUT,
                 max_attempts: int = config.FLIP_CARD_MAX_ATTEMPTS,
                 max_scrolls: int = config.FLIP_CARD_MAX_SCROLLS,
                 scroll_interval: float = config.FLIP_CARD_SCROLL_INTERVAL):
        if enter_timeout < 0 or dialog_timeout < 0 or ad_enter_timeout < 0:
            raise ValueError("翻卡超时参数不能为负数")
        if ad_wait_seconds < 0 or close_verify_timeout < 0:
            raise ValueError("ad_wait_seconds / close_verify_timeout 不能为负数")
        if poll_interval <= 0 or scroll_interval < 0:
            raise ValueError("poll_interval 必须大于 0，scroll_interval 不能为负")
        if max_close_steps < 1 or max_flips < 1:
            raise ValueError("max_close_steps / max_flips 必须 >= 1")
        if max_incomplete_retries < 0:
            raise ValueError("max_incomplete_retries 不能为负数")
        if claim_timeout < 0:
            raise ValueError("claim_timeout 不能为负数")
        if max_attempts < 1:
            raise ValueError("max_attempts 必须 >= 1")
        if max_scrolls < 0:
            raise ValueError("max_scrolls 不能为负数")

        self.enter_timeout = enter_timeout
        self.dialog_timeout = dialog_timeout
        self.ad_enter_timeout = ad_enter_timeout
        self.ad_wait_seconds = ad_wait_seconds
        self.close_verify_timeout = close_verify_timeout
        self.poll_interval = poll_interval
        self.max_close_steps = max_close_steps
        self.max_flips = max_flips
        self.max_incomplete_retries = max_incomplete_retries
        self.claim_timeout = claim_timeout
        self.max_attempts = max_attempts
        self.max_scrolls = max_scrolls
        self.scroll_interval = scroll_interval
        self.close_step_wait = config.FLIP_CARD_CLOSE_STEP_WAIT
        self._ocr_engine = _UNSET
        # 本次作业累计已翻位数：只在实例创建时清零（任务实例按作业构造）。
        # 跨 attempt、也跨框架恢复保留（recovery 是对同一实例再次调用
        # run()）：否则广告无法关闭 → 重启恢复后计数归零，已翻出的位被
        # 忘掉，扫描未确认时会被误记成 failed.recovery_exhausted
        # （2027-01-02 深夜 201 现场：已翻 3 位、积分已到账却记 failed）。
        self._flips_total = 0

    # ---------- 生命周期 ----------
    def can_start(self, ctx) -> bool:
        """在河马剧场里就可尝试；翻卡状态由 run 进入福利中心后判断。"""
        return can_start_from_home(ctx)

    def is_done(self, ctx) -> bool | None:
        """只读探测：当前屏能看到该行时给结论，否则 None 交给 run 扫描。"""
        screen = ctx.nav.snapshot()
        if not welfare.in_welfare_center_screen(screen):
            return None
        locator = welfare.WelfareTaskLocator(
            ctx.device, snapshot=lambda: screen, use_ocr=False)
        state, _ = welfare.flip_card_state_with_locator(locator, screen)
        if state == "pending":
            return False
        if state == "done":
            return True
        if welfare.flip_card_cooldown_present(screen):
            return True
        return None

    def start(self, ctx) -> bool:
        """进入福利中心；失败返回 False（瞬态 BLOCKED，可由框架恢复）。"""
        if welfare_view(ctx, self.enter_timeout) is None:
            log.warning("无法进入福利中心，无法执行翻卡领积分")
            return False
        log.info("已进入福利中心")
        return True

    def run(self, ctx) -> TaskResult:
        # 注意：不要在这里清零 _flips_total —— 框架恢复（blocked → 重启应用）
        # 会对同一任务实例再次调用 run()，清零会把恢复前已翻出的位数丢掉。
        view = self._view(ctx)
        if view is None:
            return TaskResult.blocked(
                "福利中心页面门面缺失", **_evidence(state="no_view"))
        if not view.is_visible() and not self.start(ctx):
            return TaskResult.blocked(
                "无法进入福利中心", **_evidence(state="enter_failed"))

        last_evidence = _evidence(state="init")
        for attempt in range(1, self.max_attempts + 1):
            task_progress(ctx, "翻卡领积分")
            if not view.is_visible():
                log.warning("翻卡过程中离开福利中心，尝试重新进入")
                if not self.start(ctx):
                    return TaskResult.blocked(
                        "翻卡过程中离开福利中心且无法重新进入",
                        **_evidence(state="left", attempt=attempt))

            result, failure = self._run_attempt(ctx, view, attempt)
            if result is not None:
                return result
            last_evidence = failure or _evidence(state="retry",
                                                 attempt=attempt)
            self._close_dialog_if_open(ctx, view)
            time.sleep(1.0)

        log.warning("翻卡领积分尝试 %d 次仍未完成", self.max_attempts)
        return TaskResult.blocked(
            f"翻卡领积分尝试 {self.max_attempts} 次仍未完成",
            **last_evidence)

    def finish(self, ctx) -> None:
        """收尾前关闭残留翻卡浮层（放弃翻卡 / 右上角 X），再回起点页。"""
        try:
            view = self._view(ctx)
            if view is not None:
                self._close_dialog_if_open(ctx, view)
        except Exception:
            log.debug("收尾关闭翻卡浮层失败（忽略）", exc_info=True)
        super().finish(ctx)

    # ---------- 主流程 ----------
    def _run_attempt(self, ctx, view, attempt: int):
        """定位入口 → 滚到屏幕中部 → 点领金币 → 进入翻卡循环。

        返回 ``(TaskResult | None, evidence)``；None 表示本轮未完成、可重试。
        """
        with _adb_dump_mode(ctx.device):
            locator = welfare.WelfareTaskLocator(ctx.device, view=view)
            # 2027-01-02 0.202 实测：福利中心「翻倍任务开启」弹窗（盖在签到
            # 浮层上）会挡住列表滑动，扫描被判「滑不动」→ unconfirmed →
            # 重启恢复。扫描前先清掉已知入口弹窗和签到浮层（翻卡不需要签到）。
            self._dismiss_blocking_popups(ctx, view)
            # 4 位全部翻完后入口行变成「距下次翻卡」冷却卡片：adb dump 能读到
            # 整份 H5 DOM，直接判定今日已翻完，不必再回顶逐屏扫描。
            if welfare.flip_card_cooldown_present(view.snapshot()):
                log.info("翻卡领积分今日已翻完（冷却中）")
                return self._finish_done(
                    None, self._flips_total, [], None, attempt,
                    "cooldown"), None
            lookup = welfare.locate_task_entry(
                view, welfare.FLIP_CARD_TASK_KEY, locator=locator,
                max_scrolls=self.max_scrolls,
                settle=(self.scroll_interval if self.scroll_interval > 0
                        else config.WELFARE_SCAN_SETTLE),
                allow_ocr=True, ensure_top=True,
                display_name=config.FLIP_CARD_ROW_TEXT,
                done_hints=config.FLIP_CARD_COOLDOWN_HINTS)
            if lookup.state == "left":
                return TaskResult.blocked(
                    "定位翻卡领积分入口时离开福利中心",
                    **lookup.evidence()), None
            if lookup.state == "done":
                log.info("翻卡领积分扫描到冷却卡片，今日已翻完（本次已翻 %d 位）",
                         self._flips_total)
                return self._finish_done(
                    lookup, self._flips_total, [], None, attempt,
                    "cooldown"), None
            if lookup.state == "not_found":
                if self._cooldown_present(ctx, view):
                    log.info("翻卡领积分今日已翻完（冷却中）")
                    return self._finish_done(
                        lookup, self._flips_total, [], None, attempt,
                        "cooldown"), None
                if self._flips_total > 0:
                    # 翻满后入口行会消失/变成冷却卡片且可能读不到文案；
                    # 本次已翻出 N 位（奖励已到账），按已完成处理，不再误报
                    # unavailable.entry_missing 触发无意义的恢复重试。
                    log.info("翻卡后入口已消失（本次已翻 %d 位），按已完成处理",
                             self._flips_total)
                    return TaskResult.done(
                        "翻卡完成",
                        **_lookup_evidence(lookup, "entry_gone_after_flips",
                                           attempt=attempt,
                                           flips=self._flips_total)), None
                evidence = {
                    "task": config.FLIP_CARD_ROW_TEXT,
                    "task_key": welfare.FLIP_CARD_TASK_KEY,
                    "reason": "未找到任务入口",
                    **lookup.evidence(),
                }
                log.warning("福利中心未发现翻卡领积分任务入口: %s", evidence)
                raise TaskUnavailableError(
                    "未找到任务入口", evidence,
                    code="unavailable.entry_missing")
            if not lookup.found:
                if self._flips_total > 0:
                    # 2027-01-02 实测：扫描被原生广告行劫持判 stuck（unconfirmed），
                    # 但本次已翻出 N 位、奖励已到账；继续判 blocked 会让恢复重试
                    # 耗尽后记成 failed.recovery_exhausted，与实际结果相反。
                    log.info("翻卡状态无法确认，但本次已翻 %d 位，按已完成处理",
                             self._flips_total)
                    return TaskResult.done(
                        "翻卡完成",
                        **_lookup_evidence(lookup, "scan_unconfirmed_after_flips",
                                           attempt=attempt,
                                           flips=self._flips_total)), None
                return TaskResult.blocked(
                    "无法确认翻卡领积分入口状态",
                    **lookup.evidence()), None

            row = lookup.row
            set_task_entry(ctx, lookup.entry)
            state = welfare.flip_card_row_state(row)
            if state == "done":
                log.info("福利中心「%s」行按钮为「%s」，今日已翻卡",
                         row.title, row.button_text)
                return TaskResult.done(
                    "今日已翻卡", code="done.already_done",
                    **_lookup_evidence(lookup, "done")), None
            if state != "pending":
                return TaskResult.failed(
                    "翻卡领积分入口按钮未定义", code="failed.unsupported",
                    **_lookup_evidence(lookup, "unsupported",
                                       button=row.button_text)), None

            # 把待做任务滑到屏幕中部，避开右下角宝箱浮窗热区。
            row, screen = locator.scroll_to_middle(
                welfare.FLIP_CARD_QUERY, row, screen=view.snapshot(),
                y_min_ratio=config.FLIP_CARD_SAFE_Y_MIN_RATIO,
                y_max_ratio=config.FLIP_CARD_SAFE_Y_MAX_RATIO)
            if (row is None
                    or locator.safe_click_bounds(row, screen=screen) is None):
                return TaskResult.blocked(
                    "翻卡入口不在安全点击区或被遮挡",
                    **_lookup_evidence(lookup, "unsafe_click")), None
            window = locator.window_size()
            # H5 节点缺失时用 locator.visible_nodes 合并 OCR 文字节点，
            # 否则卡片（翻个位/开）在无障碍树里根本看不到。
            nodes = locator.visible_nodes(screen)
            card_bounds = welfare.flip_card_start_card_bounds(
                screen, window, nodes=nodes)
            card_open = (card_bounds is not None
                         and welfare.flip_card_start_card_open(
                             screen, window, nodes=nodes))
            # 当天还没翻过任何一位时「领金币」置灰不可点，必须先点卡片
            # 「翻个位」（开）进入解锁浮层。OCR 兜底识别出的行拿不到
            # clickable 属性（恒为可点），所以还要看卡片上的「开」字样。
            clicked_card = False
            if card_open or not row.button_clickable:
                if card_bounds is None:
                    if not row.button_clickable:
                        return TaskResult.blocked(
                            "翻卡领积分「领金币」不可点且未找到「翻个位」卡片",
                            **_lookup_evidence(lookup, "card_missing")), None
                else:
                    log.info("首次翻卡，点击「翻个位」卡片 @ %s", card_bounds)
                    ctx.device.click_bounds(card_bounds)
                    clicked_card = True
            if not clicked_card:
                if not row.button_clickable:
                    return TaskResult.blocked(
                        "翻卡领积分「领金币」不可点且未找到「翻个位」卡片",
                        **_lookup_evidence(lookup, "card_missing")), None
                if not locator.click(row, query=welfare.FLIP_CARD_QUERY,
                                     screen=screen):
                    return TaskResult.blocked(
                        "翻卡入口点击失败",
                        **_lookup_evidence(lookup, "click_failed")), None
                log.info("点击翻卡领积分「%s」@ %s",
                         row.button_text, row.button_bounds)

        # 弹窗交互：退出 adb dump 模式后用 uiautomator2（弹窗内嵌广告动画，
        # adb dump 会因 idle 超时丢节点）。
        dialog = self._wait_dialog(ctx, view, self.dialog_timeout)
        if dialog is None and clicked_card and row.button_clickable \
                and row.button_bounds is not None:
            # 卡片点了没反应（如 bounds 偏差），改点可点的「领金币」兜底。
            log.info("点击「翻个位」卡片后未出现浮层，改点「%s」重试",
                     row.button_text)
            ctx.device.click_bounds(row.button_bounds)
            dialog = self._wait_dialog(ctx, view, self.dialog_timeout)
        if dialog is None and not clicked_card and card_bounds is not None:
            # 「领金币」点了没反应（OCR 行误判为可点/置灰，或 OCR 没认出
            # 卡片上的「开」），改点「翻个位」卡片兜底。
            log.info("点击「%s」后未出现浮层，改点「翻个位」卡片重试",
                     row.button_text)
            ctx.device.click_bounds(card_bounds)
            dialog = self._wait_dialog(ctx, view, self.dialog_timeout)
        if dialog is None:
            log.warning("点击「%s」后未出现翻卡浮层", row.button_text)
            return None, _lookup_evidence(lookup, "dialog_timeout",
                                          attempt=attempt)
        return self._flip_loop(ctx, view, lookup, dialog, attempt)

    def _dismiss_blocking_popups(self, ctx, view) -> None:
        """关闭福利中心上挡住任务列表的入口弹窗与签到浮层。

        - 已知入口弹窗（翻卡结果浮层 / 翻倍任务开启）走 ``WelfarePopupGuard``；
        - 签到浮层（「连续签到得积分 / 立即签到 +N积分」）是其它任务的业务
          浮层，入口守卫会跳过它；翻卡不需要签到，直接点右上角 X 关掉，
          否则 H5 列表被遮罩挡住滑不动。
        """
        try:
            guard = WelfarePopupGuard(ctx.device)
            screen = view.snapshot()
            if guard.detect(screen, visual=False) is not None:
                ok = guard.clear(
                    screen=screen,
                    timeout=config.WELFARE_POPUP_CLEAR_TIMEOUT,
                    visual=False,
                    incident=getattr(ctx, "incident", None))
                if ok:
                    log.info("已关闭福利中心入口弹窗（%s）",
                             ",".join(guard.last_cleared))
                else:
                    log.warning("福利中心入口弹窗未能清除，继续尝试定位入口")
        except Exception:
            log.debug("关闭福利中心入口弹窗失败（忽略）", exc_info=True)
        try:
            screen = view.snapshot()
            close_modal = getattr(view, "close_modal", None)
            if (callable(close_modal)
                    and welfare.signin_modal_open(screen)):
                log.info("关闭福利中心签到浮层（翻卡任务不需要签到）")
                close_modal(timeout=config.WELFARE_POPUP_CLEAR_TIMEOUT)
        except Exception:
            log.debug("关闭福利中心签到浮层失败（忽略）", exc_info=True)

    def _flip_loop(self, ctx, view, lookup, dialog, attempt: int):
        flips = 0
        incomplete = 0
        ad_events = []
        no_ad_retries = 0
        while True:
            task_progress(ctx, "翻卡领积分")
            if dialog.continue_bounds is not None:
                if flips >= self.max_flips:
                    return TaskResult.limited(
                        "翻卡次数达到上限", code="limit.cap",
                        **_lookup_evidence(
                            lookup, "max_flips", attempt=attempt,
                            flips=flips, ad_events=ad_events,
                            dialog=dialog.evidence())), None
                if flips >= config.FLIP_CARD_MAX_POSITIONS:
                    # 4 位已翻满：翻满后再点「继续看视频翻X位」不再出广告，
                    # 容易掉出福利中心丢状态；直接走领取/收尾。
                    log.info("已翻满 %d 位，转为领取/收尾（不再点「%s」）",
                             flips, dialog.continue_text)
                    return self._claim(ctx, view, lookup, dialog, flips,
                                       ad_events, attempt)
                log.info("点击「%s」@ %s（已翻 %d 次）",
                         dialog.continue_text, dialog.continue_bounds, flips)
                ctx.device.click_bounds(dialog.continue_bounds)
                ad_screen = self._wait_ad(ctx, self.ad_enter_timeout)
                if ad_screen is None:
                    # 广告加载可能慢于超时：先探测当前页面，确认已进入广告
                    # 就直接走等待/关闭流程，避免把广告误判成「没反应」。
                    state, _screen, activity = self._probe(ctx)
                    if state in ("ad", "confirm"):
                        ad_screen = (config.APP_PACKAGE, activity)
                    elif state == "left":
                        ad_screen = (activity or "unknown", activity)
                if ad_screen is None:
                    if self._cooldown_present(ctx, view):
                        return self._finish_done(
                            lookup, flips, ad_events, dialog, attempt,
                            "cooldown"), None
                    no_ad_retries += 1
                    if no_ad_retries >= 2:
                        return None, _lookup_evidence(
                            lookup, "ad_not_appeared", attempt=attempt,
                            flips=flips, dialog=dialog.evidence())
                    log.warning("点击「%s」后未进入广告，重试一次",
                                dialog.continue_text)
                    dialog = self._wait_dialog(ctx, view,
                                               self.dialog_timeout)
                    if dialog is None:
                        if self._cooldown_present(ctx, view):
                            return self._finish_done(
                                lookup, flips, ad_events, dialog, attempt,
                                "cooldown"), None
                        dialog = self._reopen_dialog(ctx, view)
                    if dialog is None or dialog.continue_bounds is None:
                        if self._cooldown_present(ctx, view):
                            return self._finish_done(
                                lookup, flips, ad_events, dialog, attempt,
                                "cooldown"), None
                        return None, _lookup_evidence(
                            lookup, "dialog_lost", attempt=attempt)
                    continue
                no_ad_retries = 0

                closed, info = self._wait_and_close_ad(ctx, ad_screen)
                ad_events.append(info)
                if not closed:
                    if self._flips_total > 0:
                        # 广告关不掉但本次已翻出 >=1 位（奖励已到账），
                        # 不能再走 blocked → 恢复重启后计数/入口状态丢失，
                        # 最终被记成 failed.recovery_exhausted
                        # （2027-01-02 深夜 201 现场：已翻 3 位却记 failed）。
                        log.warning(
                            "翻卡广告无法关闭，但本次已翻 %d 位（奖励已到账），"
                            "按已完成处理: %s", self._flips_total, info)
                        return TaskResult.done(
                            "翻卡完成",
                            **_lookup_evidence(
                                lookup, "ad_close_failed_after_flips",
                                attempt=attempt, flips=self._flips_total,
                                ad_events=ad_events, ad=info,
                                dialog=dialog.evidence())), None
                    log.warning("翻卡广告无法关闭: %s", info)
                    return TaskResult.blocked(
                        "翻卡广告无法关闭",
                        **_lookup_evidence(
                            lookup, "ad_close_failed", attempt=attempt,
                            flips=flips, ad=info,
                            dialog=dialog.evidence())), None

                dialog = self._wait_dialog(ctx, view, self.dialog_timeout)
                if dialog is None:
                    if self._cooldown_present(ctx, view):
                        return self._finish_done(
                            lookup, flips, ad_events, None, attempt,
                            "cooldown"), None
                    dialog = self._reopen_dialog(ctx, view)
                if dialog is None:
                    if self._cooldown_present(ctx, view):
                        return self._finish_done(
                            lookup, flips, ad_events, None, attempt,
                            "cooldown"), None
                    log.warning("关闭广告后翻卡浮层未出现")
                    return None, _lookup_evidence(
                        lookup, "dialog_missing_after_ad", attempt=attempt,
                        flips=flips, ad_events=ad_events)

                if dialog.variant == "incomplete":
                    incomplete += 1
                    log.warning("翻卡未完成（连续第 %d 次），继续看视频重试",
                                incomplete)
                    if incomplete > self.max_incomplete_retries:
                        return TaskResult.limited(
                            "翻卡未完成", code="limit.incomplete",
                            **_lookup_evidence(
                                lookup, "incomplete", attempt=attempt,
                                flips=flips,
                                incomplete_retries=incomplete,
                                ad_events=ad_events,
                                dialog=dialog.evidence())), None
                    continue
                if dialog.variant == "result":
                    flips += 1
                    self._flips_total += 1
                    incomplete = 0
                    log.info("翻卡成功（已翻 %d 次）", flips)
                    continue
                # initial/unknown：广告关闭后回到初始浮层，视为本次未翻出，
                # 继续点「继续看视频翻X位」重试。
                incomplete += 1
                if incomplete > self.max_incomplete_retries:
                    return TaskResult.limited(
                        "翻卡未完成", code="limit.incomplete",
                        **_lookup_evidence(
                            lookup, "incomplete", attempt=attempt,
                            flips=flips, incomplete_retries=incomplete,
                            ad_events=ad_events,
                            dialog=dialog.evidence())), None
                continue

            # 没有「继续看视频翻X位」：已翻完 / 无机会 / 结果浮层无下一位。
            if dialog.variant == "incomplete":
                return TaskResult.limited(
                    "翻卡未完成", code="limit.incomplete",
                    **_lookup_evidence(
                        lookup, "incomplete", attempt=attempt,
                        flips=flips, ad_events=ad_events,
                        dialog=dialog.evidence())), None
            return self._claim(ctx, view, lookup, dialog, flips,
                               ad_events, attempt)

    def _claim(self, ctx, view, lookup, dialog, flips, ad_events,
               attempt: int):
        """翻完后点击「立即领取」；最后一位结果浮层无领取按钮时先重开浮层。"""
        if dialog.claim_bounds is not None:
            return self._click_claim(ctx, view, lookup, dialog, flips,
                                     ad_events, attempt)

        if dialog.abandon_bounds is not None:
            log.info("最后一位翻卡结果浮层无领取按钮，放弃翻卡后重新打开领取")
            ctx.device.click_bounds(dialog.abandon_bounds)
            timing.wait_until(
                lambda: welfare.flip_card_dialog(view.snapshot()) is None,
                self.close_verify_timeout, interval=0.3,
                desc="关闭翻卡结果浮层")
            if self._cooldown_present(ctx, view):
                return self._finish_done(
                    lookup, flips, ad_events, dialog, attempt, "cooldown"), None
            reopened = self._reopen_dialog(ctx, view)
            if reopened is not None and reopened.claim_bounds is not None:
                return self._click_claim(ctx, view, lookup, reopened, flips,
                                         ad_events, attempt)
            if reopened is None and self._cooldown_present(ctx, view):
                return self._finish_done(
                    lookup, flips, ad_events, dialog, attempt, "cooldown"), None
            if reopened is not None:
                dialog = reopened

        target = dialog.close_bounds or dialog.abandon_bounds
        if target is None:
            # 浮层按钮还没渲染完整：不当作完成，交给外层重试。
            log.warning("翻卡浮层缺少可操作按钮（%s）", dialog.evidence())
            return None, _lookup_evidence(
                lookup, "dialog_incomplete", attempt=attempt, flips=flips,
                ad_events=ad_events, dialog=dialog.evidence())
        ctx.device.click_bounds(target)
        time.sleep(0.3)
        return TaskResult.done(
            "翻卡流程完成",
            **_lookup_evidence(
                lookup, "completed", attempt=attempt, flips=flips,
                ad_events=ad_events, dialog=dialog.evidence())), None

    def _click_claim(self, ctx, view, lookup, dialog, flips, ad_events,
                     attempt: int):
        log.info("翻卡完成，点击「%s」@ %s",
                 config.FLIP_CARD_CLAIM_TEXT, dialog.claim_bounds)
        ctx.device.click_bounds(dialog.claim_bounds)
        claimed = timing.wait_until(
            lambda: welfare.flip_card_dialog(view.snapshot()) is None,
            self.claim_timeout, interval=0.4, desc="等待翻卡领取完成")
        after = welfare.flip_card_dialog(view.snapshot())
        if claimed or after is None or after.claim_bounds is None:
            log.info("翻卡领取成功（共翻 %d 次）", flips)
            return TaskResult.done(
                "翻卡领取成功",
                **_lookup_evidence(
                    lookup, "claimed", attempt=attempt, flips=flips,
                    ad_events=ad_events, dialog=dialog.evidence(),
                    after=after.evidence() if after is not None else None)), None
        log.warning("点击「%s」后翻卡浮层仍未关闭",
                    config.FLIP_CARD_CLAIM_TEXT)
        return TaskResult.blocked(
            "点击「立即领取」后浮层未关闭",
            **_lookup_evidence(
                lookup, "claim_unconfirmed", attempt=attempt, flips=flips,
                ad_events=ad_events, dialog=after.evidence())), None

    def _finish_done(self, lookup, flips, ad_events, dialog, attempt,
                     state: str):
        """入口变成冷却卡片时的结束结果：本次翻过 → 完成，否则今日已完成。"""
        if flips > 0:
            return TaskResult.done(
                "翻卡完成",
                **_lookup_evidence(
                    lookup, state, attempt=attempt, flips=flips,
                    ad_events=ad_events,
                    dialog=dialog.evidence() if dialog is not None else None))
        return TaskResult.done(
            "今日已翻完", code="done.already_done",
            **_lookup_evidence(
                lookup, state, attempt=attempt, flips=flips,
                ad_events=ad_events,
                dialog=dialog.evidence() if dialog is not None else None))

    def _cooldown_present(self, ctx, view) -> bool:
        """入口行是否已是「距下次翻卡」冷却卡片。

        u2 在长 H5 列表滚动后可能丢节点，先看当前快照，再临时切 adb dump
        确认一次（只看当前屏，不滚动）。
        """
        try:
            if welfare.flip_card_cooldown_present(view.snapshot()):
                return True
        except Exception:
            pass
        try:
            with _adb_dump_mode(ctx.device):
                return welfare.flip_card_cooldown_present(view.snapshot())
        except Exception:
            return False

    # ---------- 浮层 / 广告 ----------
    def _wait_dialog(self, ctx, view, timeout: float):
        deadline = time.monotonic() + max(0.0, timeout)
        while True:
            task_progress(ctx, "等待翻卡弹窗")
            try:
                dialog = welfare.flip_card_dialog(view.snapshot())
            except Exception:
                dialog = None
            if dialog is not None:
                return dialog
            if time.monotonic() >= deadline:
                return None
            time.sleep(config.FLIP_CARD_DIALOG_POLL)

    def _reopen_dialog(self, ctx, view):
        """浮层不在时重新点入口「领金币」打开（位置已在中部时直接点）。"""
        log.info("重新点击翻卡领积分「%s」打开浮层", config.FLIP_CARD_ROW_TEXT)
        with _adb_dump_mode(ctx.device):
            locator = welfare.WelfareTaskLocator(ctx.device, view=view)
            screen = view.snapshot()
            if not welfare.in_welfare_center_screen(screen):
                return None
            if welfare.flip_card_cooldown_present(screen):
                return None
            row = locator.find(welfare.FLIP_CARD_QUERY, screen=screen,
                               allow_ocr=True)
            if row is None:
                lookup = welfare.locate_task_entry(
                    view, welfare.FLIP_CARD_TASK_KEY, locator=locator,
                    max_scrolls=self.max_scrolls,
                    settle=(self.scroll_interval if self.scroll_interval > 0
                            else config.WELFARE_SCAN_SETTLE),
                    allow_ocr=True, ensure_top=True,
                    display_name=config.FLIP_CARD_ROW_TEXT)
                row = lookup.row if lookup.found else None
            if row is None:
                return None
            row, screen = locator.scroll_to_middle(
                welfare.FLIP_CARD_QUERY, row, screen=screen,
                y_min_ratio=config.FLIP_CARD_SAFE_Y_MIN_RATIO,
                y_max_ratio=config.FLIP_CARD_SAFE_Y_MAX_RATIO)
            if (row is None
                    or locator.safe_click_bounds(row, screen=screen) is None):
                return None
            window = locator.window_size()
            # H5 节点缺失时用 locator.visible_nodes 合并 OCR 文字节点，
            # 否则卡片（翻个位/开）在无障碍树里根本看不到。
            nodes = locator.visible_nodes(screen)
            card_bounds = welfare.flip_card_start_card_bounds(
                screen, window, nodes=nodes)
            card_open = (card_bounds is not None
                         and welfare.flip_card_start_card_open(
                             screen, window, nodes=nodes))
            if card_open or not row.button_clickable:
                if card_bounds is None:
                    return None
                ctx.device.click_bounds(card_bounds)
            elif not locator.click(row, query=welfare.FLIP_CARD_QUERY,
                                   screen=screen):
                return None
        return self._wait_dialog(ctx, view, self.dialog_timeout)

    def _close_dialog_if_open(self, ctx, view) -> bool:
        try:
            dialog = welfare.flip_card_dialog(view.snapshot())
        except Exception:
            return False
        if dialog is None:
            return False
        target = dialog.abandon_bounds or dialog.close_bounds
        if target is None:
            return False
        try:
            log.info("关闭翻卡浮层 @ %s", target)
            ctx.device.click_bounds(target)
            time.sleep(0.3)
            return True
        except Exception:
            return False

    def _wait_ad(self, ctx, timeout: float):
        """等待点击「继续看视频翻X位」后进入广告；返回 ``(pkg, activity)``。

        部分 SDK 的 Activity 不在 ``AD_ACTIVITY_HINTS`` 里：等待期间每
        ``FLIP_CARD_AD_SCREEN_POLL`` 秒抓一次快照做广告页识别，命中就提前
        返回，不必等满 ``ad_enter_timeout``（2027-01-02 深夜实测快手/百度
        等会被白等 20 秒）。
        """
        deadline = time.monotonic() + max(0.0, timeout)
        next_screen_at = time.monotonic() + config.FLIP_CARD_AD_SCREEN_POLL
        while True:
            task_progress(ctx, "等待翻卡广告")
            try:
                pkg, activity = ctx.device.app_current()
            except Exception:
                pkg, activity = "", ""
            if pkg and pkg != config.APP_PACKAGE:
                return pkg, activity
            if ad.is_ad_activity(activity):
                return pkg, activity
            now = time.monotonic()
            screen = _UNSET
            if now >= deadline:
                try:
                    screen = Screen.capture(ctx.device)
                except Exception:
                    screen = None
            elif now >= next_screen_at:
                next_screen_at = now + config.FLIP_CARD_AD_SCREEN_POLL
                try:
                    screen = Screen.capture(ctx.device)
                except Exception:
                    screen = None
            if screen is not _UNSET and screen is not None:
                if (screen.pkg == config.APP_PACKAGE
                        and ad.looks_like_ad_screen(screen)):
                    return screen.pkg, screen.activity
            if now >= deadline:
                return None
            time.sleep(0.4)

    def _probe(self, ctx):
        """探测当前页面：返回 ``(state, screen, activity)``。

        state：``closed``（回福利中心）/ ``left``（跳出河马）/ ``confirm``
        （广告挽留确认弹窗）/ ``ad``（广告页）/ ``unknown``。
        """
        try:
            pkg, activity = ctx.device.app_current()
        except Exception:
            pkg, activity = "", ""
        if pkg and pkg != config.APP_PACKAGE:
            return "left", None, activity
        act = activity or ""
        if config.WELFARE_ACTIVITY in act:
            return "closed", None, act
        screen = None
        try:
            xml = ctx.device.dump()
            if xml:
                screen = Screen(pkg, act, xml, parse_nodes(xml))
        except Exception:
            screen = None
        if screen is not None:
            if ad.find_abandon_confirm_action(screen) is not None:
                return "confirm", screen, act
        if ad.is_ad_activity(act):
            return "ad", screen, act
        if screen is not None:
            if (config.HOME_ACTIVITY in act
                    and welfare.is_main_activity_welfare(screen)):
                return "closed", screen, act
            if ad.looks_like_ad_screen(screen):
                return "ad", screen, act
            try:
                if ad.find_skip_action(screen,
                                       ctx.device.window_size()) is not None:
                    return "ad", screen, act
            except Exception:
                pass
        return "unknown", screen, act

    def _wait_and_close_ad(self, ctx, ad_screen):
        """等待广告（默认 32 秒）后按白名单关闭，返回 ``(closed, info)``。"""
        pkg, activity = ad_screen
        info = {
            "package": pkg,
            "activity": activity,
            "waited_seconds": 0.0,
            "steps": [],
            "recovered_left": 0,
            "ocr_used": False,
        }
        started = time.monotonic()
        deadline = started + max(0.0, self.ad_wait_seconds)
        while time.monotonic() < deadline:
            task_progress(ctx, "等待翻卡广告")
            try:
                pkg, activity = ctx.device.app_current()
            except Exception:
                pkg, activity = "", ""
            if pkg and pkg != config.APP_PACKAGE:
                log.warning("翻卡广告等待期间跳出河马应用（%s）", pkg)
                if self._recover_left_app(ctx):
                    info["recovered_left"] += 1
                    continue
                # 拉不回福利中心但河马已在前台（可能停在广告 Activity）：
                # 继续走关闭循环，由广告关闭动作处理。
                try:
                    pkg2, _ = ctx.device.app_current()
                except Exception:
                    pkg2 = ""
                if pkg2 == config.APP_PACKAGE:
                    info["recovered_left"] += 1
                    continue
                info["waited_seconds"] = round(time.monotonic() - started, 1)
                info["error"] = "left_app"
                return False, info
            if config.WELFARE_ACTIVITY in (activity or ""):
                info["waited_seconds"] = round(time.monotonic() - started, 1)
                info["closed_early"] = True
                return True, info
            time.sleep(self.poll_interval)
        info["waited_seconds"] = round(time.monotonic() - started, 1)

        tried_close_x = set()
        tried_actions = set()      # 已确认无效的 (label, bounds) 点击
        tried_corners = set()
        ineffective_backs = 0      # 连续按返回键无效的次数（与画面是否变化无关）
        last_click = None          # 上一次点击的 (label, bounds)
        click_sig = None           # 上次点击时的画面指纹
        ineffective_clicks = 0
        countdown_waited = 0.0     # 已等待倒计时总秒数（上限 AD_COUNTDOWN_MAX_WAIT）

        def _usable(candidate):
            if candidate is None:
                return None
            key = (candidate[0], tuple(candidate[1]))
            return None if key in tried_actions else candidate

        for step in range(1, self.max_close_steps + 1):
            task_progress(ctx, "关闭翻卡广告")
            state, screen, activity = self._probe(ctx)
            if state == "closed":
                info["close_method"] = info.get("close_method") or "closed"
                return True, info
            if state == "left":
                if self._recover_left_app(ctx):
                    info["recovered_left"] += 1
                    info["steps"].append({"step": step,
                                          "action": "recover_left"})
                    ineffective_backs = 0
                    last_click = None
                    click_sig = None
                    ineffective_clicks = 0
                    continue
                info["error"] = "left_app_unrecovered"
                return False, info
            if (state == "ad" and screen is not None
                    and ad.is_ad_landing_screen(screen)):
                # 摇一摇 offer 落地页（sdm_myoffer_*）：无障碍树里没有关闭/
                # 跳过控件，点角落或正文会跳三方应用、返回键也无效。不再盲点，
                # 直接经 Navigator 拉回福利中心；拉不回则提前结束交框架恢复。
                info["landing"] = True
                log.warning("翻卡广告进入摇一摇落地页（无可点关闭控件，%s），"
                            "不再点击广告控件，尝试拉回福利中心", activity)
                info["steps"].append({"step": step, "action": "landing",
                                      "activity": activity})
                if self._recover_from_landing(ctx):
                    state2, _s2, _a2 = self._probe(ctx)
                    if state2 == "closed":
                        info["close_method"] = "landing"
                        return True, info
                info["error"] = "landing_page"
                return False, info

            sig = self._ad_screen_signature(state, activity, screen)
            # 同一控件连续点击后画面指纹不变 → 视为无效，换下一个关闭方式
            # （2026-12-31 百度激励视频「跳过」节点残留连点 10 次无效）。
            if last_click is not None:
                if sig == click_sig:
                    ineffective_clicks += 1
                else:
                    ineffective_clicks = 0
                if ineffective_clicks >= config.AD_CLICK_ESCALATE_AFTER:
                    tried_actions.add(last_click)
                    log.info("翻卡广告点击「%s」连续 %d 次无效果，换下一个"
                             "关闭方式（第 %d 步，%s）", last_click[0],
                             ineffective_clicks, step, activity)
                    last_click = None
                    click_sig = None
                    ineffective_clicks = 0

            action = None
            if state == "confirm" and screen is not None:
                action = _usable(ad.find_abandon_confirm_action(screen))
                if action is None:
                    action = _usable(self._ocr_ad_action(ctx, "confirm"))
                    if action is not None:
                        info["ocr_used"] = True
            elif state == "ad" and screen is not None:
                action = _usable(ad.find_skip_action(
                    screen, ctx.device.window_size()))
                if action is None:
                    action = _usable(ad.find_labeled_close_action(screen))
                if action is None:
                    action = _usable(ad.find_direct_abandon_action(screen))
                if action is None:
                    # 2027-01-02 实测 Maplehaze：倒计时「NS后可领取奖励」没走完
                    # 时点 X 会打开落地页/跳出应用，先等到倒计时结束再关；
                    # 倒计时期间 OCR 只允许找「放弃福利」（浮层被丢节点时），
                    # 绝不点 X/跳过。
                    remaining = ad.find_ad_countdown_seconds(screen)
                    if (remaining and remaining > 0
                            and self._countdown_wait_applies(activity)
                            and countdown_waited
                            < config.AD_COUNTDOWN_MAX_WAIT):
                        lines = self._ocr_lines(ctx)
                        abandon = (_usable(self._ocr_abandon_action(lines))
                                   if lines else None)
                        if abandon is not None:
                            action = abandon
                            info["ocr_used"] = True
                        else:
                            countdown_waited += self._wait_ad_countdown(
                                ctx, remaining, step, info, countdown_waited)
                            continue
                if action is None:
                    for candidate in ad.find_ad_close_candidates(
                            screen, ctx.device.window_size()):
                        if tuple(candidate[1]) in tried_close_x:
                            continue
                        if _usable(candidate) is None:
                            continue
                        action = candidate
                        break
                if action is None:
                    # 2027-01-02 0.202 实测 Sigmob 结束卡（Endcard112 WebView）：
                    # 关闭 X 画在画布上，无障碍树只有「反馈」，OCR 也认不出 X，
                    # 按右上角固定位置兜底点击。
                    action = _usable(ad.find_endcard_close_action(
                        screen, ctx.device.window_size()))
                if action is None:
                    action = _usable(ad.find_resume_action(screen, activity))
                if action is None:
                    action = _usable(self._ocr_ad_action(ctx, "ad"))
                    if action is not None:
                        info["ocr_used"] = True

            if action is not None:
                label, bounds = action
                key = (label, tuple(bounds))
                log.info("翻卡广告点击「%s」@ %s（第 %d 步，%s）",
                         label, bounds, step, activity)
                ctx.device.click_bounds(bounds)
                info["steps"].append({"step": step, "action": label,
                                      "bounds": list(bounds),
                                      "activity": activity})
                info["close_method"] = label
                if label == "关闭X":
                    tried_close_x.add(tuple(bounds))
                if not (last_click == key and click_sig == sig):
                    ineffective_clicks = 0
                last_click = key
                click_sig = sig
                ineffective_backs = 0
                time.sleep(self.close_step_wait)
                continue

            # 连续按返回键无效才升级到角落关闭：不能拿画面指纹比对——倒计时
            # 数字、素材轮播、摇一摇动画都会让指纹每步都变，升级永远不触发
            # （2027-01-02 深夜 0.201：smartdigimkt 广告空按返回 8 次）。
            if ineffective_backs >= config.AD_BACK_ESCALATE_AFTER:
                corner = self._next_corner_close(ctx, tried_corners)
                if corner is not None:
                    label, bounds = corner
                    log.info("翻卡广告返回键连续 %d 次无效，兜底点击「%s」"
                             "@ %s（第 %d 步，%s）", ineffective_backs,
                             label, bounds, step, activity)
                    ctx.device.click_bounds(bounds)
                    info["steps"].append({"step": step, "action": label,
                                          "bounds": list(bounds),
                                          "activity": activity})
                    info["close_method"] = label
                    time.sleep(self.close_step_wait)
                    continue
                log.warning("翻卡广告返回键连续无效且角落兜底已用尽，"
                            "提前结束关闭交框架恢复（第 %d 步，%s）",
                            step, activity)
                info["error"] = "back_ineffective"
                return False, info

            log.info("翻卡广告未找到跳过/确认控件，按返回键"
                     "（第 %d 步，%s）", step, activity)
            ctx.device.press_back()
            info["steps"].append({"step": step, "action": "back",
                                  "activity": activity})
            info["close_method"] = "back"
            ineffective_backs += 1
            time.sleep(self.close_step_wait)

        # 最后一步点击后可能刚好关掉广告，步数上限用尽前再确认一次状态，
        # 避免把已关闭的广告误判成「无法关闭」（2026-12-30 真机：Maplehaze
        # 第 10 步兜底点角落关闭成功，但循环直接结束判失败）。
        state, _screen, _activity = self._probe(ctx)
        if state == "closed":
            info["close_method"] = info.get("close_method") or "closed"
            info["closed_on_last_step"] = True
            return True, info
        info["error"] = "max_steps"
        return False, info

    @classmethod
    def _ad_screen_signature(cls, state, activity, screen) -> str:
        """广告页画面指纹：只留控件骨架，忽略数字、哈希、素材文案与抖动。

        快手联盟广告（``KsRewardVideoActivity``）右侧的信息流素材卡片会
        轮播：文案与个别控件 bounds 每次都差 1px。把素材文案算进指纹会让
        「同一控件连点画面无变化」的升级规则永远不触发（2027-01-02 实测
        连点「跳过」10 次关不掉）。因此：

        - 超过 ``_AD_SIG_LABEL_MAX_LEN`` 的长文案一律按 ``#long`` 忽略，
          只保留「跳过」「坚持退出」这类短控件文案；
        - bounds 不直接用原始坐标（1px 抖动就会变），而是把中心点与宽高
          按 ``_AD_SIG_BOUNDS_GRID`` 量化。
        """
        grid = _AD_SIG_BOUNDS_GRID
        parts = [state or "", activity or ""]
        for node in (getattr(screen, "nodes", None) or ()):
            label = _DIGITS_RE.sub(
                "#", _HEX_RE.sub(
                    "#", ((node.text or "") + " " + (node.desc or "")).strip()))
            if len(label) > _AD_SIG_LABEL_MAX_LEN:
                label = "#long"
            parts.append(
                f"{node.rid}|{label}|{node.clickable}|{_skeleton(node.bounds, grid)}")
        return hashlib.md5("\n".join(parts).encode("utf-8")).hexdigest()

    @staticmethod
    def _countdown_wait_applies(activity: str | None) -> bool:
        act = (activity or "").lower()
        return any(hint in act
                   for hint in config.AD_COUNTDOWN_WAIT_ACTIVITY_HINTS)

    def _wait_ad_countdown(self, ctx, seconds: int, step: int, info,
                           already_waited: float = 0.0) -> float:
        """等激励视频倒计时结束再关闭；返回实际等待秒数。

        2027-01-02 0.201 实测 Maplehaze：倒计时没走完时点右上角 X 会打开
        落地页（WebViewActivity）或跳出应用，返回键也无效。等待期间每秒
        检查一次前台应用/Activity，离开广告就提前结束等待。
        """
        budget = max(0.0, config.AD_COUNTDOWN_MAX_WAIT - already_waited)
        wait = min(float(seconds) + 1.0, budget)
        if wait <= 0:
            return 0.0
        log.info("翻卡广告倒计时未结束（%d 秒后可领取奖励），先等待 %.1f 秒"
                 "再关闭（第 %d 步）", seconds, wait, step)
        info["steps"].append({"step": step, "action": "wait_countdown",
                              "seconds": round(wait, 1)})
        started = time.monotonic()
        deadline = started + wait
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                break
            time.sleep(min(max(self.poll_interval, 0.05), left))
            try:
                pkg, activity = ctx.device.app_current()
            except Exception:
                break
            if pkg != config.APP_PACKAGE:
                break
            if config.WELFARE_ACTIVITY in (activity or ""):
                break
        return max(0.0, time.monotonic() - started)

    def _corner_close_bounds(self, ctx, index: int):
        """顶部角落兜底点击区域（以配置比例点为中心的矩形）。"""
        try:
            width, height = ctx.device.window_size()
        except Exception:
            return None
        if not width or not height:
            return None
        rx, ry = config.AD_CORNER_CLOSE_POINTS[index]
        cx, cy = int(width * rx), int(height * ry)
        hw = max(8, int(width * 0.03))
        hh = max(8, int(height * 0.02))
        return (max(0, cx - hw), max(0, cy - hh),
                min(width, cx + hw), min(height, cy + hh))

    def _next_corner_close(self, ctx, tried_corners: set):
        for index in range(len(config.AD_CORNER_CLOSE_POINTS)):
            if index in tried_corners:
                continue
            bounds = self._corner_close_bounds(ctx, index)
            if bounds is None:
                continue
            tried_corners.add(index)
            return "关闭X(角落)", bounds
        return None

    def _recover_left_app(self, ctx) -> bool:
        """广告跳出河马后先按返回，再经 Navigator 拉回福利中心。"""
        log.warning("翻卡广告跳出河马应用，尝试拉回")
        for _ in range(3):
            try:
                ctx.device.press_back()
            except Exception:
                pass
            time.sleep(0.8)
            try:
                pkg, _ = ctx.device.app_current()
            except Exception:
                pkg = ""
            if pkg == config.APP_PACKAGE:
                return True
        try:
            if ctx.nav.ensure(ModuleId.WELFARE, timeout=8.0, restarts=0):
                return True
        except Exception:
            log.debug("拉回河马剧场失败", exc_info=True)
        # 导航没到福利中心但河马已经回到前台（例如停在广告 Activity）：
        # 返回 True 交给广告关闭循环处理。
        try:
            pkg, _ = ctx.device.app_current()
        except Exception:
            pkg = ""
        return pkg == config.APP_PACKAGE

    def _recover_from_landing(self, ctx) -> bool:
        """摇一摇 offer 落地页拉回福利中心：不点广告控件，只走 Navigator。

        该页面在河马应用内（广告 Activity），返回键无效、点任何位置都会跳
        三方应用，只能靠 Navigator 退出广告模块（必要时由框架恢复重启应用）。
        """
        log.warning("尝试从广告落地页经 Navigator 拉回福利中心")
        try:
            return bool(ctx.nav.ensure(ModuleId.WELFARE, timeout=8.0,
                                       restarts=0))
        except Exception:
            log.debug("从广告落地页拉回福利中心失败", exc_info=True)
            return False

    # ---------- OCR 兜底 ----------
    def _get_ocr_engine(self):
        if self._ocr_engine is _UNSET:
            self._ocr_engine = welfare.default_ocr_engine()
        return self._ocr_engine

    def _ocr_lines(self, ctx):
        engine = self._get_ocr_engine()
        if engine is None:
            return []
        try:
            image = ctx.device.screenshot()
        except Exception:
            return []
        if image is None:
            return []
        try:
            return list(engine.recognize(image) or [])
        except Exception as e:
            log.warning("翻卡广告 OCR 识别失败（忽略）: %s", e)
            return []

    def _ocr_ad_action(self, ctx, state: str):
        """广告关闭 OCR 兜底：挽留确认 / 跳过 / 角落关闭 X / 直接放弃按钮。

        每步只截图识别一次，按优先级返回首个命中控件。
        """
        try:
            width, height = ctx.device.window_size()
        except Exception:
            width, height = 0, 0
        lines = self._ocr_lines(ctx)
        if not lines:
            return None
        if state == "confirm":
            return self._ocr_confirm_action(lines)
        return (self._ocr_skip_action(lines, height)
                or self._ocr_close_action(lines, width, height)
                or self._ocr_abandon_action(lines))

    def _ocr_skip_action(self, lines, height: int):
        for line in lines:
            text = getattr(line, "text", "") or ""
            bounds = getattr(line, "bounds", None)
            if "跳过" not in text or not bounds:
                continue
            if height and bounds[1] > height * config.AD_SKIP_MAX_Y_RATIO:
                continue
            return "跳过", welfare.text_slice_bounds(bounds, text, "跳过")
        return None

    def _ocr_confirm_action(self, lines):
        for line in lines:
            text = getattr(line, "text", "") or ""
            bounds = getattr(line, "bounds", None)
            if not bounds:
                continue
            for label in config.AD_ABANDON_CONFIRM_LABELS:
                if label in text:
                    return label, welfare.text_slice_bounds(
                        bounds, text, label)
        return None

    def _ocr_close_action(self, lines, width: int, height: int):
        """OCR 识别顶部角落的关闭 X / 关闭文案（自绘图标不在节点树里）。

        右侧只认贴近屏幕最右（x1 >= 85% 屏宽）的 X：2026-12-30 实测
        Maplehaze 广告在 79% 屏宽处有被 OCR 误认成 X 的内容，点击会打开
        广告落地页，反而更难关闭。
        """
        if width <= 0 or height <= 0:
            return None
        best = None
        for line in lines:
            text = (getattr(line, "text", "") or "").strip()
            bounds = getattr(line, "bounds", None)
            if not text or not bounds:
                continue
            x1, y1, x2, y2 = bounds
            if y2 > height * 0.15:
                continue
            if len(text) > 6:
                if ("关闭" in text and len(text) <= 20
                        and text.endswith(("关闭", "关闭广告"))
                        and any(word in text for word in ("奖励", "获得"))):
                    # BeiZi 结束卡「已经获得奖励 ｜ 关闭」：宽按钮，不是角落 X
                    return "关闭X", tuple(bounds)
                continue
            low = text.lower()
            if low in ("x", "×", "✕", "✖", "╳"):
                rank = 0
            elif low in ("关闭", "close", "关闭x", "x关闭", "关闭广告"):
                rank = 1
            else:
                continue
            if x1 >= width * 0.85:
                side = 0          # 右上角优先
            elif x2 <= width * 0.28:
                side = 1          # 左上角兜底
            else:
                continue
            key = (rank, side, y1, -x2)
            if best is None or key < best[0]:
                best = (key, tuple(bounds))
        if best is None:
            return None
        return "关闭X", best[1]

    def _ocr_abandon_action(self, lines):
        """OCR 识别「放弃福利」等直接放弃按钮（无需挽留确认）。"""
        for line in lines:
            text = getattr(line, "text", "") or ""
            bounds = getattr(line, "bounds", None)
            if not text or not bounds:
                continue
            for label in config.AD_DIRECT_ABANDON_LABELS:
                if label in text:
                    return label, welfare.text_slice_bounds(
                        bounds, text, label)
        return None

    @staticmethod
    def _view(ctx):
        try:
            return ctx.nav.view(ModuleId.WELFARE)
        except Exception:
            log.debug("获取福利中心页面门面失败", exc_info=True)
            return None
