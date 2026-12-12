import sys

from ..apps.kuaishou.tasks import watch_short_drama as _implementation

sys.modules[__name__] = _implementation
