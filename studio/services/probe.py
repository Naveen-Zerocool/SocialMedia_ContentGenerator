"""Small wrappers around ffprobe for reading media information."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path


class ProbeError(RuntimeError):
    pass


def ffprobe_json(path: str | Path) -> dict:
    exe = shutil.which("ffprobe")
    if not exe:
        raise ProbeError("ffprobe is not installed")
    result = subprocess.run(
        [exe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    if result.returncode != 0:
        raise ProbeError(result.stderr.strip() or "ffprobe failed")
    return json.loads(result.stdout)


def duration_seconds(path: str | Path) -> float | None:
    """Return the media duration in seconds, or None if it can't be read."""
    try:
        info = ffprobe_json(path)
    except (ProbeError, OSError, subprocess.SubprocessError, json.JSONDecodeError):
        return None
    value = info.get("format", {}).get("duration")
    try:
        return float(value) if value is not None else None
    except ValueError:
        return None
