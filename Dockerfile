# syntax=docker/dockerfile:1
#
# Marquee's one container image: PostgreSQL, the migration, the API, the worker, the web app,
# and the model files, started in order and watched by s6-overlay (docker/rootfs/).
#
#   docker build -t marquee:latest .                               NVIDIA GPU or CPU
#   docker build -t marquee:cpu --build-arg MARQUEE_EXTRA=cpu .    CPU only, much smaller
#
# The image holds model files whose licences do not all allow redistribution
# (docs/third-party.md): it is for the machine that built it and must not be published. It
# holds no .env file and no secret. Everything Marquee keeps, the database included, lives on
# the volume mounted at /data.
#
# Stages:
#   base         the Python image, the system libraries, the marquee user
#   deps         base plus the locked dependencies (MARQUEE_EXTRA), before any source
#   package-src  the package's source, so a change to the web app does not reinstall it
#   models       base plus the export tools (PyTorch, CPU build): builds the model files
#   s6           s6-overlay, unpacked
#   web-build    the web app, built
#   web-deps     the web app's production dependencies
#   runtime      what runs; no PyTorch, no build tool
#
# CUDA and cuDNN come from the Python wheels in the lockfile, as on a bare-metal install; the
# NVIDIA Container Toolkit supplies only the driver.

# Base images by tag and digest: the digest is the registry's manifest list for that tag
# (docker buildx imagetools inspect <tag>, 2026-11-27), so a rebuild gets the same bytes
# even when the tag is republished. To move one, put the new tag's digest here and rebuild.
# Node is the version in frontend/.node-version.
ARG PYTHON_IMAGE=python:3.12.16-slim-trixie@sha256:191083cdf6c7bda8c76158983163ead5d5cf7b77cf3033e805bb0f5296f51b4b
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.13.9@sha256:d3b601f0c7b118bc1753febf7c41cc80981df678445e0254284eecf84db79a7d
ARG NODE_IMAGE=node:26.13.1-trixie-slim@sha256:abe7e5a82b61a8ef67b315b85497c9e65173387ccf2f4a029248184b8e020be5
ARG MARQUEE_EXTRA=nvidia

FROM ${UV_IMAGE} AS uv
FROM ${NODE_IMAGE} AS node

# ── base ────────────────────────────────────────────────────────────────────
FROM ${PYTHON_IMAGE} AS base

# Only what the code needs to import and run, each found by running it:
#   libgl1           the OpenCV build PaddleOCR requires loads libGL.so.1
#   libglib2.0-0t64  that OpenCV build also loads libgthread-2.0.so.0
#   libgomp1         PaddlePaddle loads libgomp.so.1 (OpenMP)
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgl1 libglib2.0-0t64 libgomp1 \
    && rm -rf /var/lib/apt/lists/*

# Two users. marquee runs PostgreSQL, the migration, the API, and the worker; its ids become
# PUID and PGID when the container starts. web runs the web server and owns nothing.
RUN groupadd --gid 1000 marquee \
    && useradd --uid 1000 --gid 1000 --create-home marquee \
    && groupadd --gid 10001 web \
    && useradd --uid 10001 --gid 10001 --no-create-home --home-dir /nonexistent \
        --shell /usr/sbin/nologin web \
    && mkdir /data

# uv installs into /opt/venv with the base image's own Python, so the environment works
# in every stage built from this one.
ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_PYTHON_DOWNLOADS=0 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH=/opt/venv/bin:${PATH} \
    DATA_DIR=/data \
    MARQUEE_ENV_FILE=""

# ── deps: from the lockfile only, before any source, so a code change reuses them ───────────
FROM base AS deps
ARG MARQUEE_EXTRA
WORKDIR /src
RUN --mount=from=uv,source=/uv,target=/usr/local/bin/uv \
    --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    --mount=type=bind,source=.python-version,target=.python-version \
    uv sync --locked --extra "${MARQUEE_EXTRA}" --no-dev --no-install-project

# ── package-src ─────────────────────────────────────────────────────────────
FROM scratch AS package-src
COPY pyproject.toml uv.lock .python-version README.md LICENSE /
COPY marquee /marquee

# ── models ──────────────────────────────────────────────────────────────────
# The same files whichever processor the image is for: the exports run on the CPU, so this
# stage always takes the smaller cpu extra. The YOLO export runs the Ultralytics exporter
# through `uv tool run`, in an environment of its own.
FROM base AS models
COPY --from=uv /uv /uvx /usr/local/bin/
WORKDIR /src
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    --mount=type=bind,source=.python-version,target=.python-version \
    uv sync --locked --extra cpu --no-dev --group export --no-install-project
COPY docker/build-models.sh /usr/local/bin/build-models
# Finished models are kept in a build cache, under a key made from the files that decide what
# they are (build-models.sh lists them). A code change runs this step again, but it then only
# copies them out; a changed pin builds them again.
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=cache,target=/cache,id=marquee-models,sharing=locked \
    --mount=type=bind,from=package-src,target=/src \
    build-models /src /cache /models

# ── s6 ──────────────────────────────────────────────────────────────────────
# The process supervisor, from its release page, pinned by version and SHA-256.
FROM base AS s6
ARG S6_VERSION=3.2.3.2
ADD --checksum=sha256:5379750ed30a84bbd2e2dd74847ba6b5bd29cd0b2e3ea2ec58049b57eb2eda12 \
    https://github.com/just-containers/s6-overlay/releases/download/v${S6_VERSION}/s6-overlay-noarch.tar.xz /tmp/
ADD --checksum=sha256:e6befcc96a437a3831386ecfc51808c5d3e939dc5fe3c02ae9284599e8aa2408 \
    https://github.com/just-containers/s6-overlay/releases/download/v${S6_VERSION}/s6-overlay-x86_64.tar.xz /tmp/
RUN apt-get update && apt-get install -y --no-install-recommends xz-utils \
    && mkdir /s6 \
    && tar -C /s6 -Jxpf /tmp/s6-overlay-noarch.tar.xz \
    && tar -C /s6 -Jxpf /tmp/s6-overlay-x86_64.tar.xz

# ── web ─────────────────────────────────────────────────────────────────────
FROM node AS web-build
WORKDIR /app
COPY frontend/package.json frontend/package-lock.json frontend/.npmrc ./
# `prepare` generates the API types from openapi.json, which is not here yet; the build
# below generates them itself (`prebuild`).
RUN --mount=type=cache,target=/root/.npm npm ci --ignore-scripts --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM node AS web-deps
WORKDIR /app
COPY frontend/package.json frontend/package-lock.json frontend/.npmrc ./
RUN --mount=type=cache,target=/root/.npm npm ci --omit=dev --ignore-scripts --no-audit --no-fund

# ── runtime ─────────────────────────────────────────────────────────────────
FROM deps AS runtime
ARG MARQUEE_EXTRA
# PostgreSQL, the server and its client tools, from the PostgreSQL project's own apt
# repository, as postgresql.org/download/linux/debian sets it up: its signing key (pinned
# here by checksum; fingerprint B97B0AFCAA1A47F044F244A07FCC7D46ACCC4CF8) and a deb822 source
# that names it. Moving PG_MAJOR needs a dump and a restore: the container refuses to start on
# another major version's data.
ARG PG_MAJOR=19
ADD --checksum=sha256:0144068502a1eddd2a0280ede10ef607d1ec592ce819940991203941564e8e76 \
    https://www.postgresql.org/media/keys/ACCC4CF8.asc \
    /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc
# apt reads the key as its own unprivileged user. postgresql-common comes first, so it can be
# told not to make a cluster in the image. The locale is the one the postgres image uses, so
# text sorts as it did there.
RUN chmod 755 /usr/share/postgresql-common /usr/share/postgresql-common/pgdg \
    && chmod 644 /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc \
    && . /etc/os-release \
    && printf '%s\n' \
        'Types: deb' \
        'URIs: https://apt.postgresql.org/pub/repos/apt' \
        "Suites: ${VERSION_CODENAME}-pgdg" \
        'Architectures: amd64' \
        'Components: main' \
        'Signed-By: /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc' \
        > /etc/apt/sources.list.d/pgdg.sources \
    && apt-get update \
    && apt-get install -y --no-install-recommends locales postgresql-common \
    && localedef -i en_US -c -f UTF-8 -A /usr/share/locale/locale.alias en_US.UTF-8 \
    && mkdir -p /etc/postgresql-common/createcluster.d \
    && echo 'create_main_cluster = false' > /etc/postgresql-common/createcluster.d/marquee.conf \
    && apt-get install -y --no-install-recommends "postgresql-${PG_MAJOR}" \
    && test ! -e "/var/lib/postgresql/${PG_MAJOR}/main" \
    && rm -rf /var/lib/apt/lists/*

COPY --from=s6 /s6/ /
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=models /models /opt/marquee/models
COPY --from=web-deps /app/package.json /opt/marquee/web/package.json
COPY --from=web-deps /app/node_modules /opt/marquee/web/node_modules
COPY --from=web-build /app/build /opt/marquee/web/build

# The package is installed into the environment, not left as source in the image.
# It is always built anew: uv keeps the package it built last in the cache mount and looks only
# at pyproject.toml to see whether it changed, so changed code alone would not reach the image.
RUN --mount=from=uv,source=/uv,target=/usr/local/bin/uv \
    --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,from=package-src,target=/src,rw \
    uv sync --locked --extra "${MARQUEE_EXTRA}" --no-dev --no-editable --reinstall-package marquee
# The build ran in /src (the dependency stage's folder and the bind mount above); the image
# keeps no empty folder of it.
WORKDIR /home/marquee
RUN rmdir /src

COPY docker/rootfs/ /

# Marquee's own commands come first (`marquee` there drops root's privileges and sets the
# environment, so `docker compose exec marquee marquee ...` needs no flag), then PostgreSQL's
# tools, so no wrapper stands in for them.
ENV PATH=/opt/marquee/bin:/usr/lib/postgresql/${PG_MAJOR}/bin:${PATH}:/command \
    # A failed preparation or migration stops the container instead of leaving half of it up.
    S6_BEHAVIOUR_IF_STAGE2_FAILS=2 \
    S6_VERBOSITY=1

# Only the web app. The API listens on 8000 inside the container.
EXPOSE 3000
ENTRYPOINT ["/opt/marquee/bin/entrypoint"]
