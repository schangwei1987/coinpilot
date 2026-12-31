# 部署、升级和保留策略

第十二步完成可部署收尾：构建标识、数据库迁移前备份、代理版本兼容、
代理排空、历史数据清理和容器运行约定。

当前日常开发在本机直接运行（`python scripts/dev.py`），Docker Compose
保留给正式部署；两者关系见 §6。

## 1. 版本和构建标识

版本号格式为 `YYYYMMDD.NN-<短提交号>`（例如 `20261220.01-7f326cc`）：

- `YYYYMMDD`：提交日期（Asia/Shanghai）；
- `NN`：当天第几次发布，从 `01` 开始，按当天提交数递增；
- 短提交号：7 位 git commit 号，用于追溯来源；
- 本地有未提交改动时附加 `-dirty`。

`coinpilot/version.py` 按以下优先级解析当前版本：环境变量
`COINPILOT_VERSION` → 构建时生成的 `coinpilot/_build_info.py`（由
`python scripts/version.py stamp` 写入，文件不入库）→ 运行时 git 信息 →
兜底 `00000000.00-unknown`。`API_VERSION` 是 HTTP 接口主版本，与产品版本
独立。`python main.py --version` 和 `python -m coinpilot.agent --version`
输出当前版本号；自动更新比较只看日期和当日序号（`version_key`），提交号
不参与比较。

Docker 构建前先执行 `python scripts/version.py stamp`（或通过
`--build-arg COINPILOT_VERSION=...` 注入），镜像内会带上版本号。
`CHANGELOG.md` 位于仓库根目录，按天记录面向用户的更新，控制面通过
`GET /api/about` 提供给 Web 控制台「关于本站」页面；提交时用
`python scripts/changelog.py add "描述"` 追加条目，有新能力提升时才需要
更新。

控制面每个响应都带 `X-Coinpilot-Build` 和 `X-Coinpilot-API`。首页模板中
的 `__BUILD_ID__` 在服务端替换为当前构建号，`app.js`、`style.css` 使用
`?v=<构建号>` 引用，首页和资源都设置为不缓存。

网页首次加载时从 `<meta name="coinpilot-build">` 获得当前页面版本。之后
任何接口响应发现服务端构建号变化，会显示“控制台有新版本”：
- 没有正在编辑的表单、模板/设备组/定时编辑器或实时屏幕时，2 秒内保存
  页面状态并自动刷新；
- 正在输入或编辑时只显示提示，用户点击“立即刷新”才切换；
- 刷新前把当前页面、运行筛选、计划子页、任务选择和目标设备写入
  sessionStorage，重新登录/刷新后恢复页面。

接口保持向后兼容一个发布版本；旧页面在刷新前发出的请求仍由当前服务端
处理，遇到不兼容变化由构建提示要求刷新。

## 2. 数据库迁移和备份

启动控制面前先检查数据库的 `schema_migrations` 版本。存在待执行迁移时，
先把当前数据库在线备份到：

```text
<数据库目录>/backups/<数据库名>-before-v<目标版本>-<时间>.db
```

备份完成后才打开 `ControlStore` 应用迁移。新数据库或已是最新版本不备份。

迁移遵循“扩展后收缩”：

- 一次发布只新增表、列、索引或放宽约束，不立即删除旧字段；
- 服务端先兼容新旧结构，再升级代理，下一版本才清理旧字段；
- 手工恢复备份前停止控制面，使用：

  ```text
  python -m coinpilot.control.backup backup <数据库> <备份文件>
  python -m coinpilot.control.backup restore <备份文件> <目标数据库>
  ```

  恢复会删除目标旁的 `-wal`、`-shm`，不能对正在运行的控制面执行。

## 3. 代理版本和任务目录兼容

代理握手和心跳上报能力，包括：

```json
{
  "inventory": true,
  "pair": true,
  "jobs": true,
  "logs": true,
  "screenshot": true,
  "screen": true,
  "catalog_version": "<代理内置任务目录摘要>"
}
```

控制面派发新作业前检查代理能力：

- 必须支持 `jobs`；
- 代理的 `catalog_version` 必须等于当前控制面任务目录摘要；
- 不兼容代理仍可以连接、上报设备、查看截图或完成已分配作业，但
  `ControlDispatcher` 不再向它派发新作业；
- 已分配/运行的尝试继续走租约续期、日志和结果回报，不因控制面升级中断；
- 设备接口返回 `agent_upgrade_required`，设备卡片显示“代理需升级”；
- `GET /api/agents` 返回代理版本、协议版本、状态、能力、是否兼容及原因，
  不返回令牌摘要。

代理协议接受当前版本和上一个协议版本，更旧的协议在握手时返回
`protocol_mismatch`。

## 4. 代理排空

代理收到 SIGINT/SIGTERM 后进入排空：

1. 不再接收新作业，`screen_start` 等查看服务停止，新 `job_start` 返回
   `agent_draining`；
2. 等待当前设备作业完成，最多 `--drain-timeout` 秒（默认 300）；
3. 排空期间保持控制面连接，运行中作业的续租、日志续传和结果上报继续工作；
4. 超时后取消剩余作业并清理进程，然后退出。

控制面收到 `agent_draining` 时把这次执行尝试记为 `rejected`、作业保持
`queued`，并暂停向该代理继续派发新作业（不会标记结果未知或封锁设备）；
代理完成排空退出、新代理建立连接后恢复派发。其他安全拒绝（如
`device_unavailable`、`device_identity_mismatch` 等）后代理会短暂冷却约
2 秒，避免设备掉线或代理重连窗口内连续生成大量拒绝尝试。

控制面升级不需要代理立即退出：旧代理继续完成已开始的作业，新作业因
目录版本不匹配不会派给它。需要升级代理时，向代理进程发停止信号等它排空，
再替换镜像或程序。已用两台真机和 Docker 代理完成该流程的真机演练。

## 5. 历史数据保留

`RetentionManager` 随控制面启动，默认每 3600 秒执行一次：

- 日志和事故相关的保留期：`--retention-days`，默认 14 天；
- 事件记录保留期：`--events-retention-days`，默认 90 天；
- 只删除作业已进入终态且完成时间早于截止时间的尝试日志目录；
- `queued`、`leased`、`running`、`unknown` 作业的日志永远不清理；
- 与排队、运行、未知结果作业关联的事件不清理；
- 日志目录删除前校验路径位于配置的日志根目录内。

日志保留基于作业的执行尝试目录（`log_store`）和主库事件表。失败附件由代理
在作业结束后上传到同一执行尝试目录（`<log_root>/<agent_key>/<attempt_key>/
attachments/`），主库 `attachments` 表记录归属、路径、大小、摘要和接收
时间；确认上传后代理清理本地现场文件。保留清理同时删除过期终态尝试的
附件文件和记录，排队、运行和结果未知作业不受影响。

## 6. 运行方式：本机开发与 Docker 部署

开发阶段在本机直接运行，Docker 只用于正式部署。两条路径使用同一份代码和
同一套入口（`coinpilot.control.server` / `coinpilot.agent`），差别只在
依赖、路径和进程管理：

| | 本机开发 | Docker 部署 |
| --- | --- | --- |
| 启动 | `python scripts/dev.py all` | `docker compose up -d --build` |
| 配置 | 根目录 `.env` + `data/agent.toml` | `deploy/.env` + `deploy/agent.toml` |
| 数据 | 仓库内 `data/` | `COINPILOT_DATA_DIR` 下 `server` / `agent` 本地目录（默认 `deploy/data/`） |
| adb | `.venv` 内 adbutils 自带 | 镜像内 Debian `adb` 包 |
| 代码生效 | 重启脚本 | 重建镜像 |
| TLS / 反向代理 | 不需要（回环地址明文） | `docker-compose.tls.yml` |

本机开发说明见 [WEB_CONSOLE_USAGE.md](../web/WEB_CONSOLE_USAGE.md) §1；`setup`
可重复执行，负责初始化用户、轮换失效的代理令牌、生成代理配置，并可在
数据库迁移前自动备份。

## 7. 容器约定

- 服务端镜像包含接口、调度、迁移入口和前端，使用非 root 用户
  `coinpilot` 运行；`/data` 保存数据库、日志和备份。
- 代理镜像包含 adb、scrcpy 和任务执行依赖；镜像将 `HOME` 指向
  `/var/lib/coinpilot`，因此 adb 密钥保存在持久目录
  `/var/lib/coinpilot/.android`，与设备断点、运行目录、日志暂存和事故现场
  一起随本地目录保留。
- 镜像不包含运行数据和密钥；重建容器沿用同一本地目录，因此 adb 授权不因重建失效。
- 代理使用 USB 时按宿主机条件传入设备权限；通过无线 adb 时不需要 USB。
- Compose 中服务端和代理使用绑定挂载的本地目录：`${COINPILOT_DATA_DIR}/server`
  （服务端 `/data`：数据库、日志、迁移前备份）和 `${COINPILOT_DATA_DIR}/agent`
  （代理 `/var/lib/coinpilot`：adb 密钥、设备断点、运行目录、事故现场）。
  `COINPILOT_DATA_DIR` 在 `.env` 中配置，默认部署目录下的 `data/`，可改为
  绝对路径（如独立数据盘）；升级镜像或重建容器都沿用同一份数据，备份时直接
  复制该目录。`server` 子目录属主需为容器内 uid 10001；
- 代理镜像默认安装 `rapidocr_onnxruntime`（河马福利中心 OCR 兜底）；服务端镜像
  不需要 OCR，使用 `deploy/server/requirements.txt`；
- 离线交付用 `python scripts/package_deploy.py` 生成带版本号镜像标签的
  `dist/coinpilot-deploy-<版本>.tar.gz`，目标机解压后执行 `sh install.sh`；
- 基础 Compose 只把 Web 绑定到 `127.0.0.1:8080`，代理连接端口 8765 只在容器网络内使用，不映射到宿主机。
- 对外部署叠加 `deploy/docker-compose.tls.yml`：nginx 终止浏览器 HTTPS，
  控制面使用 `--agent-tls-cert/--agent-tls-key` 和 `--secure-cookies`，
  代理通过 `control.ca_file` 校验控制面证书。
- Linux USB 设备使用 `deploy/docker-compose.usb.yml` 传入 `/dev/bus/usb`；
  Docker Desktop 宿主机需要把代理直接运行在宿主机上。详细步骤见
  `deploy/README.md`。

## 8. 升级步骤

1. 停止接收新作业或进入维护窗口；控制面保留当前进程直到当前请求结束。
2. 备份数据库；停止控制面进程。
3. 替换服务端镜像并启动新版本，观察迁移前备份日志和启动日志。
4. 新控制面启动后先等待 `startup_grace` 让代理重连和续租，再恢复派发。
5. 检查 `/api/agents` 和页面设备卡片的“代理需升级”标记；旧代理不接新任务。
6. 对需要升级的代理发送 SIGTERM，等待 `--drain-timeout` 内当前作业完成，
   替换代理镜像后重新连接。
7. 观察日志和事件，确认新版本构建号已更新，旧页面自动刷新或提示刷新。
8. 下一发布版本再执行数据库收缩和旧数据清理，不在本次升级中删除兼容字段。

## 9. 验证范围和当前边界

自动化测试覆盖：

- 构建号注入首页、响应头和会话信息；
- 数据库待迁移时生成备份，已最新时不重复备份；
- 过期终态日志和事件清理，运行中、未知和未过期数据保留；
- 不兼容代理不会被派发新作业，兼容判断和升级原因接口；
- 代理排空拒绝新作业、已运行作业继续完成；
- 旧页面/刷新状态恢复使用相同接口和会话；
- 设备登记/配对/改地址/暂停派发、系统页汇总、失败附件上传下载和保留清理。

当前没有在真实 Docker 构建环境运行镜像，也没有做多版本容器滚动升级的
真机验证；多控制面高可用仍不在本期范围。验收项见
[WEB_CONSOLE_TASKS.md](../web/WEB_CONSOLE_TASKS.md)。
