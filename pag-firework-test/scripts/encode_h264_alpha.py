#!/usr/bin/env python3
"""Encode RGBA PNG sequence into PAG-compatible RGB+Alpha side-by-side H.264 Annex-B bitstream.

Matches Tencent/libpag VideoSequence + GLSLTextureEffect expectations for Android/iOS:
  - Straight (unpremultiplied) RGB in [0, W) with 4px RGB edge bleed into A==0 pixels
    so YUV 4:2:0 chroma subsampling never introduces black fringes around glowing particles.
  - 16px macroblock-aligned seam padding between RGB and Alpha regions (alphaStartX = W + 16)
    so neither H.264 16x16 macroblocks nor GPU bilinear filtering bleed across the seam.
  - Alpha stored as grayscale (A, A, A) in [alphaStartX, alphaStartX + W), mapped by ffmpeg
    into BT.601 limited-range Y [16..235] matching libpag's GLSLTextureEffect formula.
  - Main Profile Level 4.0, yuv420p, BT.601 limited range, zero B-frames (-bf 0), single slice,
    Annex-B start codes for universal Android MediaCodec / iOS VideoToolbox / libavc decoding.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import time
from pathlib import Path

from PIL import Image, ImageFilter


def bleed_rgb_into_transparent(rgba: Image.Image, radius_px: int = 4) -> Image.Image:
    """Dilate visible straight RGB colors outward into fully transparent (A==0) pixels.

    Uses Pillow MaxFilter on RGB masked only into A==0 regions so visible pixels stay untouched
    while transparent neighbors inherit bright firework colors instead of (0, 0, 0).
    """
    r, g, b, a = rgba.split()
    rgb = Image.merge("RGB", (r, g, b))

    # Binary mask: 255 where pixel already has alpha > 0, 0 where fully transparent
    solid_mask = a.point(lambda v: 255 if v > 0 else 0)
    cur_rgb = rgb
    cur_mask = solid_mask

    for _ in range(radius_px):
        # 3x3 max filter dilates bright particle RGB outward by 1px per iteration
        dilated_rgb = cur_rgb.filter(ImageFilter.MaxFilter(3))
        # Preserve original pixels where cur_mask == 255; fill only newly reached transparent neighbors
        cur_rgb = Image.composite(cur_rgb, dilated_rgb, cur_mask)
        cur_mask = cur_mask.filter(ImageFilter.MaxFilter(3))

    return cur_rgb


def build_split_rgb_frame(
    rgba: Image.Image,
    width: int,
    height: int,
    alpha_start_x: int,
    bleed_px: int = 4,
) -> Image.Image:
    """Construct [RGB (bleed-padded) | seam padding | Alpha grayscale] RGB24 frame."""
    total_w = alpha_start_x + width
    if total_w % 2 != 0:
        total_w += 1
    total_h = height if height % 2 == 0 else height + 1

    out = Image.new("RGB", (total_w, total_h), (0, 0, 0))

    rgb_bleed = bleed_rgb_into_transparent(rgba, radius_px=bleed_px) if bleed_px > 0 else rgba.convert("RGB")
    alpha_l = rgba.getchannel("A")
    alpha_rgb = Image.merge("RGB", (alpha_l, alpha_l, alpha_l))

    out.paste(rgb_bleed, (0, 0))
    out.paste(alpha_rgb, (alpha_start_x, 0))

    # Fill seam padding between RGB right edge and Alpha left edge (matching PAG FillYUVPadding)
    pad_w = alpha_start_x - width
    if pad_w > 0:
        half = pad_w // 2
        rgb_right_col = rgb_bleed.crop((width - 1, 0, width, height)).resize((half, height), Image.Resampling.NEAREST)
        alpha_left_col = alpha_rgb.crop((0, 0, 1, height)).resize((pad_w - half, height), Image.Resampling.NEAREST)
        out.paste(rgb_right_col, (width, 0))
        out.paste(alpha_left_col, (width + half, 0))

    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="Encode RGBA PNG sequence into H.264 RGB+Alpha Annex-B stream.")
    parser.add_argument("--frames-dir", required=True, help="Directory containing frame_XXXX.png")
    parser.add_argument("--output", required=True, help="Output .h264 Annex-B file path")
    parser.add_argument("--width", type=int, required=True)
    parser.add_argument("--height", type=int, required=True)
    parser.add_argument("--fps", type=float, default=30.0)
    parser.add_argument("--crf", type=int, default=22, help="x264 CRF quality (lower=higher quality, 20-26 typical)")
    parser.add_argument("--preset", default="medium", help="x264 preset")
    parser.add_argument("--gop", type=int, default=30, help="Keyframe interval in frames")
    parser.add_argument("--seam-pad", type=int, default=16, help="Padding px between RGB and Alpha (16=macroblock aligned)")
    parser.add_argument("--bleed-px", type=int, default=4, help="RGB color dilation px into transparent region")
    args = parser.parse_args()

    frames_dir = Path(args.frames_dir)
    pngs = sorted(frames_dir.glob("frame_*.png"))
    if not pngs:
        raise SystemExit(f"No frame_*.png found in {frames_dir}")

    # Align width/height to even, align alpha_start_x to macroblock boundary if seam_pad is 16
    alpha_start_x = args.width + args.seam_pad
    if alpha_start_x % 2 != 0:
        alpha_start_x += 1
    video_w = alpha_start_x + args.width
    if video_w % 2 != 0:
        video_w += 1
    video_h = args.height if args.height % 2 == 0 else args.height + 1

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    # BT.601 limited range (smpte170m + tv) matches libpag VideoSequenceDemuxer::format.colorSpace = BT601_LIMITED
    ffmpeg_cmd = [
        "ffmpeg",
        "-y",
        "-loglevel", "error",
        "-f", "rawvideo",
        "-pix_fmt", "rgb24",
        "-s", f"{video_w}x{video_h}",
        "-r", str(args.fps),
        "-i", "pipe:0",
        "-vf", "scale=in_color_matrix=bt601:out_color_matrix=bt601:out_range=tv",
        "-c:v", "libx264",
        "-profile:v", "main",
        "-level:v", "4.0",
        "-pix_fmt", "yuv420p",
        "-bf", "0",
        "-g", str(args.gop),
        "-keyint_min", str(args.gop),
        "-crf", str(args.crf),
        "-preset", args.preset,
        "-colorspace", "smpte170m",
        "-color_primaries", "smpte170m",
        "-color_trc", "smpte170m",
        "-color_range", "tv",
        "-x264-params", "annexb=1:repeat-headers=1:aud=0:slices=1",
        "-f", "h264",
        str(out_path),
    ]

    t0 = time.perf_counter()
    proc = subprocess.Popen(ffmpeg_cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin is not None

    for png in pngs:
        with Image.open(png) as img:
            rgba = img.convert("RGBA")
            if rgba.size != (args.width, args.height):
                rgba = rgba.resize((args.width, args.height), Image.Resampling.BILINEAR)
            split_frame = build_split_rgb_frame(
                rgba,
                width=args.width,
                height=args.height,
                alpha_start_x=alpha_start_x,
                bleed_px=args.bleed_px,
            )
            proc.stdin.write(split_frame.tobytes())

    proc.stdin.close()
    stderr_out = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
    ret = proc.wait()
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)

    if ret != 0:
        raise SystemExit(f"ffmpeg failed (exit={ret}): {stderr_out}")

    summary = {
        "status": "ok",
        "h264_path": str(out_path),
        "h264_bytes": out_path.stat().st_size,
        "frames": len(pngs),
        "content_width": args.width,
        "content_height": args.height,
        "video_width": video_w,
        "video_height": video_h,
        "alpha_start_x": alpha_start_x,
        "alpha_start_y": 0,
        "crf": args.crf,
        "preset": args.preset,
        "bleed_px": args.bleed_px,
        "ffmpeg_time_ms": elapsed_ms,
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
