import sys

from ..apps.kuaishou.overlays import progress_ring as _implementation

sys.modules[__name__] = _implementation
