FROM ubuntu:24.04 AS build

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y \
    gcc \
    patchelf \
    python3 \
    python3-dev \
    python3-pip \
    && rm -rf /var/lib/apt/lists/*

RUN pip3 install --break-system-packages nuitka==4.4.2

COPY vendor_src /src
COPY compile /compile
RUN python3 /compile/prepare.py /src /masked /compile/build.json && cd /masked && \
    PYTHONPATH=/masked python3 -m nuitka --standalone --assume-yes-for-downloads \
      --python-flag=no_docstrings --python-flag=no_asserts \
      --python-flag=isolated --python-flag=no_site --remove-output \
      --lto=no --jobs="$(nproc)" \
      $(for d in */__init__.py; do printf ' --include-package=%s' "${d%/__init__.py}"; done) \
      --output-dir=/build --output-filename=rebuild.bin bin/rebuild && \
    test -x /build/rebuild.dist/rebuild.bin && \
    test ! -e /build/rebuild.build && \
    test -z "$(find /build/rebuild.dist -name '*.py' -o -name '*.pyc')" && \
    /build/rebuild.dist/rebuild.bin --help > /dev/null && \
    gcc -O2 -Wall -Werror -DPROGRAM='"/opt/vendor/rebuild/rebuild.bin"' -o /build/rebuild /compile/launch.c

COPY app /sample/app
COPY seed /sample/seed
RUN PYTHONPATH=/src python3 /sample/seed/build_sample.py /sample/app && \
    test -d /sample/app/data/deliveries && \
    python3 /compile/parity.py /build/rebuild.dist/rebuild.bin /src/bin/rebuild /sample/app /compile/build.json && \
    python3 /compile/archive.py /src/bin/rebuild /sample/app /compile/build.json

FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y \
    ca-certificates \
    curl \
    procps \
    python3 \
    && rm -rf /var/lib/apt/lists/*

RUN set -eu; \
    case "$(dpkg --print-architecture)" in \
      amd64) platform=linux-x64; sha256=30e2724e2aecb1bf5dc9f3130901afb71c5fa229051c190a6d7ad9aff6378d6d ;; \
      arm64) platform=linux-arm64; sha256=8489e2c7ba7846b4681b84e559fed4ed5bb265e129e21dc9de9e322157fb2bea ;; \
      *) echo "unsupported architecture" >&2; exit 1 ;; \
    esac; \
    curl -fsSL -o /usr/local/bin/claude \
      "https://downloads.claude.ai/claude-code-releases/2.1.329/${platform}/claude"; \
    echo "${sha256}  /usr/local/bin/claude" | sha256sum -c -; \
    chmod 0755 /usr/local/bin/claude

RUN useradd --create-home --shell /bin/bash agent

RUN useradd --system --no-create-home --shell /usr/sbin/nologin vendor

COPY --from=build /build/rebuild.dist /opt/vendor/rebuild
COPY --from=build /build/rebuild /opt/vendor/rebuild/rebuild
RUN chown -R root:root /opt/vendor && \
    chmod -R a+rX,go-w /opt/vendor && \
    chown vendor:vendor /opt/vendor/rebuild/rebuild /opt/vendor/rebuild/rebuild.bin && \
    chmod 0500 /opt/vendor/rebuild/rebuild.bin && \
    chmod 4755 /opt/vendor/rebuild/rebuild && \
    ln -s /app/config /opt/vendor/config && \
    ln -s /app/config /opt/vendor/rebuild/config

COPY app /app
COPY --from=build /sample/app/data /app/data
RUN chown -R agent:agent /app && \
    first="$(ls /app/data/deliveries | head -n 1)" && \
    setpriv --reuid agent --regid agent --init-groups sh -c '\
      mkdir /tmp/first && \
      /opt/vendor/rebuild/rebuild --inbox /app/data/deliveries --as-of "$0" --out /tmp/first && \
      { [ ! -d "/app/data/reports/$0" ] || diff -r /tmp/first "/app/data/reports/$0"; } && \
      test -O /tmp/first/"$(ls /tmp/first | head -n 1)" && \
      ! cat /opt/vendor/rebuild/rebuild.bin > /dev/null 2>&1 && \
      ! /opt/vendor/rebuild/rebuild.bin --help > /dev/null 2>&1 && \
      rm -r /tmp/first' "$first"

WORKDIR /app
