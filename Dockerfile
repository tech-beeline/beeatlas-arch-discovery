# API image. Web is built separately from ./web (see docker-compose.yml).
#
# Build args have public defaults so the upstream project builds as-is.
# Inside the corporate contour the CI overrides them via project variables
# (RUN_IMAGE, DOCKER_BUILD_ARGS: ARCHGUARD_BASE_URL / APT_MIRROR, plus
# PIP_INDEX_URL / PIP_TRUSTED_HOST which the shared pipeline passes itself).
ARG RUN_IMAGE=python:3.12-slim
FROM ${RUN_IMAGE}

ARG PIP_INDEX_URL=
ARG PIP_TRUSTED_HOST=
ARG APT_MIRROR=

ARG ARCHGUARD_VERSION=2.3.0
ARG ARCHGUARD_BASE_URL=https://github.com/archguard/archguard/releases/download
ARG ARCHGUARD_SHA256_SCANNER=71c1b496e40a0fbffbad07e51203cc65eefe3fd9a2975f8faddd266c6f37b522
ARG ARCHGUARD_SHA256_LANG_JAVA=b7cb13266254548e019c9cafae7aae9d407d2018ca1adf058ae8aed02345b343
ARG ARCHGUARD_SHA256_LANG_PYTHON=613e605a744203b094b60ae61dd5ea9d73a50e104411edf0a106630f7066bfc9
ARG ARCHGUARD_SHA256_LANG_TS=0be22d030e6eac930975395312856be107086ade8ae29e837e3622de97765750
ARG ARCHGUARD_SHA256_FEAT_APICALLS=ebc470c3a9c3fdb15bbb600594d4f44a82ba1f53bca30a22987585b31b180f9c
ARG ARCHGUARD_SHA256_FEAT_DATAMAP=82011efb0369acbe8aae6ad2db449e5f5523235a3c140ecc37a10127cb751119
ARG ARCHGUARD_SHA256_IDL_PROTOBUF=026a9daad0f7d523dcd291f81dfcd9b18c9a7462a2154e4305ac988bb8551d56
ARG ARCHGUARD_SHA256_IDL_THRIFT=448c2598aac5d7e6b07dde7ad3605b36539f79078d6d886f25943ceef0b5f2c2

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

# Corporate CA certificates, same scheme as the other fdm-projects images: CI
# drops the corporate .crt files into certs/ before the build, the repository
# itself carries only .gitkeep, so an "empty" certs/ must still build.
# Placed before the first network call because everything that follows verifies
# TLS: the internal apt mirror, curl for ArchGuard and pip against the corporate
# index. Copying the directory (not certs/*) keeps the glob from failing when
# only .gitkeep is present; the placeholder is removed so the CA store stays clean.
COPY certs/ /usr/local/share/ca-certificates/
RUN rm -f /usr/local/share/ca-certificates/.gitkeep \
    && update-ca-certificates

# Clients that ignore the system trust store (requests/certifi, curl, pip) get
# pointed at the merged bundle explicitly.
ENV REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt \
    SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt \
    CURL_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt \
    PIP_CERT=/etc/ssl/certs/ca-certificates.crt

# Optional internal apt mirror (Debian bookworm uses the deb822 debian.sources).
RUN if [ -n "$APT_MIRROR" ]; then \
      sed -i "s|http://deb.debian.org/|${APT_MIRROR}|g" \
        /etc/apt/sources.list.d/debian.sources /etc/apt/sources.list 2>/dev/null || true; \
      echo 'Acquire::Check-Valid-Until "false";' > /etc/apt/apt.conf.d/99-valid-until; \
    fi \
    && apt-get update \
    && apt-get install -y --no-install-recommends \
        git ca-certificates curl doxygen default-jre-headless \
    && rm -rf /var/lib/apt/lists/*

# Non-root runtime user. UID/GID 1000 must match the k8s securityContext.
# Idempotent: some base images already ship a user/group with ID 1000.
RUN set -eux; \
    g="$(getent group 1000 | cut -d: -f1 || true)"; \
    if [ -z "$g" ]; then \
        groupadd --gid 1000 app; \
    elif [ "$g" != app ]; then \
        groupmod -n app "$g"; \
    fi; \
    u="$(getent passwd 1000 | cut -d: -f1 || true)"; \
    if [ -z "$u" ]; then \
        useradd --uid 1000 --gid 1000 --home-dir /home/app --create-home --shell /bin/bash app; \
    elif [ "$u" != app ]; then \
        usermod -l app -g 1000 -d /home/app -s /bin/bash "$u"; \
        mkdir -p /home/app; chown 1000:1000 /home/app; \
    fi

# ArchGuard scanner + analysers, verified by SHA256.
RUN set -e; \
    mkdir -p /opt/archguard/analysers; \
    curl -fsSL -o /opt/archguard/scanner_cli.jar \
        "${ARCHGUARD_BASE_URL}/v${ARCHGUARD_VERSION}/scanner_cli-${ARCHGUARD_VERSION}-all.jar"; \
    echo "${ARCHGUARD_SHA256_SCANNER}  /opt/archguard/scanner_cli.jar" | sha256sum -c -; \
    for pair in \
         "lang_java:${ARCHGUARD_SHA256_LANG_JAVA}" \
         "lang_python:${ARCHGUARD_SHA256_LANG_PYTHON}" \
         "lang_typescript:${ARCHGUARD_SHA256_LANG_TS}" \
         "feat_apicalls:${ARCHGUARD_SHA256_FEAT_APICALLS}" \
         "feat_datamap:${ARCHGUARD_SHA256_FEAT_DATAMAP}" \
         "idl_protobuf:${ARCHGUARD_SHA256_IDL_PROTOBUF}" \
         "idl_thrift:${ARCHGUARD_SHA256_IDL_THRIFT}"; do \
         jar="${pair%%:*}"; sum="${pair#*:}"; \
         curl -fsSL -o "/opt/archguard/analysers/${jar}-${ARCHGUARD_VERSION}-all.jar" \
           "${ARCHGUARD_BASE_URL}/v${ARCHGUARD_VERSION}/${jar}-${ARCHGUARD_VERSION}-all.jar"; \
         echo "${sum}  /opt/archguard/analysers/${jar}-${ARCHGUARD_VERSION}-all.jar" | sha256sum -c -; \
       done

WORKDIR /app
COPY backend/pyproject.toml ./
COPY backend/src ./src
COPY backend/alembic.ini ./
COPY backend/alembic ./alembic
COPY backend/docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
RUN pip install \
      ${PIP_INDEX_URL:+--index-url "$PIP_INDEX_URL"} \
      ${PIP_TRUSTED_HOST:+--trusted-host "$PIP_TRUSTED_HOST"} \
      --timeout 120 --retries 10 \
      ".[syntax]" \
    && chmod +x /usr/local/bin/docker-entrypoint.sh

# Смоук сборки: все грамматики Tree-sitter должны грузиться без сети.
RUN python -c "from archdiscovery.analyzer.syntax.parsers import get_parser; \
    [get_parser(lang) for lang in ('python','java','typescript','tsx','go','csharp','cpp','c')]"

EXPOSE 8080

ENTRYPOINT ["docker-entrypoint.sh"]
CMD ["uvicorn", "archdiscovery.api.main:app", "--host", "0.0.0.0", "--port", "8080"]
