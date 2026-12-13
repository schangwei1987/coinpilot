"""金币大挑战：识别并完成当前可执行环节。"""
import logging
import re
import time

from .. import spec as config
from ..modules.ids import ModuleId
from ..overlays.daily_task_entry import DailyTaskEntryOverlay
from ....tasks.base import BaseTask, task_progress

log = logging.getLogger(__name__)
_PROGRESS_RE = re.compile(r"^\s*(\d+)\s*/\s*(\d+)\s*$")
_ENTRY_ACTIONS = (
    ("complete", (config.GOLD_CHALLENGE_COMPLETE_TEXT,)),
    ("claim", config.GOLD_CHALLENGE_CLAIM_ENTRY_TEXTS),
    ("signup", (config.GOLD_CHALLENGE_SIGNUP_TEXT,)),
    ("daily", (config.GOLD_CHALLENGE_DAILY_OPEN_TEXT,)),
)


class GoldChallengeStageError(RuntimeError):
    """当前挑战阶段无法被安全识别或完成。"""


class GoldChallengeTask(BaseTask):
    """单一金币大挑战任务；根据活动页识别报名、打卡或领奖阶段。"""

    name = "金币大挑战"
    title = config.GOLD_CHALLENGE_TASK_TITLE

    def __init__(self):
        self._entry_attempted = False
        self._entry_stage = None
        self._attempted_stages = set()

    def can_start(self, ctx) -> bool:
        return (not self._entry_attempted
                and ctx.center.is_task_center())

    def start(self, ctx) -> bool:
        if self._entry_attempted or not ctx.center.is_task_center():
            return False

        close_button = ctx.nav.overlays.close_button
        candidate = close_button.find(kinds=("label",))
        if candidate is not None:
            close_button.click(candidate)
            time.sleep(config.CLOSE_TAP_WAIT)
            if close_button.find(kinds=("label",)) is not None:
                raise GoldChallengeStageError(
                    "任务入口仍被弹窗遮挡，停止且不点击背景任务")
            log.info("已关闭遮挡金币大挑战入口的弹窗")

        entry = self._find_entry(ctx)
        if entry is None:
            return False
        stage, button_text, bounds, screen = entry
        self._entry_attempted = True
        self._entry_stage = stage
        if stage == "complete":
            log.info("金币大挑战入口显示「%s」，今天已完成，不点击进入",
                     button_text)
            return True

        title_node = screen.find_text(self.title)
        click_bounds = (title_node.bounds
                        if title_node is not None and title_node.bounds
                        else bounds)

        log.info("识别到金币大挑战「%s」环节，点击「%s」入口 @ %s",
                 stage, button_text, click_bounds)
        ctx.device.click_bounds(click_bounds)
        return True

    def run(self, ctx) -> None:
        if self._entry_stage == "complete":
            log.info("金币大挑战今日任务已完成，跳过")
            return
        screen = self._event_screen(ctx)
        for _ in range(3):
            stage, bounds = self._event_action(ctx, screen)
            if stage == "complete":
                log.info("金币大挑战当前可见环节已完成或暂无待领奖项")
                return
            if stage is None:
                raise GoldChallengeStageError(
                    "无法安全识别金币大挑战当前环节，停止操作")
            if not self._stage_allowed(stage, ctx):
                raise GoldChallengeStageError(
                    f"当前设备未获授权执行「{stage}」环节")
            if stage in self._attempted_stages:
                raise GoldChallengeStageError(
                    f"「{stage}」动作已尝试过，不重复点击")
            self._attempted_stages.add(stage)

            if stage == "signup":
                self._submit_signup(ctx, bounds)
            elif stage == "daily":
                self._submit_daily_checkin(ctx, screen, bounds)
            elif stage == "claim":
                self._submit_claim(ctx, bounds)
                return

            screen = self._event_screen(ctx)
        raise GoldChallengeStageError(
            "金币大挑战环节发生变化过多，停止本次执行")

    def finish(self, ctx) -> None:
        if not ctx.nav.ensure(ModuleId.TASK_CENTER):
            log.warning("金币大挑战结束后未能返回任务中心")

    def _find_entry(self, ctx):
        overlay = DailyTaskEntryOverlay(ctx.device)
        screen = ctx.nav.snapshot()
        entry = self._entry_on_screen(ctx, overlay, screen)
        if entry is not None:
            return entry

        for _ in range(3):
            ctx.center.scroll_to_top()
            screen = ctx.nav.snapshot()
            entry = self._entry_on_screen(ctx, overlay, screen)
            if entry is not None:
                return entry

        for _ in range(config.GOLD_CHALLENGE_ENTRY_SCROLLS):
            ctx.center.scroll_up_once()
            screen = ctx.nav.snapshot()
            entry = self._entry_on_screen(ctx, overlay, screen)
            if entry is not None:
                return entry
        return None

    def _entry_on_screen(self, ctx, overlay, screen):
        for stage, button_texts in _ENTRY_ACTIONS:
            for button_text in button_texts:
                bounds = overlay.find(self.title, button_text, screen=screen)
                if bounds is None:
                    continue
                if not self._stage_allowed(stage, ctx):
                    continue
                return stage, button_text, bounds, screen
        return None

    @staticmethod
    def _stage_allowed(stage, ctx) -> bool:
        expected_serial = {
            "daily": config.GOLD_CHALLENGE_DAILY_OPEN_DEVICE,
        }.get(stage)
        if expected_serial is None:
            return True
        serial = getattr(ctx.device, "serial", "")
        if serial == expected_serial:
            return True
        log.info("金币大挑战「%s」环节仅允许设备 %s，当前设备为 %s，跳过",
                 stage, expected_serial, serial or "未知")
        return False

    def _event_screen(self, ctx):
        deadline = time.monotonic() + config.GOLD_CHALLENGE_PAGE_WAIT
        screen = None
        while True:
            screen = ctx.nav.snapshot()
            if (screen.pkg == config.APP_PACKAGE
                    and "KwaiRnActivity" in screen.activity
                    and screen.contains_text(
                        config.GOLD_CHALLENGE_EVENT_HINT)):
                return screen
            if time.monotonic() >= deadline:
                raise GoldChallengeStageError(
                    "等待金币大挑战活动页超时，停止当前阶段 "
                    f"({screen.pkg}/{screen.activity})")
            task_progress(ctx, "等待金币大挑战活动页")
            time.sleep(config.GOLD_CHALLENGE_PAGE_POLL_INTERVAL)

    def _event_action(self, ctx, screen):
        claim_bounds = _claim_button_bounds(screen)
        if claim_bounds is not None:
            return "claim", claim_bounds

        if _screen_has_any(
                screen, config.GOLD_CHALLENGE_CLAIMED_HINTS):
            return "complete", None

        signup_done = _screen_has_any(
            screen, config.GOLD_CHALLENGE_SIGNUP_DONE_HINTS)
        if (not signup_done
                and (self._entry_stage == "signup"
                     or _screen_has_any(
                         screen, config.GOLD_CHALLENGE_SIGNUP_HINTS))):
            signup_bounds = _signup_button_bounds(
                screen.ensure_image(ctx.device))
            if signup_bounds is not None:
                return "signup", signup_bounds

        progress = _today_progress(screen)
        if progress is not None:
            current, total = progress
            if current >= total:
                return "complete", None
            daily_bounds = DailyTaskEntryOverlay(ctx.device).find(
                config.GOLD_CHALLENGE_DAILY_TASK_TITLE,
                config.GOLD_CHALLENGE_DAILY_CLAIM_TEXT,
                screen=screen)
            if daily_bounds is not None:
                return "daily", daily_bounds
            raise GoldChallengeStageError(
                "今日任务未完成，但未找到明确的「去签到」按钮")

        if signup_done:
            return "complete", None
        return None, None

    def _submit_signup(self, ctx, bounds) -> None:
        if bounds is None:
            raise GoldChallengeStageError("未识别到 1000 金币报名按钮")
        log.info("已确认报名活动页及 1000 金币按钮，按授权提交一次")
        ctx.device.click_bounds(bounds)
        time.sleep(config.GOLD_CHALLENGE_POST_ACTION_WAIT)

        result = ctx.nav.snapshot()
        if _screen_has_any(result, config.GOLD_CHALLENGE_SIGNUP_DONE_HINTS):
            log.info("活动页显示报名成功")
            return
        if (result.pkg == config.APP_PACKAGE
                and "KwaiRnActivity" in result.activity
                and _signup_button_bounds(
                    result.ensure_image(ctx.device)) is None):
            log.info("报名按钮已消失，活动状态已变化")
            return
        raise GoldChallengeStageError(
            "已提交一次报名，但页面未显示成功状态；不重试")

    def _submit_daily_checkin(self, ctx, screen, bounds) -> None:
        progress = _today_progress(screen)
        if progress is None:
            raise GoldChallengeStageError(
                "无法读取金币大挑战今日任务进度，停止且不打卡")
        current, total = progress
        if current >= total:
            log.info("金币大挑战今日任务已完成 %d/%d", current, total)
            return
        if bounds is None:
            raise GoldChallengeStageError("今日打卡入口不存在，停止且不重试")

        log.info("今日任务进度 %d/%d，点击「%s」一次",
                 current, total, config.GOLD_CHALLENGE_DAILY_CLAIM_TEXT)
        ctx.device.click_bounds(bounds)

        deadline = time.monotonic() + config.GOLD_CHALLENGE_DAILY_POLL_TIMEOUT
        while True:
            task_progress(ctx, "金币大挑战每日打卡")
            result = ctx.nav.snapshot()
            progress = _today_progress(result)
            if progress is not None and progress[0] >= progress[1]:
                log.info("金币大挑战今日打卡完成 %d/%d", *progress)
                return
            if time.monotonic() >= deadline:
                break
            time.sleep(config.GOLD_CHALLENGE_DAILY_POLL_INTERVAL)
        raise GoldChallengeStageError(
            "打卡按钮已点击一次，但未观察到今日任务完成；不重试")

    def _submit_claim(self, ctx, bounds) -> None:
        if bounds is None:
            raise GoldChallengeStageError("未识别到明确的领奖按钮")
        log.info("已确认金币大挑战领奖按钮，点击一次")
        ctx.device.click_bounds(bounds)
        time.sleep(config.GOLD_CHALLENGE_POST_ACTION_WAIT)

        result = ctx.nav.snapshot()
        if _screen_has_any(result, config.GOLD_CHALLENGE_CLAIMED_HINTS):
            log.info("活动页显示领奖成功")
            return
        raise GoldChallengeStageError(
            "已点击一次领奖，但页面未显示成功状态；不重试")


def _claim_button_bounds(screen):
    matches = {
        node.bounds for node in screen.nodes
        if node.bounds is not None
        and (node.text.strip() in config.GOLD_CHALLENGE_CLAIM_ENTRY_TEXTS
             or node.desc.strip()
             in config.GOLD_CHALLENGE_CLAIM_ENTRY_TEXTS)
    }
    if len(matches) > 1:
        raise GoldChallengeStageError(
            "活动页出现多个领奖控件，无法安全确定目标")
    return next(iter(matches), None)


def _screen_has_any(screen, hints):
    text = screen.joined_text()
    if any(hint in text for hint in hints):
        return True
    return any(
        hint in node.text or hint in node.desc
        for node in screen.nodes for hint in hints)


def _signup_button_bounds(image):
    """只在已识别活动页的固定橙色报名区域匹配按钮，未知布局则跳过。"""
    width, height = image.size
    if width < 800 or height < 1700:
        return None

    x1, x2 = int(width * 0.14), int(width * 0.86)
    y1, y2 = int(height * 0.585), int(height * 0.65)
    orange = total = 0
    rgb_image = image.convert("RGB")
    for y in range(y1, y2, 4):
        for x in range(x1, x2, 4):
            red, green, blue = rgb_image.getpixel((x, y))
            total += 1
            if (red > 210 and 75 < green < 195 and blue < 100
                    and red - green > 55):
                orange += 1
    if not total or orange / total < 0.40:
        return None

    return (int(width * 0.30), int(height * 0.575),
            int(width * 0.70), int(height * 0.65))


def _today_progress(screen):
    """从「今日任务」标题右侧读取同一行的 X/Y。"""
    title = screen.find_text("今日任务", exact=False)
    if title is None or title.bounds is None:
        return None

    tx1, ty1, tx2, ty2 = title.bounds
    best = None
    for node in screen.nodes:
        if node.bounds is None:
            continue
        match = _PROGRESS_RE.fullmatch(node.text.strip())
        if match is None:
            continue
        x1, y1, x2, y2 = node.bounds
        overlap = min(ty2, y2) - max(ty1, y1)
        if overlap <= 0 or x1 < tx1 or x2 <= tx2:
            continue
        if best is None or x1 < best[0]:
            best = (x1, int(match.group(1)), int(match.group(2)))
    return (best[1], best[2]) if best else None
