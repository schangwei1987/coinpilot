# -*- coding: utf-8 -*-
"""程序版本与构建标识。构建时可用 COINPILOT_BUILD_ID 注入提交摘要。"""
from __future__ import annotations

import os

APP_VERSION = "0.12.0"
BUILD_ID = os.environ.get("COINPILOT_BUILD_ID", "0.12.0").strip() or "0.12.0"
API_VERSION = 1
