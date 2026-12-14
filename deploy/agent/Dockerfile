FROM python:3.13-slim

# scrcpy 包提供与服务端匹配的 scrcpy-server，只用于实时屏幕视频编码。
RUN apt-get update \
    && apt-get install -y --no-install-recommends android-tools-adb scrcpy ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY deploy/agent/requirements.txt /app/requirements-agent.txt
RUN pip install --no-cache-dir -r /app/requirements-agent.txt

COPY coinpilot /app/coinpilot
COPY main.py /app/main.py

ENV PYTHONUNBUFFERED=1 \
    PYTHONUTF8=1

# 运行数据（adb 密钥、断点、运行目录和事故现场）必须挂载持久卷。
RUN mkdir -p /var/lib/coinpilot
VOLUME ["/var/lib/coinpilot"]

ENTRYPOINT ["python", "-m", "coinpilot.agent"]
CMD ["--config", "/etc/coinpilot/agent.toml"]
