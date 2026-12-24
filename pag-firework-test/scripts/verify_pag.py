#!/usr/bin/env python3
"""Verify .pag artifact size, header, libpag offscreen load/seek/render, and alpha compositing."""

from __future__ import annotations

import argparse
import json
import os
import struct
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw


def parse_pag_header(pag_path: Path) -> dict[str, Any]:
    size = pag_path.stat().st_size if pag_path.exists() else 0
    if size < 9:
        return {"valid_magic": False, "file_size_bytes": size}
    with open(pag_path, "rb") as fh:
        hdr = fh.read(9)
    magic = hdr[0:3].decode("ascii", errors="replace")
    version = hdr[3]
    body_len = struct.unpack("<I", hdr[4:8])[0]
    compression = hdr[8]
    return {
        "valid_magic": (magic == "PAG"),
        "magic": magic,
        "version": version,
        "body_length_bytes": body_len,
        "compression_algorithm": compression,
        "file_size_bytes": size,
    }


def analyze_alpha_quality(img: Image.Image) -> dict[str, Any]:
    """Audit translucent edge pixels for dark fringes/gray haloes and check border clipping."""
    w, h = img.size
    px_iter = img.get_flattened_data() if hasattr(img, "get_flattened_data") else img.getdata()

    non_transparent = 0
    translucent_count = 0
    dark_fringe_count = 0
    low_sat_gray_fringe = 0
    translucent_luma_sum = 0.0

    for r, g, b, a in px_iter:
        if a == 0:
            continue
        non_transparent += 1
        if 4 <= a <= 128:
            translucent_count += 1
            max_c = max(r, g, b)
            min_c = min(r, g, b)
            luma = 0.2126 * r + 0.7152 * g + 0.0722 * b
            translucent_luma_sum += luma
            # Premultiplication/black-edge bug manifests as very dark RGB on translucent edges
            if max_c < 40:
                dark_fringe_count += 1
            # Muddy dark-gray halo on bright firework glows (excludes bright silver-white Mg strobe sparks)
            if (max_c - min_c) < 15 and 35 <= max_c <= 130:
                low_sat_gray_fringe += 1

    bbox = img.getbbox()
    clipped_edges = {
        "left": bool(bbox and bbox[0] == 0),
        "top": bool(bbox and bbox[1] == 0),
        "right": bool(bbox and bbox[2] >= w),
        "bottom": bool(bbox and bbox[3] >= h),
    }

    dark_fringe_ratio = (dark_fringe_count / translucent_count) if translucent_count else 0.0
    gray_fringe_ratio = (low_sat_gray_fringe / translucent_count) if translucent_count else 0.0
    avg_edge_luma = (translucent_luma_sum / translucent_count) if translucent_count else 0.0

    return {
        "non_transparent_pixels": non_transparent,
        "translucent_edge_pixels": translucent_count,
        "dark_fringe_pixels": dark_fringe_count,
        "dark_fringe_ratio": round(dark_fringe_ratio, 6),
        "gray_fringe_pixels": low_sat_gray_fringe,
        "gray_fringe_ratio": round(gray_fringe_ratio, 6),
        "avg_translucent_luma": round(avg_edge_luma, 2),
        "bbox": list(bbox) if bbox else None,
        "clipped_edges": clipped_edges,
        "clean_alpha_edges": (dark_fringe_ratio < 0.02 and gray_fringe_ratio < 0.05),
    }


def compare_rgba_images(rendered: Image.Image, reference: Image.Image) -> dict[str, Any]:
    if rendered.size != reference.size:
        return {"comparable": False, "reason": "size_mismatch"}
    d1 = rendered.get_flattened_data() if hasattr(rendered, "get_flattened_data") else rendered.getdata()
    d2 = reference.get_flattened_data() if hasattr(reference, "get_flattened_data") else reference.getdata()
    max_diff = 0
    sum_abs = 0
    total = rendered.size[0] * rendered.size[1] * 4
    for p1, p2 in zip(d1, d2):
        for c1, c2 in zip(p1, p2):
            diff = abs(c1 - c2)
            if diff > max_diff:
                max_diff = diff
            sum_abs += diff
    return {
        "comparable": True,
        "max_channel_diff": max_diff,
        "mean_abs_error": round(sum_abs / max(1, total), 4),
    }


def build_composite_strip(
    panels: list[tuple[str, Image.Image]],
    bg_rgb: tuple[int, int, int],
    text_rgb: tuple[int, int, int],
    border_rgb: tuple[int, int, int],
) -> Image.Image:
    """Create a 1:1 native-pixel triptych (0% | 50% | 100%) composited onto bg_rgb."""
    assert panels
    pw, ph = panels[0][1].size
    header_h = 36
    gap = 4
    total_w = pw * len(panels) + gap * (len(panels) - 1)
    total_h = ph + header_h

    strip = Image.new("RGB", (total_w, total_h), bg_rgb)
    draw = ImageDraw.Draw(strip)

    bg_panel = Image.new("RGBA", (pw, ph), (*bg_rgb, 255))
    for i, (label, rgba_img) in enumerate(panels):
        x0 = i * (pw + gap)
        comp = Image.alpha_composite(bg_panel, rgba_img).convert("RGB")
        strip.paste(comp, (x0, header_h))
        # Header label & subtle divider
        draw.rectangle([x0, 0, x0 + pw - 1, header_h - 1], fill=bg_rgb)
        draw.line([x0, header_h - 1, x0 + pw - 1, header_h - 1], fill=border_rgb, width=1)
        draw.text((x0 + 14, 10), label, fill=text_rgb)
        if i > 0:
            draw.rectangle([x0 - gap, 0, x0 - 1, total_h - 1], fill=border_rgb)
    return strip


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify .pag file via libpag offscreen rendering.")
    parser.add_argument("--pag", required=True, help="Path to output .pag file")
    parser.add_argument("--config", required=True, help="Path to input/firework.json")
    parser.add_argument("--out-dir", required=True, help="Output directory for previews and report.json")
    parser.add_argument("--verifier-bin", default="", help="Path to pag_smoke_verify native binary")
    parser.add_argument("--frames-dir", default="", help="Optional source frames dir for pixel round-trip comparison")
    parser.add_argument("--render-summary", default="", help="Optional path to render_frames summary JSON")
    parser.add_argument("--pack-summary", default="", help="Optional path to pag_packer summary JSON")
    parser.add_argument("--env-probe", default="", help="Optional path to environment probe JSON")
    parser.add_argument("--branch", default="B", help="Conversion branch executed (A or B)")
    args = parser.parse_args()

    pag_path = Path(args.pag)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    with open(args.config, "r", encoding="utf-8") as fh:
        config = json.load(fh)

    def _load_optional_json(p: str) -> Any:
        if p and Path(p).exists():
            with open(p, "r", encoding="utf-8") as fh:
                return json.load(fh)
        return None

    env_probe = _load_optional_json(args.env_probe)
    render_summary = _load_optional_json(args.render_summary)
    pack_summary = _load_optional_json(args.pack_summary)

    header_info = parse_pag_header(pag_path)
    pag_non_empty = pag_path.exists() and header_info["file_size_bytes"] > 0 and header_info["valid_magic"]

    report: dict[str, Any] = {
        "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "branch": args.branch,
        "input_config": config,
        "environment": env_probe,
        "render_frames": render_summary,
        "conversion": pack_summary,
        "pag_artifact": {
            "path": str(pag_path),
            "exists": pag_path.exists(),
            "non_empty_valid_header": pag_non_empty,
            **header_info,
        },
        "libpag_smoke": None,
        "compositing_audit": None,
        "previews": {},
        "status": "FAILED",
        "blockers": [],
    }

    if not pag_non_empty:
        report["blockers"].append("Output .pag file is missing, empty, or lacks PAG magic header.")
        with open(out_dir / "report.json", "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=2, ensure_ascii=False)
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return 2

    verifier = Path(args.verifier_bin) if args.verifier_bin else None
    if verifier is None or not verifier.exists():
        report["blockers"].append("Native libpag smoke verifier binary not found.")
        with open(out_dir / "report.json", "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=2, ensure_ascii=False)
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return 3

    with tempfile.TemporaryDirectory(prefix="pag_verify_") as tmp_str:
        tmp_dir = Path(tmp_str)
        smoke_json_path = tmp_dir / "smoke.json"
        cmd = [
            str(verifier),
            "--pag", str(pag_path),
            "--out-dir", str(tmp_dir),
            "--json-out", str(smoke_json_path),
        ]
        t0 = time.perf_counter()
        proc = subprocess.run(cmd, capture_output=True, text=True)
        verify_wall_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        if proc.returncode != 0 or not smoke_json_path.exists():
            report["libpag_smoke"] = {
                "exit_code": proc.returncode,
                "wall_time_ms": verify_wall_ms,
                "stdout": proc.stdout,
                "stderr": proc.stderr,
                "crashed": proc.returncode < 0,
            }
            report["blockers"].append(f"libpag smoke verifier failed with exit code {proc.returncode}")
            with open(out_dir / "report.json", "w", encoding="utf-8") as fh:
                json.dump(report, fh, indent=2, ensure_ascii=False)
            print(json.dumps(report, indent=2, ensure_ascii=False))
            return 4

        smoke = json.loads(smoke_json_path.read_text(encoding="utf-8"))
        smoke["exit_code"] = proc.returncode
        smoke["wall_time_ms"] = verify_wall_ms
        smoke["crashed"] = False
        if proc.stdout.strip():
            smoke["decoder_log"] = proc.stdout.strip()
        report["libpag_smoke"] = smoke

        w = int(smoke["width"])
        h = int(smoke["height"])
        panels: list[tuple[str, Image.Image]] = []
        audits: dict[str, Any] = {}

        for seek in smoke.get("seeks", []):
            label = seek["label"]
            raw_path = Path(seek["raw_rgba_path"])
            raw_bytes = raw_path.read_bytes()
            rgba_img = Image.frombytes("RGBA", (w, h), raw_bytes)
            title = f"{label} (progress={seek['progress']}, frame={seek['current_frame']})"
            panels.append((title, rgba_img))

            audit = analyze_alpha_quality(rgba_img)
            if args.frames_dir:
                ref_path = Path(args.frames_dir) / f"frame_{int(seek['current_frame']):04d}.png"
                if ref_path.exists():
                    with Image.open(ref_path) as ref_img:
                        audit["roundtrip_vs_source_png"] = compare_rgba_images(
                            rgba_img, ref_img.convert("RGBA")
                        )
            audits[label] = audit

        preview_black = build_composite_strip(
            panels, bg_rgb=(0, 0, 0), text_rgb=(235, 235, 235), border_rgb=(60, 60, 60)
        )
        preview_white = build_composite_strip(
            panels, bg_rgb=(255, 255, 255), text_rgb=(25, 25, 25), border_rgb=(200, 200, 200)
        )

        black_path = out_dir / "preview_black.png"
        white_path = out_dir / "preview_white.png"
        preview_black.save(black_path, format="PNG")
        preview_white.save(white_path, format="PNG")

        # Also save raw uncomposited transparent RGBA frame (50%) to prove true alpha background
        transparent_path = out_dir / "preview_transparent_50pct.png"
        if len(panels) >= 2:
            panels[1][1].save(transparent_path, format="PNG")

        transparent_bg_ok = all(
            (w * h - a["non_transparent_pixels"]) > int(w * h * 0.25)
            for a in audits.values()
        )

        report["previews"] = {
            "preview_black": str(black_path),
            "preview_white": str(white_path),
            "preview_transparent_50pct": str(transparent_path) if transparent_path.exists() else None,
            "strip_size": list(preview_black.size),
        }
        report["compositing_audit"] = audits

        all_clean_edges = all(a["clean_alpha_edges"] for a in audits.values())
        all_non_empty = all(a["non_transparent_pixels"] > 0 for a in audits.values())
        dims_match = (w == int(config["width"]) and h == int(config["height"]))
        fps_match = abs(float(smoke["frame_rate"]) - float(config["fps"])) < 0.01

        passed = (
            pag_non_empty
            and smoke.get("loaded", False)
            and smoke.get("all_seeks_ok", False)
            and dims_match
            and fps_match
            and all_non_empty
            and transparent_bg_ok
            and all_clean_edges
        )
        report["checks"] = {
            "pag_non_empty_and_valid_header": pag_non_empty,
            "libpag_loaded_without_crash": bool(smoke.get("loaded", False)),
            "libpag_seek_0_50_100_ok": bool(smoke.get("all_seeks_ok", False)),
            "dimensions_match_config": dims_match,
            "fps_match_config": fps_match,
            "all_seek_frames_non_empty": all_non_empty,
            "transparent_background_verified": transparent_bg_ok,
            "alpha_edges_clean_no_dark_or_gray_fringe": all_clean_edges,
        }
        report["status"] = "PASS" if passed else "WARN"

    report_path = out_dir / "report.json"
    with open(report_path, "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2, ensure_ascii=False)

    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
