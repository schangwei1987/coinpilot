import sys

from ..apps.kuaishou.tasks import claim_chest as _implementation

sys.modules[__name__] = _implementation
