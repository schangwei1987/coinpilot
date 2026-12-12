"""快手极速版识别器的旧式默认装配入口。"""

from ...runtime.recognizer import Recognizer as AppRecognizer
from .modules import build_modules
from .modules.ids import ModuleId
from .overlays.detection import detect_overlays


class Recognizer(AppRecognizer):
    """兼容旧调用方式；新应用应直接使用公共 Recognizer 并注入依赖。"""

    def __init__(self, device, modules=None, overlay_detector=None):
        super().__init__(
            device,
            build_modules() if modules is None else modules,
            detect_overlays if overlay_detector is None else overlay_detector,
            unknown_module=ModuleId.OTHER,
        )
