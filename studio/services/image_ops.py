"""Image preparation: fit any photo onto a platform canvas, (captions are added separately).

``fit`` never crops important parts of a photo badly: if the photo's shape is
close to the canvas it fills the canvas (cover); otherwise the whole photo is
shown on top of a blurred, darkened copy of itself (no black bars).
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageEnhance, ImageFilter, ImageOps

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


def prepare(path: str | Path, spec: platforms.FormatSpec) -> Image.Image:
    return fit(load_rgb(path), spec.width, spec.height)


def save_jpeg(img: Image.Image, path: str | Path) -> None:
    img.convert("RGB").save(path, "JPEG", quality=platforms.IMAGE_JPEG_QUALITY, optimize=True, progressive=True)
