"""河马剧场实现。"""

__all__ = ["HEMA"]


def __getattr__(name):
    if name == "HEMA":
        from .profile import HEMA
        return HEMA
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
