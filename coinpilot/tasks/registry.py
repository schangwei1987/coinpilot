"""快手任务注册表的兼容导出。"""

import sys

from ..apps.kuaishou.tasks import registry as _registry

sys.modules[__name__] = _registry
