FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.9.18 /uv /usr/local/bin/uv
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev
COPY api api
COPY connectors connectors
COPY processing processing
COPY embedding embedding
COPY search search
COPY samples samples
ENV OLLAMA_URL=http://host.docker.internal:11434
CMD ["/app/.venv/bin/uvicorn","api.main:app","--host","0.0.0.0","--port","8792"]
