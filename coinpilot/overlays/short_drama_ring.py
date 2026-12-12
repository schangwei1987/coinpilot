import sys

from ..apps.kuaishou.overlays import short_drama_ring as _implementation

sys.modules[__name__] = _implementation
