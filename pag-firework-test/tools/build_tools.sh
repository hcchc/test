#!/usr/bin/env bash
set -euo pipefail

TOOLS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LIBPAG_ROOT="${LIBPAG_ROOT:-/home/antigravity/libpag}"
BUILD_DIR="${TOOLS_DIR}/build"

cmake -S "${TOOLS_DIR}" -B "${BUILD_DIR}" \
  -DCMAKE_BUILD_TYPE=Release \
  -DLIBPAG_ROOT="${LIBPAG_ROOT}"
cmake --build "${BUILD_DIR}" -- -j "$(nproc 2>/dev/null || sysctl -n hw.ncpu 2>/dev/null || echo 4)"

echo "Built tools:"
ls -lh "${BUILD_DIR}/pag_packer" "${BUILD_DIR}/pag_smoke_verify"
