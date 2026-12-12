import sys

from ..apps.kuaishou.overlays import chest as _implementation

sys.modules[__name__] = _implementation
