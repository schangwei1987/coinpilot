import sys

from ..apps.kuaishou.overlays import countdown as _implementation

sys.modules[__name__] = _implementation
