"""应用无关的模块接口与快手兼容导出。"""

from .base import BaseModule, ModuleMatch

_KUAISHOU_EXPORTS = {
    "AdSession",
    "AdVideoFeedView",
    "AdVideoView",
    "AdWatchResult",
    "CheckinView",
    "FeedState",
    "ModuleId",
    "NovelView",
    "ShortDramaView",
    "TaskCenter",
    "VideoFeedView",
    "build_modules",
    "build_views",
}

__all__ = [
    "AdSession",
    "AdVideoFeedView",
    "AdVideoView",
    "AdWatchResult",
    "BaseModule",
    "CheckinView",
    "FeedState",
    "ModuleMatch",
    "ModuleId",
    "NovelView",
    "ShortDramaView",
    "TaskCenter",
    "VideoFeedView",
    "build_modules",
    "build_views",
]


def __getattr__(name):
    if name in _KUAISHOU_EXPORTS:
        from ..apps.kuaishou import modules as kuaishou_modules
        return getattr(kuaishou_modules, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
