# Docker 部署说明

> 当前处于**本机开发模式**：日常用 `python scripts/dev.py all` 在宿主机
> 直接运行，不需要 Docker。`deploy/` 下的镜像和 Compose 文件保留给正式
> 部署，届时按下面的步骤执行即可。开发模式说明见
> `docs/WEB_CONSOLE_USAGE.md` §1 和 `docs/DEPLOYMENT_UPGRADE.md` §6。

## 1. 首次初始化

在 `deploy/` 目录执行（先在仓库根目录运行 `python scripts/version.py stamp`，
把当前版本号写入 `coinpilot/_build_info.py` 供镜像使用；也可以在
`deploy/.env` 里设置 `COINPILOT_VERSION=...`）：

```text
docker compose build
docker compose run --rm --entrypoint python server \
    -m coinpilot.control.agent_admin --db /data/control.db \
    create-agent --name docker-agent-1
```

在 Git Bash（MSYS）中执行时，先设置 `export MSYS_NO_PATHCONV=1`，避免
把容器内路径 `/data/control.db` 自动改写成 Windows 路径。PowerShell 和
cmd 不需要该设置。

记下输出中的一次性代理令牌和 `agent_id`：

1. 复制 `agent/agent.docker.toml` 为 `deploy/agent.toml`；
2. 填写 `[agent].id`；模板中的 `allow_insecure = true` 只用于 Compose
   内部私有网络，多机部署请按下一节启用 TLS；
3. 设置环境变量后启动：

```text
export COINPILOT_ADMIN_USER=admin
export COINPILOT_ADMIN_PASSWORD=请改为强密码
export COINPILOT_AGENT_TOKEN=一次性令牌
docker compose up -d
```

打开 `http://127.0.0.1:8080`，使用管理员账号登录。默认只把 Web 端口绑定到
本机回环地址；对外入口请使用下一节的 HTTPS 叠加文件。

## 2. HTTPS 与代理 TLS

`docker-compose.tls.yml` 增加 nginx 反向代理，并为代理连接启用 TLS：

- Web：nginx 7443/443 终止 TLS 后代理到 `server:8080`；
- 代理连接：`server:8765` 只在 Compose 内部网络，控制面使用
  `--agent-tls-cert/--agent-tls-key` 提供 TLS，不再向宿主机暴露 8765；
- 代理配置 `[control]` 增加 `ca_file = "/etc/coinpilot/tls/agent.crt"`，
  `control.port = 8765`，并删除 `allow_insecure = true`（`ca_file` 存在时也会
  优先使用 TLS）；非本机地址默认必须启用 TLS。

准备 `deploy/tls/` 下的证书文件：

- `web.crt` / `web.key`：浏览器访问的证书，可由受信任 CA 签发；
- `agent.crt` / `agent.key`：代理连接证书，需包含代理访问控制面时使用的
  主机名或 IP（`server` 是 Compose 服务名，自签证书需包含该 SAN）。

```text
docker compose -f docker-compose.yml -f docker-compose.tls.yml up -d --build
```

浏览器访问 `https://主机:${COINPILOT_HTTPS_PORT:-8443}`；会话 Cookie 带
`Secure` 标记。实时日志 SSE、实时屏幕 NDJSON 流已关闭代理缓冲。

## 3. USB 设备（仅 Linux 宿主机）

```text
docker compose -f docker-compose.yml -f docker-compose.usb.yml up -d
```

代理容器以 root 运行以便访问 `/dev/bus/usb`；只把需要注入手机的 USB 总线
传入容器。手机重新插拔后容器若看不到新设备，执行
`docker compose restart agent`。Windows 和 macOS 的 Docker Desktop 不能直接
传入 USB，请把代理直接装在宿主机上，控制面仍放在 Docker 中。

## 4. 代理镜像内容

代理镜像基于 `python:3.13-slim`，通过 Debian `adb` 包提供 adb，并按
`--build-arg SCRCPY_VERSION=3.1`（默认 3.1）从官方发布下载
`scrcpy-server` 到 `/usr/local/share/scrcpy/scrcpy-server`；镜像同时设置
`SCRCPY_VERSION` 环境变量供代理识别服务端版本。也可以通过代理配置的
`scrcpy_server_path` 和 `scrcpy_version` 覆盖。找不到或版本不匹配时设备
截图仍然可用，网页实时画面退回截图并说明原因。

`/var/lib/coinpilot` 持久卷保存 adb 密钥（`/var/lib/coinpilot/.android`，
镜像设置 `HOME=/var/lib/coinpilot`）、设备断点、作业运行目录、日志暂存和
事故现场；重建或升级容器必须继续挂载同一个卷，避免手机重新授权。

## 5. 升级与备份

升级前先备份数据库，然后替换镜像并启动新版本；详见
`docs/DEPLOYMENT_UPGRADE.md`。在线备份命令（Git Bash 同样先设置 `MSYS_NO_PATHCONV=1`）：

```text
docker compose run --rm --entrypoint python server \
    -m coinpilot.control.backup backup /data/control.db /data/manual-backup.db
```
