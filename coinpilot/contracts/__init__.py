# -*- coding: utf-8 -*-
"""跨命令行、代理和控制面共享的数据契约。"""
from .job import (EVENT_SCHEMA_VERSION, JOB_FILE_SCHEMA_VERSION,
                  RESULT_SCHEMA_VERSION)

__all__ = [
    "EVENT_SCHEMA_VERSION",
    "JOB_FILE_SCHEMA_VERSION",
    "RESULT_SCHEMA_VERSION",
]
