"""Render a slideshow video from prepared stills with ffmpeg.

Each still gets a slow Ken Burns move (zoom in or out with a gentle pan),
stills are joined with crossfade transitions, and the result is encoded to the
H.264/AAC settings in ``platforms.VIDEO_CODEC``.
"""

from __future__ import annotations

import random
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from . import platforms

TRANSITIONS = ["fade", "dissolve", "smoothleft", "smoothright", "circleopen", "fadeblack", "smoothup"]
DEFAULT_TRANSITION_SECONDS = 0.8
ZOOM_AMOUNT = 0.12  # 12% zoom over each still


class RenderError(RuntimeError):
    pass


@dataclass(frozen=True)
class Timing:
    seconds_per_image: float
    transition: float
    total: float


def plan_timing(
    count: int,
    seconds_per_image: float,
    max_seconds: float | None,
    transition: float = DEFAULT_TRANSITION_SECONDS,
) -> Timing:
    """Work out per-image length and total length, respecting the platform cap.

    Each clip lasts ``seconds_per_image + transition`` and overlaps the next by
    ``transition``, so the total is ``count * seconds_per_image + transition``.
    """
    if count < 1:
        raise RenderError("A video needs at least one image")
    transition = transition if count > 1 else 0.0
    transition = min(transition, seconds_per_image / 2)
    total = count * seconds_per_image + transition
    if max_seconds and total > max_seconds:
        seconds_per_image = (max_seconds - transition) / count
        total = count * seconds_per_image + transition
    return Timing(round(seconds_per_image, 3), round(transition, 3), round(total, 3))


def _ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if not exe:
        raise RenderError("ffmpeg is not installed")
    return exe


def build_command(
    frames: list[str | Path],
    out_path: str | Path,
    spec: platforms.FormatSpec,
    timing: Timing,
    music_path: str | Path | None = None,
    seed: int = 0,
) -> list[str]:
    rng = random.Random(seed)
    codec = platforms.VIDEO_CODEC
    fps = codec["fps"]
    w, h = spec.width, spec.height
    clip_seconds = timing.seconds_per_image + timing.transition
    clip_frames = max(int(round(clip_seconds * fps)), 1)

    cmd = [_ffmpeg(), "-y", "-v", "error"]
    for frame in frames:
        cmd += ["-i", str(frame)]
    audio_index = len(frames)
    if music_path:
        cmd += ["-stream_loop", "-1", "-i", str(music_path)]
    else:
        cmd += ["-f", "lavfi", "-t", str(timing.total), "-i", f"anullsrc=channel_layout=stereo:sample_rate={codec['audio_rate']}"]

    filters = []
    for i in range(len(frames)):
        zoom_in = rng.random() < 0.6
        pan = rng.choice([-1, 0, 1])
        z = (
            f"1+{ZOOM_AMOUNT}*on/{clip_frames}" if zoom_in else f"{1 + ZOOM_AMOUNT}-{ZOOM_AMOUNT}*on/{clip_frames}"
        )
        # Pan horizontally a little while zooming (within the zoomed margin).
        x = f"(iw-iw/zoom)/2+({pan})*(iw-iw/zoom)/2*on/{clip_frames}"
        y = "(ih-ih/zoom)/2"
        # Upscale first so zoompan's integer steps don't cause visible jitter.
        filters.append(
            f"[{i}:v]scale={w * 2}:{h * 2}:flags=lanczos,"
            f"zoompan=z='{z}':x='{x}':y='{y}':d={clip_frames}:s={w}x{h}:fps={fps},"
            # Explicit fps: xfade needs a constant frame rate (older ffmpeg builds
            # lose it after zoompan on a single still).
            f"setsar=1,format=yuv420p,trim=duration={clip_seconds:.3f},setpts=PTS-STARTPTS,fps={fps}[v{i}]"
        )

    last = "v0"
    for i in range(1, len(frames)):
        offset = i * timing.seconds_per_image
        label = f"x{i}"
        transition = rng.choice(TRANSITIONS)
        filters.append(
            f"[{last}][v{i}]xfade=transition={transition}:duration={timing.transition:.3f}:offset={offset:.3f}[{label}]"
        )
        last = label
    # Convert full-range (JPEG) colour to standard TV range for player/platform compatibility.
    filters.append(
        f"[{last}]trim=duration={timing.total:.3f},setpts=PTS-STARTPTS,"
        f"scale=in_range=pc:out_range=tv,format=yuv420p[vout]"
    )

    fade_out = min(2.0, timing.total / 3)
    filters.append(
        f"[{audio_index}:a]atrim=duration={timing.total:.3f},asetpts=PTS-STARTPTS,"
        f"afade=t=in:d={min(1.0, timing.total / 4):.3f},"
        f"afade=t=out:st={timing.total - fade_out:.3f}:d={fade_out:.3f},"
        f"loudnorm=I=-14:TP=-1.5:LRA=11,aresample={codec['audio_rate']}[aout]"
    )

    cmd += [
        "-filter_complex", ";".join(filters),
        "-map", "[vout]", "-map", "[aout]",
        "-c:v", codec["vcodec"], "-profile:v", codec["profile"], "-pix_fmt", codec["pix_fmt"],
        "-preset", codec["preset"], "-crf", str(codec["crf"]), "-r", str(fps),
        "-c:a", codec["acodec"], "-b:a", codec["audio_bitrate"], "-ar", str(codec["audio_rate"]), "-ac", "2",
        "-t", f"{timing.total:.3f}",
        "-movflags", "+faststart",
        str(out_path),
    ]
    return cmd


def render_video(
    frames: list[str | Path],
    out_path: str | Path,
    spec: platforms.FormatSpec,
    seconds_per_image: float,
    music_path: str | Path | None = None,
    seed: int = 0,
    timeout: int = 1800,
) -> Timing:
    """Render the video to ``out_path`` and return the timing used."""
    if not spec.is_video:
        raise RenderError(f"{spec.label} is not a video format")
    timing = plan_timing(len(frames), seconds_per_image, spec.max_seconds)
    cmd = build_command(frames, out_path, spec, timing, music_path, seed)
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise RenderError("Video rendering took too long and was stopped") from exc
    if result.returncode != 0:
        raise RenderError(f"ffmpeg failed: {result.stderr.strip()[-1500:]}")
    return timing


def extract_thumbnail(video_path: str | Path, out_path: str | Path, size: tuple[int, int], at: float = 1.0) -> None:
    """Save one frame of the video as a JPEG of ``size``."""
    w, h = size
    cmd = [
        _ffmpeg(), "-y", "-v", "error", "-ss", f"{at:.2f}", "-i", str(video_path),
        "-frames:v", "1",
        "-vf", f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}",
        "-q:v", "3", str(out_path),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if result.returncode != 0:
        raise RenderError(f"Thumbnail extraction failed: {result.stderr.strip()[-500:]}")
