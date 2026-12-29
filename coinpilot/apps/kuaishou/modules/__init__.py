"""快手极速版页面模块和页面门面。"""
from __future__ import annotations

from .activity_page import ActivityPageModule
from .ad_video import AdSession, AdVideoModule, AdVideoView, AdWatchResult
from .ad_video_feed import AdVideoFeedModule, AdVideoFeedView, FeedState
from ....modules.base import BaseModule, ModuleMatch
from .ids import ModuleId
from .checkin import CheckinModule, CheckinView
from .friends import (ChatSearchModule, FriendsModule, FriendsView,
                      ImChatModule, ImShareModule, MessageSearchModule)
from .live import LiveModule
from .lucky_draw import LuckyDrawModule, LuckyDrawView
from .meal import MealModule, MealView
from .novel import NovelModule, NovelView
from .other import OtherModule
from .search import SearchModule, SearchView
from .short_drama import ShortDramaModule, ShortDramaView
from .surprise_activity import SurpriseActivityModule
from .task_center import TaskCenter, TaskCenterModule
from .video_feed import VideoFeedModule, VideoFeedView
from .walk import WalkModule, WalkView

__all__ = [
    "AdSession",
    "AdVideoFeedView",
    "AdVideoView",
    "AdWatchResult",
    "BaseModule",
    "CheckinView",
    "FeedState",
    "FriendsView",
    "LuckyDrawView",
    "MealView",
    "ModuleId",
    "ModuleMatch",
    "NovelView",
    "SearchView",
    "ShortDramaView",
    "TaskCenter",
    "VideoFeedView",
    "WalkView",
    "build_modules",
    "build_views",
]


def build_modules() -> list[BaseModule]:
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
        MealModule(),
        WalkModule(),
        NovelModule(),
        SearchModule(),
        FriendsModule(),
        MessageSearchModule(),
        ChatSearchModule(),
        ImChatModule(),
        ImShareModule(),
        LuckyDrawModule(),
        OtherModule(),
    ]


def build_views(device, nav, overlays) -> dict[ModuleId, object]:
    center = TaskCenter(device, nav, overlays)
    return {
        ModuleId.TASK_CENTER: center,
        ModuleId.VIDEO_FEED: VideoFeedView(device, nav),
        ModuleId.AD_VIDEO: AdVideoView(device, overlays),
        ModuleId.AD_VIDEO_FEED: AdVideoFeedView(device),
        ModuleId.SHORT_DRAMA: ShortDramaView(device, nav),
        ModuleId.CHECKIN: CheckinView(device, nav),
        ModuleId.MEAL: MealView(device, nav),
        ModuleId.WALK: WalkView(device, nav),
        ModuleId.NOVEL: NovelView(device, nav),
        ModuleId.SEARCH: SearchView(device, nav),
        ModuleId.FRIENDS: FriendsView(device, nav),
        ModuleId.LUCKY_DRAW: LuckyDrawView(device, nav),
    }
