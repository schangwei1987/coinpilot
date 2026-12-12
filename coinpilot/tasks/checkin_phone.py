import sys

from ..apps.kuaishou.tasks import checkin_phone as _implementation

sys.modules[__name__] = _implementation
