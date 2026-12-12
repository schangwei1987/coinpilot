import sys

from ..apps.kuaishou.modules import short_drama as _implementation

sys.modules[__name__] = _implementation
