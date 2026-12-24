# syntax=docker/dockerfile:1.7
# Imagem única para os processos app, worker e scheduler.

ARG PYTHON_IMAGE=python:3.12-slim-bookworm

FROM ${PYTHON_IMAGE} AS build
COPY --from=ghcr.io/astral-sh/uv:0.11.32 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /srv
COPY pyproject.toml uv.lock ./
# O pacote `btv-sync` chega de git+https (repositório público, Apache-2.0): o resgate
# precisa do binário `git`, mas apenas neste estágio intermediário — a imagem final
# (runtime) não herda o git, só o `.venv` já resolvido.
RUN apt-get update \
 && apt-get install -y --no-install-recommends git \
 && rm -rf /var/lib/apt/lists/*
# Segredo opcional "extra_ca": só para builds atrás de proxy corporativo com TLS próprio.
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=secret,id=extra_ca,required=false \
    if [ -f /run/secrets/extra_ca ]; then export SSL_CERT_FILE=/run/secrets/extra_ca; fi; \
    uv sync --frozen --no-dev --no-install-project

FROM ${PYTHON_IMAGE} AS runtime
ARG APP_VERSION=dev
ARG APP_GIT_SHA=unknown
LABEL org.opencontainers.image.title="rental-desk-ai" \
      org.opencontainers.image.version="${APP_VERSION}" \
      org.opencontainers.image.revision="${APP_GIT_SHA}"
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    PATH="/srv/.venv/bin:${PATH}" TZ=America/Sao_Paulo \
    APP_VERSION=${APP_VERSION} APP_GIT_SHA=${APP_GIT_SHA}
RUN groupadd --system --gid 10001 app \
 && useradd --system --uid 10001 --gid app --home-dir /srv --shell /usr/sbin/nologin app \
 && install -d -o app -g app -m 0755 /var/lib/rentaldesk/erasures \
 && install -d -o app -g app -m 0700 /var/lib/rentaldesk/media
# ↑ Volumes do livro de eliminações e das imagens do chat (D101): o volume nomeado herda dono e
#   permissão deste diretório (as imagens, só o usuário `app`).
WORKDIR /srv
COPY --from=build --chown=app:app /srv/.venv /srv/.venv
COPY --chown=app:app app ./app
COPY --chown=app:app migrations ./migrations
COPY --chown=app:app alembic.ini ./
USER app
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=3 \
  CMD ["python", "-c", "import urllib.request,sys; urllib.request.urlopen('http://127.0.0.1:8000/health/live', timeout=4); sys.exit(0)"]
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", \
     "--proxy-headers", "--forwarded-allow-ips", "*", "--no-server-header", "--no-access-log"]
