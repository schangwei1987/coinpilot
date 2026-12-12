import sys

from ..apps.kuaishou.modules import other as _implementation

sys.modules[__name__] = _implementation
