FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    ROUTING_CONFIG_PATH=/config/routing.yaml \
    SKILLS_DIR=/skills \
    LAYA_ENGINE_URL=http://laya-engine:8000 \
    LAYA_ENGINE_TIMEOUT_SECONDS=10.0 \
    MCP_TRANSPORT=stdio \
    MCP_HOST=0.0.0.0 \
    MCP_PORT=8080

WORKDIR /app

COPY pyproject.toml README.md ./
COPY src ./src
COPY skills /skills

RUN pip install --no-cache-dir . && \
    groupadd --system --gid 10001 laya && \
    useradd --system --uid 10001 --gid laya --create-home --home-dir /home/laya --shell /usr/sbin/nologin laya && \
    mkdir -p /config && \
    chown -R laya:laya /app /config /skills /home/laya

USER laya

EXPOSE 8080

CMD ["laya-mcp"]
