import sys

from ..apps.kuaishou.modules import video_feed as _implementation

sys.modules[__name__] = _implementation
