import sys

from ..apps.kuaishou.overlays import reward_modal as _implementation

sys.modules[__name__] = _implementation
