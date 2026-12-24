#!/usr/bin/env python3
"""Generate deterministic RGBA transparent firework PNG sequence for PAG conversion.

Supports two JSON input modes:
  1. Drawn-firework JSON exported from web/index.html (contains non-empty "points" list).
     Uses the same launch, radial burst, drag, gravity, and shimmer physics as the web preview.
  2. Default procedural multi-shell firework JSON (width, height, fps, frames, seed).

Produces frame_0000.png .. frame_{N-1}.png with clean straight-alpha (unpremultiplied)
glowing particles so compositing on any background (dark, light, or app UI) has zero black fringe.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import time
from pathlib import Path
from typing import Any

from PIL import Image


def _parse_hex_rgb(hex_color: str) -> tuple[int, int, int]:
    s = hex_color.strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    if len(s) != 6:
        return (255, 215, 70)
    try:
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
    except ValueError:
        return (255, 215, 70)


def _make_glow_sprite(radius: int, rgb: tuple[int, int, int]) -> Image.Image:
    """Create a straight-alpha radial glow sprite (bright vivid RGB, smooth alpha falloff)."""
    size = radius * 2 + 1
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    px = img.load()
    r0, g0, b0 = rgb
    cx = float(radius)
    cy = float(radius)
    inv_r = 1.0 / max(radius, 1)

    for y in range(size):
        dy = (y - cy) * inv_r
        dy2 = dy * dy
        for x in range(size):
            dx = (x - cx) * inv_r
            dist = math.sqrt(dx * dx + dy2)
            if dist >= 1.0:
                continue
            alpha = (1.0 - dist) ** 2.2
            core = max(0.0, 1.0 - dist * 2.1)
            r = int(min(255, r0 + (255 - r0) * core))
            g = int(min(255, g0 + (255 - g0) * core))
            b = int(min(255, b0 + (255 - b0) * core))
            a = int(round(alpha * 255))
            if a > 0:
                px[x, y] = (r, g, b, a)
    return img


_RESIZE_CACHE: dict[tuple[int, int, int], Image.Image] = {}


def _blend_sprite(
    canvas: Image.Image,
    sprite: Image.Image,
    cx: float,
    cy: float,
    scale: float = 1.0,
    opacity: float = 1.0,
) -> None:
    """Alpha-composite a glow sprite onto canvas at (cx, cy) with given scale and opacity."""
    if opacity <= 0.01 or scale <= 0.05:
        return
    sw, sh = sprite.size
    tw = max(3, int(round(sw * scale)))
    th = max(3, int(round(sh * scale)))
    if tw == sw and th == sh:
        spr = sprite
    else:
        key = (id(sprite), tw, th)
        spr = _RESIZE_CACHE.get(key)
        if spr is None:
            spr = sprite.resize((tw, th), Image.Resampling.BILINEAR)
            _RESIZE_CACHE[key] = spr

    if opacity < 0.995:
        r, g, b, a = spr.split()
        a = a.point(lambda v: int(round(v * opacity)))
        spr = Image.merge("RGBA", (r, g, b, a))

    x0 = int(round(cx - tw * 0.5))
    y0 = int(round(cy - th * 0.5))
    cw, ch = canvas.size

    sx0 = max(0, -x0)
    sy0 = max(0, -y0)
    dx0 = max(0, x0)
    dy0 = max(0, y0)
    copy_w = min(tw - sx0, cw - dx0)
    copy_h = min(th - sy0, ch - dy0)
    if copy_w <= 0 or copy_h <= 0:
        return

    crop_spr = spr.crop((sx0, sy0, sx0 + copy_w, sy0 + copy_h))
    region = canvas.crop((dx0, dy0, dx0 + copy_w, dy0 + copy_h))
    composited = Image.alpha_composite(region, crop_spr)
    canvas.paste(composited, (dx0, dy0))


def _generate_burst_particles(
    rng: random.Random,
    center_x: float,
    center_y: float,
    burst_frame: int,
    color_indices: list[int],
    count: int,
    speed_scale: float,
    pattern: str,
) -> list[dict[str, Any]]:
    particles: list[dict[str, Any]] = []
    for i in range(count):
        if pattern == "star":
            theta = (2.0 * math.pi * i) / count
            star_mod = 0.58 + 0.42 * math.cos(5.0 * theta)
            speed = speed_scale * star_mod * rng.uniform(0.92, 1.08)
        elif pattern == "ring":
            theta = (2.0 * math.pi * i) / count + rng.uniform(-0.04, 0.04)
            speed = speed_scale * rng.uniform(0.94, 1.06)
        else:
            theta = rng.uniform(0.0, 2.0 * math.pi)
            speed = speed_scale * (0.35 + 0.65 * math.sqrt(rng.random()))

        particles.append(
            {
                "x0": center_x,
                "y0": center_y,
                "vx": math.cos(theta) * speed,
                "vy": math.sin(theta) * speed,
                "burst_frame": burst_frame,
                "color_idx": color_indices[i % len(color_indices)],
                "size": rng.uniform(0.55, 1.15),
                "drag": rng.uniform(0.945, 0.968),
                "gravity": rng.uniform(0.16, 0.28),
                "life": rng.uniform(55.0, 82.0),
                "twinkle_phase": rng.uniform(0.0, math.pi * 2.0),
            }
        )
    return particles


def _particle_pos(p: dict[str, Any], dt: float) -> tuple[float, float]:
    if dt <= 0.0:
        return p["x0"], p["y0"]
    drag = p["drag"]
    factor = (1.0 - (drag ** dt)) / (1.0 - drag)
    x = p["x0"] + p["vx"] * factor
    y = p["y0"] + p["vy"] * factor + 0.5 * p["gravity"] * dt * dt
    return x, y


def inspect_frame(path: Path) -> dict[str, Any]:
    """Verify a PNG frame is RGBA and neither all-black nor all-transparent."""
    with Image.open(path) as img:
        mode = img.mode
        bands = len(img.getbands())
        w, h = img.size
        rgba = img.convert("RGBA") if mode != "RGBA" else img
        r_ext, g_ext, b_ext, a_ext = rgba.getextrema()
        non_black_visible = 0
        a_hist = rgba.getchannel("A").histogram()
        non_transparent = (w * h) - a_hist[0]
        max_rgb = max(r_ext[1], g_ext[1], b_ext[1])
        bbox = rgba.getbbox()
        if bbox is not None:
            cropped = rgba.crop(bbox)
            pixel_iter = (
                cropped.get_flattened_data()
                if hasattr(cropped, "get_flattened_data")
                else cropped.getdata()
            )
            for r, g, b, a in pixel_iter:
                if a > 0 and (r > 0 or g > 0 or b > 0):
                    non_black_visible += 1
        return {
            "file": path.name,
            "mode": mode,
            "channels": bands,
            "width": w,
            "height": h,
            "alpha_min": a_ext[0],
            "alpha_max": a_ext[1],
            "rgb_max": max_rgb,
            "non_transparent_pixels": non_transparent,
            "non_black_visible_pixels": non_black_visible,
            "bbox": list(bbox) if bbox else None,
            "valid_rgba": (mode == "RGBA" and bands == 4),
            "not_all_transparent": non_transparent > 0,
            "not_all_black": non_black_visible > 0,
        }


def _build_drawn_scene(
    config: dict[str, Any],
    width: int,
    height: int,
    rng: random.Random,
) -> tuple[list[Image.Image], list[dict[str, Any]], list[dict[str, Any]], int]:
    """Build shells and particles directly from web-editor exported JSON points."""
    launch = config.get("launch", {})
    physics = config.get("physics", {})

    start_x = float(launch.get("start_x", 0.5)) * width
    start_y = float(launch.get("start_y", 0.90)) * height
    burst_x = float(launch.get("burst_x", 0.5)) * width
    burst_y = float(launch.get("burst_y", 0.42)) * height
    burst_frame = int(launch.get("burst_frame", 16))

    spread = float(physics.get("spread", 0.36))
    base_drag = float(physics.get("drag", 0.935))
    base_gravity = float(physics.get("gravity", 0.14))
    base_life = float(physics.get("life", 72.0))
    trail_steps = int(physics.get("trail_steps", 4))

    min_dim = float(min(width, height))
    unit = min_dim / 720.0

    # Cache unique RGB glow sprites (sprite 0 = Warm Gold for launch tail)
    color_to_idx: dict[tuple[int, int, int], int] = {(255, 215, 70): 0}
    sprites: list[Image.Image] = [_make_glow_sprite(22, (255, 215, 70))]

    def get_sprite_idx(hex_color: str) -> int:
        rgb = _parse_hex_rgb(hex_color)
        idx = color_to_idx.get(rgb)
        if idx is None:
            idx = len(sprites)
            color_to_idx[rgb] = idx
            sprites.append(_make_glow_sprite(22, rgb))
        return idx

    shells = [
        {
            "launch_start": 0,
            "burst_frame": burst_frame,
            "start_x": start_x,
            "start_y": start_y,
            "burst_x": burst_x,
            "burst_y": burst_y,
            "color_idx": 0,
        }
    ]

    particles: list[dict[str, Any]] = []
    for pt in config.get("points", []):
        px = float(pt.get("x", 0.0))
        py = float(pt.get("y", 0.0))
        hex_col = str(pt.get("color", "#FFD746"))
        pt_size = float(pt.get("size", 1.0))

        jx = (rng.random() - 0.5) * 0.025
        jy = (rng.random() - 0.5) * 0.025
        target_dx = (px + jx) * spread * min_dim
        target_dy = (py + jy) * spread * min_dim

        particles.append(
            {
                "x0": burst_x,
                "y0": burst_y,
                "vx": target_dx * (1.0 - base_drag),
                "vy": target_dy * (1.0 - base_drag),
                "burst_frame": burst_frame,
                "color_idx": get_sprite_idx(hex_col),
                "size": pt_size * 0.95,
                "drag": base_drag + (rng.random() - 0.5) * 0.008,
                "gravity": base_gravity * unit * (0.88 + rng.random() * 0.24),
                "life": max(65.0, base_life * (0.94 + rng.random() * 0.16)),
                "twinkle_phase": rng.uniform(0.0, math.pi * 2.0),
            }
        )

    return sprites, shells, particles, trail_steps


def _build_default_scene(
    width: int,
    height: int,
    rng: random.Random,
) -> tuple[list[Image.Image], list[dict[str, Any]], list[dict[str, Any]], int]:
    palette = [
        (255, 215, 70),   # 0: Warm Gold
        (255, 95, 145),   # 1: Sakura Pink
        (70, 225, 255),   # 2: Cyan Spark
        (255, 130, 50),   # 3: Tangerine
        (175, 120, 255),  # 4: Lavender Violet
        (120, 255, 175),  # 5: Mint Glow
    ]
    sprites = [_make_glow_sprite(22, c) for c in palette]
    unit = min(width, height) / 720.0

    shells = [
        {
            "launch_start": 0,
            "burst_frame": 16,
            "start_x": width * 0.50,
            "start_y": height * 0.90,
            "burst_x": width * 0.50,
            "burst_y": height * 0.38,
            "color_idx": 0,
        },
        {
            "launch_start": 16,
            "burst_frame": 34,
            "start_x": width * 0.30,
            "start_y": height * 0.92,
            "burst_x": width * 0.33,
            "burst_y": height * 0.32,
            "color_idx": 1,
        },
        {
            "launch_start": 28,
            "burst_frame": 48,
            "start_x": width * 0.72,
            "start_y": height * 0.92,
            "burst_x": width * 0.67,
            "burst_y": height * 0.35,
            "color_idx": 2,
        },
    ]

    particles: list[dict[str, Any]] = []
    particles.extend(
        _generate_burst_particles(
            rng, shells[0]["burst_x"], shells[0]["burst_y"], shells[0]["burst_frame"],
            [0, 3, 1], 65, 10.5 * unit, "star"
        )
    )
    particles.extend(
        _generate_burst_particles(
            rng, shells[0]["burst_x"], shells[0]["burst_y"], shells[0]["burst_frame"],
            [0, 2], 36, 5.5 * unit, "ring"
        )
    )
    particles.extend(
        _generate_burst_particles(
            rng, shells[1]["burst_x"], shells[1]["burst_y"], shells[1]["burst_frame"],
            [1, 4, 0], 52, 8.8 * unit, "chrysanthemum"
        )
    )
    particles.extend(
        _generate_burst_particles(
            rng, shells[2]["burst_x"], shells[2]["burst_y"], shells[2]["burst_frame"],
            [2, 5, 0], 56, 9.2 * unit, "star"
        )
    )
    return sprites, shells, particles, 4


def render_sequence(config: dict[str, Any], out_dir: Path) -> dict[str, Any]:
    width = int(config.get("width", 720))
    height = int(config.get("height", 720))
    fps = float(config.get("fps", 30))
    frames = int(config.get("frames", 90))
    seed = int(config.get("seed", 42))

    out_dir.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)
    flash_sprite = _make_glow_sprite(48, (255, 240, 190))
    unit = min(width, height) / 720.0

    drawn_points = config.get("points")
    is_drawn = isinstance(drawn_points, list) and len(drawn_points) > 0
    if is_drawn:
        sprites, shells, particles, trail_steps = _build_drawn_scene(config, width, height, rng)
    else:
        sprites, shells, particles, trail_steps = _build_default_scene(width, height, rng)

    t0 = time.perf_counter()
    for f in range(frames):
        canvas = Image.new("RGBA", (width, height), (0, 0, 0, 0))

        # 1. Rising shells & ascent trails
        for sh in shells:
            if sh["launch_start"] <= f <= sh["burst_frame"]:
                span = max(1, sh["burst_frame"] - sh["launch_start"])
                prog = (f - sh["launch_start"]) / span
                for step in range(5):
                    tp = max(0.0, prog - step * 0.055)
                    te = 1.0 - (1.0 - tp) ** 1.8
                    px = sh["start_x"] + (sh["burst_x"] - sh["start_x"]) * te
                    py = sh["start_y"] + (sh["burst_y"] - sh["start_y"]) * te
                    op = (1.0 - step * 0.19) * 0.95
                    sc = (0.85 - step * 0.12) * unit
                    _blend_sprite(canvas, sprites[sh["color_idx"]], px, py, scale=sc, opacity=op)

            # Burst flash bloom
            dt_flash = f - sh["burst_frame"]
            if 0 <= dt_flash <= 4:
                flash_op = max(0.0, 1.0 - dt_flash * 0.23)
                flash_sc = (0.7 + dt_flash * 0.35) * unit
                _blend_sprite(
                    canvas, flash_sprite, sh["burst_x"], sh["burst_y"],
                    scale=flash_sc, opacity=flash_op
                )

        # 2. Burst particles & luminous trails
        for p in particles:
            dt = f - p["burst_frame"]
            if dt < 0 or dt > p["life"]:
                continue
            life_frac = dt / p["life"]
            base_alpha = (1.0 - life_frac) ** (1.15 if is_drawn else 1.25)
            if life_frac > 0.52:
                twinkle = 0.65 + 0.35 * math.sin(f * 0.85 + p["twinkle_phase"])
                base_alpha *= twinkle

            spr = sprites[p["color_idx"]]
            for t_idx in range(trail_steps):
                t_dt = dt - t_idx * 0.72
                if t_dt < 0:
                    continue
                px, py = _particle_pos(p, t_dt)
                fade = (1.0 - t_idx / max(1, trail_steps)) ** 1.45
                op = base_alpha * fade
                sc = p["size"] * (0.62 - t_idx * 0.095) * unit
                _blend_sprite(canvas, spr, px, py, scale=sc, opacity=op)

        out_path = out_dir / f"frame_{f:04d}.png"
        canvas.save(out_path, format="PNG", compress_level=3)

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)

    sample_indices = sorted({0, frames // 2, max(0, frames - 1)})
    samples = [inspect_frame(out_dir / f"frame_{idx:04d}.png") for idx in sample_indices]
    all_ok = all(
        s["valid_rgba"] and s["not_all_transparent"] and s["not_all_black"]
        for s in samples
    )

    return {
        "mode": "drawn" if is_drawn else "procedural_default",
        "drawn_points_count": len(drawn_points) if is_drawn else 0,
        "width": width,
        "height": height,
        "fps": fps,
        "frames": frames,
        "seed": seed,
        "render_time_ms": elapsed_ms,
        "samples": samples,
        "sample_check_passed": all_ok,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Render RGBA transparent firework PNG sequence from JSON.")
    parser.add_argument("--config", required=True, help="Path to firework.json (default or web-editor exported)")
    parser.add_argument("--out-dir", required=True, help="Output directory for frame_XXXX.png")
    parser.add_argument("--summary-json", default="", help="Optional path to write frame render summary JSON")
    args = parser.parse_args()

    with open(args.config, "r", encoding="utf-8") as fh:
        config = json.load(fh)

    summary = render_sequence(config, Path(args.out_dir))
    if args.summary_json:
        Path(args.summary_json).parent.mkdir(parents=True, exist_ok=True)
        with open(args.summary_json, "w", encoding="utf-8") as fh:
            json.dump(summary, fh, indent=2, ensure_ascii=False)

    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0 if summary["sample_check_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
