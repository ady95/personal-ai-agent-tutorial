FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.8 /uv /uvx /bin/
WORKDIR /app
ENV UV_LINK_MODE=copy UV_CACHE_DIR=/tmp/uv PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PATH=/app/.venv/bin:$PATH TZ=Asia/Seoul
RUN apt-get update && apt-get install -y --no-install-recommends tzdata && rm -rf /var/lib/apt/lists/*
# 자주 바뀌지 않는 것을 먼저 넣어, 코드만 고쳤을 때 다시 받지 않게 한다.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project && uv pip install --python .venv/bin/python "mcp-server-time==2026.12.25"
COPY agent agent
COPY servers servers
COPY skills skills
COPY data/sample data/sample
COPY policy.json models.json prices.json ./
COPY mcp.compose.json mcp.json
RUN useradd --uid 1000 agent && mkdir -p data && chown agent data
USER agent
CMD ["python", "-m", "agent.worker"]
