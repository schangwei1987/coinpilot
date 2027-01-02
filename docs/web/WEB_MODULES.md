# Web 控制台模块与功能清单

> 依据当前代码（`coinpilot/version.py` 中 `APP_VERSION = 0.12.0`，接口版本 1）
> 逐项整理，用于功能梳理和后续完善修改。整理时间 2026-12-16。
> 启动方式、部署步骤见 [WEB_CONSOLE_USAGE.md](WEB_CONSOLE_USAGE.md)；
> 模板/Cron 语义见 [SCHEDULING.md](../architecture/SCHEDULING.md)；实时屏幕见
> [SCREEN_LIVE.md](../architecture/SCREEN_LIVE.md)。

## 1. 总体结构

| 层 | 位置 | 说明 |
| --- | --- | --- |
| 页面 | `web/index.html`、`web/app.js`、`web/style.css` | 原生 JS 单页，无构建步骤，由控制面直接托管 |
| HTTP 接口 | `coinpilot/control/web_server.py` | 标准库 `ThreadingHTTPServer`，统一 JSON 错误格式 |
| 业务状态 | `coinpilot/control/store.py` + `db.py` | SQLite 单主库，带 schema 迁移 |
| 派发 | `coinpilot/control/dispatcher.py` | 队列、租约、取消、结果回报、截图通道 |
| 定时 | `coinpilot/control/scheduling.py` | Cron 计算、触发、错过策略 |
| 实时屏幕 | `coinpilot/control/screen_hub.py` | 按需启动 H.264 会话，多观看者扇出 |
| 日志/附件 | `coinpilot/control/log_store.py`、`attachment_store.py` | 按执行尝试落文件卷，主库只存索引 |
| 保留清理 | `coinpilot/control/retention.py` | 只清理终态且超期的尝试日志与附件 |
| 登录/会话 | `coinpilot/control/web_auth.py`、`auth.py` | PBKDF2 口令、会话摘要、CSRF |
| 代理通道 | `coinpilot/control/agent_server.py` | 代理握手、心跳、设备登记/配对/重连、屏幕流 |

控制面单进程内同时运行：Web(8080)、代理连接(8765)、日志存储、派发/租约/
恢复循环、定时调度、保留清理。启动入口 `coinpilot/control/server.py`。

## 2. 前端页面框架

- 布局：桌面端左侧固定侧栏（212px，底色与页面同色，发丝线分隔），
  分为「工作」（设备 / 任务 / 运行 / 待处理）与「配置」（计划 / 用户 / 系统）
  两组；选中行是白卡片 + 极淡阴影。侧栏底部是连接状态（绿/红圆点）与
  当前用户 + 退出。
- 顶栏：左侧面包屑「分组 / 页面」，随 `updateNav()` 与
  `updateBreadcrumb()` 更新；分组只是文字标签，可返回的上级页面渲染为
  按钮（如作业详情里的「运行」），当前页加粗并带 `aria-current`。作业
  详情只在面包屑标出位置，标题不重复。
- 升级横幅：响应头 `X-Coinpilot-Build` 与页面 build 不一致时提示，
  空闲（无输入焦点、无编辑表单、无实时屏幕）时自动刷新。
- 全局轮询：`setInterval(poll, 1000)`；标签页隐藏时跳过，恢复可见立即拉一次。
- UI 状态（当前页、选中作业、筛选、计划子页、任务选择、首选设备）存
  `sessionStorage`，刷新后恢复。
- 窄屏（≤720px）：侧栏收起，底部为 tab 条（设备 / 任务 / 运行 / 待处理 +
  「更多」收纳配置三页），顶部保留品牌、连接状态、当前用户与退出；
  暗色跟随系统 `prefers-color-scheme`。

样式约定（`web/style.css`）：

- 设计 token 集中在 `:root`，明暗两套同名变量；正文 13px/1.45，
  副行 11.5px，分组标签 11px。主色 `--accent`（靛蓝）一屏只用于一个
  实心主按钮。
- 列表是「一张卡 + 发丝线分行」：`.list > .row`（行高 ≥44px，`row-title`
  名称 + 徽标、`row-sub` 副行、`row-side` 行尾操作）。行尾更多操作用
  `<details class="menu">` + `.menu-pop`，不需要 JS 状态。
- 按钮四级：裸按钮（默认，hover 出底色）/ `.primary` 实心 / `.small`
  小号 / `.danger`（hover 才变红）；输入控件 28px 高、圆角 7px。
- 设备页、运行/待处理页、计划页（模板/设备组/定时三个列表）已迁到列表行；
  任务、系统页与各编辑表单仍用 `.card` 分节布局，共享同一套 token。

## 3. 页面模块详解

### 3.1 登录页

- 用户名 + 密码 → `POST /api/login`，会话 Cookie（HttpOnly、SameSite=Strict）。
- CSRF 令牌只放内存，由登录响应和 `/api/session` 下发，写请求走
  `X-CSRF-Token` 头。
- 任何非登录接口返回 401 时自动回登录页。

### 3.2 设备页（`renderDevices` / `renderDeviceWizard` / `renderScreenPanel`）

设备以列表行展示（一张卡片内发丝线分行）。行标题：名称（可点重命名）、
连接状态徽标、暂停/结果未知封锁/代理需升级标记；副行：地址 · 型号与
Android 版本 · 所属代理及版本 · 当前作业（可点进详情）或排队数/空闲 ·
最后联系时间/删除时间/封锁与暂停原因。`identity_conflict` 单独一行告警。

行操作：

| 操作 | 行为 |
| --- | --- |
| 提交任务 | 跳到任务页并预选该设备 |
| 更多 → 查看屏幕 | 打开屏幕面板（截图，可切实时） |
| 更多 → 暂停/恢复派发 | `POST /api/devices/{id}/pause`，只影响后续派发，不打断当前作业 |
| 重命名 | 点设备名，行内切换为输入表单，`POST /api/devices/{id}/name`；留空恢复代理上报名 |
| 更多 → 修改地址 | 行内输入，`POST /api/devices/{id}/address`，设备身份不变 |
| 更多 → 重新连接 | `POST /api/devices/{id}/reconnect` |
| 更多 → 删除设备 / 恢复设备 | `POST /api/devices/{id}/delete` 软删除（从列表隐藏、停止派发、移出设备组）；页面「显示已删除」可查看并恢复 |

存在排队/运行/未知作业时拒绝删除。

添加设备向导：

1. 选择所属代理（来自 `/api/agents`，显示在线/离线、需升级）；
2. 填设备名称与连接地址（`ip:port` 或 USB 序列号）→
   `POST /api/devices/register`，代理连接并等待手机授权；
3. 可选「Android 11+ 无线调试配对」：配对地址、配对端口、一次性配对码 →
   `POST /api/devices/pair`，结果码映射为中文提示
   （配对成功/配对码错误/被拒绝/超时/失败/adb 不可用）；
4. 待确认设备列表（未授权、配对中、连接失败等）。

异常呈现：`identity_conflict`（地址上是另一台设备）单独告警并阻止执行。

屏幕面板：

- 截图模式：`GET /api/devices/{id}/screenshot`，2 秒最多刷新一次；
  取图失败时展示上次缓存并标注「上次截图」。
- 实时模式：`GET /api/devices/{id}/screen/stream`（NDJSON），浏览器
  WebCodecs `VideoDecoder` 解码 H.264；不支持时按钮禁用并保留截图模式；
  解码失败/流结束自动降级并提示原因。
- 支持全屏、保存截图；切页、标签页隐藏、全屏切换时暂停轮询/停止实时流。

### 3.3 任务页（`renderTasks` + `web/plan.js`）

- 左侧任务列表来自 `/api/catalog`（服务端按任务声明生成，前端不硬编码），
  按 APP 分组、每组可点击组头收起/展开；默认展开第一组，
  选中项所在组也会自动展开（用户手动切换过则以手动状态为准）；
  每项显示任务名 + 任务键（mono 小字），总数放在卡片标题右侧与组计数对齐；
- 右侧参数面板与模板编辑、收益统计「重新提交」共用 `web/plan.js`：
  「已修改 / 全部」两视图、高级参数折叠、单字段恢复默认、随机表达式输入；
- 「加入计划」把当前任务与参数作为一步放入计划篮；「直接提交」走单步计划：
  点击后弹出确认对话框（与收益统计「重新提交」同一套样式）：显示任务名/APP/任务键/
  描述/预计耗时/已修改参数，选择目标设备（设备或设备组）与优先级，确认后提交；
  对话框默认带入计划篮「目标」，确认后写回，下次提交沿用；
- 计划篮：排序（拖动或 ↑↓）、停用、复制、删除、点行回填参数编辑、
  从模板载入、清空、多设备/设备组目标、保存为模板、提交计划；
- 提交 `POST /api/jobs` 的 `plan` 形态（`state_key` 自动生成，避免与模板共用断点），
  带 `Idempotency-Key`，成功后打开作业详情或运行列表。

### 3.4 运行页（`renderRunsList` / `renderJobDetail`）

列表：按创建时间倒序，状态筛选以分段标签呈现（全部/进行中/排队中/待处理/成功/失败/已取消）；
每行两行布局——第一行「状态徽标 + 任务标题 + 设备名（编号后 6 位）」，
第二行「作业号前 12 位 + 来源（手动/定时·规则名/重试）+ 创建时间 + 耗时」；
列表底部「加载更多」按 `before_created_at`+`before_id` 游标翻页，
轮询只刷新第一页、不会冲掉已展开的历史作业。

作业详情分区：

页头左侧是返回来源页的按钮（如「← 运行」），主标题直接显示任务名并带
状态徽标，副行只显示设备名称（多步骤时附带步骤数）；完整设备编号放在
悬浮提示里，基本信息不再重复任务名。

| 分区 | 内容 |
| --- | --- |
| 操作区 | 排队/运行中 → 取消（二次确认，仅发请求）；失败/已取消 → 重新执行；结果未知 → 三选一处理（标记完成 / 确认未执行重新排队 / 放弃）+ 处理说明 |
| 基本信息 | 作业号、任务标题（多步骤显示步数）、设备名+编号、来源（手动/定时·规则名/重试）、提交人、各时间点、错误 |
| 计划快照 | 可折叠展示实际提交的 `plan_snapshot`（参数排查用） |
| 步骤结果 | 多步骤作业每行带「步骤 N」编号；步骤名带 APP 名称（如「快手极速版 · 看视频任务」）、中文结果徽标（完成/未执行/达到上限/卡住/失败/跳过/中断）、是否已执行、可能已产生副作用（带悬浮说明）、原因/错误、证据摘要、恢复次数、事故现场数 |
| 执行尝试 | 第 N 次、状态、起止时间、租约与到期、错误、处理结论，可切换查看该次日志 |
| 任务日志 | 按 `after_seq` 增量拉取，显示日志缺口，保留滚动位置 |
| 失败附件 | 按事故现场折叠分组（摘要来自 `incident.json`：原因、恢复次数），截图缩略图 + 页内预览，UI dump/日志尾部等文本按需查看或下载 |
| 设备与操作事件 | 最近 80 条事件倒序（类型、操作人、明细） |

### 3.4.1 计划页增删改查

- 模板：新建/编辑/复制/提交/删除；被定时规则引用时显示引用数并禁用删除；
- 设备组：新建/编辑/删除；被定时规则引用时禁用删除；
- 定时规则：新建/编辑/启停/删除（软删除保留触发记录）；编辑器支持断点方式
  （继续原断点 / 忽略已完成记录重新执行）。

### 3.4.2 用户页

- 登录用户以列表行展示：名称 +「当前登录」徽标、活动会话数与创建时间；
  行尾 `重置密码`（行内展开新密码表单） + `⋯` 菜单（踢下线）；
  页面上方保留「新建登录用户」表单。

### 3.4.3 系统页

- 增加「立即备份」：调用 `POST /api/system/backup` 生成在线备份并刷新备份列表。

### 3.5 待处理页

- 汇总 `status=unknown` 的作业（结果未知不会自动重试），导航角标实时显示数量；
- 必须进详情明确选择处理方式，列表本身不提供一键处理。

### 3.6 计划页（三个子页，`renderPlans*`）

三个子页都用「一张卡 + 发丝线分行」列表（`.list > .row`），页头用分段
标签切换子页；行尾直接显示 2-3 个常用操作，其余收进 `⋯` 菜单；手机
（≤720px）减少行内按钮，被收起的操作在 `⋯` 菜单里补回。

**模板**：列表行副行显示修订号、步骤数、轮数、被定时规则引用数、中文
步骤链；行尾 `提交`、`编辑`、`复制` + `⋯`（导出 TOML / 导出 JSON / 删除；
手机上编辑、复制也收进菜单），页头有 `导入模板` 与 `新建模板`。

编辑器是「步骤优先」两栏布局：

- 左栏执行步骤（也是任务预览）：从上到下即执行顺序；拖动 ⠿ 或 ↑↓ 排序，
  行内可停用、复制、删除；显示任务名、应用徽标、已改参数摘要与「已停用」；
  底部汇总启用步数、轮数、间隔与预计总耗时；`+ 添加步骤` 打开可搜索的
  任务选择器；
- 右栏步骤参数：复用 `web/plan.js` 的「已修改 / 全部」视图、高级参数折叠、
  单字段与整步恢复默认、随机表达式输入（`ƒ` 徽标），顶部可换任务；
- 计划设置：轮数、任务间隔、应用分组、断点续跑、`state_key`、日切小时、
  应用切换间隔、轮次间隔；导入配置里的其它字段（logging/recovery 等）
  显示为保留字段并在保存时原样保留；
- 保存只写与任务默认值不同的参数，步骤写入稳定 `id` 与 `enabled`；
  新建模板固定 `state_key = 模板名`，之后改名不重置当天断点；
- 手机（≤720px）单列，点步骤从底部弹出参数抽屉。

**导入/导出**：导出下载与 `configs/*.toml` 同构的 TOML 或 JSON，可直接
`python main.py --config`；导入支持选择文件或粘贴文本，先 `dry_run` 解析
预览（名称、步骤数、轮数、state_key），可改名称；同名时另存为副本或
覆盖现有模板（定义变化才递增修订号）。

**设备组**：新建/编辑，勾选成员设备；行副行显示成员数、被引用数、成员
名称；行尾 `编辑` + `⋯`（删除设备组）。

**定时**：新建/编辑规则，分两段。上半段是**所有时间点共用**的字段（名称、
模板、目标类型设备/组、目标、时区、设备忙时跳过/排队、错过触发不补/宽限期
补最近一次、补跑宽限秒、优先级、启用开关）；下半段「触发时间」是可增删的
时间点列表（最多 20 个），每个时间点有独立的启用开关，并可在「预设 / 自定义
/ 原始表达式」三种填法间切换，卡片头实时显示表达式与中文说明，卡片内独立
报错；底部按启用的时间点合并、排序、去重后展示接下来 5 次触发，并标注来自
第几个时间点。

列表平铺：行首显示规则名、启用状态与时间点数（含停用数），副行依次是各
时间点的 Cron（停用的加删除线，超过 3 条折成 `+N`）、下次触发与倒计时，
以及模板、目标、策略摘要；行尾 `编辑`、`启用/停用`、`触发记录` + `⋯`
（删除规则；手机上编辑、触发记录收进菜单）。触发记录同样以列表行展示。

### 3.7 系统页（`renderSystem`）

- 控制面版本：程序版本、构建标识、接口版本、代理协议、数据库结构版本/最新；
- 数据与日志存储：主库、WAL、日志尝试数、日志占用；
- 日志与事件保留：日志天数、事件天数、清理间隔，并说明只清理终态数据；
- 代理连接与版本：名称、状态、版本、协议、最后联系、兼容性与升级原因；
- 数据库迁移记录（最近 10 条）；
- 迁移前备份列表（最近 10 个 `.db`，大小与时间）。

## 4. 接口清单

前端实际使用的标注 ✔；未标注的接口已实现但页面暂未调用。

### GET

| 路径 | 作用 |
| --- | --- |
| ✔ `/api/session` | 登录状态、CSRF、build/版本 |
| ✔ `/api/catalog` | 任务目录（应用、任务、参数声明、目录摘要） |
| ✔ `/api/devices` | 设备、连接状态、当前作业、排队数、待确认设备 |
| ✔ `/api/agents` | 代理版本、能力、兼容性 |
| ✔ `/api/system` | 版本、迁移、备份、保留设置、存储占用 |
| ✔ `/api/jobs` | 作业列表，倒序 + 游标分页（`before_created_at`/`before_id`），支持 `status`（逗号分隔）、`device_id`、`limit`；每项含 `title`、`device_name`、`task_count`、`source_label` |
| ✔ `/api/devices/{id}/name` | 修改设备显示名（空串回落代理上报名），写 `device_renamed` 事件 |
| ✔ `/api/devices/{id}/delete`、`/restore` | 软删除/恢复设备（`archived_at`），写事件 |
| ✔ `/api/users`、`/api/users/{username}/password`、`/kick` | 用户列表、新建、重置密码、踢下线 |
| ✔ `/api/system/backup` | 立即备份数据库 |
| ✔ `/api/jobs/{id}` | 作业详情（含计划快照、尝试、附件与事故摘要、事件） |
| ✔ `/api/attempts/{id}/log` | 日志增量读取（`after_seq`）与缺口 |
| `/api/attempts/{id}/attachments` | 单次尝试的附件列表与事故摘要 `incidents` |
| ✔ `/api/attachments/{id}/content` | 附件内容（登录态） |
| ✔ `/api/devices/{id}/screenshot` | 按需截图，失败回落缓存 |
| ✔ `/api/devices/{id}/screen/stream` | 实时屏幕 NDJSON |
| ✔ `/api/templates`、`/api/templates/{id}` | 模板列表/详情 |
| ✔ `/api/templates/{id}/export?format=toml\|json` | 导出模板为命令行配置（附件下载） |
| ✔ `/api/groups`、`/api/groups/{id}` | 设备组 |
| ✔ `/api/schedules`、`/api/schedules/{id}` | 定时规则 |
| ✔ `/api/schedules/{id}/occurrences` | 触发记录（含跳过原因） |
| `/api/schedules/{id}/preview`、`/api/schedules/preview` | Cron 后续触发时间 |
| `/api/events` | 事件游标分页 |
| `/api/stream` | 事件 SSE（带 `after_event` 续传） |

### POST（均需登录 + CSRF）

| 路径 | 作用 |
| --- | --- |
| ✔ `/api/login`、`/api/logout` | 登录/注销 |
| ✔ `/api/devices/register` | 向指定代理登记设备地址与名称 |
| ✔ `/api/devices/pair` | Android 11+ 无线调试配对 |
| ✔ `/api/devices/{id}/address` | 修改地址 |
| ✔ `/api/devices/{id}/reconnect` | 重新连接 |
| ✔ `/api/devices/{id}/pause` | 暂停/恢复派发 |
| ✔ `/api/templates`、`/api/templates/{id}` | 模板创建/更新（服务端校验参数并生成计划快照；支持 `id`/`enabled`/表达式与计划设置字段） |
| ✔ `/api/templates/import` | 导入 TOML/JSON 配置；`dry_run` 只预览，`overwrite` + `template_id` 覆盖 |
| ✔ `/api/groups`、`/api/groups/{id}` | 设备组创建/更新 |
| ✔ `/api/schedules`、`/api/schedules/{id}` | 定时规则创建/更新 |
| ✔ `/api/schedules/preview` | 提交前预览触发时间 |
| ✔ `/api/jobs` | 提交作业，支持 `device_id` / `device_ids` / `group_id` 三选一，`template_id` / `tasks` / `plan` 三选一，`resume`、`priority`、`Idempotency-Key`；`tasks` 的随机表达式在提交时抽样一次 |
| ✔ `/api/jobs/{id}/cancel` | 请求取消 |
| ✔ `/api/jobs/{id}/retry` | 失败/已取消重新排队 |
| ✔ `/api/jobs/{id}/resolve` | 结果未知处理：`complete` / `requeue` / `abandon` |

无 `PUT`/`DELETE` 路由；所有更新走 `POST`。

## 5. 状态模型

- 作业：`queued → leased → running → succeeded/failed/cancelled/unknown`；
  同一设备同时只允许一个 `leased/running/unknown` 作业（数据库唯一索引）。
- 尝试：`offered → accepted → running → succeeded/failed/cancelled/unknown/
  rejected/expired`，带租约令牌与到期时间。
- 设备连接：`online / offline / unauthorized / unreachable /
  identity_conflict / revoked`。
- `unknown` 只能由人工 `resolve` 结束，轮询与超时都不会自动解除。
- 定时触发：`schedule_occurrences` 记录 `queued`（已生成作业）或
  `skipped`（含原因），`(schedule_id, scheduled_for, device_id)` 唯一防重。

## 6. 安全与权限

- 口令 PBKDF2-SHA256 20 万次加盐；会话只存 token 的 SHA-256 摘要。
- Cookie：`HttpOnly`、`SameSite=Strict`，HTTPS 部署加 `--secure-cookies`。
- 写请求强制 `X-CSRF-Token`；未登录接口一律 401。
- 响应头：`X-Content-Type-Options`、`X-Frame-Options: DENY`、
  `Referrer-Policy: no-referrer`、CSP（`default-src 'self'`，禁止内联脚本）、
  `Cache-Control: no-store`。
- 前端所有拼接内容经 `esc()` 转义。
- 审计事件：登录/失败登录/退出/提交/取消/重试/未知处理/设备登记/配对/
  改地址/重连/暂停/模板与定时变更等。
- 代理令牌只存摘要，明文仅在创建/轮换时输出一次。

## 7. 运行参数（控制面）

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `--db` | `data/control.db` | 主库 |
| `--host` / `--port` | `127.0.0.1` / `8080` | Web |
| `--agent-host` / `--agent-port` | `127.0.0.1` / `8765` | 代理连接 |
| `--agent-tls-cert` / `--agent-tls-key` | 无 | 代理连接 TLS |
| `--log-root` | `data/logs` | 日志与附件卷 |
| `--session-ttl` | 43200 | 会话秒数 |
| `--lease-seconds` / `--startup-grace` | 120 / 2 | 租约与启动核对窗口 |
| `--scheduler-interval` | 0.5 | 定时检查间隔 |
| `--retention-days` / `--events-retention-days` | 14 / 90 | 保留天数 |
| `--retention-interval` | 3600 | 清理间隔 |
| `--backup-dir` | 库旁 `backups/` | 迁移前备份目录 |

环境变量：`COINPILOT_ADMIN_USER`、`COINPILOT_ADMIN_PASSWORD`、
`COINPILOT_AGENT_TOKEN`、`COINPILOT_BUILD_ID`（以及 `scripts/dev.py` 用的
`COINPILOT_WEB_PORT`、`COINPILOT_AGENT_PORT`）。

## 8. 当前缺口与可完善点

按类别整理，供后续排期参考（均为当前代码事实，不含推测）。

### 8.1 功能缺口

1. **无删除/重命名**：模板、设备组、定时规则、设备都没有删除接口和按钮；
   设备名称只能在登记时设置，之后不能改。
2. **任务页只能单设备提交**：服务端支持 `device_ids` 批量与 `group_id`，
   页面只提供单选；批量入口仅存在于模板提交。
3. **提交时不能用优先级**：服务端支持 `priority`，任务页和模板提交面板
   都没有暴露；定时规则有优先级。
4. **定时规则不能选断点方式**：数据库和创建接口支持 `resume`，编辑器没有
   该字段（新建固定 `continue`，编辑时保持不变）。
5. **计划快照不可见**：`/api/jobs/{id}` 返回 `plan_snapshot`，详情页未展示，
   无法确认作业实际提交的参数。
6. **设备机型信息未用**：`model`、`android_version`、`port` 已下发，
   卡片未展示。
7. **事件 SSE 未接入**：`/api/stream`、`/api/events` 已实现，前端仍用
   1 秒轮询；页面也没有全局审计事件页（事件只在作业详情内按作业展示）。
8. **无用户管理界面**：创建用户、重置密码只能走
   `python -m coinpilot.control.user_admin`；代理令牌只能走 `agent_admin`。
9. **无恢复/下载操作**：系统页只能看备份列表，不能触发备份或恢复；
   日志不能下载，附件只能逐个打开。
10. **作业列表无分页**：前端固定拉 `limit=300` 后在本地筛选，更早作业看不到。
11. **设备页统计方式**：`/api/devices` 每次拉最多 5000 条作业再算活动/排队，
    作业量增长后需要改成聚合查询。

### 8.2 交互/体验

1. 模板提交面板里目标下拉是单选的「设备或组」，没有多选设备。
2. 结果未知处理是站内确认弹窗 + 文本域，缺少「先看截图再决定」的引导
   （附件在详情下方，需要滚动）。
3. 日志区没有按级别/关键字过滤、没有自动滚动开关。
4. 计划页三个子页都只能在保存后看到列表，没有「复制为新模板/规则」。
5. 升级横幅自动刷新对「计划编辑器」保守等待（编辑中不刷新），长时间编辑时
   横幅会一直挂着，没有手动「稍后」。
6. 设备向导的配对表单在 `<details>` 里，配对成功后没有自动跳到登记步骤。
7. 屏幕面板只覆盖设备页顶部，切到其他页会关闭，不能「边看屏幕边看日志」。

### 8.3 工程/前端结构

1. `web/app.js` 单文件约 2800 行，页面渲染、事件处理、网络请求混在一起；
   若要继续加功能，建议按页面拆模块（或引入构建链，接口保持不变）。
2. 页面状态用全局 `state` 对象 + `innerHTML` 重绘，重绘时机靠
   `isEditingMain()` 和渲染键判断，新增页面需要遵循同样的模式，否则输入框
   会失焦。
3. 无前端单元测试，页面回归靠 `tests/test_web_server.py`、
   `tests/test_device_management.py`、`tests/test_system_page.py` 等
   接口级测试加人工冒烟。
