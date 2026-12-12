"""应用无关的 Overlay 基类与快手兼容导出。"""

from .base import BaseOverlay

_KUAISHOU_EXPORTS = (
    "ChestOverlay",
    "CloseButtonOverlay",
    "CloseCandidate",
    "CountdownOverlay",
    "DailyTaskEntryOverlay",
    "HotDramaCountdownOverlay",
    "OverlayRegistry",
    "ProgressRingOverlay",
    "RewardModalOverlay",
    "ShortDramaRingOverlay",
)

__all__ = ["BaseOverlay", *_KUAISHOU_EXPORTS]


def __getattr__(name):
    if name in _KUAISHOU_EXPORTS:
        from ..apps.kuaishou import overlays as kuaishou_overlays
        return getattr(kuaishou_overlays, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
