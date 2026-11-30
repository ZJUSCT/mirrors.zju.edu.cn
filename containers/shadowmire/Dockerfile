ARG PYTHON_VERSION=3
ARG UV_VERSION=latest
ARG SHADOWMIRE_REF=master

FROM ghcr.io/astral-sh/uv:${UV_VERSION} AS uv

FROM docker.io/library/python:${PYTHON_VERSION}-slim AS builder

ARG SHADOWMIRE_REF

COPY --from=uv /uv /usr/local/bin/uv

RUN <<'EOF'
set -xe
apt-get update
apt-get install -y --no-install-recommends ca-certificates git
rm -rf /var/lib/apt/lists/*
EOF

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/shadowmire

WORKDIR /app

RUN <<EOF
set -xe
git clone --depth 1 --branch ${SHADOWMIRE_REF} https://github.com/taoky/shadowmire .
uv sync --locked --no-dev --no-editable
EOF

FROM docker.io/library/python:${PYTHON_VERSION}-slim AS runtime

ENV PATH="/opt/shadowmire/bin:${PATH}" \
    PYTHONUNBUFFERED=1

COPY --from=builder /opt/shadowmire /opt/shadowmire

WORKDIR /mirror

ENTRYPOINT ["shadowmire"]
CMD ["--help"]
