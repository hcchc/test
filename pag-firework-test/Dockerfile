# syntax=docker/dockerfile:1

# Production Linux x64 image for HD WebGL2 HDR+Bloom Fireworks -> Transparent H.264+Alpha .pag
# Uses prebuilt 15MB Linux x64 libpag tools (no C++ compilation needed).
# For building Tencent/libpag completely from source, see Dockerfile.source.
FROM --platform=linux/amd64 ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive
ARG NODE_VERSION=22.24.0

# 1. Core runtime deps: ffmpeg (libx264), Python3 + Pillow, CJK fonts for Chinese text fireworks
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    curl \
    ffmpeg \
    fontconfig \
    fonts-noto-cjk \
    python3 \
    python3-pil \
    xz-utils \
  && rm -rf /var/lib/apt/lists/* \
  && fc-cache -f

# 2. Node.js 22 (provides built-in WebSocket & fetch for zero-dependency CDP headless capture)
RUN curl -fsSL "https://nodejs.org/dist/v${NODE_VERSION}/node-v${NODE_VERSION}-linux-x64.tar.xz" -o /tmp/node.tar.xz \
  && tar -xJf /tmp/node.tar.xz -C /usr/local --strip-components=1 \
  && rm -f /tmp/node.tar.xz \
  && node --version

# 3. Google Chrome Stable (.deb, non-Snap) with WebGL2 SwiftShader support for headless Linux servers
RUN curl -fsSL "https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb" -o /tmp/chrome.deb \
  && apt-get update \
  && apt-get install -y --no-install-recommends /tmp/chrome.deb \
  && rm -rf /tmp/chrome.deb /var/lib/apt/lists/* \
  && google-chrome --version

WORKDIR /app

COPY prebuilt/pag-tools-linux-x64.tar.gz /tmp/pag-tools-linux-x64.tar.gz
RUN mkdir -p /app/tools/build \
  && tar -xzf /tmp/pag-tools-linux-x64.tar.gz -C /app/tools/build \
  && rm -f /tmp/pag-tools-linux-x64.tar.gz

COPY scripts/ /app/scripts/
COPY input/ /app/input/
COPY web/ /app/web/

RUN chmod +x /app/scripts/*.sh /app/scripts/*.py /app/scripts/*.mjs \
    /app/tools/build/pag_packer /app/tools/build/pag_smoke_verify \
  && mkdir -p /app/work /app/out

ENTRYPOINT ["/app/scripts/convert_to_pag.sh"]
CMD ["--input", "/app/input/webgl_happy_new_year.json", "--output", "/app/out/firework_webgl_hd.pag", "--crf", "20", "--preset", "fast", "--bleed-px", "2"]
