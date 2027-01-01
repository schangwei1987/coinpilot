"""抖音极速版识别模块标识。"""
from enum import Enum


class ModuleId(str, Enum):
    HOME = "home"        # 首页推荐信息流
    EARN = "earn"        # 赚钱任务面板（自绘 View，内容靠 OCR）
    RESERVE = "reserve"  # 天天预约领金币页（H5，BulletContainerActivity）
    AD = "ad"            # 激励广告页（ExcitingVideoActivity）
    OTHER = "other"
