import sys

from ..apps.kuaishou.modules import activity_page as _implementation

sys.modules[__name__] = _implementation
