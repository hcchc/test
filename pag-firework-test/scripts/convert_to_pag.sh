#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
INPUT_JSON="${ROOT_DIR}/input/firework.json"
OUT_DIR="${ROOT_DIR}/out"
OUT_PAG=""
WORK_ROOT="${ROOT_DIR}/work"
TOOLS_BUILD_DIR="${ROOT_DIR}/tools/build"
LIBPAG_ROOT="${LIBPAG_ROOT:-/home/antigravity/libpag}"
PACK_MODE="${PACK_MODE:-video_h264}" # video_h264 | cropped_webp | cropped_png | full_png
WEBP_QUALITY="${WEBP_QUALITY:-85}"
H264_CRF="${H264_CRF:-22}"
H264_PRESET="${H264_PRESET:-medium}"
H264_BLEED_PX="${H264_BLEED_PX:-4}"
SKIP_VERIFY=0

usage() {
  cat <<EOF
Usage: $(basename "$0") [options]

Convert a firework JSON (exported from web/index.html or input/firework.json)
into a transparent-background .pag animation file.

Options:
  -i, --input <path>      Input JSON file (default: input/firework.json)
  -o, --output <path>     Output .pag file path (default: out/firework.pag)
  -m, --mode <mode>       Packing mode: video_h264 (default) | cropped_webp | cropped_png | full_png
      --crf <num>         H.264 CRF quality for video_h264 mode (default: 22, higher=smaller file)
      --preset <name>     x264 preset (default: medium, e.g. fast / medium)
      --bleed-px <num>    RGB edge bleed pixels to prevent 4:2:0 dark fringes (default: 4)
      --skip-verify       Skip libpag offscreen smoke verification & preview generation
  -h, --help              Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    -i|--input) INPUT_JSON="$2"; shift 2 ;;
    -o|--output) OUT_PAG="$2"; shift 2 ;;
    -m|--mode) PACK_MODE="$2"; shift 2 ;;
    --crf) H264_CRF="$2"; shift 2 ;;
    --preset) H264_PRESET="$2"; shift 2 ;;
    --bleed-px) H264_BLEED_PX="$2"; shift 2 ;;
    --skip-verify) SKIP_VERIFY=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; usage >&2; exit 1 ;;
  esac
done

if [[ -z "${OUT_PAG}" ]]; then
  OUT_PAG="${OUT_DIR}/firework.pag"
else
  mkdir -p "$(dirname "${OUT_PAG}")"
  OUT_DIR="$(cd "$(dirname "${OUT_PAG}")" && pwd)"
fi

if [[ ! -f "${INPUT_JSON}" ]]; then
  echo "ERROR: input JSON not found: ${INPUT_JSON}" >&2
  exit 1
fi

mkdir -p "${OUT_DIR}" "${WORK_ROOT}"
TMP_DIR="$(mktemp -d "${WORK_ROOT}/run_XXXXXX")"

cleanup() {
  rm -rf "${TMP_DIR}"
}
trap cleanup EXIT

# 0. Probe environment (no fabricated flags)
python3 - "${TMP_DIR}/env_probe.json" "${LIBPAG_ROOT}" "${TOOLS_BUILD_DIR}" <<'PYEOF'
import json, platform, shutil, subprocess, sys
from pathlib import Path

out_path = Path(sys.argv[1])
libpag_root = Path(sys.argv[2])
tools_build = Path(sys.argv[3])

def cmd_ver(cmd, args):
    p = shutil.which(cmd)
    if not p:
        return {"installed": False, "path": None, "version": None}
    try:
        res = subprocess.run([p, *args], capture_output=True, text=True, timeout=5)
        line = (res.stdout or res.stderr).strip().splitlines()[0] if (res.stdout or res.stderr).strip() else ""
        return {"installed": True, "path": p, "version": line}
    except Exception as e:
        return {"installed": True, "path": p, "version": str(e)}

probe = {
    "os": platform.platform(),
    "arch": platform.machine(),
    "tools": {
        "python3": cmd_ver("python3", ["--version"]),
        "node": cmd_ver("node", ["--version"]),
        "ffmpeg": cmd_ver("ffmpeg", ["-version"]),
        "chromium": cmd_ver("chromium", ["--version"]),
        "google-chrome": cmd_ver("google-chrome", ["--version"]),
        "cmake": cmd_ver("cmake", ["--version"]),
        "g++": cmd_ver("g++", ["--version"]),
        "pag_convertor": cmd_ver("pag_convertor", ["--help"]),
        "PAGConvertor": cmd_ver("PAGConvertor", ["--help"]),
    },
    "libpag_sdk": {
        "source_root": str(libpag_root) if libpag_root.exists() else None,
        "headers_dir": str(libpag_root / "linux/vendor/libpag/include") if (libpag_root / "linux/vendor/libpag/include").exists() else None,
        "static_lib": str(libpag_root / "linux/vendor/libpag/linux/x64/libpag.a") if (libpag_root / "linux/vendor/libpag/linux/x64/libpag.a").exists() else None,
        "swiftshader_egl": str(libpag_root / "linux/vendor/swiftshader/linux/x64/libEGL.so") if (libpag_root / "linux/vendor/swiftshader/linux/x64/libEGL.so").exists() else None,
        "swiftshader_gles": str(libpag_root / "linux/vendor/swiftshader/linux/x64/libGLESv2.so") if (libpag_root / "linux/vendor/swiftshader/linux/x64/libGLESv2.so").exists() else None,
        "prototype_packer_bin": str(tools_build / "pag_packer") if (tools_build / "pag_packer").exists() else None,
        "prototype_verifier_bin": str(tools_build / "pag_smoke_verify") if (tools_build / "pag_smoke_verify").exists() else None,
    },
}
out_path.write_text(json.dumps(probe, indent=2, ensure_ascii=False), encoding="utf-8")
PYEOF

# 1. Generate RGBA transparent PNG sequence (auto-select WebGL2 HDR+Bloom vs Pillow fallback)
ENGINE=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("engine","pillow"))' "${INPUT_JSON}")
if [[ "${ENGINE}" == "webgl2" ]]; then
  echo "[1/3] Rendering HD WebGL2 HDR+Bloom transparent PNG frames from ${INPUT_JSON}..."
  node "${ROOT_DIR}/scripts/render_webgl_frames.mjs" \
    --config "${INPUT_JSON}" \
    --out-dir "${TMP_DIR}/frames" \
    --summary-json "${TMP_DIR}/render_summary.json" >/dev/null
else
  echo "[1/3] Rendering RGBA transparent PNG frames from ${INPUT_JSON}..."
  python3 "${ROOT_DIR}/scripts/render_frames.py" \
    --config "${INPUT_JSON}" \
    --out-dir "${TMP_DIR}/frames" \
    --summary-json "${TMP_DIR}/render_summary.json" >/dev/null
fi

# Read width, height, fps from input JSON
read -r CFG_W CFG_H CFG_FPS < <(
  python3 -c 'import json,sys; c=json.load(open(sys.argv[1])); print(c.get("width",720), c.get("height",720), c.get("fps",30))' "${INPUT_JSON}"
)

# 2. Detect available convertor (Branch A: system CLI; Branch B: libpag C++ SDK prototype)
echo "[2/3] Converting RGBA sequence to ${OUT_PAG} (PACK_MODE=${PACK_MODE})..."
BRANCH="B"
if command -v pag_convertor >/dev/null 2>&1; then
  BRANCH="A"
  pag_convertor --input "${TMP_DIR}/frames/frame_%04d.png" --output "${OUT_PAG}"
elif command -v PAGConvertor >/dev/null 2>&1; then
  BRANCH="A"
  PAGConvertor "${TMP_DIR}/frames" "${OUT_PAG}"
elif [[ -x "${TOOLS_BUILD_DIR}/pag_packer" ]]; then
  BRANCH="B"
  EXTRA_ARGS=(--test-reserialize)

  if [[ "${PACK_MODE}" == "video_h264" ]]; then
    if ! command -v ffmpeg >/dev/null 2>&1; then
      echo "ERROR: video_h264 mode requires ffmpeg (with libx264). Install ffmpeg or use --mode cropped_webp." >&2
      exit 2
    fi
    python3 "${ROOT_DIR}/scripts/encode_h264_alpha.py" \
      --frames-dir "${TMP_DIR}/frames" \
      --output "${TMP_DIR}/firework_rgba.h264" \
      --width "${CFG_W}" \
      --height "${CFG_H}" \
      --fps "${CFG_FPS}" \
      --crf "${H264_CRF}" \
      --preset "${H264_PRESET}" \
      --bleed-px "${H264_BLEED_PX}" > "${TMP_DIR}/h264_summary.json"

    read -r ALPHA_X ALPHA_Y < <(
      python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print(d["alpha_start_x"], d["alpha_start_y"])' "${TMP_DIR}/h264_summary.json"
    )

    if [[ -f "${LIBPAG_ROOT}/assets/2J.pag" ]]; then
      python3 -c 'from PIL import Image; import sys; Image.open(sys.argv[1]).save(sys.argv[2], format="WEBP", quality=85)' \
        "${TMP_DIR}/frames/frame_0045.png" "${TMP_DIR}/tpl_img.webp"
      EXTRA_ARGS+=(--test-template "${LIBPAG_ROOT}/assets/2J.pag" "${TMP_DIR}/tpl_img.webp" "${TMP_DIR}/template_replaced.pag")
    fi

    "${TOOLS_BUILD_DIR}/pag_packer" \
      --h264 "${TMP_DIR}/firework_rgba.h264" \
      --output "${OUT_PAG}" \
      --width "${CFG_W}" \
      --height "${CFG_H}" \
      --fps "${CFG_FPS}" \
      --alpha-start-x "${ALPHA_X}" \
      --alpha-start-y "${ALPHA_Y}" \
      "${EXTRA_ARGS[@]}" > "${TMP_DIR}/pack_raw.json"

    python3 - "${TMP_DIR}/pack_raw.json" "${TMP_DIR}/h264_summary.json" "${TMP_DIR}/pack_summary.json" <<'PYEOF'
import json, sys
pack = json.load(open(sys.argv[1]))
h264 = json.load(open(sys.argv[2]))
pack["pack_mode"] = "video_h264"
pack["h264_encode"] = h264
with open(sys.argv[3], "w", encoding="utf-8") as fh:
    json.dump(pack, fh, indent=2, ensure_ascii=False)
PYEOF
  elif [[ "${PACK_MODE}" == "cropped_png" || "${PACK_MODE}" == "cropped_webp" ]]; then
    python3 - "${TMP_DIR}/frames" "${TMP_DIR}/cropped" "${PACK_MODE}" "${WEBP_QUALITY}" <<'PYEOF'
import sys
from pathlib import Path
from PIL import Image

src_dir = Path(sys.argv[1])
dst_dir = Path(sys.argv[2])
mode = sys.argv[3]
webp_q = int(sys.argv[4])
dst_dir.mkdir(parents=True, exist_ok=True)
manifest_lines = []

for png in sorted(src_dir.glob("frame_*.png")):
    with Image.open(png) as img:
        rgba = img.convert("RGBA")
        bbox = rgba.getbbox()
        if bbox is None:
            cropped = Image.new("RGBA", (1, 1), (0, 0, 0, 0))
            x, y = 0, 0
        else:
            x, y, x2, y2 = bbox
            cropped = rgba.crop(bbox)
        if mode == "cropped_webp":
            out_name = png.with_suffix(".webp").name
            cropped.save(dst_dir / out_name, format="WEBP", quality=webp_q, method=4)
        else:
            out_name = png.name
            cropped.save(dst_dir / out_name, format="PNG", optimize=True)
        manifest_lines.append(f"{out_name}\t{x}\t{y}\t1")

(dst_dir / "frames.tsv").write_text("\n".join(manifest_lines) + "\n", encoding="utf-8")
PYEOF
    if [[ -f "${LIBPAG_ROOT}/assets/2J.pag" ]]; then
      TPL_IMG="${TMP_DIR}/cropped/frame_0045.webp"
      if [[ ! -f "${TPL_IMG}" ]]; then
        python3 -c 'from PIL import Image; import sys; Image.open(sys.argv[1]).save(sys.argv[2], format="WEBP", quality=85)' \
          "${TMP_DIR}/frames/frame_0045.png" "${TMP_DIR}/tpl_img.webp"
        TPL_IMG="${TMP_DIR}/tpl_img.webp"
      fi
      EXTRA_ARGS+=(--test-template "${LIBPAG_ROOT}/assets/2J.pag" "${TPL_IMG}" "${TMP_DIR}/template_replaced.pag")
    fi
    "${TOOLS_BUILD_DIR}/pag_packer" \
      --manifest "${TMP_DIR}/cropped/frames.tsv" \
      --output "${OUT_PAG}" \
      --width "${CFG_W}" \
      --height "${CFG_H}" \
      --fps "${CFG_FPS}" \
      "${EXTRA_ARGS[@]}" > "${TMP_DIR}/pack_summary.json"
  else
    if [[ -f "${LIBPAG_ROOT}/assets/2J.pag" ]]; then
      python3 -c 'from PIL import Image; import sys; Image.open(sys.argv[1]).save(sys.argv[2], format="WEBP", quality=85)' \
        "${TMP_DIR}/frames/frame_0045.png" "${TMP_DIR}/tpl_img.webp"
      EXTRA_ARGS+=(--test-template "${LIBPAG_ROOT}/assets/2J.pag" "${TMP_DIR}/tpl_img.webp" "${TMP_DIR}/template_replaced.pag")
    fi
    "${TOOLS_BUILD_DIR}/pag_packer" \
      --frames-dir "${TMP_DIR}/frames" \
      --output "${OUT_PAG}" \
      --width "${CFG_W}" \
      --height "${CFG_H}" \
      --fps "${CFG_FPS}" \
      "${EXTRA_ARGS[@]}" > "${TMP_DIR}/pack_summary.json"
  fi
else
  echo "BLOCKED: pag_packer binary not found at ${TOOLS_BUILD_DIR}/pag_packer. Run tools/build_tools.sh first." >&2
  exit 2
fi

if [[ "${SKIP_VERIFY}" -eq 1 ]]; then
  echo "[3/3] Skipping verification (--skip-verify). Output: ${OUT_PAG}"
  cat "${TMP_DIR}/pack_summary.json"
  exit 0
fi

# 3. Smoke verify .pag with libpag offscreen renderer and generate previews + report.json
echo "[3/3] Verifying ${OUT_PAG} with libpag offscreen renderer..."
python3 "${ROOT_DIR}/scripts/verify_pag.py" \
  --pag "${OUT_PAG}" \
  --config "${INPUT_JSON}" \
  --out-dir "${OUT_DIR}" \
  --verifier-bin "${TOOLS_BUILD_DIR}/pag_smoke_verify" \
  --frames-dir "${TMP_DIR}/frames" \
  --render-summary "${TMP_DIR}/render_summary.json" \
  --pack-summary "${TMP_DIR}/pack_summary.json" \
  --env-probe "${TMP_DIR}/env_probe.json" \
  --branch "${BRANCH}"
