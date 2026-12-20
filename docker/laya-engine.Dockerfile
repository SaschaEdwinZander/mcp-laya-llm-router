FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HOME=/home/laya/.cache/huggingface \
    LAYA_HOST=0.0.0.0 \
    LAYA_PORT=8000 \
    LAYA_DEVICE=cpu \
    LAYA_MODELS=multilingual \
    LAYA_DEFAULT_MODEL=multilingual \
    LAYA_MODEL=multilingual \
    LAYA_PRELOAD=1 \
    HF_HUB_OFFLINE=0

# Install CPU-only PyTorch first in its own cached layer so laya[serve] does not pull CUDA wheels
RUN pip install --no-cache-dir --default-timeout=120 --retries=5 --index-url https://download.pytorch.org/whl/cpu torch==2.16.0
RUN pip install --no-cache-dir --default-timeout=120 --retries=5 "laya[serve]==0.6.0"

RUN groupadd --system --gid 10001 laya && \
    useradd --system --uid 10001 --gid laya --create-home --home-dir /home/laya --shell /usr/sbin/nologin laya && \
    mkdir -p /home/laya/.cache/huggingface && \
    chown -R laya:laya /home/laya

WORKDIR /home/laya
USER laya

EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=60s --retries=20 \
    CMD ["python", "-c", "import json, sys, urllib.request; d = json.loads(urllib.request.urlopen('http://localhost:8000/health', timeout=5).read()); ok = isinstance(d, dict) and str(d.get('status', '')).lower() == 'ok' and ('loaded' not in d or bool(d.get('loaded'))); sys.exit(0 if ok else 1)"]

CMD ["laya-serve"]
