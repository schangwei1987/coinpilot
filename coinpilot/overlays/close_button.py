import sys

from ..apps.kuaishou.overlays import close_button as _implementation

sys.modules[__name__] = _implementation
