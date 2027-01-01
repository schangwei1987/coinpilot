"""抖音极速版识别模块标识。"""
from enum import Enum


class ModuleId(str, Enum):
    HOME = "home"    # 首页推荐信息流（起点页）
    EARN = "earn"    # 赚钱任务面板（自绘 View，内容靠 OCR）
    OTHER = "other"
