"""金币大挑战：识别并完成当前可执行环节。"""
import logging
import re
import time

from .. import spec as config
from ..modules.ids import ModuleId
from ..modules.task_center import is_task_center_bottom
from ..overlays.daily_task_entry import DailyTaskEntryOverlay
from ....tasks.base import (BaseTask, TaskFailedError, TaskResult,
                           TaskUnavailableError, task_progress)

log = logging.getLogger(__name__)
_PROGRESS_RE = re.compile(r"^\s*(\d+)\s*/\s*(\d+)\s*$")
_CLAIM_POPUP_RE = re.compile(config.GOLD_CHALLENGE_CLAIM_POPUP_RE)
_CLAIM_RENEWED_RE = re.compile(config.GOLD_CHALLENGE_CLAIM_RENEWED_RE)
_CLAIM_RENEWED_BUTTON_RE = re.compile(
    config.GOLD_CHALLENGE_CLAIM_RENEWED_BUTTON_RE)
_CLAIM_BUTTON_TEXTS = (
    config.GOLD_CHALLENGE_CLAIM_ENTRY_TEXTS
    + config.GOLD_CHALLENGE_CLAIM_POPUP_TEXTS
)
_ENTRY_ACTIONS = (
    ("complete", config.GOLD_CHALLENGE_COMPLETE_ENTRY_TEXTS),
    ("claim", config.GOLD_CHALLENGE_CLAIM_ENTRY_TEXTS),
    ("signup", (config.GOLD_CHALLENGE_SIGNUP_TEXT,)),
    ("daily", (config.GOLD_CHALLENGE_DAILY_OPEN_TEXT,)),
)


class GoldChallengeStageError(TaskFailedError):
    """当前挑战阶段无法被安全识别或完成（业务性终态失败）。

    阶段动作不可重复执行，抛出后由框架统一采证并直接判定失败，不做
    重启重试；任务规格同时保留 max_recoveries=0 作为双保险。
    """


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
            log.warning("未找到任务入口「%s」", self.title)
            raise TaskUnavailableError(
                "未找到任务入口", {"task": self.title})
        stage, button_text, bounds, screen, row = entry
        self._entry_attempted = True
        self._entry_stage = stage
        ctx.task_entry = row
        if stage == "complete":
            log.info("金币大挑战入口显示「%s」，今天已完成，不点击进入",
                     button_text)
            return True

        # 入口点击范围取同一行标题左侧区域，避开右侧遮挡。
        click_bounds = bounds

        log.info("识别到金币大挑战「%s」环节，点击「%s」入口 @ %s",
                 stage, button_text, click_bounds)
        ctx.device.click_bounds(click_bounds)
        return True

    def run(self, ctx) -> TaskResult:
        if self._entry_stage == "complete":
            log.info("金币大挑战今日任务已完成，跳过")
            return TaskResult.unavailable("今日已完成",
                                          stage="complete")
        screen = self._event_screen(ctx)
        for _ in range(3):
            stage, bounds = self._event_action(ctx, screen)
            if stage == "complete":
                log.info("金币大挑战当前可见环节已完成或暂无待领奖项")
                return TaskResult.done(
                    "当前可见环节已完成或暂无待领奖项",
                    entry_stage=self._entry_stage)
            if stage is None:
                raise GoldChallengeStageError(
                    "无法安全识别金币大挑战当前环节，停止操作")
            if stage in self._attempted_stages:
                raise GoldChallengeStageError(
                    f"「{stage}」动作已尝试过，不重复点击")
            self._attempted_stages.add(stage)

            if stage == "signup":
                self._submit_signup(ctx, bounds)
            elif stage == "daily":
                self._submit_daily_checkin(ctx, screen, bounds)
                return TaskResult.done("每日打卡完成", stage=stage)
            elif stage == "claim":
                self._submit_claim(ctx, bounds)
                return TaskResult.done("领奖完成", stage=stage)

            screen = self._event_screen(ctx)
        raise GoldChallengeStageError(
            "金币大挑战环节发生变化过多，停止本次执行")

    def finish(self, ctx) -> None:
        # 执行结束（含失败后的恢复）要清空入口/环节状态：恢复重试会再次
        # 调用 start，必须允许重新进入活动页，否则重试只会得到
        # 「start returned False」。start 自身抛异常时不会走到 finish，
        # 入口点击仍然只发生一次。
        self._entry_attempted = False
        self._entry_stage = None
        self._attempted_stages.clear()
        if not ctx.nav.ensure(ModuleId.TASK_CENTER):
            log.warning("金币大挑战结束后未能返回任务中心")

    def _find_entry(self, ctx):
        screen = ctx.nav.snapshot()
        entry = self._entry_on_screen(ctx, screen)
        if entry is not None:
            return entry

        for _ in range(3):
            ctx.center.scroll_to_top()
            screen = ctx.nav.snapshot()
            entry = self._entry_on_screen(ctx, screen)
            if entry is not None:
                return entry

        for _ in range(config.GOLD_CHALLENGE_ENTRY_SCROLLS):
            ctx.center.scroll_up_once()
            screen = ctx.nav.snapshot()
            entry = self._entry_on_screen(ctx, screen)
            if entry is not None:
                return entry
            if is_task_center_bottom(screen):
                break
        return None

    def _entry_on_screen(self, ctx, screen):
        # 标题用于确认任务身份；按钮只用于确定当前挑战环节。
        rows = ctx.center.find_task_rows("gold-challenge", screen=screen)
        if not rows:
            return None
        if len(rows) > 1:
            log.warning("金币大挑战标题命中多行，拒绝选择入口")
            raise GoldChallengeStageError(
                "金币大挑战标题命中多行，无法安全选择入口",
                evidence={"rows": [row.title for row in rows]})
        row = rows[0]
        for stage, button_texts in _ENTRY_ACTIONS:
            if row.button_text in button_texts:
                return (stage, row.button_text, row.title_click_bounds,
                        screen, row)
        log.error("金币大挑战入口按钮未定义：%r（标题=%r 描述=%r）",
                  row.button_text, row.title, row.description)
        raise GoldChallengeStageError(
            f"金币大挑战入口按钮未定义：{row.button_text!r}",
            evidence={"title": row.title, "description": row.description,
                      "button": row.button_text})

    def _event_screen(self, ctx):
        deadline = time.monotonic() + config.GOLD_CHALLENGE_PAGE_WAIT
        screen = None
        while True:
            screen = ctx.nav.snapshot()
            if _is_gold_challenge_page(screen):
                return screen
            if _is_foreign_challenge_page(screen):
                # 进了别的活动页（如「投币瓜分百亿金币」3 天挑战 H5），
                # 立刻停止并说明原因，不要干等超时，更不要在新页面上操作。
                raise GoldChallengeStageError(
                    "进入了「%s」活动页，不是金币大挑战，停止当前阶段 (%s/%s)"
                    % (config.GOLD_CHALLENGE_FOREIGN_TITLE,
                       screen.pkg, screen.activity))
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

        if _claim_page_done(screen):
            return "complete", None

        if _claim_popup_visible(screen):
            raise GoldChallengeStageError(
                "已识别金币大挑战领奖浮层，但未找到明确的领奖按钮")

        signup_done = _screen_has_any(
            screen, config.GOLD_CHALLENGE_SIGNUP_DONE_HINTS)
        if (not signup_done
                and self._entry_stage != "claim"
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
            if _daily_completed(result):
                log.info("金币大挑战今日打卡完成（页面提示已完成）")
                self._dismiss_daily_done_popup(ctx, result)
                return
            progress = _today_progress(result)
            if progress is not None and progress[0] >= progress[1]:
                log.info("金币大挑战今日打卡完成 %d/%d", *progress)
                return
            if time.monotonic() >= deadline:
                break
            time.sleep(config.GOLD_CHALLENGE_DAILY_POLL_INTERVAL)
        raise GoldChallengeStageError(
            "打卡按钮已点击一次，但未观察到今日任务完成；不重试")

    def _dismiss_daily_done_popup(self, ctx, screen) -> bool:
        """点掉「完成今日任务」浮层的「我知道了」按钮。"""
        node, label = _popup_dismiss_node(screen)
        if node is None:
            return False
        bounds = _clickable_target_bounds(screen, node)
        log.info("关闭打卡完成弹窗「%s」@ %s", label, bounds)
        ctx.device.click_bounds(bounds)
        time.sleep(config.GOLD_CHALLENGE_POST_ACTION_WAIT)
        return True

    def _submit_claim(self, ctx, bounds) -> None:
        if bounds is None:
            raise GoldChallengeStageError("未识别到明确的领奖按钮")
        log.info("已确认金币大挑战领奖按钮，点击一次")
        ctx.device.click_bounds(bounds)
        time.sleep(config.GOLD_CHALLENGE_POST_ACTION_WAIT)

        deadline = time.monotonic() + config.GOLD_CHALLENGE_CLAIM_POLL_TIMEOUT
        while True:
            result = ctx.nav.snapshot()
            if _claim_succeeded(result):
                log.info("金币大挑战领奖/续期成功")
                self._dismiss_claim_popup(ctx, result)
                return
            if time.monotonic() >= deadline:
                break
            task_progress(ctx, "金币大挑战领奖确认")
            time.sleep(config.GOLD_CHALLENGE_CLAIM_POLL_INTERVAL)
        raise GoldChallengeStageError(
            "已点击一次领奖，但页面未显示成功状态；不重试")

    def _dismiss_claim_popup(self, ctx, screen) -> bool:
        """点掉领奖续期后的「报名成功 / 记得N日来打卡」浮层。"""
        for node, label in _claim_dismiss_candidates(screen):
            bounds = _clickable_target_bounds(screen, node)
            log.info("关闭领奖续期弹窗「%s」@ %s", label, bounds)
            ctx.device.click_bounds(bounds)
            time.sleep(config.GOLD_CHALLENGE_POST_ACTION_WAIT)
            return True
        return False


def _is_gold_challenge_page(screen) -> bool:
    """金币大挑战活动页：5 日挑战 RN 页（KwaiRnActivity）。"""
    return (screen.pkg == config.APP_PACKAGE
            and "KwaiRnActivity" in screen.activity
            and screen.contains_text(config.GOLD_CHALLENGE_EVENT_HINT))


def _is_foreign_challenge_page(screen) -> bool:
    """任务中心另一个活动「投币瓜分百亿金币」（3 天挑战 H5 页）。"""
    if screen.pkg != config.APP_PACKAGE:
        return False
    if screen.contains_text(*config.GOLD_CHALLENGE_FOREIGN_PAGE_HINTS):
        return True
    return "KwaiYodaWebViewActivity" in screen.activity


def _claim_button_bounds(screen):
    matches = set()
    for node in screen.nodes:
        if node.bounds is None:
            continue
        if (node.text.strip() not in _CLAIM_BUTTON_TEXTS
                and node.desc.strip() not in _CLAIM_BUTTON_TEXTS):
            continue
        # 页面顶部阶段进度条里的「领奖」只是阶段名（不可点击、也没有可点击
        # 容器），不能当成领奖按钮；否则打卡阶段一进活动页就会误点阶段标签。
        if not _has_clickable_target(screen, node):
            continue
        matches.add(node.bounds)
    if len(matches) > 1:
        raise GoldChallengeStageError(
            "活动页出现多个领奖控件，无法安全确定目标")
    return next(iter(matches), None)


def _has_clickable_target(screen, node) -> bool:
    """节点本身可点击，或被一个按钮级可点击容器包住。"""
    return _enclosing_clickable_bounds(screen, node) is not None


def _enclosing_clickable_bounds(screen, node):
    """节点本身或其最小按钮级可点击容器的 bounds；没有返回 None。

    按钮文案常放在不可点击的 TextView 里，所以要向上找可点击容器。但弹窗
    遮罩、页面根容器同样 ``clickable=true`` 且覆盖整屏，此时按坐标包含关系
    会把页面里的普通标签也算成按钮；按钮容器只占屏幕一小部分，用面积排除。
    """
    if not node.bounds:
        return None
    if node.clickable:
        return node.bounds
    x1, y1, x2, y2 = node.bounds
    screen_area = _screen_area(screen)
    best = None
    for other in screen.nodes:
        if not other.clickable or not other.bounds:
            continue
        if (screen_area and other.area > screen_area * 0.25):
            continue
        ox1, oy1, ox2, oy2 = other.bounds
        if ox1 <= x1 and oy1 <= y1 and x2 <= ox2 and y2 <= oy2:
            if best is None or other.area < best.area:
                best = other
    return best.bounds if best is not None else None


def _clickable_target_bounds(screen, node):
    """点击文字按钮时优先用它的可点击容器，退回到文字自身 bounds。"""
    return _enclosing_clickable_bounds(screen, node) or node.bounds


def _daily_completed(screen) -> bool:
    """活动页出现「完成今日任务 / 明日记得来瓜分」等完成提示。"""
    return _screen_has_any(screen, config.GOLD_CHALLENGE_DAILY_DONE_HINTS)


def _claim_popup_visible(screen) -> bool:
    """活动页出现「第N期挑战成功 / 成功获得瓜分奖励」领奖浮层。"""
    return (_screen_has_regex(screen, _CLAIM_POPUP_RE)
            or _screen_has_any(
                screen, config.GOLD_CHALLENGE_CLAIM_POPUP_HINTS))


def _claim_page_done(screen) -> bool:
    """领奖续期已完成：页面显示「已报名N期」或「记得…来打卡」。"""
    return (_screen_has_regex(screen, _CLAIM_RENEWED_RE)
            or _screen_has_regex(screen, _CLAIM_RENEWED_BUTTON_RE))


def _claim_succeeded(screen) -> bool:
    """点击领奖/再来一轮后出现成功状态。"""
    return (_screen_has_any(screen, config.GOLD_CHALLENGE_CLAIMED_HINTS)
            or _screen_has_any(screen, ("报名成功", "名成功"))
            or _screen_has_regex(screen, _CLAIM_RENEWED_RE)
            or _screen_has_regex(screen, _CLAIM_RENEWED_BUTTON_RE))


def _popup_dismiss_node(screen):
    """「完成今日任务」等浮层的通用关闭按钮节点。"""
    for text in config.GOLD_CHALLENGE_DAILY_DONE_OK_TEXTS:
        node = screen.find_text(text)
        if node is not None and node.bounds:
            return node, text
    return None, None


def _claim_dismiss_candidates(screen):
    """领奖续期「报名成功」浮层上可关闭弹窗的按钮。"""
    for node in screen.nodes:
        if not node.bounds:
            continue
        label = _node_label(node)
        if label and _CLAIM_RENEWED_BUTTON_RE.fullmatch(label):
            yield node, label
    if not (_screen_has_any(screen, ("报名成功", "名成功"))
            or _claim_popup_visible(screen)):
        return
    for text in ("我知道了", "知道了", "好的"):
        node = screen.find_text(text)
        if node is not None and node.bounds:
            yield node, text


def _node_label(node) -> str:
    return (node.text or "").strip() or (node.desc or "").strip()


def _screen_has_regex(screen, pattern) -> bool:
    if pattern.search(screen.joined_text()):
        return True
    for node in screen.nodes:
        for value in (node.text, node.desc):
            if value and pattern.search(value):
                return True
    return False


def _screen_area(screen) -> int:
    width = max((n.bounds[2] for n in screen.nodes if n.bounds), default=0)
    height = max((n.bounds[3] for n in screen.nodes if n.bounds), default=0)
    return width * height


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
