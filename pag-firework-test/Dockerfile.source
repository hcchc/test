# syntax=docker/dockerfile:1

# ==============================================================================
# Stage 1: Build Tencent/libpag (Linux x64 + SwiftShader) and native C++ tools
# Forced to linux/amd64 because libpag's bundled Linux SwiftShader targets x64.
# Works seamlessly on Apple Silicon (via Docker Desktop Rosetta) and Linux x64.
# ==============================================================================
FROM --platform=linux/amd64 ubuntu:24.04 AS builder

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    curl \
    g++ \
    git \
    git-lfs \
    libx11-dev \
    ninja-build \
    nodejs \
    npm \
    cmake \
    yasm \
    zlib1g-dev \
  && rm -rf /var/lib/apt/lists/* \
  && git lfs install

WORKDIR /opt
RUN git clone --depth 1 https://github.com/Tencent/libpag.git /opt/libpag

WORKDIR /opt/libpag
RUN ./sync_deps.sh && ./linux/build_pag.sh

WORKDIR /src/tools
COPY tools/CMakeLists.txt tools/pag_packer.cpp tools/pag_smoke_verify.cpp tools/build_tools.sh ./
RUN chmod +x ./build_tools.sh && LIBPAG_ROOT=/opt/libpag ./build_tools.sh

# ==============================================================================
# Stage 2: Minimal runtime image (only ~38 MB native binaries + python3/PIL/ffmpeg)
# Zero compiler/source leftovers on host machine.
# ==============================================================================
FROM --platform=linux/amd64 ubuntu:24.04 AS runtime

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    ffmpeg \
    python3 \
    python3-pil \
  && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY --from=builder /src/tools/build/pag_packer /app/tools/build/pag_packer
COPY --from=builder /src/tools/build/pag_smoke_verify /app/tools/build/pag_smoke_verify
COPY --from=builder /src/tools/build/libEGL.so /app/tools/build/libEGL.so
COPY --from=builder /src/tools/build/libGLESv2.so /app/tools/build/libGLESv2.so

COPY scripts/ /app/scripts/
COPY input/ /app/input/
COPY web/ /app/web/

RUN chmod +x /app/scripts/*.sh /app/scripts/*.py /app/tools/build/pag_packer /app/tools/build/pag_smoke_verify \
  && mkdir -p /app/work /app/out

ENTRYPOINT ["/app/scripts/convert_to_pag.sh"]
CMD ["--input", "/app/input/drawn_heart_sample.json", "--output", "/app/out/firework.pag"]
