#!/usr/bin/env python3
"""
Resumable Google Gemini API batch generator for true semi-transparent ink/watercolor
illustrations.

Features:
- Pure Python stdlib HTTP + Pillow (no fragile third-party API SDK required).
- Optional style reference image(s) via --ref (0 to 3 images).
- Built-in anti-disconnect protection: resume/skip completed items, per-request
  pacing, periodic batch cooldowns, exponential backoff retries on HTTP 429/5xx
  and stream drops, atomic writes, and JSONL progress logging.
- Automatic Color-to-Alpha translucent PNG extraction via extract_ink_alpha.py.
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import http.client
import io
import json
import mimetypes
import os
import random
import re
import socket
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import extract_ink_alpha as alpha_tool  # noqa: E402

DEFAULT_MODEL = "gemini-2.5-flash-image"

WHITE_BG_CONSTRAINTS = (
    "Create one standalone isolated illustration on a pure flat solid #FFFFFF white background. "
    "No paper texture, no off-white backdrop, no painted background panel, no floor plane, "
    "no cast shadow box, no frame, no border, no text, no watermark, no label. "
    "Center the complete motif with roughly 12% clean white breathing margin on all sides; "
    "keep all important details fully inside the frame."
)

DEFAULT_STYLE_PROMPT = (
    "Hand-painted delicate ink-and-watercolor illustration with fine warm-sepia pen outlines "
    "and translucent layered watercolor washes. Softly muted natural pigments, subtle dry-brush "
    "grain, airy uneven painted edges, simple readable silhouette."
)

REF_GUIDANCE = (
    "The supplied image(s) are STYLE REFERENCES ONLY for brushstroke texture, line weight, "
    "and pigment transparency feel. Create a completely new subject and natural color palette "
    "matching the description below; do not copy the reference subject, pose, or layout."
)


def load_manifest(path: Path) -> List[Dict[str, str]]:
    """Load subjects from a JSON list or a plain-text file (one subject per line)."""
    text = path.read_text(encoding="utf-8").strip()
    if not text:
        raise ValueError(f"Manifest is empty: {path}")

    if path.suffix.lower() == ".json":
        data = json.loads(text)
        if not isinstance(data, list):
            raise ValueError("JSON manifest must be a list of objects or strings.")
        items: List[Dict[str, str]] = []
        for idx, entry in enumerate(data, 1):
            if isinstance(entry, str):
                items.append({"id": slugify(entry, fallback=f"item-{idx:03d}"), "subject": entry})
            elif isinstance(entry, dict):
                subject = str(entry.get("subject") or entry.get("prompt") or "").strip()
                if not subject:
                    raise ValueError(f"Manifest item #{idx} is missing a 'subject' field.")
                item_id = str(entry.get("id") or "").strip() or slugify(subject, fallback=f"item-{idx:03d}")
                items.append({"id": item_id, "subject": subject})
            else:
                raise ValueError(f"Unsupported manifest entry at index {idx}.")
        return items

    # Plain-text manifest: optional `id | subject` or just `subject` per line.
    items = []
    for idx, raw_line in enumerate(text.splitlines(), 1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if "|" in line:
            left, right = line.split("|", 1)
            item_id = slugify(left.strip(), fallback=f"item-{idx:03d}")
            subject = right.strip()
        else:
            item_id = f"item-{idx:03d}"
            subject = line
        items.append({"id": item_id, "subject": subject})
    return items


def slugify(text: str, fallback: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "-", text.lower()).strip("-")
    return cleaned[:48] if cleaned else fallback


def load_reference_parts(ref_paths: List[Path]) -> List[Dict[str, Any]]:
    parts: List[Dict[str, Any]] = []
    for ref in ref_paths:
        if not ref.is_file():
            raise FileNotFoundError(f"Reference image not found: {ref}")
        mime, _ = mimetypes.guess_type(str(ref))
        if not mime or not mime.startswith("image/"):
            mime = "image/png"
        encoded = base64.b64encode(ref.read_bytes()).decode("ascii")
        parts.append({"inlineData": {"mimeType": mime, "data": encoded}})
    return parts


def build_prompt(style_prompt: str, subject: str, has_refs: bool) -> str:
    sections = [WHITE_BG_CONSTRAINTS, style_prompt.strip()]
    if has_refs:
        sections.append(REF_GUIDANCE)
    sections.append(f"Subject: {subject.strip()}")
    return "\n\n".join(sections)


def call_gemini_image_api(
    *,
    api_key: str,
    model: str,
    prompt: str,
    ref_parts: List[Dict[str, Any]],
    aspect_ratio: str,
    timeout: int,
) -> Tuple[bytes, str]:
    """Call Google Gemini generateContent REST endpoint and return (image_bytes, mime_type)."""
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    parts: List[Dict[str, Any]] = list(ref_parts)
    parts.append({"text": prompt})

    payload: Dict[str, Any] = {
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {
            "responseModalities": ["IMAGE"],
        },
    }
    if aspect_ratio:
        payload["generationConfig"]["imageConfig"] = {"aspectRatio": aspect_ratio}

    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
        },
        method="POST",
    )

    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw_resp = resp.read()

    data = json.loads(raw_resp.decode("utf-8"))
    candidates = data.get("candidates") or []
    for cand in candidates:
        content = cand.get("content") or {}
        for part in content.get("parts") or []:
            inline = part.get("inlineData") or part.get("inline_data")
            if inline and inline.get("data"):
                mime = inline.get("mimeType") or inline.get("mime_type") or "image/png"
                return base64.b64decode(inline["data"]), mime

    finish_reason = candidates[0].get("finishReason") if candidates else "NO_CANDIDATES"
    raise RuntimeError(f"Gemini response did not include image data (finishReason={finish_reason}).")


def generate_with_retry(
    *,
    api_key: str,
    model: str,
    prompt: str,
    ref_parts: List[Dict[str, Any]],
    aspect_ratio: str,
    timeout: int,
    max_retries: int,
) -> Tuple[bytes, str]:
    """Retry on rate limits (429), transient 5xx, and mid-stream disconnects."""
    last_err: Optional[Exception] = None
    for attempt in range(1, max_retries + 1):
        try:
            return call_gemini_image_api(
                api_key=api_key,
                model=model,
                prompt=prompt,
                ref_parts=ref_parts,
                aspect_ratio=aspect_ratio,
                timeout=timeout,
            )
        except urllib.error.HTTPError as e:
            err_body = ""
            try:
                err_body = e.read().decode("utf-8", errors="ignore")[:300]
            except Exception:
                pass
            last_err = RuntimeError(f"HTTP {e.code}: {err_body}")
            # Fail fast on invalid key / bad request (400/401/403/404).
            if e.code in (400, 401, 403, 404):
                raise last_err from e
            retryable = e.code in (408, 429, 500, 502, 503, 504)
            if not retryable or attempt == max_retries:
                raise last_err from e
            wait_s = min(90.0, (2 ** attempt) * 3.0 + random.uniform(0.5, 2.5))
            print(f"  [retry {attempt}/{max_retries}] HTTP {e.code} (限流/服务繁忙)，{wait_s:.1f}s 后重试...", flush=True)
            time.sleep(wait_s)
        except (
            urllib.error.URLError,
            http.client.IncompleteRead,
            http.client.RemoteDisconnected,
            socket.timeout,
            TimeoutError,
            ConnectionError,
            RuntimeError,
        ) as e:
            last_err = e
            if attempt == max_retries:
                raise
            wait_s = min(90.0, (2 ** attempt) * 2.5 + random.uniform(0.5, 2.0))
            print(f"  [retry {attempt}/{max_retries}] 连接中断/异常 ({type(e).__name__}: {e})，{wait_s:.1f}s 后重试...", flush=True)
            time.sleep(wait_s)

    raise RuntimeError(f"Failed after {max_retries} retries: {last_err}")


def append_log(log_path: Path, record: Dict[str, Any]) -> None:
    record = {"ts": dt.datetime.now(dt.timezone.utc).isoformat(), **record}
    with log_path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Batch-generate true semi-transparent ink/watercolor illustrations via Google Gemini API."
    )
    parser.add_argument("--manifest", type=Path, required=True, help="JSON or plain-text list of subjects.")
    parser.add_argument("--output-dir", type=Path, required=True, help="Output directory (creates raw/ and png/).")
    parser.add_argument(
        "--style-prompt",
        type=str,
        default=DEFAULT_STYLE_PROMPT,
        help="Style description appended to the white-background constraint.",
    )
    parser.add_argument(
        "--ref",
        type=Path,
        action="append",
        default=[],
        help="Optional style reference image path (repeatable, recommended 0 to 3 images).",
    )
    parser.add_argument("--model", type=str, default=DEFAULT_MODEL, help=f"Gemini image model (default: {DEFAULT_MODEL}).")
    parser.add_argument("--aspect-ratio", type=str, default="1:1", help="Image aspect ratio (default: 1:1).")
    parser.add_argument("--size", type=int, default=1024, help="Final square PNG canvas size (default: 1024).")
    parser.add_argument("--keep-size", action="store_true", help="Keep API output size without square recentering.")
    parser.add_argument("--padding", type=float, default=0.11, help="Breathing margin ratio (default: 0.11).")
    parser.add_argument("--white-threshold", type=float, default=0.985, help="White paper noise threshold (default: 0.985).")
    parser.add_argument("--alpha-gamma", type=float, default=1.0, help="Alpha gamma curve (default: 1.0).")
    parser.add_argument(
        "--opaque-threshold",
        type=float,
        default=0.0,
        help="Optional solid-dark cutoff in [0, 0.5] (default: 0.0 = disabled; e.g. 0.15 forces dense darks to 100%% opaque).",
    )
    parser.add_argument("--delay", type=float, default=2.5, help="Seconds to wait between API calls (default: 2.5).")
    parser.add_argument("--batch-size", type=int, default=20, help="Cooldown every N generated images (default: 20).")
    parser.add_argument("--batch-cooldown", type=float, default=15.0, help="Cooldown duration in seconds (default: 15).")
    parser.add_argument("--timeout", type=int, default=120, help="Per-request HTTP timeout in seconds (default: 120).")
    parser.add_argument("--max-retries", type=int, default=5, help="Max retries per image on 429/5xx/disconnect (default: 5).")
    parser.add_argument("--limit", type=int, default=None, help="Process at most N pending items (great for test runs).")
    parser.add_argument("--overwrite", action="store_true", help="Regenerate items even if output PNG already exists.")
    parser.add_argument("--preview-sheet", action="store_true", help="Also generate 4-surface QA preview strips in preview/.")
    parser.add_argument("--dry-run", action="store_true", help="Validate manifest, refs, and prompts without calling the API.")
    args = parser.parse_args()

    items = load_manifest(args.manifest)
    ref_parts = load_reference_parts(args.ref)

    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or ""
    if not args.dry_run and not api_key:
        print(
            "错误：未检测到 Google API Key。\n"
            "请先到 https://aistudio.google.com/apikey 获取 Key，然后在终端运行：\n"
            '  export GEMINI_API_KEY="你的_Google_API_Key"\n'
            "再重新执行本脚本（支持自动断点续传）。",
            file=sys.stderr,
        )
        return 2

    raw_dir = args.output_dir / "raw"
    png_dir = args.output_dir / "png"
    preview_dir = args.output_dir / "preview" if args.preview_sheet else None
    log_path = args.output_dir / "progress.jsonl"
    raw_dir.mkdir(parents=True, exist_ok=True)
    png_dir.mkdir(parents=True, exist_ok=True)

    print(
        f"Loaded {len(items)} subjects | model={args.model} | refs={len(args.ref)} | "
        f"resume={'OFF' if args.overwrite else 'ON'} | dry_run={args.dry_run}",
        flush=True,
    )

    canvas_size = None if args.keep_size else args.size
    generated_count = 0
    skipped_count = 0
    failed_count = 0

    for idx, item in enumerate(items, 1):
        item_id = item["id"]
        subject = item["subject"]
        raw_path = raw_dir / f"{item_id}.png"
        png_path = png_dir / f"{item_id}.png"
        preview_path = (preview_dir / f"{item_id}_preview.jpg") if preview_dir else None

        if png_path.exists() and not args.overwrite:
            skipped_count += 1
            print(f"[{idx}/{len(items)}] SKIP {item_id} (already exists)", flush=True)
            continue

        if args.limit is not None and generated_count >= args.limit:
            print(f"Reached --limit {args.limit}. Stopping cleanly.", flush=True)
            break

        prompt = build_prompt(args.style_prompt, subject, has_refs=bool(ref_parts))

        if args.dry_run:
            print(f"[{idx}/{len(items)}] DRY-RUN {item_id}")
            if generated_count == 0:
                print("--- Sample Assembled Prompt ---")
                print(prompt)
                print("-------------------------------")
            generated_count += 1
            continue

        print(f"[{idx}/{len(items)}] GENERATING {item_id} ...", flush=True)
        try:
            img_bytes, _mime = generate_with_retry(
                api_key=api_key,
                model=args.model,
                prompt=prompt,
                ref_parts=ref_parts,
                aspect_ratio=args.aspect_ratio,
                timeout=args.timeout,
                max_retries=args.max_retries,
            )
            # Save raw white-background master atomically as PNG.
            raw_im = Image.open(io.BytesIO(img_bytes))
            raw_tmp = raw_path.with_suffix(".png.tmp")
            raw_im.save(raw_tmp, format="PNG")
            raw_tmp.replace(raw_path)

            # Extract true variable-opacity semi-transparent PNG.
            alpha_tool.extract_file(
                raw_path,
                png_path,
                calibrate=True,
                white_threshold=args.white_threshold,
                alpha_gamma=args.alpha_gamma,
                opaque_threshold=args.opaque_threshold,
                canvas_size=canvas_size,
                padding_ratio=args.padding,
                preview_path=preview_path,
            )
            generated_count += 1
            append_log(log_path, {"id": item_id, "status": "ok", "png": str(png_path)})
            print(f"  -> OK: {png_path.name}", flush=True)
        except Exception as e:
            failed_count += 1
            append_log(log_path, {"id": item_id, "status": "error", "error": str(e)})
            print(f"  -> FAILED {item_id}: {e}", file=sys.stderr, flush=True)

        # Pacing & periodic batch cooldown to avoid rate-limit drops.
        if args.batch_size > 0 and generated_count > 0 and generated_count % args.batch_size == 0:
            print(f"  [cooldown] 已生成 {generated_count} 张，冷却 {args.batch_cooldown}s 防止断流...", flush=True)
            time.sleep(args.batch_cooldown)
        elif args.delay > 0:
            time.sleep(args.delay)

    print(
        f"Done. generated={generated_count}, skipped={skipped_count}, failed={failed_count}. "
        f"Output: {args.output_dir}",
        flush=True,
    )
    return 1 if failed_count > 0 else 0


if __name__ == "__main__":
    raise SystemExit(main())
