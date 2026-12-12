import sys

from ..apps.kuaishou.modules import surprise_activity as _implementation

sys.modules[__name__] = _implementation
