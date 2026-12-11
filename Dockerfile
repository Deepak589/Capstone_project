# syntax=docker/dockerfile:1
# Python services, two targets from one image base:
#   api   - FastAPI backend (docker build --target api -t filingcheck/api .)
#   embed - BGE-M3 embedding service with the model baked in (--target embed)
# Secrets come from the environment at run time (k8s Secret / .env); none are copied in.

FROM python:3.11-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never \
    PATH="/app/.venv/bin:$PATH"
COPY --from=ghcr.io/astral-sh/uv:0.12.5 /uv /usr/local/bin/uv
WORKDIR /app
# dependencies first: this layer is reused until uv.lock changes
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-install-project
COPY README.md ./
COPY filingcheck ./filingcheck
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev
RUN useradd --uid 10001 --no-create-home app

FROM base AS api
# SEC responses are cached under data/cache (k8s mounts an emptyDir here)
RUN mkdir -p /app/data && chown 10001 /app/data
USER 10001
EXPOSE 8000
# one worker: claims already run on a thread pool, and rate limits live in process memory
CMD ["uvicorn", "filingcheck.api.app:app", "--host", "0.0.0.0", "--port", "8000"]

FROM base AS embed
ENV HF_HOME=/models
# download as the app user: a chown afterwards would copy the 2 GB model into a second layer
RUN mkdir /models && chown 10001 /models
USER 10001
# the exact revision the stored chunk vectors were made with; changing it means re-embedding
ARG BGE_REVISION=5617a9f61b028005a4858fdac845db406aefb181
RUN python -c "from huggingface_hub import snapshot_download; \
snapshot_download('BAAI/bge-m3', revision='${BGE_REVISION}', \
ignore_patterns=['onnx/*', '*.onnx', 'imgs/*', '*.jpg', 'colbert_linear.pt', 'sparse_linear.pt'])" \
 && mkdir -p /models/hub/models--BAAI--bge-m3/refs \
 && echo -n "${BGE_REVISION}" > /models/hub/models--BAAI--bge-m3/refs/main
ENV HF_HUB_OFFLINE=1
EXPOSE 8001
CMD ["uvicorn", "filingcheck.api.embed_service:app", "--host", "0.0.0.0", "--port", "8001"]
