import sys

from ..apps.kuaishou.overlays import daily_task_entry as _implementation

sys.modules[__name__] = _implementation
