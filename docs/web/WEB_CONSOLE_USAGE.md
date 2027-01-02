# Web 控制台使用与接口

控制台提供：登录、设备登记/配对/改地址/暂停派发、由任务声明生成的任务
表单、提交到队列、运行列表、作业详情、实时日志轮询、失败附件查看、取消、
失败重试、结果未知的明确处理、模板/设备组/定时、屏幕查看和系统信息页。

## 1. 启动

日常开发在本机直接运行，不走 Docker（Docker 只用于正式部署，见
[DEPLOYMENT_UPGRADE.md](../architecture/DEPLOYMENT_UPGRADE.md) 和 `deploy/README.md`）。

### 本机开发（推荐）

```text
python scripts/dev.py setup     # 初始化本机数据库、登录用户、代理令牌和代理配置
python scripts/dev.py all       # 控制面 + 代理，Ctrl+C 依次排空停止
```

`setup` 幂等，可重复执行：

- 生成根目录 `.env`（已 gitignore），保存登录用户、密码、代理令牌和端口；
  缺密码或密码与数据库不一致时自动写入，`--reset-password` 强制重置并
  让旧会话失效；
- 生成 `data/agent.toml`，路径指向仓库内 `data/agent-data/`，adb 使用
  `.venv` 内 adbutils 自带版本；
- 明文代理令牌只存一次摘要，`.env` 里没有有效令牌时自动轮换
  （`rotate-token`），无需删库重建代理。

也可以只启动其中一半（`server` / `agent`），或直接用 VS Code 的
F5「coinpilot: 全部」。脚本会用文件锁拦住重复启动，并用 Windows 作业对象
保证启动器被强制结束时子进程一并退出。

改代码后重启脚本即可生效；`web/` 静态文件由控制面直接托管，改完刷新
浏览器，不需要构建步骤。

### 手动启动控制面

```text
python -m coinpilot.control.server \
    --db data/control.db \
    --log-root data/logs \
    --host 127.0.0.1 --port 8080 \
    --agent-host 127.0.0.1 --agent-port 8765
```

控制面进程内同时运行：

- Web 与 HTTP 接口（默认 8080）；
- 代理连接服务（默认 8765）；
- 日志文件存储（`--log-root`）；
- 派发、租约和恢复循环（`ControlDispatcher`）。

### 创建代理并连接

```text
python -m coinpilot.control.agent_admin --db data/control.db \
    create-agent --name linux-1
```

记下输出的一次性令牌和 `agent_id`，配置到代理环境变量
`COINPILOT_AGENT_TOKEN` 和代理配置 `[agent].id`。代理配置示例见
`deploy/agent/agent.example.toml`。令牌明文无法找回，丢失时用
`rotate-token --agent-id <ID>` 重新签发（旧令牌立即失效）。

### Docker Compose（正式部署）

`deploy/docker-compose.yml` 包含 `server` 和 `agent`，Web 默认只绑定
`127.0.0.1:8080`，不向宿主机暴露代理端口 8765：

1. 使用 `deploy/agent/agent.docker.toml` 生成 `deploy/agent.toml` 并填写
   `agent.id`；
2. 设置 `COINPILOT_ADMIN_USER`、`COINPILOT_ADMIN_PASSWORD` 和
   `COINPILOT_AGENT_TOKEN`；
3. 在 `deploy/` 目录执行 `docker compose up --build`。

`coinpilot-data` 保存 SQLite、日志、备份和失败附件，`agent-data` 保存代理
adb 密钥、运行目录、设备状态和事故现场。HTTPS 反向代理、代理连接 TLS 和
USB 设备传入分别使用 `deploy/docker-compose.tls.yml` 和
`deploy/docker-compose.usb.yml`，初始化步骤见 `deploy/README.md`。

## 2. 登录与安全

- 密码使用 PBKDF2-SHA256 加盐保存，不存明文；
- 登录会话存储随机令牌的 SHA-256 摘要，Cookie 为 HttpOnly 和
  SameSite=Strict，HTTPS 部署时使用 `--secure-cookies`；
- 所有修改数据的请求必须携带登录会话的 `X-CSRF-Token`，该值由登录响应和
  `/api/session` 返回，前端只在内存中保存；
- 除登录页、静态文件和 `/api/session` 外，所有接口未登录都返回 401；
- 登录、失败登录、退出、提交、取消、重试、未知结果处理都会写入事件表。

错误格式统一为：

```json
{"error": {"code": "invalid_params", "message": "..."}}
```

## 3. 接口

| 方法和路径 | 作用 |
| --- | --- |
| `POST /api/login` | 用户名密码登录，设置会话 Cookie |
| `GET /api/session` | 查询当前登录状态和 CSRF 令牌 |
| `POST /api/logout` | 注销当前会话 |
| `GET /api/catalog` | 任务目录（来自任务声明） |
| `GET /api/devices` | 设备、连接状态、当前作业、排队数、代理升级标记和待确认设备；`?include_archived=1` 包含已删除设备 |
| `POST /api/devices/register` | 向指定代理登记设备地址和名称 |
| `POST /api/devices/pair` | 发起 Android 11+ 无线调试配对 |
| `POST /api/devices/{id}/name` | 修改设备显示名（≤100 字，空串回落代理上报名） |
| `POST /api/devices/{id}/address` | 修改连接地址，不改变设备身份 |
| `POST /api/devices/{id}/reconnect` | 重新连接当前地址 |
| `POST /api/devices/{id}/pause` | 暂停或恢复派发，不影响当前作业 |
| `POST /api/devices/{id}/disable` | 下线设备（带离/停用）：停止派发、定时触发与余额采集，通知代理停止重连；有进行中或结果未知作业时拒绝；排队作业保留 |
| `POST /api/devices/{id}/enable` | 恢复上线：重新纳入派发与定时，并通知代理立即重连 |
| `POST /api/devices/{id}/delete` | 软删除设备（有未完成作业时拒绝；从列表隐藏、停止派发、移出设备组，历史作业保留） |
| `POST /api/devices/{id}/restore` | 恢复已删除设备 |
| `GET /api/users` | 登录用户列表与活动会话数 |
| `POST /api/users` | 新建登录用户 |
| `POST /api/users/{username}/password` | 重置密码（旧会话全部失效） |
| `POST /api/users/{username}/kick` | 踢下线（使该用户全部会话失效） |
| `GET /api/agents` | 代理版本、能力、连接状态和版本兼容性 |
| `GET /api/system` | 版本与构建号、代理兼容、迁移记录、备份和保留设置 |
| `POST /api/system/backup` | 立即生成数据库在线备份 |
| `GET /api/devices/{id}/screenshot` | 按需获取设备截图，失败返回上次缓存 |
| `GET /api/devices/{id}/apps` | 读取已支持应用（快手极速版 / 河马剧场）的安装状态与版本，60 秒缓存，`?refresh=1` 强制刷新；旧代理返回 409 `agent_upgrade_required` |
| `GET /api/devices/{id}/screen/stream` | 实时屏幕 NDJSON 视频流（H.264 base64） |
| `GET /api/jobs` | 作业列表，按创建时间倒序；支持 status（逗号分隔）、device_id、limit 与 `before_created_at`+`before_id` 游标；返回 `next_cursor`，每项带 `title`、`device_name`、`task_count` |
| `POST /api/jobs` | 提交作业，必须带 `Idempotency-Key` |
| `GET /api/jobs/{id}` | 作业、执行尝试（含失败附件与事故摘要 `attempts[].incidents`）、事件和结果 |
| `POST /api/jobs/{id}/cancel` | 取消排队或运行中作业 |
| `POST /api/jobs/{id}/retry` | 失败或已取消作业重新排队 |
| `POST /api/jobs/{id}/resolve` | 处理结果未知：complete / requeue / abandon |
| `GET /api/attempts/{id}/log?after_seq=N` | 按序号增量读取日志和缺口 |
| `GET /api/attempts/{id}/attachments` | 执行尝试的失败附件列表和事故摘要 `incidents` |
| `GET /api/attachments/{id}/content` | 读取失败附件内容，需要登录 |
| `GET /api/events?after_id=N` | 按编号增量读取事件 |
| `GET /api/stream?after_event=N&job_id=...` | 事件 SSE，断线后携带编号续传 |
| `/api/templates`、`/api/templates/{id}` | 模板列表、创建、查看和更新 |
| `POST /api/templates/{id}/copy` | 复制模板（默认名「原名 副本」，重名自动加序号） |
| `POST /api/templates/{id}/delete` | 删除模板（被定时规则引用时拒绝；历史作业保留计划快照） |
| `/api/groups`、`/api/groups/{id}` | 设备组和成员管理 |
| `POST /api/groups/{id}/delete` | 删除设备组（被定时规则引用时拒绝，成员设备保留） |
| `/api/schedules`、`/api/schedules/{id}` | 定时规则管理、启停 |
| `POST /api/schedules/{id}/delete` | 删除定时规则（软删除，保留历史触发记录） |
| `/api/schedules/preview` 等 | Cron 后续触发时间预览 |
| `/api/schedules/{id}/occurrences` | 定时触发记录，包括跳过原因 |

模板、设备组、Cron 语义和错过触发规则详见 [SCHEDULING.md](../architecture/SCHEDULING.md)。

提交作业只接受设备编号、任务键和参数，不接受命令、可执行路径或任意环境
变量。服务端按任务声明校验参数后生成计划快照。`Idempotency-Key` 相同且
请求相同的提交返回原作业；相同键不同内容返回 409。

取消运行中作业只是发出请求，最终状态仍由代理回报或租约超时决定。结果
未知只能通过 `resolve` 明确选择处理方式，不会因为轮询或超时自动解除。

## 4. 网页

网页位于 `web/`，当前使用无需构建的原生 JavaScript 单页，由控制面直接
托管；接口与后续构建型前端保持同一套 JSON。

页面结构（侧栏分为「工作」和「管理」两组，手机底部 tab 使用两字短标签）：

- **设备管理**：连接状态、当前作业、排队数、暂停或未知结果封锁、提交任务、
  添加设备向导（选择代理、登记地址、无线配对和待确认设备状态）、修改地址、
  重新连接、暂停/恢复派发、点击铅笔图标重命名，以及按需打开的屏幕区域（截图每 2 秒最多刷新一次，
  支持全屏和保存，切换到其他页面或后台时停止，规则见
  [DEVICE_SCREEN.md](../architecture/DEVICE_SCREEN.md)）；身份冲突单独提示并阻止执行；
- **任务中心**：应用和任务下拉框来自任务目录，参数表单按声明生成，高级参数
  折叠显示，提交时生成并复用同一个幂等键；
- **运行记录**：列表两行显示「状态 + 任务标题」和「设备名 + 作业号 + 时间 + 耗时」，
  支持状态筛选、滚动加载更多；打开详情后可取消、重试和查看日志；
- **异常处理**：集中展示结果未知作业，进入详情后必须明确选择处理方式；
- **计划调度**：模板、设备组和定时三个子页，可创建多步骤计划模板、按设备组
  批量提交；定时规则一条可配多个触发时间点（模板、目标、时区和各项策略共用，
  每个时间点可单独启用/停用，支持预设/自定义/原始表达式三种填法），并实时
  预览合并后的后续触发时间；
- **收益统计**：收益区（整体收益卡片）右侧「采集余额」按钮立即为可用设备投递一次金币余额
  快照作业，返回提交数与跳过（设备忙/已有待执行快照等）；余额快照的周期采集在
  「计划调度 → 定时」中配置模板「余额快照」的目标与 Cron（内置规则不可删除，可编辑/停用）。
- **作业详情**：页头以任务名为标题并带状态徽标，返回按钮和面包屑都指向
  进入详情前的页面；状态、结果步骤（多步骤带步骤编号）、每次执行尝试、
  任务日志、失败附件（事故现场截图、UI dump、日志尾部等，打开才下载）、
  事件时间线；日志每 1 秒按 `after_seq` 增量读取，断线重连不会依赖浏览器
  缓存；
- **用户管理**：登录用户与活动会话，新建用户、踢下线；
- **系统管理**：控制面版本与构建号、数据库结构和迁移记录、代理连接与版本兼容、
  迁移前备份列表、日志与事件保留设置、数据库和日志卷占用。

页面每 1 秒刷新状态，日志保留用户滚动位置，标签页隐藏时停止轮询。
窄屏使用底部导航与「更多」面板（任务中心、异常处理、用户管理、系统管理、
关于本站）、单列表单、卡片布局和足够点击面积，360 像素宽度下可完成登录、
查看设备、提交、查看日志、取消和处理异常。静态资源暂不依赖
外网 CDN，页面带 CSP 头限制脚本和样式来源。

## 5. 当前边界

- 当前前端是原生 JS 基线，没有 Vite/TypeScript 构建链；后续可替换为构建
  型 SPA，接口和页面职责不变；
- 事件 SSE 已提供，页面主要使用带游标的轮询，刷新和断线恢复行为一致；
- 失败附件单文件上限 2 MiB、每次尝试最多上传 50 个，超过上限的文件跳过
  并记录警告；附件写入控制面日志卷，随执行尝试一起保留清理；
- 设备归属迁移、代理动态多设备编排不在网页范围内；
- 定时和模板功能见 [SCHEDULING.md](../architecture/SCHEDULING.md)，实时屏幕实现与降级规则
  见 [SCREEN_LIVE.md](../architecture/SCREEN_LIVE.md)，部署升级、代理排空和保留清理见
  [DEPLOYMENT_UPGRADE.md](../architecture/DEPLOYMENT_UPGRADE.md)；
- 默认 Compose 不配置 TLS 和反向代理，需叠加 `deploy/docker-compose.tls.yml`；
- 桌面 1280px 与移动 360px 视口已用 Edge 无头浏览器完成回归；真实
  Android/iOS 手机浏览器人工冒烟尚未进行。
- 真实 Docker 构建、真机、多代理和实时屏幕联调的验收清单见
  [WEB_CONSOLE_TASKS.md](WEB_CONSOLE_TASKS.md)。
