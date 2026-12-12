import sys

from ..apps.kuaishou.tasks import watch_continuous_ad as _implementation

sys.modules[__name__] = _implementation
