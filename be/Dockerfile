FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.7.8 /uv /uvx /bin/

RUN useradd -m -u 1000 appuser

WORKDIR /app

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev

COPY . .

RUN mkdir -p /app/.uploads && chown -R 1000:1000 /app /home/appuser

ENV PATH="/app/.venv/bin:$PATH"
ENV UPLOAD_DIR="/app/.uploads"
ENV FORWARDED_ALLOW_IPS=""

USER 1000

EXPOSE 8000

CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000"]
