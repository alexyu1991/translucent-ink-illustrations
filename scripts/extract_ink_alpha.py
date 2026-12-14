#!/usr/bin/env python3
"""
Convert white-background hand-painted / AI illustrations into true
variable-opacity semi-transparent RGBA PNGs (Color-to-Alpha pigment extraction).

Works with Python 3.9+ and Pillow only (automatically uses NumPy if installed
for faster batch throughput).
"""

from __future__ import annotations

import argparse
import math
import statistics
import sys
from pathlib import Path
from typing import Iterable, Tuple

from PIL import Image, ImageDraw

try:
    import numpy as np  # type: ignore

    HAS_NUMPY = True
except ImportError:
    HAS_NUMPY = False

SUPPORTED_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}


def _pixels(im: Image.Image):
    """Compatibility helper avoiding Pillow 14 deprecation warnings."""
    if hasattr(im, "get_flattened_data"):
        return im.get_flattened_data()
    return im.getdata()


def estimate_paper_white(im: Image.Image) -> Tuple[float, float, float]:
    """Estimate near-white paper tone from the 4 corners of an RGB image."""
    w, h = im.size
    patch = max(4, min(24, w // 20, h // 20))
    boxes = [
        (0, 0, patch, patch),
        (w - patch, 0, w, patch),
        (0, h - patch, patch, h),
        (w - patch, h - patch, w, h),
    ]
    rs, gs, bs = [], [], []
    for box in boxes:
        crop = im.crop(box)
        for r, g, b in _pixels(crop):
            rs.append(r)
            gs.append(g)
            bs.append(b)
    wr = statistics.median(rs)
    wg = statistics.median(gs)
    wb = statistics.median(bs)
    # Only calibrate if the border actually looks like light paper.
    if min(wr, wg, wb) >= 210:
        return (float(wr), float(wg), float(wb))
    return (255.0, 255.0, 255.0)


def _color_to_alpha_numpy(
    im: Image.Image,
    paper_rgb: Tuple[float, float, float],
    white_threshold: float,
    alpha_gamma: float,
    opaque_threshold: float = 0.0,
) -> Image.Image:
    arr = np.asarray(im, dtype=np.float32)
    wr, wg, wb = paper_rgb
    r = np.clip(arr[:, :, 0] / max(wr, 1.0), 0.0, 1.0)
    g = np.clip(arr[:, :, 1] / max(wg, 1.0), 0.0, 1.0)
    b = np.clip(arr[:, :, 2] / max(wb, 1.0), 0.0, 1.0)

    w_share = np.minimum(np.minimum(r, g), b)
    raw_alpha = 1.0 - w_share

    # Map [noise_floor, 1 - opaque_threshold] -> [0, 1].
    # When opaque_threshold == 0 (default), dark strokes retain natural watercolor translucency.
    # When opaque_threshold > 0 (e.g. 0.15), pixels with min(R,G,B) <= opaque_threshold become 100% solid.
    noise_floor = max(0.0, 1.0 - white_threshold)
    opaque_cap = max(noise_floor + 1e-4, 1.0 - max(0.0, min(0.95, opaque_threshold)))
    span = opaque_cap - noise_floor
    if noise_floor > 0.0 or opaque_threshold > 0.0:
        alpha_base = np.clip((raw_alpha - noise_floor) / span, 0.0, 1.0)
    else:
        alpha_base = raw_alpha

    # Un-premultiply white paper using alpha_unmix = max(raw_alpha, alpha_base) so:
    # - opaque dark strokes (alpha_base == 1.0) preserve exact original dark color C
    # - translucent washes stay physically accurate on white with zero channel clipping
    alpha_unmix = np.maximum(raw_alpha, alpha_base)
    safe_a = np.where(alpha_unmix > 1e-5, alpha_unmix, 1.0)
    pr = np.where(alpha_unmix > 1e-5, np.clip((r - (1.0 - alpha_unmix)) / safe_a, 0.0, 1.0), 0.0)
    pg = np.where(alpha_unmix > 1e-5, np.clip((g - (1.0 - alpha_unmix)) / safe_a, 0.0, 1.0), 0.0)
    pb = np.where(alpha_unmix > 1e-5, np.clip((b - (1.0 - alpha_unmix)) / safe_a, 0.0, 1.0), 0.0)

    alpha = alpha_base
    if abs(alpha_gamma - 1.0) > 1e-4:
        alpha = np.power(alpha, alpha_gamma)

    # Zero out RGB wherever alpha rounds to 0 to keep PNG cleanly compressible.
    a_u8 = np.rint(alpha * 255.0).astype(np.uint8)
    mask = a_u8 > 0
    out = np.zeros((arr.shape[0], arr.shape[1], 4), dtype=np.uint8)
    out[:, :, 0] = np.where(mask, np.rint(pr * 255.0).astype(np.uint8), 0)
    out[:, :, 1] = np.where(mask, np.rint(pg * 255.0).astype(np.uint8), 0)
    out[:, :, 2] = np.where(mask, np.rint(pb * 255.0).astype(np.uint8), 0)
    out[:, :, 3] = a_u8
    return Image.fromarray(out, mode="RGBA")


def _color_to_alpha_pillow(
    im: Image.Image,
    paper_rgb: Tuple[float, float, float],
    white_threshold: float,
    alpha_gamma: float,
    opaque_threshold: float = 0.0,
) -> Image.Image:
    wr, wg, wb = paper_rgb
    inv_r = 1.0 / max(wr, 1.0)
    inv_g = 1.0 / max(wg, 1.0)
    inv_b = 1.0 / max(wb, 1.0)
    noise_floor = max(0.0, 1.0 - white_threshold)
    opaque_cap = max(noise_floor + 1e-4, 1.0 - max(0.0, min(0.95, opaque_threshold)))
    inv_span = 1.0 / (opaque_cap - noise_floor)
    use_gamma = abs(alpha_gamma - 1.0) > 1e-4

    src = _pixels(im)
    out = []
    append = out.append
    for rr, gg, bb in src:
        r = rr * inv_r
        if r > 1.0:
            r = 1.0
        g = gg * inv_g
        if g > 1.0:
            g = 1.0
        b = bb * inv_b
        if b > 1.0:
            b = 1.0

        w_share = r if r < g else g
        if b < w_share:
            w_share = b

        raw_a = 1.0 - w_share
        if raw_a <= noise_floor:
            append((0, 0, 0, 0))
            continue

        a_base = (raw_a - noise_floor) * inv_span
        if a_base > 1.0:
            a_base = 1.0
        a_out = math.pow(a_base, alpha_gamma) if use_gamma else a_base
        a_u8 = int(a_out * 255.0 + 0.5)
        if a_u8 <= 0:
            append((0, 0, 0, 0))
            continue
        if a_u8 > 255:
            a_u8 = 255

        a_unmix = a_base if a_base > raw_a else raw_a
        inv_a = 255.0 / a_unmix
        base = 1.0 - a_unmix
        pr = int((r - base) * inv_a + 0.5)
        pg = int((g - base) * inv_a + 0.5)
        pb = int((b - base) * inv_a + 0.5)
        pr = 0 if pr < 0 else (255 if pr > 255 else pr)
        pg = 0 if pg < 0 else (255 if pg > 255 else pg)
        pb = 0 if pb < 0 else (255 if pb > 255 else pb)
        append((pr, pg, pb, a_u8))

    res = Image.new("RGBA", im.size)
    res.putdata(out)
    return res


def center_on_square_canvas(
    im: Image.Image,
    canvas_size: int,
    padding_ratio: float,
    bbox_alpha_threshold: int = 10,
) -> Image.Image:
    """Trim transparent margins and optically center the motif on a square canvas."""
    alpha = im.getchannel("A")
    mask = alpha.point(lambda v: 255 if v >= bbox_alpha_threshold else 0)
    bbox = mask.getbbox()
    if not bbox:
        return Image.new("RGBA", (canvas_size, canvas_size), (0, 0, 0, 0))

    # Keep a tiny 2px safety halo around the threshold bbox so faint feathered strokes aren't clipped.
    x0 = max(0, bbox[0] - 2)
    y0 = max(0, bbox[1] - 2)
    x1 = min(im.width, bbox[2] + 2)
    y1 = min(im.height, bbox[3] + 2)
    cropped = im.crop((x0, y0, x1, y1))

    inner = max(16, int(round(canvas_size * (1.0 - 2.0 * padding_ratio))))
    scale = min(inner / cropped.width, inner / cropped.height)
    new_w = max(1, int(round(cropped.width * scale)))
    new_h = max(1, int(round(cropped.height * scale)))
    resized = cropped.resize((new_w, new_h), Image.Resampling.LANCZOS)

    canvas = Image.new("RGBA", (canvas_size, canvas_size), (0, 0, 0, 0))
    ox = (canvas_size - new_w) // 2
    oy = (canvas_size - new_h) // 2
    canvas.paste(resized, (ox, oy))
    return canvas


def render_translucency_preview(rgba: Image.Image, out_path: Path, cell: int = 420) -> None:
    """Render a 4-panel proof strip (checkerboard, grid paper, kraft, sage) for QA."""
    im_s = rgba.resize((cell, cell), Image.Resampling.LANCZOS)
    sheet = Image.new("RGBA", (cell * 4, cell), (255, 255, 255, 255))
    draw = ImageDraw.Draw(sheet)

    # Panel 1: PNG transparency checkerboard
    sq = 20
    for y in range(0, cell, sq):
        for x in range(0, cell, sq):
            c = (238, 238, 238, 255) if ((x // sq) + (y // sq)) % 2 == 0 else (214, 214, 214, 255)
            draw.rectangle([x, y, x + sq, y + sq], fill=c)

    # Panel 2: Grid notebook paper
    x1 = cell
    draw.rectangle([x1, 0, x1 + cell, cell], fill=(249, 246, 239, 255))
    for gx in range(x1, x1 + cell, 24):
        draw.line([(gx, 0), (gx, cell)], fill=(208, 216, 224, 255), width=1)
    for gy in range(0, cell, 24):
        draw.line([(x1, gy), (x1 + cell, gy)], fill=(208, 216, 224, 255), width=1)

    # Panel 3: Warm kraft paper
    x2 = cell * 2
    draw.rectangle([x2, 0, x2 + cell, cell], fill=(200, 172, 136, 255))

    # Panel 4: Muted sage cardstock
    x3 = cell * 3
    draw.rectangle([x3, 0, x3 + cell, cell], fill=(184, 198, 185, 255))

    for ox in (0, x1, x2, x3):
        sheet.alpha_composite(im_s, (ox, 0))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.convert("RGB").save(out_path, quality=92)


def extract_image(
    im: Image.Image,
    *,
    calibrate: bool = True,
    white_threshold: float = 0.985,
    alpha_gamma: float = 1.0,
    opaque_threshold: float = 0.0,
    canvas_size: int | None = 1024,
    padding_ratio: float = 0.11,
) -> Image.Image:
    """Convert an input PIL Image on white background into a true translucent RGBA PNG."""
    if im.mode == "RGBA":
        # Flatten onto pure white first in case the input has opaque white + minor alpha.
        bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
        bg.alpha_composite(im)
        rgb = bg.convert("RGB")
    else:
        rgb = im.convert("RGB")

    paper_rgb = estimate_paper_white(rgb) if calibrate else (255.0, 255.0, 255.0)
    if HAS_NUMPY:
        rgba = _color_to_alpha_numpy(rgb, paper_rgb, white_threshold, alpha_gamma, opaque_threshold)
    else:
        rgba = _color_to_alpha_pillow(rgb, paper_rgb, white_threshold, alpha_gamma, opaque_threshold)

    if canvas_size is not None and canvas_size > 0:
        rgba = center_on_square_canvas(rgba, canvas_size, padding_ratio)
    return rgba


def extract_file(
    src_path: Path,
    dst_path: Path,
    *,
    calibrate: bool = True,
    white_threshold: float = 0.985,
    alpha_gamma: float = 1.0,
    opaque_threshold: float = 0.0,
    canvas_size: int | None = 1024,
    padding_ratio: float = 0.11,
    preview_path: Path | None = None,
) -> Image.Image:
    im = Image.open(src_path)
    rgba = extract_image(
        im,
        calibrate=calibrate,
        white_threshold=white_threshold,
        alpha_gamma=alpha_gamma,
        opaque_threshold=opaque_threshold,
        canvas_size=canvas_size,
        padding_ratio=padding_ratio,
    )
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dst_path.with_suffix(dst_path.suffix + ".tmp")
    rgba.save(tmp_path, format="PNG", optimize=True)
    tmp_path.replace(dst_path)

    if preview_path is not None:
        render_translucency_preview(rgba, preview_path)
    return rgba


def iter_images(folder: Path) -> Iterable[Path]:
    for p in sorted(folder.iterdir()):
        if p.is_file() and p.suffix.lower() in SUPPORTED_EXTS:
            yield p


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Extract true variable-opacity ink/watercolor alpha channel from white-background illustrations."
    )
    parser.add_argument("input", type=Path, help="Input image file or directory of white-background images.")
    parser.add_argument("output", type=Path, help="Output PNG file or output directory.")
    parser.add_argument(
        "--size",
        type=int,
        default=1024,
        help="Square output canvas size in pixels (default: 1024). Use --keep-size to keep original dimensions.",
    )
    parser.add_argument(
        "--keep-size",
        action="store_true",
        help="Keep original image dimensions without trimming/centering.",
    )
    parser.add_argument(
        "--padding",
        type=float,
        default=0.11,
        help="Breathing margin ratio around the centered motif when --size is used (default: 0.11).",
    )
    parser.add_argument(
        "--white-threshold",
        type=float,
        default=0.985,
        help="Normalized brightness above which faint background dust becomes fully transparent (default: 0.985).",
    )
    parser.add_argument(
        "--alpha-gamma",
        type=float,
        default=1.0,
        help="Alpha curve adjustment: <1.0 richer/bolder ink, >1.0 lighter/airier wash (default: 1.0).",
    )
    parser.add_argument(
        "--opaque-threshold",
        type=float,
        default=0.0,
        help=(
            "Optional solid-dark cutoff in [0, 0.5] (default: 0.0 = disabled, natural translucent darks). "
            "Set e.g. 0.15 to force dense dark strokes (min RGB <= 0.15) to 100%% solid opacity."
        ),
    )
    parser.add_argument(
        "--no-calibrate",
        action="store_true",
        help="Disable automatic 4-corner paper white-point calibration (assume exact #FFFFFF).",
    )
    parser.add_argument(
        "--preview-dir",
        type=Path,
        default=None,
        help="Optional directory to save 4-surface translucency QA strips.",
    )
    args = parser.parse_args()

    canvas_size = None if args.keep_size else args.size

    if args.input.is_file():
        out_path = args.output
        if out_path.is_dir():
            out_path = out_path / f"{args.input.stem}.png"
        preview = (args.preview_dir / f"{args.input.stem}_preview.jpg") if args.preview_dir else None
        extract_file(
            args.input,
            out_path,
            calibrate=not args.no_calibrate,
            white_threshold=args.white_threshold,
            alpha_gamma=args.alpha_gamma,
            opaque_threshold=args.opaque_threshold,
            canvas_size=canvas_size,
            padding_ratio=args.padding,
            preview_path=preview,
        )
        print(f"OK: {args.input.name} -> {out_path}")
        return 0

    if args.input.is_dir():
        args.output.mkdir(parents=True, exist_ok=True)
        files = list(iter_images(args.input))
        if not files:
            print(f"No supported images found in {args.input}", file=sys.stderr)
            return 1
        for idx, src in enumerate(files, 1):
            dst = args.output / f"{src.stem}.png"
            preview = (args.preview_dir / f"{src.stem}_preview.jpg") if args.preview_dir else None
            extract_file(
                src,
                dst,
                calibrate=not args.no_calibrate,
                white_threshold=args.white_threshold,
                alpha_gamma=args.alpha_gamma,
                opaque_threshold=args.opaque_threshold,
                canvas_size=canvas_size,
                padding_ratio=args.padding,
                preview_path=preview,
            )
            print(f"[{idx}/{len(files)}] {src.name} -> {dst.name}")
        return 0

    print(f"Input path does not exist: {args.input}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
