# -*- coding: utf-8 -*-
"""天天抽大奖：助力、获取抽奖机会、抽奖三阶段自动化。

流程（真机标定 2026-12-29，43.122 / 43.1）：
1. 解析任务参数 ``targets``（``设备=好友1,好友2;设备=好友3``）得到本机
   需要助力/分享的好友列表；
2. 助力阶段：朋友页 → 消息搜索关键字 → 聊天记录 → 目标好友 → 今天的
   记录（纯时间 ``HH:MM``）→ 聊天页 → 点击抽奖卡片（打开活动页即完成助力）；
3. 获取抽奖机会：活动页中心为「抽奖800金币/次」时，点底部「邀好友得抽奖
   机会」→ 私信朋友 → 逐个搜索好友并点「分享」；
4. 抽奖阶段：中心变为「抽奖可抽N次」时点中心，处理「开心收下」弹窗。

机会不会在分享后立刻到账，需要好友点击自己的卡片且重进活动页刷新；因此
任务支持多轮调度执行：本次没机会时返回 LIMIT，下次调度继续助力/分享/抽奖。
获奖（至少完成一次抽奖）即视为今日完成（DONE）。
"""
from __future__ import annotations

import logging
import re
import time

from .. import spec as config
from ..modules.friends import normalize_name
from ..modules.ids import ModuleId
from ....tasks.base import (BaseTask, TaskFailedError, TaskResult,
                           TaskUnavailableError, task_progress)

log = logging.getLogger(__name__)

_TASK_KEY = "lucky-draw"


def parse_targets_config(text: str) -> dict[str, list[str]]:
    """解析 ``43.122=兔子201;43.1=兔子202`` 形式的设备好友配置。

    支持中文分号/逗号、换行分隔；同一设备多个好友用逗号分隔。
    """
    raw = (text or "").replace("；", ";").replace("，", ",")
    mapping: dict[str, list[str]] = {}
    for part in re.split(r"[;\n]+", raw):
        part = part.strip()
        if not part:
            continue
        if config.LUCKY_DRAW_TARGETS_PAIR_SEP not in part:
            raise ValueError(f"好友配置缺少 '=': {part!r}")
        device, friends_text = part.split(
            config.LUCKY_DRAW_TARGETS_PAIR_SEP, 1)
        device = device.strip()
        if not device:
            raise ValueError(f"好友配置设备为空: {part!r}")
        friends = []
        for item in friends_text.split(config.LUCKY_DRAW_TARGETS_FRIEND_SEP):
            name = item.strip()
            if name and name not in friends:
                friends.append(name)
        if not friends:
            raise ValueError(f"设备 {device!r} 未配置好友")
        bucket = mapping.setdefault(device, [])
        for name in friends:
            if name not in bucket:
                bucket.append(name)
    if not mapping:
        raise ValueError("好友配置为空")
    return mapping


def resolve_targets_for_device(serial: str,
                               mapping: dict[str, list[str]]) -> list[str]:
    """按设备 serial 取好友列表；支持完整 serial/主机名或点号边界后缀。"""
    serial = (serial or "").strip()
    host = serial.split(":")[0]
    exact = [key for key in mapping
             if key == serial or key == host]
    if exact:
        return list(mapping[exact[0]])
    suffix = [key for key in mapping
              if host.endswith("." + key) or serial.endswith("." + key)]
    if len(suffix) > 1:
        raise ValueError(
            f"设备 {serial!r} 匹配到多个配置项: {', '.join(sorted(suffix))}")
    if suffix:
        return list(mapping[suffix[0]])
    raise ValueError(f"设备 {serial!r} 未在好友配置中找到对应项")


def targets_for_serial(text: str, serial: str) -> list[str]:
    return resolve_targets_for_device(serial, parse_targets_config(text))


class LuckyDrawTask(BaseTask):
    name = "天天抽大奖"
    title = config.LUCKY_DRAW_TASK_TITLE

    def __init__(self, targets: str = None, keyword: str = None,
                 card_title_keyword: str = None,
                 max_assist_passes: int = None,
                 max_draws: int = None,
                 enter_timeout: float = None,
                 action_timeout: float = None,
                 poll_interval: float = None):
        """
        targets: 设备好友配置，格式 43.122=兔子201;43.1=兔子202
        keyword: 消息搜索关键字（默认 抽大奖）
        card_title_keyword: 聊天卡片标题关键字（默认 抽大奖）
        max_assist_passes: 助力轮次（分享前后各一轮，默认 2）
        max_draws: 单次运行最多抽奖次数（默认 20）
        enter_timeout: 进入页面/面板等待秒数
        action_timeout: 搜索/分享/抽奖弹窗等待秒数
        poll_interval: 轮询间隔秒数
        """
        self.targets = (config.LUCKY_DRAW_TARGETS_DEFAULT
                        if targets is None else targets)
        self.keyword = (config.LUCKY_DRAW_KEYWORD
                        if keyword is None else keyword)
        self.card_title_keyword = (
            config.LUCKY_DRAW_CARD_TITLE_KEYWORD
            if card_title_keyword is None else card_title_keyword)
        self.max_assist_passes = (
            config.LUCKY_DRAW_MAX_ASSIST_PASSES
            if max_assist_passes is None else max_assist_passes)
        self.max_draws = (config.LUCKY_DRAW_MAX_DRAWS
                          if max_draws is None else max_draws)
        self.enter_timeout = (config.LUCKY_DRAW_ENTER_TIMEOUT
                              if enter_timeout is None else enter_timeout)
        self.action_timeout = (config.LUCKY_DRAW_ACTION_TIMEOUT
                               if action_timeout is None else action_timeout)
        self.poll_interval = (config.LUCKY_DRAW_POLL_INTERVAL
                              if poll_interval is None else poll_interval)
        self._resolved = None

    # ---------- 生命周期 ----------
    def can_start(self, ctx) -> bool:
        return ctx.center.is_task_center()

    def start(self, ctx) -> bool:
        if not ctx.center.ensure():
            return False
        self._resolved = self._resolve_targets(ctx)
        friends = ctx.nav.view(ModuleId.FRIENDS)
        if not friends.ensure_friends_tab():
            log.warning("无法进入「%s」标签", config.LUCKY_DRAW_FRIENDS_TAB)
            return False
        return True

    def is_done(self, ctx) -> bool | None:
        day_state = getattr(ctx, "day_state", None)
        if day_state is None:
            return None
        try:
            drawn = int(day_state.get(_TASK_KEY, "drawn", 0) or 0)
        except Exception:
            return None
        return drawn > 0

    def run(self, ctx) -> TaskResult:
        targets = self._resolved or self._resolve_targets(ctx)
        assisted = self._load_names(ctx, "assisted")
        shared = self._load_names(ctx, "shared")
        drawn = self._load_drawn(ctx)
        if drawn > 0:
            return TaskResult.done(
                "今日已抽奖获奖", code="done.already_done",
                draws=drawn, assisted=sorted(assisted),
                shared=sorted(shared))

        friends = ctx.nav.view(ModuleId.FRIENDS)
        draw = ctx.nav.view(ModuleId.LUCKY_DRAW)
        if not friends.ensure_friends_tab():
            return TaskResult.blocked("无法进入朋友标签")

        passes = max(1, int(self.max_assist_passes or 1))
        state = None
        for index in range(passes):
            task_progress(ctx, "助力阶段")
            pending = [t for t in targets if t not in assisted]
            if pending:
                self._assist_targets(ctx, friends, pending, assisted)
            if index == 0:
                state = self._handle_share_stage(
                    ctx, friends, draw, targets, shared, assisted)
                if isinstance(state, TaskResult):
                    return state

        task_progress(ctx, "抽奖阶段")
        if not draw.is_visible():
            if not friends.open_lucky_draw_page(self.keyword):
                raise TaskUnavailableError(
                    "未找到抽奖活动入口",
                    {"keyword": self.keyword, "targets": targets},
                    code="unavailable.entry_missing")
        state = draw.wait_state(self.enter_timeout)
        if state.kind == "unknown":
            return TaskResult.failed(
                "无法识别活动页中心状态",
                code="failed.rule_mismatch",
                assisted=sorted(assisted), shared=sorted(shared))
        if state.kind == "cost":
            log.info("活动页仍为「%s」，本次无抽奖机会，等待下次调度",
                     state.text)
            return TaskResult.limited(
                "已助力/分享，暂无抽奖机会",
                code="limit.incomplete",
                assisted=sorted(assisted), shared=sorted(shared),
                state=state.text)

        draws, error = self._draw_all(ctx, draw)
        if draws > 0:
            return TaskResult.done(
                "抽奖成功", code="done.completed",
                draws=draws, assisted=sorted(assisted),
                shared=sorted(shared), error=error)
        if error:
            return TaskResult.failed(
                error, code="failed.side_effect_unconfirmed",
                assisted=sorted(assisted), shared=sorted(shared))
        return TaskResult.limited(
            "未产生抽奖结果", code="limit.incomplete",
            assisted=sorted(assisted), shared=sorted(shared))

    # ---------- 配置与当日状态 ----------
    def _resolve_targets(self, ctx) -> list[str]:
        serial = getattr(getattr(ctx, "device", None), "serial", "") or ""
        try:
            mapping = parse_targets_config(self.targets)
            return resolve_targets_for_device(serial, mapping)
        except ValueError as e:
            raise TaskFailedError(
                f"好友配置无效: {e}",
                {"targets": self.targets, "serial": serial},
                code="failed.generic") from e

    def _day_state(self, ctx):
        return getattr(ctx, "day_state", None)

    def _load_names(self, ctx, key: str) -> set[str]:
        day_state = self._day_state(ctx)
        if day_state is None:
            return set()
        try:
            values = day_state.get(_TASK_KEY, key, []) or []
        except Exception:
            return set()
        if not isinstance(values, (list, tuple, set)):
            return set()
        return {str(v).strip() for v in values if str(v).strip()}

    def _load_drawn(self, ctx) -> int:
        day_state = self._day_state(ctx)
        if day_state is None:
            return 0
        try:
            return int(day_state.get(_TASK_KEY, "drawn", 0) or 0)
        except Exception:
            return 0

    def _save(self, ctx, *, assisted=None, shared=None, drawn=None) -> None:
        day_state = self._day_state(ctx)
        if day_state is None:
            return
        values = {}
        if assisted is not None:
            values["assisted"] = sorted(assisted)
        if shared is not None:
            values["shared"] = sorted(shared)
        if drawn is not None:
            values["drawn"] = int(drawn)
        if not values:
            return
        try:
            day_state.update(_TASK_KEY, **values)
        except Exception as e:
            log.warning("保存当日进度失败（忽略）: %s", e)

    # ---------- 助力阶段 ----------
    def _assist_targets(self, ctx, friends, targets, assisted) -> None:
        if not friends.ensure_friends_tab():
            log.warning("未能进入朋友标签，跳过助力")
            return
        if not friends.open_message_search():
            log.warning("未能进入消息搜索，跳过助力")
            return
        screen = friends.search_chat_records(self.keyword)
        for target in targets:
            task_progress(ctx, f"助力 {target}")
            if not friends.is_message_search():
                if not friends.back_to_message_search():
                    log.warning("未能回到消息搜索页，停止本轮助力")
                    break
            rows = friends.chat_record_rows()
            if not rows:
                screen = friends.search_chat_records(self.keyword)
                rows = friends.chat_record_rows(screen)
            row = None
            wanted = normalize_name(target)
            for item in rows:
                if normalize_name(item.name) == wanted:
                    row = item
                    break
            if row is None:
                log.info("聊天记录搜索未命中好友「%s」，跳过助力", target)
                continue

            friends.open_chat_record(row)
            hits = friends.chat_hit_rows()
            today_hits = [
                h for h in hits
                if normalize_name(h.sender) == wanted and h.is_today
            ]
            if not today_hits:
                log.info("好友「%s」今天没有分享卡片，跳过助力", target)
                friends.back_to_message_search()
                continue

            hit = today_hits[0]
            log.info("好友「%s」今日记录: %s %s",
                     target, hit.time_text, hit.message)
            friends.open_chat_hit(hit)
            if friends.click_chat_card(self.card_title_keyword,
                                       time_text=hit.time_text):
                assisted.add(target)
                self._save(ctx, assisted=assisted)
                log.info("已助力好友「%s」", target)
            else:
                log.warning("点击好友「%s」卡片后未进入活动页", target)
            friends.back_to_message_search()

    # ---------- 获取抽奖机会阶段 ----------
    def _handle_share_stage(self, ctx, friends, draw, targets, shared,
                            assisted):
        task_progress(ctx, "获取抽奖机会")
        if not draw.is_visible():
            if not friends.open_lucky_draw_page(self.keyword):
                raise TaskUnavailableError(
                    "未找到抽奖活动入口",
                    {"keyword": self.keyword, "targets": targets},
                    code="unavailable.entry_missing")
        state = draw.wait_state(self.enter_timeout)
        if state.kind == "unknown":
            return TaskResult.failed(
                "无法识别活动页中心状态",
                code="failed.rule_mismatch",
                assisted=sorted(assisted), shared=sorted(shared))
        if state.kind != "cost":
            return state

        pending = [t for t in targets if t not in shared]
        if pending:
            log.info("活动页为「%s」，开始分享给好友: %s",
                     state.text, "、".join(pending))
            self._share_targets(ctx, friends, pending, shared)
            if not friends.refresh_lucky_draw(self.keyword):
                log.warning("分享后未能刷新活动页")
            state = draw.wait_state(self.enter_timeout)
            if state.kind == "unknown":
                return TaskResult.failed(
                    "刷新后无法识别活动页中心状态",
                    code="failed.rule_mismatch",
                    assisted=sorted(assisted), shared=sorted(shared))
        return state

    def _share_targets(self, ctx, friends, targets, shared) -> None:
        if not friends.open_share_sheet():
            log.warning("未能打开分享面板")
            return
        if not friends.tap_private_message():
            log.warning("未能进入「私信朋友」面板")
            friends.close_share_panel()
            return
        for target in targets:
            task_progress(ctx, f"分享 {target}")
            result = friends.share_to_friend(target)
            if result in ("shared", "already"):
                shared.add(target)
                self._save(ctx, shared=shared)
                log.info("好友「%s」%s", target,
                         "分享成功" if result == "shared" else "今日已分享")
            else:
                log.warning("分享给好友「%s」失败: %s", target, result)
            friends.clear_share_search()
        friends.close_share_panel()

    # ---------- 抽奖阶段 ----------
    def _draw_all(self, ctx, draw):
        draws = 0
        error = ""
        # 页面文案先于 H5 交互层就绪：刚进入活动页立刻点中心会被忽略
        time.sleep(config.LUCKY_DRAW_PAGE_SETTLE)
        while draws < max(1, int(self.max_draws or 1)):
            task_progress(ctx, f"抽奖 {draws + 1}")
            state = draw.wait_state(self.action_timeout)
            if state.kind != "chances" or state.value <= 0:
                break
            if not draw.click_draw():
                break
            popup = draw.wait_draw_popup(self.action_timeout)
            if popup is None:
                error = "点击抽奖后未出现结果弹窗"
                log.warning(error)
                break
            drawn = self._load_drawn(ctx) + 1
            self._save(ctx, drawn=drawn)
            draws += 1
            log.info("抽奖成功（第 %d 次），累计当日 %d 次", draws, drawn)
            if not draw.claim_draw_result(popup):
                error = "抽奖结果弹窗未能关闭"
                log.warning(error)
                break
            time.sleep(max(self.poll_interval, 1.0))
        return draws, error
