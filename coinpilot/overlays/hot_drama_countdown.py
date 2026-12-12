import sys

from ..apps.kuaishou.overlays import hot_drama_countdown as _implementation

sys.modules[__name__] = _implementation
