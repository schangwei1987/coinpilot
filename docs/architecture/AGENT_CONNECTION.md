# 代理连接、设备接入与身份

第五步只实现代理连接和识别设备，不启动作业。代理进程不打开主数据库，
只通过出站连接与控制面交换消息。

## 1. 组成

- `coinpilot/contracts/agent.py`：协议版本、错误码、配对结果码。
- `coinpilot/contracts/wire.py`：JSON 行分帧、大小限制、线程安全发送。
- `coinpilot/control/agent_server.py`：控制面监听、认证、心跳、清单和配对。
- `coinpilot/control/auth.py`：令牌生成、摘要和校验。
- `coinpilot/control/agent_admin.py`：签发和撤销代理令牌的命令。
- `coinpilot/agent/`：代理配置、adb 后台、设备识别、出站客户端和启动入口。
- `deploy/agent/`：最小代理镜像和配置示例。

传输当前使用换行的 UTF-8 JSON 消息；协议层不依赖 TCP 细节，后续接入
WebSocket 时替换连接层即可。单条消息上限 1 MiB。

## 2. 令牌和身份

### 代理令牌

运维命令创建代理并只显示一次明文令牌，数据库只保存 SHA-256 摘要：

```text
python -m coinpilot.control.agent_admin --db control.db \
    create-agent --name linux-1
python -m coinpilot.control.agent_admin --db control.db \
    revoke-agent --agent-id <AGENT_ID>
```

代理配置优先从环境变量 `COINPILOT_AGENT_TOKEN` 读取令牌，也可以使用权限
受限的 `token_file`。令牌不写入日志和异常消息。撤销后：

- 新连接返回 `token_revoked`；
- 已建立连接在下一次心跳时被关闭，需要重新认证。

### 控制面标识

每个控制面数据库生成并持久化一个随机 `server_id`。代理首次握手时与该
标识绑定；以后发现控制面标识变化，控制面返回 `server_mismatch`，代理也
在本地检查并停止，不会转去连接另一个控制面实例。

代理配置可以预先指定 `control.server_id` 以固定目标。代理之间互不共享
数据库；第二个数据库中的控制面即使用相同令牌也会被拒绝绑定。

### 传输安全

代理连接携带令牌，明文只允许本机回环地址。连接非本机控制面必须配置
`control.ca_file` 使用 TLS；`allow_insecure = true` 只用于明确隔离的调试
网络。控制面的 TLS 证书和反向代理在部署阶段接入。

## 3. 协议

消息信封：

```json
{"protocol": 1, "type": "hello", "request_id": "...", "payload": {}}
```

回复带 `reply_to` 对应请求编号；错误回复类型为 `error`，负载为
`{"code": "...", "message": "..."}`。

流程：

1. **连接**：代理主动连接并发送 `hello`，包含代理编号、令牌、代理版本、
   协议版本、能力和已知 `server_id`。服务端认证后回复 `hello_ok`，给出
   控制面标识、心跳间隔和设备清单间隔；之后保持双向长连接。
2. **心跳**：代理定期发送 `heartbeat`，服务端更新在线状态和最后联系时间。
   已撤销令牌的连接在心跳时关闭。
3. **设备清单**：代理周期性发送 `inventory`，服务端在一个事务中处理全部
   条目并返回逐项结果 `inventory_result`。
4. **配对**：控制面向指定代理发送 `pair_request`，包含设备地址、配对端口
   和一次性配对码；代理执行 `adb pair` 后回复 `pair_result`。网页通过
   `POST /api/devices/pair` 发起配对并分类展示结果。
5. **设备登记与连接**：控制面通过 `device_add` 向代理登记或修改连接地址与
   名称（`address`、`name`、可选 `replace_address`），代理把控制面登记的
   地址持久化到 `state_root/control-devices.json`，随配置地址一起参与清单
   上报；`device_reconnect` 重新连接当前地址。两者都会返回 `ok`、`state`、
   `identity` 和 `message`：只有设备回到 `device` 状态且身份与登记一致才算
   成功，USB 设备离线时返回明确原因，不再默认成功。
   修改地址不会改变稳定设备编号，地址被另一身份占用时仍由清单核对阻止。
6. **设备控制**：控制面向代理发送 `device_control`，负载为
   `{device_id, address, action, params}`；代理核对 `address` 在 adb 列表中
   为 `device`、`read_identity(address) == device_id` 后执行白名单动作，
   回复 `device_control_result`（`ok`、`action`、`message`、`state`）。
   动作包括 `status`、`apps`、`wake`、`unlock`、`screen_off`、`dim`、
   `restore_brightness`、`mute`、`unmute`、`stay_awake_on`、
   `stay_awake_off`，不接受任意 shell 命令。`dim` / `mute` 会保存原始
   亮度与音量，供 `restore_brightness` / `unmute` 恢复。`apps` 是只读查询：
   按注册表只查当前支持的应用包，回复里额外带 `apps`（每项含 `key`、
   `label`、`package`、`installed`、`version_name`、`version_code`、
   `updated_at`），不附带 `state`。

协议常量在 `coinpilot/contracts/agent.py`，未知消息类型返回 `bad_message`
并保持连接，JSON 损坏或消息过大时关闭连接。

## 4. 设备接入和清单

### 稳定身份

身份与连接地址分开：

- 优先读取 `getprop ro.serialno`，有效时使用 `serial:<序列号>`；
- 读不到或为占位值时读取 `settings get secure android_id`，使用
  `android:<ID>`；
- 都不可用时只上报待确认条目，不创建正式设备。

设备编号主键就是稳定身份；`address`、`port` 可随无线端口、IP 或 USB/无线
切换而更新。服务端在首次登记和每次变更时保存地址，不把地址当设备编号。

### 清单条目

代理从配置地址和 adb 可见设备汇总条目：

- 正式设备：`kind=device`，包含稳定身份、当前地址、传输方式、型号、
  系统版本和在线状态；
- 待确认：`kind=pending`，包含地址、连接状态和错误信息，例如未授权、
  地址不可达或无法读取身份。

无线配置地址未在线时会先执行 `adb connect` 并重新查询；仍失败则作为待
确认条目上报。USB 设备可以通过 adb 列表发现，也可关闭 `discover_usb`
只处理配置地址。

### 服务端处理规则

`ControlStore.apply_inventory` 在一个事务中逐项处理：

- **首次见到的身份**：登记到该代理名下，返回 `accepted`。
- **同一身份、新地址**：核对新地址没有被另一身份占用后更新地址，记录
  `device_address_changed`，返回 `address_changed`。
- **地址已被另一个身份登记**：这是 IP 被重新分配或连接错误。不会创建
  新设备，不会把地址交给新身份；原设备标记 `identity_conflict`，记录
  `device_identity_conflict`，返回 `address_conflict` 和双方身份。只有
  正确身份再次通过同一地址验证后才恢复正常。
- **同一身份属于另一个代理**：返回 `ownership_conflict`，不移动设备归属。
- **待确认条目**：地址上已有本代理正式设备时只更新其连接状态；没有正式
  设备时写入 `pending_devices`，同代理、地址只有一条记录。身份确认后
  删除对应待确认记录。
- 人工暂停和结果未知封锁字段不被清单上报修改。

代理收到 `address_conflict`、`ownership_conflict` 或 `invalid` 会记录
警告；后续派发阶段还需要把这些结果作为地址不可用的依据。

## 5. 配对

配对在代理所在主机执行 `adb pair <host>:<配对端口> <配对码>`，结果归类为：

| 结果码 | 含义 |
| --- | --- |
| `paired` | 配对成功 |
| `pairing_code_invalid` | 配对码错误或不匹配 |
| `pairing_refused` | 连接被拒绝、不可达 |
| `pairing_timeout` | 超时或 adb 报告超时 |
| `adb_unavailable` | 找不到 adb 可执行文件 |
| `pairing_failed` | 其他失败 |

配对只完成信任建立，不代替连接当前调试端口。配对成功后还需要用手机
当前显示的调试端口执行连接，这一流程由后续网页向导编排。

## 6. 代理启动

```text
python -m coinpilot.agent --config /etc/coinpilot/agent.toml
```

配置结构见 `deploy/agent/agent.example.toml`。代理周期发送心跳和清单；
连接中断会按指数退避重连（1→2→5→10 秒上限），连接建立后开启 TCP
keepalive，超过 `2.5 × heartbeat_interval` 未收到控制面消息会主动断开重连。
认证失败、令牌撤销、控制面标识变化属于停止条件，代理记录错误后退出，
不无限重试。控制面侧同样在心跳超时后关闭连接并标记代理离线。

## 6.1 设备自动重连

代理内的 `DeviceLinkSupervisor` 负责设备层重连，清单上报不再同步执行
`adb connect`（离线设备不再拖慢清单或拖断代理连接）：

- 无线设备：`adb disconnect` → `adb connect` → 等待回到 `device`，再核对
  设备身份；身份变化标记 `identity_conflict` 并停止自动重试；
- USB 设备：只在 adb 报告 `offline` 时尝试 `adb reconnect offline`，
  不在列表时返回“检查数据线或调试授权”；
- 单设备指数退避 5→10→20→40→80→120 秒，同一设备不并发重连；
- 重连状态随清单条目 `reconnect` 字段上报（`state`、`active`、`attempt`、
  `next_retry_at`、`last_error`），控制面保存后在设备列表显示。

最小代理镜像只包含 adb、Python 和 adbutils，用于连接与控制面核对设备；
任务执行依赖在后续代理进程步骤加入。

## 7. 当前边界

- 网页设备管理已接入：登记设备、配对、修改地址、重新连接和暂停/恢复派发
  见 [WEB_CONSOLE_USAGE.md](../web/WEB_CONSOLE_USAGE.md)；
- 作业进程、日志、失败附件和租约派发见 [AGENT_JOBS.md](AGENT_JOBS.md)
  与 [DISPATCH_RECOVERY.md](DISPATCH_RECOVERY.md)；
- 代理连接 TLS 由控制面启动参数 `--agent-tls-cert/--agent-tls-key` 启用，
  Compose 部署示例见 `deploy/README.md`；
- 设备归属迁移仍需人工完成，网页暂不提供迁移操作；配对只建立信任，
  连接地址仍需按手机当前调试端口登记。
