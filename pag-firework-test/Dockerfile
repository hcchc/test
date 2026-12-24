# syntax=docker/dockerfile:1

# Fast prebuilt runtime image (~20-30s build, zero C++ compilation on your machine).
# For building Tencent/libpag completely from source, see Dockerfile.source.
FROM --platform=linux/amd64 ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    ffmpeg \
    python3 \
    python3-pil \
  && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY prebuilt/pag-tools-linux-x64.tar.gz /tmp/pag-tools-linux-x64.tar.gz
RUN mkdir -p /app/tools/build \
  && tar -xzf /tmp/pag-tools-linux-x64.tar.gz -C /app/tools/build \
  && rm -f /tmp/pag-tools-linux-x64.tar.gz

COPY scripts/ /app/scripts/
COPY input/ /app/input/
COPY web/ /app/web/

RUN chmod +x /app/scripts/*.sh /app/scripts/*.py /app/tools/build/pag_packer /app/tools/build/pag_smoke_verify \
  && mkdir -p /app/work /app/out

ENTRYPOINT ["/app/scripts/convert_to_pag.sh"]
CMD ["--input", "/app/input/drawn_heart_sample.json", "--output", "/app/out/firework.pag"]
