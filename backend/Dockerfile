# syntax=docker/dockerfile:1.7
#
# Backend image used by the API, Celery worker, Celery Beat and migration job.
# Dependencies are installed from the committed uv.lock; the runtime image is
# non-root, contains no build tools and can run with a read-only root filesystem
# (writable paths are mounted explicitly by Compose).

FROM ghcr.io/astral-sh/uv:0.13.9@sha256:d3b601f0c7b118bc1753febf7c41cc80981df678445e0254284eecf84db79a7d AS uv

FROM python:3.13-slim-bookworm@sha256:e7eb637a371cde6969075753238611dfda78dc9eeea4b5790708ebf4f1addee7 AS builder

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

COPY --from=uv /uv /uvx /bin/

WORKDIR /app

# Install locked runtime dependencies (including the optional S3 extra so the
# same image supports LOG_STORAGE_BACKEND=s3). The project has no build step;
# application code is copied separately and imported via PYTHONPATH.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --extra s3 --no-install-project

COPY app ./app
COPY alembic ./alembic
COPY alembic.ini ./

FROM python:3.13-slim-bookworm@sha256:e7eb637a371cde6969075753238611dfda78dc9eeea4b5790708ebf4f1addee7 AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    PATH="/app/.venv/bin:$PATH" \
    HOME=/tmp

# The runtime never installs packages; drop pip and its bundled dependencies
# so the final image has no package installer and no stale vendored libraries.
RUN python -m pip uninstall --yes pip \
    && rm -rf /usr/local/lib/python3.13/site-packages/pip \
       /usr/local/lib/python3.13/site-packages/pip-*.dist-info \
    && rm -f /usr/local/bin/pip /usr/local/bin/pip3 /usr/local/bin/pip3.13 \
    && groupadd --gid 10001 cifi \
    && useradd --uid 10001 --gid 10001 --no-create-home --home-dir /tmp \
       --shell /usr/sbin/nologin cifi \
    && mkdir -p /var/lib/cifi/logs \
    && chown -R 10001:10001 /var/lib/cifi

WORKDIR /app

COPY --from=builder /app/.venv /app/.venv
COPY --from=builder /app/app /app/app
COPY --from=builder /app/alembic /app/alembic
COPY --from=builder /app/alembic.ini /app/alembic.ini

USER 10001:10001

EXPOSE 8000

# Uvicorn proxy headers are disabled: client-IP trust is controlled explicitly
# by RATE_LIMIT_TRUSTED_PROXY_HOPS in the application, not by uvicorn's
# forwarded-allow-ips default.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-proxy-headers"]
