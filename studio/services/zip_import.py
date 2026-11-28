"""Import images and music from uploaded files or ZIP archives, safely.

Safety measures:
- Only known extensions are accepted, and content is checked (Pillow decodes
  images; audio files must start with a known signature).
- ZIP member names are never used as filesystem paths: only the base name is
  kept and Django storage writes it under MEDIA_ROOT (no zip-slip).
- Total uncompressed size, number of files and compression ratio are capped
  (zip-bomb protection).
"""

from __future__ import annotations

import io
import os
import zipfile
from dataclasses import dataclass, field
from typing import Iterable

from django.conf import settings
from django.core.files.base import ContentFile
from PIL import Image, UnidentifiedImageError

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}
AUDIO_EXTENSIONS = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"}

MAX_FILES_PER_ZIP = 2000
MAX_COMPRESSION_RATIO = 200  # uncompressed / compressed, per member

IMAGE = "image"
AUDIO = "audio"


@dataclass
class ImportResult:
    created: list = field(default_factory=list)
    skipped: list[tuple[str, str]] = field(default_factory=list)

    def merge(self, other: "ImportResult") -> None:
        self.created.extend(other.created)
        self.skipped.extend(other.skipped)


class ImportErrorTooLarge(ValueError):
    pass


def _max_bytes() -> int:
    return int(getattr(settings, "MAX_UPLOAD_MB", 500)) * 1024 * 1024


def _is_junk(name: str) -> bool:
    base = os.path.basename(name)
    parts = name.replace("\\", "/").split("/")
    return (
        not base
        or base.startswith(".")
        or base.startswith("._")
        or "__MACOSX" in parts
        or base.lower() in {"thumbs.db", "desktop.ini"}
    )


def _safe_basename(name: str) -> str:
    base = os.path.basename(name.replace("\\", "/"))
    base = "".join(c for c in base if c.isprintable() and c not in '<>:"|?*')
    return base[:150] or "file"


def check_image(data: bytes) -> str | None:
    """Return an error message, or None when the bytes are a valid image."""
    try:
        with Image.open(io.BytesIO(data)) as img:
            img.verify()
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as exc:
        return f"not a valid image ({exc.__class__.__name__})"
    return None


def check_audio(data: bytes) -> str | None:
    head = data[:12]
    ok = (
        head.startswith(b"ID3")
        or (len(head) >= 2 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0)  # MPEG/AAC frame sync
        or (head.startswith(b"RIFF") and head[8:12] == b"WAVE")
        or head[4:8] == b"ftyp"  # MP4/M4A
        or head.startswith(b"OggS")
        or head.startswith(b"fLaC")
    )
    return None if ok else "not a recognised audio file"


def _kind_for(name: str) -> str | None:
    ext = os.path.splitext(name)[1].lower()
    if ext in IMAGE_EXTENSIONS:
        return IMAGE
    if ext in AUDIO_EXTENSIONS:
        return AUDIO
    return None


def iter_zip_members(data: bytes) -> Iterable[tuple[str, bytes]]:
    """Yield (safe_name, bytes) for each acceptable member of a ZIP archive."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise ValueError("The file is not a valid ZIP archive.") from exc
    with zf:
        members = [m for m in zf.infolist() if not m.is_dir()]
        if len(members) > MAX_FILES_PER_ZIP:
            raise ImportErrorTooLarge(f"ZIP has {len(members)} files; the limit is {MAX_FILES_PER_ZIP}.")
        total = sum(m.file_size for m in members)
        if total > _max_bytes():
            raise ImportErrorTooLarge(
                f"ZIP would unpack to {total // (1024 * 1024)} MB; the limit is {settings.MAX_UPLOAD_MB} MB."
            )
        for m in members:
            name = m.filename
            if _is_junk(name):
                continue
            norm = name.replace("\\", "/")
            if norm.startswith("/") or ".." in norm.split("/") or ":" in norm.split("/")[0]:
                yield name, b""  # reported as skipped by the caller
                continue
            if m.compress_size and m.file_size / m.compress_size > MAX_COMPRESSION_RATIO:
                yield name, b""
                continue
            with zf.open(m) as fh:
                yield name, fh.read(m.file_size + 1)


def import_files(uploads, kind: str, batch: str = "") -> ImportResult:
    """Import a list of uploaded files (each may be a ZIP) as assets of ``kind``.

    ``kind`` is IMAGE or AUDIO. Returns the created model instances and the
    skipped names with reasons.
    """
    result = ImportResult()
    for upload in uploads:
        name = getattr(upload, "name", "upload")
        data = upload.read()
        if name.lower().endswith(".zip"):
            try:
                for member_name, member_data in iter_zip_members(data):
                    result.merge(_import_one(member_name, member_data, kind, batch))
            except ValueError as exc:
                result.skipped.append((name, str(exc)))
        else:
            result.merge(_import_one(name, data, kind, batch))
    return result


def _import_one(name: str, data: bytes, kind: str, batch: str) -> ImportResult:
    from studio.models import ImageAsset, MusicTrack  # avoid import cycle

    result = ImportResult()
    norm = name.replace("\\", "/")
    if not data:
        reason = "unsafe path in archive" if (".." in norm.split("/") or norm.startswith("/")) else "suspicious compression or empty file"
        result.skipped.append((name, reason))
        return result
    detected = _kind_for(name)
    if detected != kind:
        result.skipped.append((name, f"not an accepted {'image' if kind == IMAGE else 'audio'} file type"))
        return result
    error = check_image(data) if kind == IMAGE else check_audio(data)
    if error:
        result.skipped.append((name, error))
        return result
    safe = _safe_basename(name)
    if kind == IMAGE:
        obj = ImageAsset(image=ContentFile(data, name=safe), original_name=safe, uploaded_batch=batch)
    else:
        obj = MusicTrack(file=ContentFile(data, name=safe))
    obj.save()
    result.created.append(obj)
    return result
