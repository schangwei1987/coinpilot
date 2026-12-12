import sys

from ..apps.kuaishou.tasks import watch_hot_drama as _implementation

sys.modules[__name__] = _implementation
