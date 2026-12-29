# -*- coding: utf-8 -*-
"""任务中心宝箱叠加控件。

宝箱挂件在无障碍树里：
  可领取：text="点击领176"，clickable=true
  部分版本把可领取文案拆成右侧的「点击」「领」「176」节点
  倒计时：text="19:55 领58"（不可领取）

领取后的奖励弹窗由 ``RewardModalOverlay`` 负责关闭（匿名右上角 X）。
"""
from __future__ import annotations

import logging
import re

from .. import spec as config
from .... import timing
from ....screen import Screen
from ....overlays.base import BaseOverlay

log = logging.getLogger(__name__)


class ChestOverlay(BaseOverlay):
    key = "chest"

    def __init__(self, device, reward_modal=None):
        self.device = device
        self.reward_modal = reward_modal

    def detect(self, screen: Screen) -> bool:
        return self.find_claim(screen) is not None

    # ---------- 宝箱入口 ----------
    def find_claim(self, screen: Screen = None):
        """找「点击领XXX」的宝箱按钮；没有可领取宝箱返回 None。"""
        screen = screen or Screen.capture(self.device)
        candidates = []
        for node in screen.nodes:
            text = node.text.strip()
            if not text.startswith(config.CHEST_CLAIM_PREFIX):
                continue
            if not any(ch.isdigit() for ch in text):
                continue
            if not self._valid_bounds(node.bounds):
                continue
            if node.clickable:
                return node.bounds
            candidates.append(node)

        if candidates or self._has_split_claim_parts(screen):
            min_x = int(self.device.window_size()[0] * 0.6)
            for node in candidates:
                if node.bounds[0] >= min_x:
                    return node.bounds

            split_claim = self._find_split_claim(screen, min_x)
            if split_claim is not None:
                return split_claim[0]
        return self._find_image_chest(screen)

    def claim_text(self, screen: Screen = None) -> str:
        """可领取宝箱的文案（如「点击领176」）；没有返回 ""。"""
        screen = screen or Screen.capture(self.device)
        for node in screen.nodes:
            text = node.text.strip()
            if node.clickable and text.startswith(config.CHEST_CLAIM_PREFIX):
                return text
        candidates = [
            node for node in screen.nodes
            if (node.bounds
                and node.text.strip().startswith(config.CHEST_CLAIM_PREFIX)
                and any(ch.isdigit() for ch in node.text.strip()))
        ]
        if not candidates and not self._has_split_claim_parts(screen):
            return ""
        min_x = int(self.device.window_size()[0] * 0.6)
        for node in candidates:
            if node.bounds[0] >= min_x:
                return node.text.strip()
        split_claim = self._find_split_claim(screen, min_x)
        if split_claim is not None:
            return split_claim[1]
        return ""

    @staticmethod
    def _valid_bounds(bounds) -> bool:
        return bool(bounds and bounds[2] > bounds[0] and bounds[3] > bounds[1])

    @staticmethod
    def _has_split_claim_parts(screen: Screen) -> bool:
        texts = {node.text.strip() for node in screen.nodes}
        return ("点击" in texts and "领" in texts
                and any(re.fullmatch(r"\d+", text) for text in texts))

    @staticmethod
    def _find_split_claim(screen: Screen, min_x: int):
        nodes = screen.nodes
        for index in range(len(nodes) - 2):
            click, claim, amount = nodes[index:index + 3]
            if (click.text.strip() != "点击"
                    or claim.text.strip() != "领"
                    or not re.fullmatch(r"\d+", amount.text.strip())
                    or not click.bounds or not claim.bounds or not amount.bounds):
                continue

            bounds = (click.bounds, claim.bounds, amount.bounds)
            if min(part[0] for part in bounds) < min_x:
                continue
            if (max(part[1] for part in bounds)
                    - min(part[1] for part in bounds) > 8
                    or max(part[3] for part in bounds)
                    - min(part[3] for part in bounds) > 8):
                continue
            if (click.bounds[2] > claim.bounds[0] + 12
                    or claim.bounds[2] > amount.bounds[0] + 12):
                continue

            merged = (
                min(part[0] for part in bounds),
                min(part[1] for part in bounds),
                max(part[2] for part in bounds),
                max(part[3] for part in bounds),
            )
            return merged, f"点击领{amount.text.strip()}"
        return None

    def _find_image_chest(self, screen: Screen):
        """新版宝箱是纯图片浮层：按位置/结构识别可点击容器。

        实测 1080x2340：容器 [836,1136][1044,1344]，内部有一个等大的
        ImageView；冷却时截图显示「09:33领115」，但无障碍树没有文本。
        只接受右侧、日常任务区块高度范围内、带大尺寸 ImageView 的匿名
        可点击容器，避免误点右上角「看广告」红包和「领福利」按钮。
        """
        try:
            w, h = self.device.window_size()
        except Exception:
            return None
        best = None
        for node in screen.nodes:
            if not node.clickable or not node.bounds:
                continue
            if node.text or node.desc or node.rid:
                continue
            x1, y1, x2, y2 = node.bounds
            bw, bh = x2 - x1, y2 - y1
            if bw <= 0 or bh <= 0:
                continue
            if x1 < w * config.CHEST_WIDGET_MIN_X_RATIO:
                continue
            if x2 < w * config.CHEST_WIDGET_MIN_X2_RATIO:
                continue
            if not (h * config.CHEST_WIDGET_MIN_Y_RATIO
                    <= y1 <= h * config.CHEST_WIDGET_MAX_Y_RATIO):
                continue
            if not (w * config.CHEST_WIDGET_MIN_WIDTH_RATIO
                    <= bw <= w * config.CHEST_WIDGET_MAX_WIDTH_RATIO):
                continue
            if not (h * config.CHEST_WIDGET_MIN_HEIGHT_RATIO
                    <= bh <= h * config.CHEST_WIDGET_MAX_HEIGHT_RATIO):
                continue
            if not self._has_image_child(screen, node.bounds):
                continue
            if best is None or node.area > best.area:
                best = node
        return best.bounds if best is not None else None

    @staticmethod
    def _has_image_child(screen: Screen, bounds) -> bool:
        """容器内是否有覆盖至少一半面积的 ImageView（宝箱图片）。"""
        x1, y1, x2, y2 = bounds
        area = (x2 - x1) * (y2 - y1)
        if area <= 0:
            return False
        for node in screen.nodes:
            if node.cls != "android.widget.ImageView" or not node.bounds:
                continue
            ix1, iy1, ix2, iy2 = node.bounds
            overlap = ((min(x2, ix2) - max(x1, ix1))
                       * (min(y2, iy2) - max(y1, iy1)))
            if overlap >= area * 0.5:
                return True
        return False

    def find_countdown(self, screen: Screen = None) -> str:
        """找宝箱冷却倒计时；没有倒计时返回空字符串。"""
        screen = screen or Screen.capture(self.device)
        for node in screen.nodes:
            text = node.label.strip()
            if re.match(config.CHEST_COUNTDOWN_RE, text):
                return text
        return ""

    def find_video_choice(self, screen: Screen = None):
        """找奖励选择弹窗里的高奖励视频选项。"""
        screen = screen or Screen.capture(self.device)
        has_choice_context = screen.contains_text(
            *(config.CHEST_CHOICE_TITLE_HINTS + ("开宝箱奖励", "直接领"))
        )
        candidates = []
        for node in screen.nodes:
            if not node.bounds:
                continue
            text = re.sub(r"\s+", "", node.label)
            is_video_choice = (
                "看视频领更多" in text
                or (has_choice_context and (
                    ("再看" in text and "视频" in text)
                    or ("看视频" in text
                        and any(hint in text for hint in ("得更多", "再领")))
                ))
            )
            if is_video_choice:
                candidates.append(node)
        if not candidates:
            return None
        # Prefer the actionable node; if labels are split across nodes, favor
        # the right-hand option as used by the reward dialog.
        candidate = max(candidates,
                        key=lambda node: (node.clickable, node.bounds[0]))
        return candidate.bounds

    def wait_claim_response(self, timeout: float = None) -> str:
        """等待奖励/视频选择/冷却提示；超时返回空字符串。

        返回值：``video``（奖励选择）、``reward``（奖励已到账）、
        ``cooling``（冷却提示「倒计时结束，才能开宝箱哦」）。
        """
        timeout = config.CHEST_REWARD_TIMEOUT if timeout is None else timeout

        def response():
            screen = Screen.capture(self.device)
            if self.find_video_choice(screen) is not None:
                return "video"
            if screen.contains_text(config.CHEST_REWARD_TITLE):
                return "reward"
            if screen.contains_text(config.CHEST_COOLDOWN_TITLE):
                return "cooling"
            return None

        return timing.poll(response, timeout, interval=0.5,
                           desc="等待宝箱奖励/视频选择/冷却提示") or ""

    # ---------- 领取成功弹窗的进度 ----------
    def reward_progress(self, screen: Screen = None):
        """从「开宝箱奖励已到账」弹窗解析当日宝箱进度。

        返回 ``{"index": N, "total": 20}``；不在该弹窗或解析不到返回 None。
        实测节点：
        - TextView ``今天共有20个宝箱可开启``
        - ViewGroup.content-desc ``41金币 第3个 `` / ``89金币 第4个 ``
        """
        screen = screen or Screen.capture(self.device)
        texts = []
        for node in screen.nodes:
            texts.append(node.text or "")
            texts.append(node.desc or "")
        joined = "\n".join(texts)
        total_match = re.search(config.CHEST_TOTAL_RE, joined)
        if not total_match:
            return None
        indices = [int(m) for m in
                   re.findall(config.CHEST_INDEX_RE, joined)]
        if not indices:
            return None
        return {"index": min(indices),
                "total": int(total_match.group(1))}

    def summary_info(self, screen: Screen = None):
        """「明天领金币」汇总弹窗：今日共领金币数（可选）。"""
        screen = screen or Screen.capture(self.device)
        text = screen.joined_text()
        if config.CHEST_SUMMARY_TOMORROW not in text \
                and config.CHEST_SUMMARY_TITLE not in text:
            return None
        coins = None
        m = re.search(r"今天开宝箱共领\s*(\d+)", text)
        if m:
            coins = int(m.group(1))
        return {"today_coins": coins,
                "tomorrow": config.CHEST_SUMMARY_TOMORROW in text}

    # ---------- 奖励弹窗 ----------
    def reward_visible(self, screen: Screen = None) -> bool:
        screen = screen or Screen.capture(self.device)
        return screen.contains_text(*config.CHEST_MODAL_TITLES)

    def wait_reward(self, timeout: float = None) -> bool:
        timeout = config.CHEST_REWARD_TIMEOUT if timeout is None else timeout
        return timing.wait_until(self.reward_visible, timeout, interval=0.5,
                                 desc="等待宝箱奖励弹窗")

    def close_reward(self, timeout: float = None) -> bool:
        """点 X 关闭奖励弹窗，直到标题消失。"""
        if self.reward_modal is not None:
            return self.reward_modal.dismiss(timeout)
        return not self.reward_visible()
