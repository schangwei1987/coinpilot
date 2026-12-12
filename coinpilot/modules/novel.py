import sys

from ..apps.kuaishou.modules import novel as _implementation

sys.modules[__name__] = _implementation
