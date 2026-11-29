"""Image preparation: fit any photo onto a platform canvas, and draw captions.

``fit`` never crops important parts of a photo badly: if the photo's shape is
close to the canvas it fills the canvas (cover); otherwise the whole photo is
shown on top of a blurred, darkened copy of itself (no black bars).
"""

from __future__ import annotations

import functools
import os
import unicodedata
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps, features

from . import platforms

# If the photo's aspect ratio is within this fraction of the canvas, fill
# (crop a little) instead of letterboxing.
COVER_TOLERANCE = 0.12


# --- Fitting ----------------------------------------------------------------

def load_rgb(path: str | Path) -> Image.Image:
    """Open an image, apply EXIF rotation and convert to RGB (flattening alpha)."""
    with Image.open(path) as src:
        img = ImageOps.exif_transpose(src)
        img.load()
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        bg = Image.new("RGB", rgba.size, (255, 255, 255))
        bg.paste(rgba, mask=rgba.split()[-1])
        return bg
    return img.convert("RGB")


def fit(img: Image.Image, width: int, height: int) -> Image.Image:
    """Return a ``width`` x ``height`` RGB image containing ``img``."""
    src_aspect = img.width / img.height
    dst_aspect = width / height
    if abs(src_aspect - dst_aspect) / dst_aspect <= COVER_TOLERANCE:
        return ImageOps.fit(img, (width, height), Image.Resampling.LANCZOS, centering=(0.5, 0.45))

    # Blurred background filling the canvas.
    bg = ImageOps.fit(img, (width // 4, height // 4), Image.Resampling.BILINEAR)
    bg = bg.filter(ImageFilter.GaussianBlur(radius=max(width, height) / 160))
    bg = bg.resize((width, height), Image.Resampling.BICUBIC)
    bg = ImageEnhance.Brightness(bg).enhance(0.55)

    fg = ImageOps.contain(img, (width, height), Image.Resampling.LANCZOS)
    bg.paste(fg, ((width - fg.width) // 2, (height - fg.height) // 2))
    return bg


def prepare(path: str | Path, spec: platforms.FormatSpec, caption: str = "") -> Image.Image:
    img = fit(load_rgb(path), spec.width, spec.height)
    if caption.strip():
        img = draw_caption(img, caption, spec)
    return img


def save_jpeg(img: Image.Image, path: str | Path) -> None:
    img.convert("RGB").save(path, "JPEG", quality=platforms.IMAGE_JPEG_QUALITY, optimize=True, progressive=True)


# --- Fonts ------------------------------------------------------------------

FONT_DIRS = [
    "/usr/share/fonts",
    "/usr/local/share/fonts",
    os.path.expanduser("~/.fonts"),
    "C:/Windows/Fonts",
    "/System/Library/Fonts",
    "/Library/Fonts",
]

# Script -> candidate font files, best first.
SCRIPT_FONTS = {
    "latin": ["NotoSans-Bold.ttf", "DejaVuSans-Bold.ttf", "arialbd.ttf", "Arial Bold.ttf"],
    "devanagari": ["NotoSansDevanagari-Bold.ttf", "NirmalaB.ttf", "Nirmala.ttf"],
    "bengali": ["NotoSansBengali-Bold.ttf", "NirmalaB.ttf"],
    "gurmukhi": ["NotoSansGurmukhi-Bold.ttf", "NirmalaB.ttf"],
    "gujarati": ["NotoSansGujarati-Bold.ttf", "NirmalaB.ttf"],
    "tamil": ["NotoSansTamil-Bold.ttf", "NirmalaB.ttf"],
    "telugu": ["NotoSansTelugu-Bold.ttf", "NirmalaB.ttf"],
    "kannada": ["NotoSansKannada-Bold.ttf", "NirmalaB.ttf"],
    "malayalam": ["NotoSansMalayalam-Bold.ttf", "NirmalaB.ttf"],
    "arabic": ["NotoSansArabic-Bold.ttf", "NotoNaskhArabic-Bold.ttf", "arialbd.ttf"],
    "thai": ["NotoSansThai-Bold.ttf", "LeelaUIb.ttf", "tahomabd.ttf"],
    "cjk": ["NotoSansCJK-Bold.ttc", "NotoSansCJKsc-Bold.otf", "msyhbd.ttc", "malgunbd.ttf"],
}

_SCRIPT_PREFIXES = [
    ("DEVANAGARI", "devanagari"),
    ("BENGALI", "bengali"),
    ("GURMUKHI", "gurmukhi"),
    ("GUJARATI", "gujarati"),
    ("TAMIL", "tamil"),
    ("TELUGU", "telugu"),
    ("KANNADA", "kannada"),
    ("MALAYALAM", "malayalam"),
    ("ARABIC", "arabic"),
    ("THAI", "thai"),
    ("CJK", "cjk"),
    ("HIRAGANA", "cjk"),
    ("KATAKANA", "cjk"),
    ("HANGUL", "cjk"),
]

RTL_SCRIPTS = {"arabic"}


def detect_script(text: str) -> str:
    counts: dict[str, int] = {}
    for ch in text:
        if not ch.isalpha():
            continue
        name = unicodedata.name(ch, "")
        script = next((s for prefix, s in _SCRIPT_PREFIXES if name.startswith(prefix)), "latin")
        counts[script] = counts.get(script, 0) + 1
    if not counts:
        return "latin"
    return max(counts, key=counts.get)


@functools.lru_cache(maxsize=1)
def _font_index() -> dict[str, str]:
    index: dict[str, str] = {}
    for root in FONT_DIRS:
        if not os.path.isdir(root):
            continue
        for dirpath, _, files in os.walk(root):
            for f in files:
                index.setdefault(f.lower(), os.path.join(dirpath, f))
    return index


def find_font(script: str) -> str | None:
    index = _font_index()
    for name in SCRIPT_FONTS.get(script, []) + SCRIPT_FONTS["latin"]:
        if name.lower() in index:
            return index[name.lower()]
    return None


def load_font(script: str, size: int) -> ImageFont.ImageFont:
    path = find_font(script)
    if path is None:
        return ImageFont.load_default(size=size)
    layout = ImageFont.Layout.RAQM if features.check("raqm") else ImageFont.Layout.BASIC
    return ImageFont.truetype(path, size=size, layout_engine=layout)


# --- Captions ---------------------------------------------------------------

def _wrap(draw: ImageDraw.ImageDraw, text: str, font, max_width: int, direction: str | None) -> list[str]:
    def width(s: str) -> float:
        return draw.textlength(s, font=font, direction=direction) if direction else draw.textlength(s, font=font)

    tokens = text.split() if " " in text.strip() else list(text.strip())
    joiner = " " if " " in text.strip() else ""
    lines: list[str] = []
    current = ""
    for token in tokens:
        trial = f"{current}{joiner}{token}" if current else token
        if width(trial) <= max_width or not current:
            current = trial
        else:
            lines.append(current)
            current = token
    if current:
        lines.append(current)
    return lines


BOTTOM, TOP, CENTER = "bottom", "top", "center"
HOOK_COLOR = (255, 214, 10)  # bright yellow: the classic high-attention hook colour


def draw_hook(img: Image.Image, text: str, spec: platforms.FormatSpec) -> Image.Image:
    """Big hook text at the top of the first frame (inside the safe zone)."""
    return draw_caption(img, text, spec, max_lines=2, position=TOP, scale=1.25, fill=HOOK_COLOR)


def draw_cta(img: Image.Image, text: str, spec: platforms.FormatSpec) -> Image.Image:
    """Call to action in the middle of the last frame (the 'end card')."""
    return draw_caption(img, text, spec, max_lines=2, position=CENTER, scale=1.0)


def make_thumbnail(path: str | Path, size: tuple[int, int], text: str = "") -> Image.Image:
    """A thumbnail from one image, with big high-contrast words if ``text`` is given."""
    w, h = size
    img = fit(load_rgb(path), w, h)
    img = ImageEnhance.Contrast(img).enhance(1.15)
    img = ImageEnhance.Color(img).enhance(1.2)
    if text.strip():
        spec = platforms.FormatSpec("thumbnail", "thumbnail", "Thumbnail", w, h, safe_top=0.08, safe_bottom=0.08)
        img = draw_caption(img, text.upper(), spec, max_lines=2, position=CENTER, scale=2.0, fill=HOOK_COLOR)
    return img


def draw_caption(
    img: Image.Image,
    text: str,
    spec: platforms.FormatSpec,
    max_lines: int = 3,
    position: str = BOTTOM,
    scale: float = 1.0,
    fill: tuple[int, int, int] = (255, 255, 255),
) -> Image.Image:
    """Draw ``text`` inside the safe zone: at the bottom (default), top or centre."""
    text = " ".join(text.split())
    if not text:
        return img
    img = img.convert("RGB").copy()
    w, h = img.size
    script = detect_script(text)
    direction = "rtl" if script in RTL_SCRIPTS and features.check("raqm") else None
    draw = ImageDraw.Draw(img)
    max_width = int(w * 0.84)

    size = int(min(w, h) * 0.075 * scale)
    min_size = int(min(w, h) * 0.035)
    while True:
        font = load_font(script, size)
        lines = _wrap(draw, text, font, max_width, direction)
        if len(lines) <= max_lines or size <= min_size:
            break
        size = int(size * 0.9)
    lines = lines[:max_lines]

    line_height = int(size * 1.3)
    block_h = line_height * len(lines)
    safe_top = int(h * spec.safe_top) + int(h * 0.02)
    bottom = int(h * (1 - spec.safe_bottom)) - int(h * 0.03)
    if position == TOP:
        top = safe_top
    elif position == CENTER:
        top = max(safe_top, (h - block_h) // 2)
    else:
        top = max(safe_top, bottom - block_h)

    # Soft dark band behind the text for readability.
    band = Image.new("L", (w, h), 0)
    band_draw = ImageDraw.Draw(band)
    pad = int(size * 0.8)
    band_top, band_bottom = max(0, top - pad), min(h, top + block_h + pad)
    for y in range(band_top, band_bottom):
        dist = min(y - band_top, band_bottom - y) / max(pad, 1)
        band_draw.line([(0, y), (w, y)], fill=int(150 * min(1.0, dist)))
    img = Image.composite(Image.new("RGB", (w, h), (0, 0, 0)), img, band)
    draw = ImageDraw.Draw(img)

    stroke = max(2, size // 16)
    for i, line in enumerate(lines):
        kwargs = {"font": font, "stroke_width": stroke, "stroke_fill": (0, 0, 0), "fill": fill}
        if direction:
            kwargs["direction"] = direction
        line_w = draw.textlength(line, font=font, **({"direction": direction} if direction else {}))
        x = (w - line_w) / 2
        y = top + i * line_height
        draw.text((x, y), line, **kwargs)
    return img
