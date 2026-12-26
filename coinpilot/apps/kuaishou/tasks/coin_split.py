# -*- coding: utf-8 -*-
"""投币瓜分百亿金币（coin-split）。

流程（43.1 实测）：
1. 任务中心完整匹配标题「投币瓜分百亿金币」（避开上方「瓜分百亿」横幅），
   点标题左侧区域进入；按钮为「明天再来」或描述含「打卡成功」则今日已完成，
   直接返回不进入。
2. 进入后是 H5 活动页（KwaiYodaWebViewActivity），通常先弹上一期瓜分收益
   弹窗（「成功瓜分…金币」/「开心收下」），点「开心收下」关闭。
3. 签到：未打卡时页面有「去签到」（「打卡任务」行）和主按钮「立即打卡」，
   点击「去签到」（无则点「立即打卡」），随后弹出「明日一定来瓜分 /
   打卡任务完成 / 我知道了」，点「我知道了」关闭并确认已打卡态。
4. 副任务奖励（可选 handle_milestones=True）：下滑识别「累计参与额外得金币」
   里程碑卡片，只尝试领取未「已领取」的里程碑奖励（不做任何投币/看广告），
   处理完把页面滚回顶部。
5. 下期报名（可选 signup_next=True，默认开启）：点「报名下期」打开档位浮层，
   OCR 解析所有档位，**显式选中金额最大的档位**（即使默认已是最大也再确认
   选中态），随后点一次「立即投币」并校验报名结果。

安全约束：
- 弹窗（收益/打卡成功/档位浮层）不进 XML 无障碍树，坐标一律来自实时 OCR；
- 签到、投币均只点击一次，结果未确认绝不重投；
- 默认识别「余额」低于目标档位金额时跳过投币并关闭浮层，防止扣账户现金；
- 任务 max_recoveries=0，异常后不重跑「立即投币」。
"""
from __future__ import annotations

import logging
import time

from .. import spec as config
from ..modules import coin_split as page
from .base import bring_app_back, search_task_entry
from ....screen import Screen
from ....tasks.base import (BaseTask, TaskFailedError, TaskResult,
                            TaskUnavailableError, task_progress)

log = logging.getLogger(__name__)


class CoinSplitTask(BaseTask):
    name = "投币瓜分百亿金币"
    title = config.COIN_SPLIT_TASK_TITLE

    def __init__(self, signup_next: bool = True,
                 max_bet_coins: int = 0,
                 min_bet_coins: int = 200000,
                 require_balance_enough: bool = True,
                 handle_milestones: bool = True,
                 entry_scrolls: int = None,
                 action_timeout: float = None,
                 poll_interval: float = None):
        """
        signup_next: 是否报名下一期（默认 True）
        max_bet_coins: 投币金额上限；0 = 不限制，直接选页面最高档；
            >0 时选「不超过该上限的最大档」
        min_bet_coins: 投币金额下限（默认 200000 = 20 万）；0 = 不设下限。
            页面没有 ≥ 下限的可投档位时跳过下期投币（不降级投小额档）
        require_balance_enough: 余额不足目标档位时跳过投币（防止扣现金，默认 True）
        handle_milestones: 是否尝试领取「累计参与额外得金币」里程碑奖励（默认 True）
        entry_scrolls: 任务中心入口最多下滑查找屏数
        action_timeout: 点击签到后等待状态变化的秒数
        poll_interval: 状态轮询间隔（秒）
        """
        self.signup_next = signup_next
        self.max_bet_coins = max_bet_coins
        self.min_bet_coins = min_bet_coins
        self.require_balance_enough = require_balance_enough
        self.handle_milestones = handle_milestones
        self.entry_scrolls = (config.COIN_SPLIT_ENTRY_SCROLLS
                              if entry_scrolls is None else entry_scrolls)
        self.action_timeout = (config.COIN_SPLIT_ACTION_TIMEOUT
                               if action_timeout is None else action_timeout)
        self.poll_interval = (config.COIN_SPLIT_POLL_INTERVAL
                              if poll_interval is None else poll_interval)
        self._already_done = False
        self._done_reason = ""
        self._done_evidence: dict = {}
        self._ocr_engine = None

    # ---------- 生命周期 ----------
    def can_start(self, ctx) -> bool | TaskResult:
        if not ctx.center.is_task_center():
            return False
        row = self._screen_row(ctx)
        if row is not None and self._entry_done(row) and not self.signup_next:
            log.info("投币瓜分今日已打卡且未开启下期报名（%s | %s），跳过",
                     row.button_text, row.description)
            return TaskResult.done(
                "今日已打卡", code="done.already_done",
                title=row.title, button=row.button_text,
                description=row.description)
        return True

    def is_done(self, ctx) -> bool | None:
        # 入口「明天再来」只证明今日已签到，不代表下期已报名；交给任务进入活动页确认
        return None

    def start(self, ctx) -> bool:
        self._already_done = False
        self._done_reason = ""
        self._done_evidence = {}
        if not ctx.center.ensure():
            log.warning("未能进入任务中心，投币瓜分任务暂不执行")
            return False
        row = self._find_entry(ctx)
        if row is None:
            log.warning("未找到任务入口「%s」", self.title)
            raise TaskUnavailableError("未找到任务入口", {"task": self.title})

        ctx.task_entry = row
        button = (row.button_text or "").strip()
        entry_done = self._entry_done(row)
        if entry_done and not self.signup_next:
            log.info("投币瓜分今日已打卡（按钮=%r），且未开启下期报名，跳过进入", button)
            self._already_done = True
            self._done_reason = "今日已打卡"
            self._done_evidence = {"title": row.title, "button": row.button_text,
                                  "description": row.description}
            return True

        # 按钮文案随状态有「去瓜分 / 去打卡 / 去报名」等多种变体，身份已由标题精确规则确认，
        # 除明确完成态外一律点标题进入，签到与报名状态在活动页内再判定。
        click_bounds = row.title_click_bounds or row.title_bounds
        log.info("▶ 点击投币瓜分入口标题「%s」（按钮=%r）@ %s",
                 row.title, button, click_bounds)
        ctx.device.click_bounds(click_bounds)
        return True

    def run(self, ctx) -> TaskResult:
        if self._already_done:
            return TaskResult.done(self._done_reason or "今日已打卡",
                                   code="done.already_done",
                                   **self._done_evidence)
        # 确认进入活动页
        if not self._wait_coin_page(ctx, config.COIN_SPLIT_PAGE_TIMEOUT):
            raise TaskFailedError("未进入投币瓜分活动页", evidence={"title": self.title})

        # 首次进入会弹上一期收益弹窗，先清弹窗
        self._clear_known_popups(ctx, max_rounds=3)

        signed_now = False
        did_signin = False
        milestones_done = False

        # 1) 今日打卡签到（只点击一次）
        for _ in range(3):
            task_progress(ctx, "投币瓜分签到")
            snap, lines, popup = self._snapshot_ocr(ctx)
            if popup != page.POPUP_NONE:
                if self._dismiss_popup(ctx, snap, lines, popup):
                    continue
                return TaskResult.blocked(f"投币瓜分弹窗未关闭（{popup}）")
            if not self._on_coin_page(snap, lines):
                log.warning("投币瓜分页面丢失（当前 %s/%s）", snap.pkg, snap.activity)
                if not self._return_to_coin_page(ctx):
                    return TaskResult.blocked("投币瓜分活动页无法恢复")
                continue
            if self._is_signed(snap, lines):
                signed_now = True
                log.info("投币瓜分今日已处于已打卡状态，跳过签到点击")
                break
            btn = (page.main_signed_button(snap)
                   or page.main_instant_signin_button(snap))
            if btn is None:
                # OCR 找「去签到」作为 XML 失效时的后备
                line = page.find_ocr_line(lines, "去签到")
                if line is not None:
                    bounds = self._ocr_click_bounds(snap, line)
                    log.info("XML 未找到签到按钮，按 OCR「去签到」位置点击 @ %s", bounds)
                    ctx.device.click_bounds(bounds)
                    did_signin = True
                    time.sleep(config.COIN_SPLIT_POST_TAP_WAIT)
                    signed_now = self._wait_signed_state(ctx)
                    break
                log.warning("未找到可点击的签到按钮")
                return TaskResult.blocked("未找到投币瓜分签到按钮")
            log.info("▶ 点击「%s」@ %s", (btn.text or "").strip(), btn.bounds)
            ctx.device.click_bounds(btn.bounds)
            did_signin = True
            time.sleep(config.COIN_SPLIT_POST_TAP_WAIT)
            signed_now = self._wait_signed_state(ctx)
            break

        if not signed_now:
            # 投币本金「未打卡不退」，未完成签到绝不往下报名
            return TaskResult.blocked("签到结果未确认，停止后续投币操作")

        # 2) 副任务：累计参与里程碑奖励（只领取，不投币、不看广告）
        if self.handle_milestones:
            try:
                milestones_done = self._claim_milestones(ctx)
            except Exception as e:  # 副任务奖励不影响主流程
                log.warning("累计参与里程碑处理异常（忽略）：%s", e)

        # 3) 下期报名检查：只有看到「报名下期」才投；已报名则直接确认
        signup_extra = {}
        if self.signup_next:
            signup_outcome = self._signup_next_period(ctx)
            if isinstance(signup_outcome, TaskResult):
                return signup_outcome
            signup_extra = signup_outcome or {}

        did_signup = bool(signup_extra.get("signup_next"))
        already_signed_up = bool(signup_extra.get("already_signed_up"))
        if not did_signin and not did_signup and (already_signed_up or not self.signup_next):
            log.info("今日已打卡%s（无需操作，正常完成）",
                     "且下期已报名" if self.signup_next else "")
            return TaskResult.done(
                "今日已打卡" + ("且下期已报名" if self.signup_next else ""),
                code="done.already_done",
                signed=True, signup_next=False, already_signed_up=already_signed_up)

        reason_parts = ["今日签到完成" if did_signin else "今日已是打卡状态"]
        if did_signup:
            reason_parts.append("已按最高档报名下一期")
        elif self.signup_next and already_signed_up:
            reason_parts.append("下期已报名")
        elif self.signup_next:
            reason_parts.append("无下期可报或下期报名已跳过")
        merged_extra = {
            k: v for k, v in signup_extra.items()
            if k not in ("signup_next", "already_signed_up")
        }
        return TaskResult.done(
            "，".join(reason_parts),
            signed=True, signup_next=did_signup,
            already_signed_up=already_signed_up,
            milestones=bool(milestones_done), **merged_extra)

    def finish(self, ctx) -> None:
        self._already_done = False
        # 若停留在 Yoda H5 页，按一次返回回任务中心，再交统一 ensure
        try:
            snap = ctx.nav.snapshot()
            if page.is_coin_split_activity(snap) and not ctx.center.is_task_center():
                ctx.device.press_back()
                time.sleep(1.5)
        except Exception as e:
            log.debug("投币瓜分收尾返回检查忽略异常: %s", e)
        bring_app_back(ctx)

    # ---------- 入口查找 ----------
    def _screen_row(self, ctx, screen=None):
        rows = ctx.center.find_task_rows("coin-split", screen=screen)
        if not rows:
            return None
        if len(rows) > 1:
            log.warning("投币瓜分入口命中多行，只取首行（完整精确规则一般不会多行）")
        return rows[0]

    def _find_entry(self, ctx):
        def finder(screen):
            rows = ctx.center.find_task_rows("coin-split", screen=screen)
            if not rows:
                return None
            row = rows[0]
            settle = getattr(ctx.center, "settle_title_screen", None)
            if callable(settle):
                settled = settle(row.title, screen)
                if settled is not None and settled is not screen:
                    rows2 = ctx.center.find_task_rows("coin-split", screen=settled)
                    if rows2:
                        row = rows2[0]
            return row

        return search_task_entry(
            ctx, finder, scrolls=self.entry_scrolls, label=self.name)

    @staticmethod
    def _entry_done(row) -> bool:
        button = (row.button_text or "").strip()
        desc = row.description or ""
        if button in config.COIN_SPLIT_ENTRY_DONE_BUTTONS:
            return True
        return any(h in desc for h in config.COIN_SPLIT_ENTRY_DONE_DESC_HINTS)

    # ---------- 快照与 OCR ----------
    def _lines(self, ctx, snap: Screen) -> list:
        engine = self._engine()
        image = snap.ensure_image(ctx.device)
        return engine.recognize(image) if image is not None else []

    def _engine(self):
        engine = self._ocr_engine
        if engine is None:
            from ....ocr import default_ocr_engine
            engine = self._ocr_engine = default_ocr_engine()
        if engine is None:
            raise TaskFailedError("当前环境未安装 rapidocr_onnxruntime，无法安全识别投币弹窗",
                              code="failed.env")
        return engine

    def _snapshot_ocr(self, ctx):
        # 弹窗可能在任意帧弹出且不入 XML；每次重新 dump + 新截图跑 OCR 保证不漏弹窗。
        snap = Screen.capture(ctx.device, image=True)
        image = snap.ensure_image(ctx.device)
        lines = self._engine().recognize(image) if image is not None else []
        popup = page.classify_popup(lines, image.size if image else None)
        return snap, lines, popup

    @staticmethod
    def _on_coin_page(screen: Screen, lines: list) -> bool:
        return page.is_coin_split_activity(screen) and page.has_page_anchor(screen, lines)

    def _is_signed(self, screen: Screen, lines: list) -> bool:
        if page.is_xml_signed(screen):
            return True
        if page.find_ocr_line(lines, "期已打卡") is not None:
            return True
        return False

    def _wait_coin_page(self, ctx, timeout: float) -> bool:
        deadline = time.monotonic() + timeout
        while True:
            snap = ctx.nav.snapshot()
            if page.is_coin_split_activity(snap):
                return True
            if time.monotonic() >= deadline:
                return False
            task_progress(ctx, "进入投币瓜分活动页")
            time.sleep(0.5)

    def _return_to_coin_page(self, ctx) -> bool:
        nav = ctx.nav
        # 优先导航门面（若模块注册在 nav 中不可用则手动 back）
        for _ in range(2):
            ctx.device.press_back()
            time.sleep(1.5)
            snap = ctx.nav.snapshot()
            if page.is_coin_split_activity(snap):
                return True
        return False

    # ---------- 弹窗处理 ----------
    def _clear_known_popups(self, ctx, max_rounds: int = 4) -> bool:
        for _ in range(max_rounds):
            task_progress(ctx, "关闭投币瓜分弹窗")
            snap, lines, popup = self._snapshot_ocr(ctx)
            if popup == page.POPUP_NONE:
                return True
            if popup == page.POPUP_SIGNUP_TIERS:
                # 档位浮层属于下一步主动流程，不在这里关掉
                return True
            if not self._dismiss_popup(ctx, snap, lines, popup):
                return False
        snap, _, popup = self._snapshot_ocr(ctx)
        return popup in (page.POPUP_NONE, page.POPUP_SIGNUP_TIERS)

    def _dismiss_popup(self, ctx, snap, lines, popup: str) -> bool:
        if popup == page.POPUP_SIGNUP_TIERS:
            # 关闭未完成的档位浮层：优先点灰色圆 X，找不到才按返回
            image = snap.ensure_image(ctx.device)
            close_pt = page.find_modal_close_circle(image, lines)
            if close_pt is not None:
                log.info("关闭档位浮层：点灰色圆 X @ %s", close_pt)
                ctx.device.click_bounds((close_pt[0] - 20, close_pt[1] - 20,
                                         close_pt[0] + 20, close_pt[1] + 20))
            else:
                log.info("未定位到档位浮层 X，按返回键关闭")
                ctx.device.press_back()
            time.sleep(config.COIN_SPLIT_POST_TAP_WAIT)
            _, _, after = self._snapshot_ocr(ctx)
            return after != page.POPUP_SIGNUP_TIERS

        line = page.find_dismiss_button_line(lines)
        if line is None:
            log.warning("弹窗 %s 未识别到关闭按钮文字", popup)
            return False
        bounds = self._ocr_click_bounds(snap, line)
        log.info("关闭弹窗（%s）：点击「%s」@ %s", popup, line.text, bounds)
        ctx.device.click_bounds(bounds)
        time.sleep(config.COIN_SPLIT_POST_TAP_WAIT)
        _, _, after = self._snapshot_ocr(ctx)
        return after != popup

    def _ocr_click_bounds(self, snap: Screen, line):
        """优先取包住 OCR 文本的最小 XML 可点击容器，退回到文字 bounds 外扩。"""
        x1, y1, x2, y2 = line.bounds
        best = None
        for node in snap.nodes:
            if not node.clickable or not node.bounds:
                continue
            nx1, ny1, nx2, ny2 = node.bounds
            if nx1 <= x1 and ny1 <= y1 and nx2 >= x2 and ny2 >= y2:
                area = (nx2 - nx1) * (ny2 - ny1)
                if best is None or area < best[0]:
                    best = (area, node.bounds)
        if best is not None and best[0] < 450000:
            return best[1]
        return (max(0, x1 - 60), max(0, y1 - 18), x2 + 60, y2 + 18)

    def _wait_signed_state(self, ctx) -> bool:
        deadline = time.monotonic() + self.action_timeout
        while True:
            task_progress(ctx, "等待投币瓜分签到完成")
            snap, lines, popup = self._snapshot_ocr(ctx)
            if popup == page.POPUP_SIGNIN_DONE:
                log.info("已弹出「打卡任务完成」，点击「我知道了」")
                if self._dismiss_popup(ctx, snap, lines, popup):
                    continue
            if self._is_signed(snap, lines):
                log.info("投币瓜分已确认今日已打卡")
                return True
            if time.monotonic() >= deadline:
                return False
            time.sleep(self.poll_interval)

    # ---------- 副任务：累计参与里程碑 ----------
    def _scroll_to_page_top(self, ctx, max_swipes: int = 8) -> Screen:
        """连续下拉把手势滚回活动页顶部（以顶部奖池/主按钮区出现为准）。"""
        w, h = ctx.device.window_size()
        snap = ctx.nav.snapshot()
        for _ in range(max_swipes):
            # 顶部出现期号奖池或大按钮「立即打卡 / 已打卡 / 报名下期」即认为回到顶部
            if self._at_top_controls(snap):
                return snap
            ctx.device.swipe(int(w * 0.5), int(h * 0.30), int(w * 0.5), int(h * 0.88), 0.35)
            time.sleep(0.9)
            snap = ctx.nav.snapshot()
        return snap

    @staticmethod
    def _at_top_controls(screen: Screen) -> bool:
        for node in screen.nodes:
            if node.bounds is None:
                continue
            x1, y1, x2, y2 = node.bounds
            # 顶部主按钮区 bounds 必须真实非零（不是离屏回收节点）
            if x2 <= x1 or y2 <= y1 or y1 > 1650:
                continue
            label = (node.text or node.desc or "").strip()
            if ("期已打卡" in label or "报名下期" in label
                    or label.startswith("立即打卡")):
                return True
        return False

    def _is_next_period_already_signed_up(self, screen: Screen) -> bool:
        """确认处于顶部主按钮区，且右侧按钮已不是「报名下期」而是「已报名」。"""
        if page.next_signup_button(screen) is not None:
            return False
        # 左侧必须是「X期已打卡」大按钮（说明在顶部按钮区，不是下面 STEP 步骤条）
        left = None
        for node in screen.nodes:
            if node.clickable and node.bounds and "期已打卡" in (node.text or ""):
                bw = node.bounds[2] - node.bounds[0]
                bh = node.bounds[3] - node.bounds[1]
                if bw > 150 and bh > 80:
                    left = node
                    break
        if left is None:
            return False
        lx1, ly1, lx2, ly2 = left.bounds
        for node in screen.nodes:
            if not node.clickable or not node.bounds:
                continue
            x1, y1, x2, y2 = node.bounds
            # 右侧紧邻的可点击按钮（同一行高度范围）
            if x1 < lx2 - 20 or x1 > lx2 + 120:
                continue
            if abs(y1 - ly1) > 40 or (y2 - y1) < 60:
                continue
            label = (node.text or node.desc or "").strip()
            if "已报名" in label or label.startswith("已投"):
                return True
        # 文本可能由 OCR 渲染：核对左按钮右侧区域的 OCR「已报名」文字
        return False

    def _claim_milestones(self, ctx) -> bool:
        # 只在 XML 明确含「累计参与额外得金币」卡片时才处理（不同账号卡片不同）
        snap = ctx.nav.snapshot()
        if config.COIN_SPLIT_MILESTONE_HEADER not in snap.joined_text():
            log.info("当前账号无「累计参与额外得金币」卡片，跳过里程碑处理")
            return False

        claimed_any = False
        # 滚到能看到该里程碑卡片
        for _ in range(3):
            snap = ctx.nav.snapshot()
            engine = self._engine()
            img = snap.ensure_image(ctx.device)
            lines = engine.recognize(img) if img is not None else []
            if page.find_ocr_line(lines, config.COIN_SPLIT_MILESTONE_HEADER) is not None:
                break
            w, h = ctx.device.window_size()
            ctx.device.swipe(int(w * 0.5), int(h * 0.80), int(w * 0.5), int(h * 0.40), 0.35)
            time.sleep(1.5)
        else:
            return False

        # 里程碑最多尝试 2 个不同的容器（已达成的一般一次就能领完；不做投币/广告）
        tried_bounds = set()
        for _ in range(2):
            snap = ctx.nav.snapshot()
            lines = self._lines(ctx, snap)
            cells = [c for c in page.find_milestone_cells(lines, snap)
                     if c.bounds not in tried_bounds]
            if not cells:
                break
            cell = cells[0]
            tried_bounds.add(cell.bounds)
            log.info("尝试点击累计参与里程碑容器 @ %s", cell.bounds)
            ctx.device.click_bounds(cell.bounds)
            time.sleep(config.COIN_SPLIT_POST_TAP_WAIT)
            self._clear_known_popups(ctx, max_rounds=2)
            # 若弹出未识别的详情浮层，按一次返回关闭并确认仍在活动页
            after = ctx.nav.snapshot()
            if not page.xml_has_page_anchor(after):
                ctx.device.press_back()
                time.sleep(1.5)
                if not page.xml_has_page_anchor(ctx.nav.snapshot()):
                    log.info("里程碑点击后离开活动页，停止里程碑领取")
                    return claimed_any
            claimed_any = True

        self._scroll_to_page_top(ctx)
        return claimed_any

    # ---------- 报名下一期 ----------
    def _signup_next_period(self, ctx) -> TaskResult | None:
        # 若报名弹层已开着（例如上次中断恢复），直接处理
        snap, lines, popup = self._snapshot_ocr(ctx)
        if popup != page.POPUP_SIGNUP_TIERS:
            # 无条件先滚回顶部主按钮区，避免在页面底部找不到顶部双按钮
            snap = self._scroll_to_page_top(ctx)
            btn = page.next_signup_button(snap)
            if btn is None and not self._at_top_controls(snap):
                # 再下拉几次确保到顶
                w, h = ctx.device.window_size()
                for _ in range(4):
                    ctx.device.swipe(int(w * 0.5), int(h * 0.30), int(w * 0.5), int(h * 0.88), 0.35)
                    time.sleep(0.9)
                    snap = ctx.nav.snapshot()
                    btn = page.next_signup_button(snap)
                    if btn is not None:
                        break

            if btn is None:
                # 只有确实位于顶部主按钮区且右侧不再是「报名下期」（显示「已报名」）才算已报名
                if self._is_next_period_already_signed_up(snap):
                    log.info("顶部按钮区已显示「已报名」（无「报名下期」入口），下期已报名")
                    return {"already_signed_up": True, "signup_next": False}
                log.warning("回到顶部后仍未确认「报名下期」按钮状态，不盲目点击")
                return TaskResult.failed(
                    "今日打卡已完成，但未确认下期是否已报名（未投币）",
                    code="failed.side_effect_unconfirmed",
                    signup_next=False, already_signed_up=False)

            log.info("▶ 点击「%s」@ %s", (btn.text or "").strip(), btn.bounds)
            ctx.device.click_bounds(btn.bounds)
            time.sleep(config.COIN_SPLIT_POST_TAP_WAIT)
            if not self._wait_signup_modal(ctx):
                log.warning("点击「报名下期」后未弹出档位选择浮层，不重复点击")
                return TaskResult.limited(
                    "今日打卡已完成，下期报名浮层未弹出（未投币）",
                    code="limit.incomplete", signup_next=False)

        return self._choose_and_submit_tier(ctx)

    def _wait_signup_modal(self, ctx) -> bool:
        deadline = time.monotonic() + 8.0
        while time.monotonic() < deadline:
            task_progress(ctx, "等待下期报名档位浮层")
            _, _, popup = self._snapshot_ocr(ctx)
            if popup == page.POPUP_SIGNUP_TIERS:
                return True
            time.sleep(self.poll_interval)
        return False

    def _choose_and_submit_tier(self, ctx) -> TaskResult | None:
        snap, lines, popup = self._snapshot_ocr(ctx)
        if popup != page.POPUP_SIGNUP_TIERS:
            return TaskResult.limited("档位浮层已关闭（未投币）",
                                  code="limit.incomplete", signup_next=False)
        tiers = page.parse_tiers(lines)
        if not tiers:
            self._dismiss_popup(ctx, snap, lines, page.POPUP_SIGNUP_TIERS)
            raise TaskFailedError("报名档位浮层未解析到任何档位，已安全关闭未投币",
                              code="failed.rule_mismatch")

        # 在满足上下限区间的档位里仍选最高档；无符合档位则不降级投小额
        target_pool = tiers
        if self.min_bet_coins and self.min_bet_coins > 0:
            target_pool = [t for t in target_pool if t.amount >= self.min_bet_coins]
        if self.max_bet_coins and self.max_bet_coins > 0:
            target_pool = [t for t in target_pool if t.amount <= self.max_bet_coins]
        if not target_pool:
            self._dismiss_popup(ctx, snap, lines, page.POPUP_SIGNUP_TIERS)
            log.info("页面档位 %s 不满足投币区间 [%s, %s]，跳过下期投币（不降级投小额）",
                     [t.amount for t in tiers], self.min_bet_coins,
                     self.max_bet_coins or "不限")
            return TaskResult.limited(
                f"今日打卡已完成；下期可投档位不满足金额区间 [{self.min_bet_coins}, "
                f"{self.max_bet_coins or '不限'}]，已跳过投币",
                code="limit.incomplete",
                signup_next=False, skip_reason="bet_bounds_unmatched",
                min_bet_coins=self.min_bet_coins, max_bet_coins=self.max_bet_coins,
                available_tiers=[t.amount for t in tiers])
        target = max(target_pool, key=lambda t: t.amount)
        max_amount = target.amount
        amounts = [t.amount for t in tiers]
        balance = page.parse_balance(lines)
        log.info("报名浮层档位列表：%s；目标最高档=%d；余额=%s",
                 amounts, max_amount, balance)

        # 余额保护：余额不足时绝不点「立即投币」（提示文案写明会扣账户余额）
        if self.require_balance_enough and (balance is None or balance < max_amount):
            log.warning("余额（%s）不足或无法确认（最高档 %d），为防扣现金跳过投币并关闭浮层",
                        balance, max_amount)
            self._dismiss_popup(ctx, snap, lines, page.POPUP_SIGNUP_TIERS)
            return TaskResult.limited(
                f"今日打卡已完成；下期报名因余额不足或未读到余额而跳过（最高档 {max_amount}）",
                code="limit.incomplete",
                signup_next=False, skip_reason="balance_insufficient",
                target_amount=max_amount, balance=balance)

        # 显式选中最大金额档位（用户要求：报名一定要选钱最多的选项）
        image = snap.ensure_image(ctx.device)
        if not page.is_tier_selected(image, target):
            log.info("目标最高档 %d 当前未选中，点击档位 @ %s", max_amount, target.bounds)
            cx, cy = target.center
            ctx.device.click_bounds((cx - 15, cy - 15, cx + 15, cy + 15))
            time.sleep(1.5)
            snap, lines, popup = self._snapshot_ocr(ctx)
            if popup != page.POPUP_SIGNUP_TIERS:
                return TaskResult.limited("选择档位时浮层关闭（未投币）",
                                  code="limit.incomplete", signup_next=False)
            # 重新解析（坐标基本不变，但防页面抖动）
            re_tiers = page.parse_tiers(lines)
            re_target = next((t for t in re_tiers if t.amount == max_amount), target)
            image = snap.ensure_image(ctx.device)
            if not page.is_tier_selected(image, re_target):
                self._dismiss_popup(ctx, snap, lines, page.POPUP_SIGNUP_TIERS)
                raise TaskFailedError(
                    f"点击 {max_amount} 档位后未确认选中态，已安全关闭浮层未投币",
                    code="failed.side_effect_unconfirmed")
        else:
            log.info("最高档 %d 已是默认选中态", max_amount)
            # 用户强调「一定要选钱最多」；默认已选中时不重复点击以免个别 UI 切换态，
            # 上面已用像素严格校验选中态。

        # 找「立即投币」按钮，只点一次
        submit_line = page.find_submit_button_line(lines)
        if submit_line is None:
            self._dismiss_popup(ctx, snap, lines, page.POPUP_SIGNUP_TIERS)
            raise TaskFailedError("未定位到「立即投币」按钮文字，已关闭浮层未投币",
                              code="failed.rule_mismatch")

        submit_bounds = self._ocr_click_bounds(snap, submit_line)
        log.info("▶ 确认最高档位 %d 已选中，点击「立即投币」一次 @ %s",
                 max_amount, submit_bounds)
        ctx.device.click_bounds(submit_bounds)
        time.sleep(config.COIN_SPLIT_POST_TAP_WAIT)

        # 投币结果校验：浮层消失 且（出现新期未投入金额 / 已报名成功 / 回到活动主页面）
        deadline = time.monotonic() + config.COIN_SPLIT_SIGNUP_POLL_TIMEOUT
        confirmed = False
        last_lines: list = []
        while time.monotonic() < deadline:
            task_progress(ctx, "校验下期报名结果")
            snap, last_lines, popup = self._snapshot_ocr(ctx)
            if popup != page.POPUP_SIGNUP_TIERS:
                texts = "".join(l.text for l in last_lines)
                norm = texts.replace(",", "").replace(" ", "")
                still_next_btn = page.next_signup_button(snap) is not None
                if ("报名成功" in norm or "已投入" in norm
                        or (self._on_coin_page(snap, last_lines)
                            and not still_next_btn
                            and any(h in norm for h in config.COIN_SPLIT_SIGNED_HINTS))):
                    confirmed = True
                    break
            time.sleep(1.0)

        if confirmed:
            log.info("下期报名成功（已投 %d 金币）", max_amount)
            self._clear_known_popups(ctx, max_rounds=2)
            return {"signed_amount": max_amount, "signup_next": True}

        # 结果未确认：绝不再次点击立即投币；关闭浮层安全退出，提示人工核对
        log.warning("点击「立即投币」后未确认报名结果，安全关闭浮层且不重试投币")
        snap_now, lines_now, popup_now = self._snapshot_ocr(ctx)
        if popup_now == page.POPUP_SIGNUP_TIERS:
            self._dismiss_popup(ctx, snap_now, lines_now, page.POPUP_SIGNUP_TIERS)
        return TaskResult.failed(
            f"今日打卡已完成，但报名 {max_amount} 金币的结果未确认（未重复投币，请人工查看活动页）",
            code="failed.side_effect_unconfirmed",
            signup_next=False, target_amount=max_amount, submit_unconfirmed=True)
