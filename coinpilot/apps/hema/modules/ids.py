"""河马剧场识别模块标识。"""
from enum import Enum


class ModuleId(str, Enum):
    DRAMA = "drama"     # 默认首页信息流或播放页，均带金币控件
    AD = "ad"           # 广告 / 看视频页（没有金币控件，不能上滑）
    OTHER = "other"
