import sys

from ..apps.kuaishou.modules import task_center as _implementation

sys.modules[__name__] = _implementation
