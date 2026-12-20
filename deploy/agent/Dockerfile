FROM python:3.13-slim

ARG SCRCPY_VERSION=3.1
# 版本号由 `python scripts/version.py stamp` 写入 coinpilot/_build_info.py，
# 或在构建时通过 --build-arg COINPILOT_VERSION=... 注入。
ARG COINPILOT_VERSION=
ENV COINPILOT_VERSION=${COINPILOT_VERSION}

# Debian 提供 adb；scrcpy-server 按固定版本从官方发布下载，只用于实时屏幕视频编码。
# libgl1 / libglib2.0-0 / libgomp1 供 OCR 依赖（opencv、onnxruntime）加载动态库。
RUN apt-get update \
    && apt-get install -y --no-install-recommends adb ca-certificates curl \
       libgl1 libglib2.0-0 libgomp1 \
    && mkdir -p /usr/local/share/scrcpy \
    && curl -fsSL -o /tmp/scrcpy-server.jar \
       "https://github.com/Genymobile/scrcpy/releases/download/v${SCRCPY_VERSION}/scrcpy-server-v${SCRCPY_VERSION}" \
    && python -c "import zipfile; from pathlib import Path; src=Path('/tmp/scrcpy-server.jar'); dst=Path('/usr/local/share/scrcpy/scrcpy-server'); dst.write_bytes(zipfile.ZipFile(src).read('classes.dex') if zipfile.is_zipfile(src) else src.read_bytes())" \
    && rm -f /tmp/scrcpy-server.jar \
    && chmod 644 /usr/local/share/scrcpy/scrcpy-server \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY deploy/agent/requirements.txt /app/requirements-agent.txt
RUN pip install --no-cache-dir -r /app/requirements-agent.txt \
    && python -c "import cv2, onnxruntime, rapidocr_onnxruntime"

COPY coinpilot /app/coinpilot
COPY main.py /app/main.py

ENV PYTHONUNBUFFERED=1 \
    PYTHONUTF8=1 \
    SCRCPY_VERSION=${SCRCPY_VERSION} \
    HOME=/var/lib/coinpilot

# 运行数据（adb 密钥、断点、运行目录和事故现场）必须挂载持久卷。
# HOME 指向持久卷，adb 密钥保存在 /var/lib/coinpilot/.android。
RUN mkdir -p /var/lib/coinpilot/.android
VOLUME ["/var/lib/coinpilot"]

LABEL org.opencontainers.image.title="coinpilot-agent" \
      org.opencontainers.image.version="${COINPILOT_VERSION}"

ENTRYPOINT ["python", "-m", "coinpilot.agent"]
CMD ["--config", "/etc/coinpilot/agent.toml"]
