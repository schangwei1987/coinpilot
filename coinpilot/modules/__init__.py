# -*- coding: utf-8 -*-
"""基础模块注册表。

每个模块只依赖 Screen，不操作设备；新增页面类型时在这里注册即可。
"""
from __future__ import annotations

from .activity_page import ActivityPageModule
from .ad_video import AdSession, AdVideoModule, AdVideoView, AdWatchResult
from .ad_video_feed import AdVideoFeedModule, AdVideoFeedView, FeedState
from .base import BaseModule, ModuleId, ModuleMatch
from .checkin import CheckinModule, CheckinView
from .live import LiveModule
from .novel import NovelModule, NovelView
from .other import OtherModule
from .short_drama import ShortDramaModule, ShortDramaView
from .surprise_activity import SurpriseActivityModule
from .task_center import TaskCenter, TaskCenterModule
from .video_feed import VideoFeedModule, VideoFeedView

__all__ = [
    "AdSession",
    "AdVideoFeedView",
    "AdVideoView",
    "AdWatchResult",
    "BaseModule",
    "CheckinView",
    "FeedState",
    "ModuleId",
    "ModuleMatch",
    "NovelView",
    "ShortDramaView",
    "TaskCenter",
    "VideoFeedView",
    "build_modules",
]


def build_modules() -> list[BaseModule]:
    """按注册顺序构建模块列表（识别时按得分选最高，顺序只用于同分兜底）。"""
    return [
        TaskCenterModule(),
        VideoFeedModule(),
        AdVideoModule(),
        LiveModule(),
        AdVideoFeedModule(),
        SurpriseActivityModule(),
        ActivityPageModule(),
        ShortDramaModule(),
        CheckinModule(),
        NovelModule(),
        OtherModule(),
    ]
