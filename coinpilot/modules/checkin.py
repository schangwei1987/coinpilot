import sys

from ..apps.kuaishou.modules import checkin as _implementation

sys.modules[__name__] = _implementation
