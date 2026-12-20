FROM python:3.13-slim

# 版本号由 `python scripts/version.py stamp` 写入 coinpilot/_build_info.py，
# 或在构建时通过 --build-arg COINPILOT_VERSION=... 注入。
ARG COINPILOT_VERSION=
ENV COINPILOT_VERSION=${COINPILOT_VERSION}

WORKDIR /app
COPY deploy/server/requirements.txt /app/requirements-core.txt
RUN pip install --no-cache-dir -r /app/requirements-core.txt

COPY coinpilot /app/coinpilot
COPY web /app/web
COPY CHANGELOG.md /app/CHANGELOG.md
COPY main.py /app/main.py

ENV PYTHONUNBUFFERED=1 \
    PYTHONUTF8=1

RUN useradd --create-home --uid 10001 coinpilot \
    && mkdir -p /data \
    && chown -R coinpilot:coinpilot /app /data
USER coinpilot

EXPOSE 8080 8765
VOLUME ["/data"]

LABEL org.opencontainers.image.title="coinpilot-server" \
      org.opencontainers.image.version="${COINPILOT_VERSION}"

ENTRYPOINT ["python", "-m", "coinpilot.control.server"]
CMD ["--db", "/data/control.db", "--log-root", "/data/logs", \
     "--host", "0.0.0.0", "--port", "8080", \
     "--agent-host", "0.0.0.0", "--agent-port", "8765"]
