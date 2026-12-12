import sys

from .apps.kuaishou import vision as _implementation

sys.modules[__name__] = _implementation
