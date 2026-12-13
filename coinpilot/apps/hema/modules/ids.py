"""河马剧场识别模块标识。"""
from enum import Enum


class ModuleId(str, Enum):
    DRAMA = "drama"     # 默认首页信息流或播放页，均带金币控件
    OTHER = "other"
