#!/bin/sh
# CoinPilot 离线部署包首次启动脚本：
#   1. 加载 images/ 下的服务端和代理镜像（已存在则跳过）；
#   2. 生成 .env（随机管理员密码、Web 端口和数据目录）；
#   3. 准备持久化目录 <COINPILOT_DATA_DIR>/server、<COINPILOT_DATA_DIR>/agent
#      （必要时从旧命名卷迁移数据）；
#   4. 首次初始化代理令牌并生成 agent.toml；
#   5. 启动服务（数据保存在 COINPILOT_DATA_DIR 下，默认部署目录的 data/）。
# 可重复执行；已有 .env / agent.toml / 数据目录会原样保留。
set -eu

cd "$(dirname "$0")"
VERSION="__COINPILOT_VERSION__"
AGENT_NAME="${COINPILOT_AGENT_NAME:-docker-agent-1}"

if ! command -v docker >/dev/null 2>&1; then
    echo "未找到 docker，请先安装 Docker Engine 与 Compose v2。" >&2
    exit 1
fi

# 1. 加载镜像
for name in server agent; do
    image="coinpilot-$name:$VERSION"
    if docker image inspect "$image" >/dev/null 2>&1; then
        echo "镜像已存在: $image"
        continue
    fi
    tar="images/coinpilot-$name-$VERSION.tar"
    if [ ! -f "$tar" ]; then
        echo "缺少镜像包 $tar，且本机没有镜像 $image。" >&2
        exit 1
    fi
    echo "加载镜像: $tar"
    docker load -i "$tar"
done

set_env() {
    key="$1"
    value="$2"
    tmp=".env.tmp.$$"
    awk -v k="$key" -v v="$value" '
        BEGIN { done = 0 }
        index($0, k "=") == 1 { print k "=" v; done = 1; next }
        { print }
        END { if (!done) print k "=" v }
    ' .env > "$tmp"
    mv "$tmp" .env
}

get_env() {
    key="$1"
    awk -v k="$key" 'index($0, k "=") == 1 { sub("^[^=]*=", ""); print; exit }' .env
}

GENERATED_PASSWORD=""
# 2. 生成 .env（数据目录可在部署前预先写入 .env 或 .env.example）
if [ ! -f .env ]; then
    cp .env.example .env
    GENERATED_PASSWORD="$(head -c 32 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | cut -c1-20)"
    set_env COINPILOT_ADMIN_PASSWORD "$GENERATED_PASSWORD"
    chmod 600 .env
else
    set_env COINPILOT_VERSION "$VERSION"
fi
DATA_DIR="$(get_env COINPILOT_DATA_DIR)"
[ -n "$DATA_DIR" ] || { DATA_DIR="./data"; set_env COINPILOT_DATA_DIR "$DATA_DIR"; }
# 去掉结尾斜杠；相对路径相对部署目录（与 docker compose 的解析方式一致），
# 同时兼容 Linux 绝对路径和 Windows 盘符路径。
DATA_DIR="${DATA_DIR%/}"
case "$DATA_DIR" in
    /*|[A-Za-z]:/*|[A-Za-z]:\\*) ;;
    *) DATA_DIR="$(pwd)/${DATA_DIR#./}" ;;
esac
SERVER_DIR="$DATA_DIR/server"
AGENT_DIR="$DATA_DIR/agent"

host_dir() {
    if command -v cygpath >/dev/null 2>&1; then
        cygpath -w "$1"
    else
        printf '%s' "$1"
    fi
}

# 旧版本使用 Docker 命名卷；目标目录为空且旧卷存在时把数据复制过来。
migrate_volume_to_dir() {
    vol="$1"
    dir="$2"
    owner="$3"
    if [ -n "$(ls -A "$dir" 2>/dev/null || true)" ]; then
        return 0
    fi
    if ! docker volume inspect "$vol" >/dev/null 2>&1; then
        return 0
    fi
    echo "检测到旧数据卷 $vol，复制到本地目录 $dir ..."
    docker run --rm --user root --entrypoint sh \
        -v "$vol":/from:ro -v "$(host_dir "$dir")":/to \
        "coinpilot-server:$VERSION" -c "cp -a /from/. /to/ && chown -R $owner /to"
}

# 3. 准备持久化目录
mkdir -p "$SERVER_DIR" "$AGENT_DIR"
migrate_volume_to_dir coinpilot-data "$SERVER_DIR" 10001:10001
migrate_volume_to_dir deploy_coinpilot-data "$SERVER_DIR" 10001:10001
migrate_volume_to_dir agent-data "$AGENT_DIR" 0:0
migrate_volume_to_dir deploy_agent-data "$AGENT_DIR" 0:0
# 服务端容器以 uid 10001 运行，确保数据目录可写（已有数据也修正属主）。
docker run --rm --user root --entrypoint sh \
    -v "$(host_dir "$SERVER_DIR")":/data \
    "coinpilot-server:$VERSION" -c "chown -R 10001:10001 /data"

# 4. 首次创建代理并生成 agent.toml；已有同名代理（例如从旧数据迁移）时轮换令牌
USER_COUNT=0
if [ ! -f agent.toml ]; then
    echo "初始化代理令牌..."
    output="$(
        docker compose run --rm --no-deps \
            -e COINPILOT_INIT_AGENT_NAME="$AGENT_NAME" \
            --entrypoint python server -c "
import os
from coinpilot.control.store import ControlStore
name = os.environ.get('COINPILOT_INIT_AGENT_NAME') or 'docker-agent-1'
with ControlStore('/data/control.db') as store:
    existing = [a for a in store.list_agents() if a['name'] == name]
    if existing:
        agent, token = store.rotate_agent_token(existing[0]['id'])
    else:
        agent, token = store.create_agent_with_token(name)
    user_count = store.user_count()
    store.checkpoint()
print('AGENT_ID=' + agent['id'])
print('AGENT_TOKEN=' + token)
print('USER_COUNT=' + str(user_count))
"
    )"
    AGENT_ID="$(printf '%s\n' "$output" | sed -n 's/^AGENT_ID=//p' | tail -n 1)"
    AGENT_TOKEN="$(printf '%s\n' "$output" | sed -n 's/^AGENT_TOKEN=//p' | tail -n 1)"
    USER_COUNT="$(printf '%s\n' "$output" | sed -n 's/^USER_COUNT=//p' | tail -n 1)"
    if [ -z "$AGENT_ID" ] || [ -z "$AGENT_TOKEN" ]; then
        echo "创建代理失败，命令输出：" >&2
        printf '%s\n' "$output" >&2
        exit 1
    fi
    sed "s|^id = \"[^\"]*\"\$|id = \"$AGENT_ID\"|" agent.docker.toml > agent.toml
    set_env COINPILOT_AGENT_TOKEN "$AGENT_TOKEN"
    chmod 600 .env agent.toml
    echo "已创建代理 $AGENT_NAME (agent_id=$AGENT_ID)，令牌写入 .env。"
fi

# 5. 启动
docker compose up -d
echo
echo "CoinPilot $VERSION 已启动。"
echo "Web 控制台: http://127.0.0.1:$(get_env COINPILOT_WEB_PORT)"
if [ -n "$GENERATED_PASSWORD" ]; then
    if [ "${USER_COUNT:-0}" -gt 0 ]; then
        echo "数据库已有登录用户（可能来自旧部署迁移），请使用原管理员账号密码登录；.env 中新生成的密码不会覆盖已有用户。"
    else
        echo "管理员账号: $(get_env COINPILOT_ADMIN_USER)"
        echo "管理员密码: $GENERATED_PASSWORD  （已写入 .env，请妥善保存）"
    fi
fi
echo "数据目录: $SERVER_DIR -> /data，$AGENT_DIR -> /var/lib/coinpilot（升级/重建容器保留）。"
