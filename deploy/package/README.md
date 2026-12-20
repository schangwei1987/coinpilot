# CoinPilot 部署包 __COINPILOT_VERSION__

离线部署包：包含服务端和代理两个 Docker 镜像及 Compose 配置，目标机器无需源码、
无需联网构建。代理镜像已包含 adb、scrcpy 与河马福利中心 OCR 兜底依赖
（`rapidocr_onnxruntime`，离线随镜像分发）。

## 包内容

| 路径 | 说明 |
| --- | --- |
| `images/coinpilot-server-__COINPILOT_VERSION__.tar` | 控制面镜像 `coinpilot-server:__COINPILOT_VERSION__` |
| `images/coinpilot-agent-__COINPILOT_VERSION__.tar` | 代理镜像 `coinpilot-agent:__COINPILOT_VERSION__` |
| `images/SHA256SUMS` | 镜像包校验和 |
| `docker-compose.yml` | 基础编排，固定镜像版本和持久化卷名 |
| `docker-compose.tls.yml` | HTTPS 反向代理叠加文件 |
| `docker-compose.usb.yml` | Linux 宿主机 USB 设备传入叠加文件 |
| `nginx/coinpilot.conf` | TLS 反向代理配置 |
| `agent.docker.toml` | 代理配置模板 |
| `.env.example` | 环境变量模板 |
| `install.sh` | 首次启动脚本（加载镜像、准备数据目录、生成 `.env` 和 `agent.toml`、启动） |

## 前置条件

- Linux 宿主机，Docker Engine + Compose v2（`docker compose version` 可用）；
- 代理使用 USB 直连手机时需要 Linux 宿主机（叠加 `docker-compose.usb.yml`）；
  Windows / macOS 的 Docker Desktop 不能传入 USB，可只在本机部署控制面，
  代理直接运行在宿主机或另一台 Linux 机器（通过多机 TLS 连接）。

## 首次启动

```sh
tar -xzf coinpilot-deploy-__COINPILOT_VERSION__.tar.gz
cd coinpilot-deploy-__COINPILOT_VERSION__
sh install.sh
```

`install.sh` 会：

1. 执行 `docker load` 加载两个版本化镜像（本机已有同版本镜像则跳过）；
2. 生成 `.env`，写入随机管理员密码（权限 600）；数据根目录取
   `COINPILOT_DATA_DIR`（默认 `./data`）；
3. 创建 `<COINPILOT_DATA_DIR>/server`、`<COINPILOT_DATA_DIR>/agent` 并修正
   服务端目录属主（必要时从旧版命名卷迁移数据）；
4. 在 `<COINPILOT_DATA_DIR>/server/control.db` 中创建代理 `docker-agent-1`，
   把令牌写入 `.env`，并根据 `agent.docker.toml` 生成填好 `agent_id` 的
   `agent.toml`；
5. 执行 `docker compose up -d` 启动。

脚本可重复执行，已有的 `.env`、`agent.toml`、数据目录都会保留。

启动后访问 `http://127.0.0.1:8080`，使用 `.env` 中的管理员账号登录。
默认只监听本机回环地址；局域网直接访问可在 `.env` 设置
`COINPILOT_WEB_BIND=0.0.0.0`（并可用 `COINPILOT_WEB_PORT` 改端口）；对外访问
请叠加 TLS 文件（见下文）。容器时区由 `.env` 的 `TZ` 控制，默认 `Asia/Shanghai`。

## 数据持久化

运行数据全部保存在**本地目录**（Compose 绑定挂载），删除/重建容器、
升级镜像都不会丢失。数据根目录由 `.env` 的 `COINPILOT_DATA_DIR` 指定：

- 默认 `./data`，即部署目录下的 `data/`；
- 可写绝对路径把数据放到独立数据盘，例如
  `COINPILOT_DATA_DIR=/srv/coinpilot/data`。可以在首次运行 `install.sh` 之前
  先把 `.env` 从 `.env.example` 复制出来并改好这一项，`install.sh` 会按它
  创建目录并修正属主，不会覆盖已有 `.env`；
- 数据目录不要放在临时挂载或会被清理的位置。

| 本地目录 | 容器路径 | 内容 |
| --- | --- | --- |
| `$COINPILOT_DATA_DIR/server` | 服务端 `/data` | `control.db` 数据库、`logs/` 日志与附件、迁移前备份 `backups/` |
| `$COINPILOT_DATA_DIR/agent` | 代理 `/var/lib/coinpilot` | adb 密钥（`.android/`）、设备断点 `device-state/`、作业运行目录 `attempts/`、事故现场 `incidents/` |

注意事项：

- 不要删除数据目录；`docker compose down`、`docker compose up -d --force-recreate`
  都不会影响数据；
- `<数据目录>/server` 的属主需为 uid 10001（容器内 `coinpilot` 用户），
  `install.sh` 会自动执行 `chown`；手工创建目录或从别处复制数据后需执行
  `sudo chown -R 10001:10001 <数据目录>/server`，否则服务端无法写入数据库和日志；
- adb 授权保存在 `agent/.android/` 中，重建/升级代理容器不需要重新授权手机；
- 如果目标机此前用旧版命名卷部署过（`coinpilot-data` / `agent-data` 或
  `deploy_coinpilot-data` / `deploy_agent-data`），`install.sh` 会在对应本地目录
  为空时自动把旧卷数据复制过来，已有数据则不会覆盖；
- 数据库迁移前控制面会自动备份到 `server/backups/`；
- 备份数据库（Git Bash 先执行 `export MSYS_NO_PATHCONV=1`）：

```sh
docker compose run --rm --no-deps --entrypoint python server \
    -m coinpilot.control.backup backup /data/control.db /data/manual-backup.db
docker compose cp server:/data/manual-backup.db ./manual-backup.db
```

- 恢复备份前先 `docker compose stop server agent`，再执行
  `docker compose run --rm --no-deps --entrypoint python server -m coinpilot.control.backup restore /data/manual-backup.db /data/control.db`，
  最后 `docker compose up -d`；
- 整目录备份：停止服务后直接复制/打包 `COINPILOT_DATA_DIR` 目录即可
  （`docker compose stop && tar czf coinpilot-data-$(date +%F).tgz -C "${COINPILOT_DATA_DIR:-./data}" .`），
  恢复时解压回同一目录并确认 `server` 子目录属主为 10001。

## 升级

1. 解压新版本部署包到新目录（例如 `coinpilot-deploy-<新版本>`）；
2. 把旧目录的 `.env`、`agent.toml` 复制到新目录。`.env` 中的
   `COINPILOT_DATA_DIR` 保持不变即可继续使用原有数据；若数据在旧部署目录下
   且新目录换了位置，把整个数据目录复制到新位置并同步修改
   `COINPILOT_DATA_DIR`；
3. 在新目录执行 `sh install.sh`（会加载新版本镜像并按 `COINPILOT_DATA_DIR`
   挂载数据；新版本首次启动会自动做数据库迁移前备份）。

也可以直接在原目录替换部署文件（保留 `.env`、`agent.toml`、`data/`）后执行
`sh install.sh`。旧版本镜像仍保留在本机，可回退：修改 `.env` 的
`COINPILOT_VERSION` 和 `docker-compose.yml` 中的镜像标签后重新
`docker compose up -d` 即可。

## HTTPS 与多机部署

准备 `tls/` 证书：

- `tls/web.crt` / `tls/web.key`：浏览器访问的证书；
- `tls/agent.crt` / `tls/agent.key`：控制面与代理连接证书，自签时需包含
  代理访问的主机名或 IP（Compose 内部服务名为 `server`）。

按 `agent.docker.toml` 中的注释修改 `agent.toml` 的 `[control]` 段：删除
`allow_insecure = true`，改为 `ca_file = "/etc/coinpilot/tls/agent.crt"`。
然后启动：

```sh
docker compose -f docker-compose.yml -f docker-compose.tls.yml up -d
```

浏览器访问 `https://<主机>:8443`（端口由 `.env` 的 `COINPILOT_HTTPS_PORT` 控制）。
多机部署时，控制面使用 TLS 配置并通过防火墙开放 8765 给代理机器，代理机器
只需运行代理容器并指向控制面地址。

## USB 设备（仅 Linux 宿主机）

```sh
docker compose -f docker-compose.yml -f docker-compose.usb.yml up -d
```

手机重新插拔后如容器看不到设备，执行 `docker compose restart agent`。
代理容器以 root 运行并传入 `/dev/bus/usb`；也可以使用无线 adb，此时不需要
叠加 USB 文件。

## 校验

```sh
cd images && sha256sum -c SHA256SUMS
```
