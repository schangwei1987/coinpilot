"""快手极速版识别模块标识。"""
from enum import Enum


class ModuleId(str, Enum):
    TASK_CENTER = "task_center"
    VIDEO_FEED = "video_feed"
    AD_VIDEO = "ad_video"
    LIVE = "live"
    AD_VIDEO_FEED = "ad_video_feed"
    SURPRISE_ACTIVITY = "surprise_activity"
    ACTIVITY_PAGE = "activity_page"
    SHORT_DRAMA = "short_drama"
    CHECKIN = "checkin"
    MEAL = "meal"
    WALK = "walk"
    NOVEL = "novel"
    SEARCH = "search"
    OTHER = "other"
