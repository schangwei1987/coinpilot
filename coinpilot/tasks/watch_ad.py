import sys

from ..apps.kuaishou.tasks import watch_ad as _implementation

sys.modules[__name__] = _implementation
