#!/usr/bin/env bash
set -euo pipefail

TOOLS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LIBPAG_ROOT="${LIBPAG_ROOT:-/home/antigravity/libpag}"
BUILD_DIR="${TOOLS_DIR}/build"
LIBPAG_MACOS_VERSION="${LIBPAG_MACOS_VERSION:-4.5.108}"

if [[ "$(uname)" == "Darwin" ]]; then
  VENDOR_MAC="${TOOLS_DIR}/vendor/macos"
  FW_PATH="${VENDOR_MAC}/libpag.xcframework/macos-arm64_x86_64/libpag.framework"
  if [[ ! -d "${FW_PATH}" ]]; then
    echo "Downloading official prebuilt macOS universal libpag v${LIBPAG_MACOS_VERSION}..."
    mkdir -p "${VENDOR_MAC}"
    ZIP_URL="https://github.com/Tencent/libpag/releases/download/v${LIBPAG_MACOS_VERSION}/libpag_${LIBPAG_MACOS_VERSION}_macOS_arm64_x86_64.zip"
    curl -fL "${ZIP_URL}" -o "${VENDOR_MAC}/libpag_macos.zip"
    unzip -q -o "${VENDOR_MAC}/libpag_macos.zip" -d "${VENDOR_MAC}"
    rm -f "${VENDOR_MAC}/libpag_macos.zip"
  fi
  cmake -S "${TOOLS_DIR}" -B "${BUILD_DIR}" -DCMAKE_BUILD_TYPE=Release
  cmake --build "${BUILD_DIR}" -- -j "$(sysctl -n hw.ncpu 2>/dev/null || echo 4)"
else
  cmake -S "${TOOLS_DIR}" -B "${BUILD_DIR}" \
    -DCMAKE_BUILD_TYPE=Release \
    -DLIBPAG_ROOT="${LIBPAG_ROOT}"
  cmake --build "${BUILD_DIR}" -- -j "$(nproc 2>/dev/null || echo 4)"
  # Copy SwiftShader .so next to binaries ($ORIGIN RPATH) so ~/libpag can be deleted cleanly after build
  cp -a "${LIBPAG_ROOT}/linux/vendor/swiftshader/linux/x64/libEGL.so" "${BUILD_DIR}/"
  cp -a "${LIBPAG_ROOT}/linux/vendor/swiftshader/linux/x64/libGLESv2.so" "${BUILD_DIR}/"
fi

echo "Built tools:"
ls -lh "${BUILD_DIR}/pag_packer" "${BUILD_DIR}/pag_smoke_verify"
