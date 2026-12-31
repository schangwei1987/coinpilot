# -*- coding: utf-8 -*-
"""代理与控制面之间的协议常量。"""

PROTOCOL_VERSION = 1
DEFAULT_HEARTBEAT_SECONDS = 30.0
DEFAULT_INVENTORY_SECONDS = 10.0
DEFAULT_PAIR_TIMEOUT = 20.0

# 错误码：认证与连接
ERR_AUTH_FAILED = "auth_failed"
ERR_TOKEN_REVOKED = "token_revoked"
ERR_UNKNOWN_AGENT = "unknown_agent"
ERR_SERVER_MISMATCH = "server_mismatch"
ERR_PROTOCOL_MISMATCH = "protocol_mismatch"
ERR_BAD_MESSAGE = "bad_message"
ERR_ALREADY_CONNECTED = "already_connected"
ERR_AGENT_OFFLINE = "agent_offline"

# 配对结果码
PAIR_OK = "paired"
PAIR_CODE_INVALID = "pairing_code_invalid"
PAIR_REFUSED = "pairing_refused"
PAIR_TIMEOUT = "pairing_timeout"
PAIR_FAILED = "pairing_failed"
PAIR_ADB_UNAVAILABLE = "adb_unavailable"

# 设备控制动作白名单（控制面与代理共用）
DEVICE_CONTROL_ACTIONS = (
    "status",
    "apps",
    "wake",
    "unlock",
    "screen_off",
    "dim",
    "restore_brightness",
    "mute",
    "unmute",
    "stay_awake_on",
    "stay_awake_off",
)

# 设备清单处理结果
INVENTORY_ACCEPTED = "accepted"
INVENTORY_ADDRESS_CHANGED = "address_changed"
INVENTORY_ADDRESS_CONFLICT = "address_conflict"
INVENTORY_OWNERSHIP_CONFLICT = "ownership_conflict"
INVENTORY_PENDING = "pending"
INVENTORY_INVALID = "invalid"
