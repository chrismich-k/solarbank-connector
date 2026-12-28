FROM python:3.14-slim AS builder
WORKDIR /app
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY src/ ./src/
RUN uv sync --frozen --no-dev --no-editable

FROM python:3.14-slim
WORKDIR /app
COPY --from=builder /app/.venv ./.venv
ENV PATH="/app/.venv/bin:$PATH"

# runs as an unprivileged user; all other env vars are set at runtime
# keeps the login at Anker if a volume is mounted, which takes over the owner
RUN install -d -o nobody -g nogroup /cache
ENV TMPDIR=/cache
USER nobody
CMD ["python", "-m", "solarbank_connector.main"]
