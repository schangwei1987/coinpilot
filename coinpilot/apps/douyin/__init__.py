"""抖音极速版实现。"""

__all__ = ["DOUYIN"]


def __getattr__(name):
    if name == "DOUYIN":
        from .profile import DOUYIN
        return DOUYIN
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
