"""快手极速版实现。"""

__all__ = ["KUAISHOU"]


def __getattr__(name):
    if name == "KUAISHOU":
        from .profile import KUAISHOU
        return KUAISHOU
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
