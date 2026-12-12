"""快手识别器的兼容导出；公共实现位于 ``coinpilot.runtime``。"""

from .apps.kuaishou.overlays.detection import detect_overlays
from .apps.kuaishou.recognizer import Recognizer
from .apps.kuaishou.modules.ids import ModuleId

__all__ = ["ModuleId", "Recognizer", "detect_overlays"]
