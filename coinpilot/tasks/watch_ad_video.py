import sys

from ..apps.kuaishou.tasks import watch_ad_video as _implementation

sys.modules[__name__] = _implementation
