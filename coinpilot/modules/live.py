import sys

from ..apps.kuaishou.modules import live as _implementation

sys.modules[__name__] = _implementation
