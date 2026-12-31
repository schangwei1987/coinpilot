# 收尾任务清单：Docker 化多设备任务控制台

> 对照 [WEB_CONSOLE_PLAN.md](../archive/WEB_CONSOLE_PLAN.md) 与
> [WEB_CONSOLE_IMPLEMENTATION_ORDER.md](../archive/WEB_CONSOLE_IMPLEMENTATION_ORDER.md)。
> 步骤 0–12 的主体代码已落地；T1–T4 已完成并做过真实 Docker 验证。
> P1 已用两台真机（192.168.0.201/202）在容器中完成执行链路、并行作业、
> 取消/暂停、故障恢复、备份恢复、实时屏幕协议与浏览器回归、负载限制、
> 多代理部署、定时触发和代理排空滚动升级验收。剩余真实 Android/iOS
> 手机浏览器人工冒烟（自动化环境无法替代）。

## P0 功能缺口（未实现，完成后才算功能齐全）

### T1 设备管理接口与网页（方案 6.2、7.3）✅

- [x] 控制面接口（需登录与 CSRF，写事件审计）：
  - 登记设备到指定代理（代理当前只从 `agent.devices` 静态读取地址，
    需要通过协议下发或代理配置接口补充动态地址能力）；
  - 发起配对（调用 `AgentServer.request_pair`，返回配对结果码）；
  - 修改连接地址（只改地址，不改设备身份）；
  - 重新连接当前地址；
  - 暂停派发 / 恢复派发（复用 `ControlStore.set_device_paused`）。
- [x] 网页设备页：
  - 添加设备分步向导：选择代理 → 填写地址 → 等待连接 / 手机确认；
    需要配对时再填写配对端口和一次性配对码；
  - 失败阶段展示：未授权、配对码错误、端口不可达、身份不一致；
  - 身份不一致单独呈现，不能按普通离线处理；
  - 设备卡片提供修改地址、暂停/恢复派发、重新连接操作。
- [x] 测试：未登录 401、CSRF 校验、配对结果码映射、暂停只阻止后续派发
  不影响当前作业、改地址不改变设备编号、身份冲突阻止派发。
  （`tests/test_device_management.py`）

### T2 系统页（方案 7.2）✅

- [x] 导航增加“系统”页（桌面端），移动端保留对应入口。
- [x] 后端汇总接口 `GET /api/system`：控制面版本与构建号、代理
  连接和版本差异/需升级、备份状态与最近迁移结果、日志保留设置、
  数据与日志占用。
- [x] 网页展示上述信息；不参与每秒轮询，进入页面和手动刷新时读取。
- [x] 测试：接口鉴权、字段内容、代理不兼容标记、备份/迁移状态读取。
  （`tests/test_system_page.py`）

### T3 失败附件上传与展示（方案 7.3、第 8 节）✅

- [x] 代理上传失败截图与事故现场附件：`attachment_upload` 协议、确认机制、
  控制面不可用时保留本地文件重试、单文件 2 MiB / 每次 50 个限制。
- [x] 控制面按执行尝试落文件卷，主库 `attachments` 表只存元数据；提供
  鉴权列表与内容接口。
- [x] 作业详情增加“失败附件”区域，与任务日志、设备事件分开。
- [x] 纳入 `RetentionManager` 清理范围；运行中、排队、结果未知作业
  的附件不删除。
- [x] 测试：补传不重复、确认后清理现场、未登录拒绝、路径校验、保留期
  边界。（`tests/test_attachments.py`）

### T4 Docker 部署与安全补齐（方案第 10、11 节）✅

- [x] 在真实 Docker 环境执行 `docker compose up --build`，验证
  server 与 agent 镜像可构建、可启动、卷挂载正确。已用 Docker Desktop
  实测：server/agent 镜像构建成功；基础 Compose 启动后 agent 在线、
  登录和 `/api/agents`、`/api/system` 正常；TLS 叠加文件启动 nginx、
  代理经 TLS 连接成功；服务端以非 root（uid 10001）运行；代理镜像内
  adb 和 scrcpy-server 3.1 可用。修正了 Debian 无 scrcpy 包的问题，
  改为下载官方 scrcpy-server，并在 `agent.docker.toml` 为 Compose 内部
  私有网络设置 `allow_insecure = true`。
- [x] 提供 HTTPS 反向代理示例（`deploy/docker-compose.tls.yml`、
  `deploy/nginx/coinpilot.conf`）；控制面 `--agent-tls-cert/--agent-tls-key`，
  代理通过 `control.ca_file` 校验；默认不向宿主机暴露 8765，
  Web 只绑定 127.0.0.1。
- [x] Compose 首次使用流程写入 `deploy/README.md`：管理员账号初始化、
  代理令牌签发、`agent.toml` 配置步骤。
- [x] Linux USB 传入示例 `deploy/docker-compose.usb.yml`；
  Windows/macOS 宿主机代理部署说明写入 `deploy/README.md`。
- [x] 核对代理镜像内 scrcpy-server 查找路径与版本探测说明、服务端非 root
  运行、镜像不含密钥/数据库/日志；部署文件测试见 `tests/test_deployment.py`。

## P1 真实环境验收（代码有自动化测试，但未实测）

### T5 真机与容器执行链路（步骤 5、6、7 验收）✅（真机实测）

- [x] Linux 容器内代理通过无线接入两台真机
  （192.168.0.201:5555 / 192.168.0.202:5555），核对稳定身份
  `serial:TNL0220806015693`（Android 12）和
  `serial:46HDU19105006732`（Android 10）；地址变化/地址占用的拒绝逻辑
  由自动化测试覆盖，真机未修改网络地址。
- [x] 完成真实作业：两台设备并行提交 `kuaishou/watch-video`
  （禁用点赞/评论/收藏、限制 1 个视频）均成功，控制面收到完整结果和
  无缺口日志；示例日志 23/20 条，结果 `succeeded`。
- [x] 验证暂停/恢复派发（暂停时作业保持排队，恢复后执行）、同设备第二个
  作业排队等待、运行中取消（状态 `cancelled`，后续排队作业继续成功）、
  强杀代理后租约超时转 `unknown` 并封锁设备、人工 `resolve(abandon)`
  解除封锁后设备恢复在线。
- [x] 故障演练：运行中强杀控制面容器 5 秒后重启，代理子进程继续执行，
  同一执行尝试完成并 `succeeded`，没有重复派发；强杀代理后同一设备没有
  产生第二个进程。
- [x] 重建容器后 adb 密钥不变：修正代理镜像 `HOME=/var/lib/coinpilot`，
  adb 密钥保存在持久卷 `.android`；用命名卷两次启动容器校验 adbkey
  摘要一致（`5ebcf21e...`）。

### T6 屏幕查看真机与浏览器联调（步骤 10、11 验收）✅（仅剩真实手机浏览器人工冒烟）

- [x] 真机验证 `ScrcpySource`：scrcpy-server 3.1 下载包需提取
  `classes.dex`；抽象 socket 名为 `scrcpy_%08x`（8 位补齐）；协议前缀为
  1 字节哑字节 + 64 字节设备名 + 12 字节编码信息（codec/宽/高）；
  adb forward 连接需等待服务端首字节就绪。两台真机（Android 12/10）均
  返回 `meta` 和 H.264 关键帧/增量帧，两个观看者共用同一编码会话，
  最后一人离开后设备端 scrcpy 进程和 adb forward 均清理。
- [x] 真机截图：两台设备通过 `/api/devices/{id}/screenshot` 返回真实
  JPEG（201: 591x1280，202: 598x1280），`X-Screenshot-Cached: 0`。
- [x] 浏览器 WebCodecs 实际播放、失败自动退回截图的 UI 提示：
  已在 Edge 159（Playwright 无头，360px 移动视口与 1280px 桌面视口）
  针对真实设备通过 WebCodecs 解出 H.264 画面（canvas 非空），两个页面
  共享一个 scrcpy 会话；无 WebCodecs 时禁用实时按钮并提示，模拟流失败
  自动退回截图并显示原因；缓存截图显示“上次截图”提示。
- [x] 移动端 360 像素视口：设备、添加设备向导、系统、任务表单、
  作业详情、运行列表、实时画面、待处理页均无整页横向滚动；完成登录、
  截图查看（按需刷新、关闭停止、保存 JPEG、全屏）、任务提交、实时日志、
  取消作业、处理待处理（强杀代理产生 unknown 后在页面放弃）。
  （桌面 360px 模拟，不等同真实手机浏览器。）
- [ ] 真实手机浏览器（Android/iOS 真机浏览器）兼容性实测（需人工在真机
  浏览器上冒烟：后台暂停/恢复、全屏、保存截图、360px 布局）。
- [x] 负载/帧率/分辨率限制验证，确认查看画面不改变作业结果、不中止
  任务。两台真机同时执行 `watch-video`，D1 两个浏览器观看者、D2 一个
  浏览器观看者并叠加原始流读取：meta 为 592x1280 / 600x1280、15 fps，
  15.5 秒窗口实测平均 14.98 / 14.85 fps、0.13 / 0.56 Mbps（上限 15 fps /
  2 Mbps），两个作业均 `succeeded`，日志 26 / 30 条无缺口，停止查看后
  scrcpy 进程和 adb forward 全部清理；另以 640px / 8fps / 600kbps 重启
  代理验证上限裁剪，meta 296x640、8 fps，实测 8.00 fps / 0.14 Mbps。
- [x] 应用 T6 浏览器修复后的最终完整浏览器回归（见下方续做记录）。
  桌面 1280px 与移动 360px 视口全部通过，含布局、截图刷新/关闭停止/
  保存/全屏、双观看者实时画面与清理、无 WebCodecs/模拟 503 流失败/
  缓存截图三种降级、任务提交与增量日志、取消、强杀代理后待处理页放弃，
  控制台无 404/CSP 报错（仅允许模拟 503）。

### T7 多代理与定时验收（步骤 9、12 验收）✅

- [x] 单代理两台真机同时执行 `watch-video` 互不等待（两台设备几乎同一
  时刻进入 `running` 并各自成功）；暂停/队列/取消行为符合预期。
- [x] 两台代理独立部署、设备组展开与定时触发真机验收（当前自动化测试
  已覆盖设备组、触发去重、忙时/错过策略和跨代理归属冲突）。两台 Docker
  代理分别独占一台真机（D1→`t7-a1`，D2→`t7-a2`），设备组任务由
  `* * * * *` 规则在整点真实触发：同一 `scheduled_for` 展开为 2 个
  `source=schedule` 作业并派发给各自归属代理，均 `succeeded`（46 / 47 条
  日志无缺口）；下一分钟设备仍忙，记录 2 条 `skipped/device_busy`，触发
  记录按 `(schedule_id, scheduled_for, device_id)` 去重。
- [x] 控制面强杀/重启期间运行中的作业继续完成，旧执行尝试没有被重复
  派发；旧目录版本代理拒绝新作业和升级提示由自动化测试覆盖。
- [x] 滚动升级镜像与代理排空真机演练：运行中作业收到 SIGTERM 后代理进入
  排空并继续完成作业（`docker stop` 返回 0，容器退出码 0，日志完整无
  缺口），排空期间提交的新作业保持排队；排空期间若控制面投递新作业，代理
  返回 `agent_draining`，控制面把该尝试记为 `rejected`、作业保持排队并
  暂停向该代理派发，不再误判为 `unknown` 或封锁设备；更换新镜像容器后
  排队作业由新代理继续执行并 `succeeded`。同时修复了安全拒绝后的立即重试
  风暴（2 秒冷却），相关单元测试见 `tests/test_dispatcher.py`。
- [x] 备份恢复演练：真实控制面在线备份并在新路径恢复，恢复后设备 2 台、
  作业 7 个、schema v6、无残留 unknown 作业；保留清理逻辑自动化测试通过。

## P2 文档与工程收尾

### T8 更新过时文档 ✅

- [x] [WEB_CONSOLE_PLAN.md](../archive/WEB_CONSOLE_PLAN.md) 顶部状态从“方案，尚未
  实现”改为当前实施状态，并在已知限制中补充未完成项。
- [x] [DEVICE_SCREEN.md](../architecture/DEVICE_SCREEN.md) 删除“步骤 11 尚未实现”，改为
  指向 [SCREEN_LIVE.md](../architecture/SCREEN_LIVE.md)。
- [x] [AGENT_CONNECTION.md](../architecture/AGENT_CONNECTION.md) 第 7 节当前边界已过时
  （作业进程、派发、网页等已实现），按现状更新。
- [x] [WEB_CONSOLE_USAGE.md](WEB_CONSOLE_USAGE.md) 在 T1–T3 完成后更新
  页面结构、接口表和“当前边界”。
- [x] 如 T1–T4 完成，补充设备登记/配对和附件上传的操作文档。

### T9 可选改进（不阻塞收尾）

- [ ] 前端接入已有 SSE（`/api/stream`）或明确轮询为标准方案。
- [ ] 评估迁移到 Vite + TypeScript 构建，接口保持不变。
- [ ] 为系统页增加备份触发/校验等运维入口时，确认不放进网页请求内
  阻塞执行。

## T6 续做记录（2026-12-16）

已在浏览器联调中发现并修复以下问题（均已有对应前端/单元测试或手工
验证，修复后已完成最终整轮浏览器回归）：

- 360px 下底部 6 个导航按钮和作业事件长 JSON 造成横向溢出（`web/style.css`）；
- 每秒轮询重绘打断全屏中的 `#screen-frame`（`web/app.js` 增加
  `fullscreenPending` 和全屏期间跳过重绘）；
- 截图请求在实时画面启动后返回导致 canvas 被替换、第二观看者空白
  （`web/app.js` 重绘增加 `!state.screenLive` 保护）；
- CSP `img-src` 不含 `blob:` 导致 blob URL 截图被拦截（`web_server.py`）；
- favicon.ico 404（`web/index.html` 增加空 data favicon）；
- Windows 下 `CTRL_BREAK_EVENT` 对应 `SIGBREAK`，作业取消守卫未处理导致
  取消变成 `unknown/结果文件缺失`（`job_mode.py` 已处理并加测试）。

### 完成结果（2026-12-16）

1. 本地测试栈（`tmp/t6`）：下载 `scrcpy-server-v3.1`，host agent 通过
   `/api/devices/register` 登记 `192.168.0.201:5555` 与 `192.168.0.202:5555`，
   两台设备均 online，代理兼容。
2. Playwright（Edge 159 无头）完整回归通过：
   - 桌面 1280x800 与 360x740 视口下设备、添加设备向导、系统、任务、运行、
     待处理、计划（模板/设备组/定时）、作业详情、截图面板、实时画面均无
     整页横向滚动；
   - 截图按需获取、手动刷新、关闭后 4 秒内不再请求；保存 JPEG 成功；
     全屏期间轮询不破坏 `#screen-frame`，退出全屏后恢复截图；
   - 两个观看者共享一个 scrcpy 会话与一个 adb forward，首个离开后另一
     观看者继续实时解码，最后一个断开后设备端进程和转发清理；
   - 无 WebCodecs 时禁用实时按钮并提示；模拟 503 流失败显示原因并退回
     截图且恢复刷新；模拟缓存截图响应显示“当前显示上次截图”；
   - 360px 视口提交 `watch-video`，日志增量显示后取消成功；强杀代理后
     租约超时转 `unknown` 并封锁设备，在待处理页 `abandon` 后解除封锁，
     重启代理设备恢复在线；
   - 全部页面控制台/网络无 404/CSP 报错，仅模拟 503 被允许。
3. 负载/帧率/分辨率限制验证通过（见 T6 验收项）：2 台真机作业 + 3 个
   浏览器观看者 + 2 个原始流读取并发，作业均成功且日志无缺口；640px /
   8fps / 600kbps 限制裁剪验证通过后已恢复默认 1280px / 15fps / 2Mbps。
4. 真实 Android/iOS 手机浏览器人工冒烟仍待人工在真机浏览器上确认。
5. T7 多代理与排空滚动升级验收见 T7 条目；验收过程中修复：
   - `ControlDispatcher` 收到 `agent_draining` 时拒绝该尝试并保持作业
     排队、暂停向排空代理派发，代理新连接接管后恢复派发；不再误标
     `unknown` 封锁设备（`agent_server.py` 增加连接回调）；
   - 安全拒绝（如设备短时不可用）后增加 2 秒代理冷却，避免升级重连窗口
     连续生成大量 rejected 尝试；
   - 新增对应单元测试，完整测试 818 项通过。

## 剩余事项

T1–T8 已完成。剩余：

1. **T6 人工项**：真实 Android/iOS 手机浏览器冒烟（无头浏览器 360px
   模拟已完成，不等同真机浏览器；此项需人工操作手机确认）；
2. **T9 可选改进**：SSE 接入或明确轮询、Vite/TypeScript、系统页运维入口。

## 完成判定

- 功能齐全：T1–T4 完成，自动化测试通过。
- 可交付/生产可用：T5–T7 验收通过，T8 文档更新完成；仅剩真实手机浏览器
  人工冒烟和 T9 可选改进。
