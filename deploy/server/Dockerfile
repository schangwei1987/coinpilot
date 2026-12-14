FROM python:3.13-slim

WORKDIR /app
COPY deploy/agent/requirements.txt /app/requirements-core.txt
RUN pip install --no-cache-dir -r /app/requirements-core.txt

COPY coinpilot /app/coinpilot
COPY web /app/web
COPY main.py /app/main.py

ENV PYTHONUNBUFFERED=1 \
    PYTHONUTF8=1

RUN useradd --create-home --uid 10001 coinpilot \
    && mkdir -p /data \
    && chown -R coinpilot:coinpilot /app /data
USER coinpilot

EXPOSE 8080 8765
VOLUME ["/data"]

ENTRYPOINT ["python", "-m", "coinpilot.control.server"]
CMD ["--db", "/data/control.db", "--log-root", "/data/logs", \
     "--host", "0.0.0.0", "--port", "8080", \
     "--agent-host", "0.0.0.0", "--agent-port", "8765"]
