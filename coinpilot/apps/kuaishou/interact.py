# -*- coding: utf-8 -*-
"""看视频过程中的随机互动：点赞、收藏、评论。"""
import logging
import random
import time

from ... import timing
from . import spec as config

log = logging.getLogger(__name__)


class VideoInteractor:
    def __init__(self, device, like_prob: float, comment_prob: float,
                 favorite_prob: float, comment_texts=None):
        self.device = device
        self.like_prob = max(0.0, min(1.0, like_prob))
        self.comment_prob = max(0.0, min(1.0, comment_prob))
        self.favorite_prob = max(0.0, min(1.0, favorite_prob))
        self.comment_texts = tuple(comment_texts or config.COMMENT_TEXTS)

    def interact_if_needed(self):
        """三个互动各自独立随机，返回实际完成的动作列表。"""
        if self.like_prob <= 0 and self.comment_prob <= 0 and self.favorite_prob <= 0:
            return []

        do_like = random.random() < self.like_prob
        do_favorite = random.random() < self.favorite_prob
        do_comment = random.random() < self.comment_prob
        if not (do_like or do_favorite or do_comment):
            return []

        nodes = self._side_nodes()
        pending = []
        if do_like:
            pending.append(("点赞", self.like))
        if do_favorite:
            pending.append(("收藏", self.favorite))
        random.shuffle(pending)

        actions = []
        for name, action in pending:
            if action(nodes):
                actions.append(name)
                timing.pause(0.5, 1.2)

        if do_comment and self.comment(nodes=nodes):
            actions.append("评论")
        return actions

    def _side_nodes(self):
        """一次 dump 拿到右侧所有可点击控件，避免每次互动重复 dump。"""
        w, _ = self.device.window_size()
        return self.device.find_clickable_descs(min_x=int(w * 0.6))

    @staticmethod
    def _pick(nodes, prefix: str):
        for desc, bounds in nodes.items():
            if desc.startswith(prefix):
                return bounds
        return None

    def like(self, nodes=None) -> bool:
        """点赞；节点已点亮返回 False（不重复点）。"""
        bounds = self._pick(nodes or self._side_nodes(), "未点赞")
        if bounds is None:
            return False
        self.device.click_bounds(bounds)
        log.info("  已点赞")
        return True

    def favorite(self, nodes=None) -> bool:
        """收藏；已收藏返回 False（不重复点）。"""
        bounds = self._pick(nodes or self._side_nodes(), "未收藏")
        if bounds is None:
            return False
        self.device.click_bounds(bounds)
        log.info("  已收藏")
        return True

    def comment(self, button_bounds=None, nodes=None) -> bool:
        """打开评论区 → 输入随机文案 → 发送 → 关闭评论区。"""
        if button_bounds is None:
            button_bounds = self._pick(nodes or self._side_nodes(), "评论")
        if button_bounds is None:
            return False
        log.info("  打开评论区 ...")
        self.device.click_bounds(button_bounds)

        editor = hint = None
        for attempt in range(6):
            time.sleep(0.8)
            editor = self.device.find_bounds_by_resource_id(config.COMMENT_EDITOR_RID)
            hint = self.device.find_bounds_by_text("发条有爱评论~")
            if hint is None:
                hint = self.device.find_bounds_prefix("评论框", clickable=False)
            if editor is not None or hint is not None:
                break
            if attempt == 3:
                log.info("  评论区未打开，重试点击评论按钮")
                self.device.click_bounds(button_bounds)

        if editor is None and hint is None:
            log.warning("  未找到评论输入框")
            self._close_comments()
            return False

        if editor is None:
            self.device.click_bounds(hint)
            for _ in range(5):
                time.sleep(0.6)
                editor = self.device.find_bounds_by_resource_id(config.COMMENT_EDITOR_RID)
                if editor is not None:
                    break
        if editor is None:
            log.warning("  评论输入框未激活")
            self._close_comments()
            return False

        text = random.choice(self.comment_texts)
        try:
            self.device.set_text(text, resource_id=config.COMMENT_EDITOR_RID)
        except Exception as e:
            log.warning("  输入评论失败: %s", e)
            self._close_comments()
            return False

        send = None
        for _ in range(6):
            time.sleep(0.5)
            send = self.device.find_bounds_by_text("发送")
            if send is None:
                send = self.device.find_bounds_by_resource_id(config.COMMENT_SEND_RID)
            if send is not None:
                break
        if send is None:
            log.warning("  未找到发送按钮")
            self._close_comments()
            return False

        self.device.click_bounds(send)
        log.info("  已发送评论: %s", text)
        time.sleep(1.5)
        self._close_comments()
        return True

    def _close_comments(self) -> None:
        """关闭评论区并确认回到视频流。"""
        bounds = self.device.find_bounds_prefix("关闭评论区", clickable=True)
        if bounds:
            self.device.click_bounds(bounds)
        else:
            self.device.press_back()
        time.sleep(1.0)

        if self.device.find_bounds_by_resource_id(config.COMMENT_EDITOR_RID) is not None:
            self.device.press_back()
            time.sleep(1.0)
