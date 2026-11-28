"""Procedural, copyright-free background music.

Every sound is synthesised from scratch with numpy (no samples, no loops from
other works), so the result carries no third-party copyright. A seed makes a
track reproducible; different seeds give different keys, tempos, chord
progressions and melodies.

Styles:
- "ambient": soft pads, sine bass and sparse plucked melody.
- "lofi": the same plus a gentle kick, brushed hi-hat and vinyl crackle.
"""

from __future__ import annotations

import random
from dataclasses import dataclass

import numpy as np
from scipy import signal
from scipy.io import wavfile

SAMPLE_RATE = 48000
STYLES = ("ambient", "lofi")

# Chord progressions as (semitone offset from key root, chord quality).
MAJOR_PROGRESSIONS = [
    [(0, "maj7"), (7, "maj"), (9, "min7"), (5, "maj7")],  # I V vi IV
    [(0, "maj7"), (9, "min7"), (5, "maj7"), (7, "maj")],  # I vi IV V
    [(9, "min7"), (5, "maj7"), (0, "maj7"), (7, "maj")],  # vi IV I V
    [(0, "maj7"), (5, "maj7"), (9, "min7"), (7, "sus2")],  # I IV vi V
    [(5, "maj7"), (7, "maj"), (4, "min7"), (9, "min7")],  # IV V iii vi
]
MINOR_PROGRESSIONS = [
    [(0, "min7"), (8, "maj7"), (3, "maj7"), (10, "maj")],  # i VI III VII
    [(0, "min7"), (5, "min7"), (8, "maj7"), (7, "min")],  # i iv VI v
    [(0, "min7"), (10, "maj"), (8, "maj7"), (10, "sus2")],  # i VII VI VII
]
CHORD_INTERVALS = {
    "maj": [0, 4, 7],
    "min": [0, 3, 7],
    "maj7": [0, 4, 7, 11],
    "min7": [0, 3, 7, 10],
    "sus2": [0, 2, 7],
}
MAJOR_PENTATONIC = [0, 2, 4, 7, 9]
MINOR_PENTATONIC = [0, 3, 5, 7, 10]


@dataclass
class TrackInfo:
    seed: int
    style: str
    bpm: int
    key_root: int  # MIDI note
    minor: bool
    duration: float

    @property
    def description(self) -> str:
        names = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
        return f"{self.style} in {names[self.key_root % 12]} {'minor' if self.minor else 'major'}, {self.bpm} BPM"


def midi_to_hz(note: float) -> float:
    return 440.0 * 2 ** ((note - 69) / 12)


def _envelope(n: int, attack: float, release: float) -> np.ndarray:
    env = np.ones(n)
    a = min(int(attack * SAMPLE_RATE), n // 2)
    r = min(int(release * SAMPLE_RATE), n - a)
    if a:
        env[:a] = np.linspace(0, 1, a) ** 2
    if r:
        env[n - r:] *= np.linspace(1, 0, r) ** 2
    return env


def _saw(freq: float, n: int, phase: float = 0.0) -> np.ndarray:
    t = np.arange(n) / SAMPLE_RATE
    return 2.0 * np.mod(freq * t + phase, 1.0) - 1.0


def _lowpass(x: np.ndarray, cutoff: float, order: int = 2) -> np.ndarray:
    sos = signal.butter(order, cutoff, btype="low", fs=SAMPLE_RATE, output="sos")
    return signal.sosfilt(sos, x)


def _add(buf: np.ndarray, start: int, sound: np.ndarray) -> None:
    end = min(start + len(sound), len(buf))
    if start < end:
        buf[start:end] += sound[: end - start]


def _pad_chord(notes: list[int], seconds: float, rng: random.Random) -> np.ndarray:
    n = int(seconds * SAMPLE_RATE)
    out = np.zeros(n)
    for note in notes:
        f = midi_to_hz(note)
        for detune in (-0.08, 0.08):  # two slightly detuned saws per note
            out += _saw(f * 2 ** (detune / 12), n, rng.random())
    out = _lowpass(out, 900 + rng.random() * 500)
    out *= _envelope(n, attack=min(1.2, seconds / 3), release=min(1.5, seconds / 2))
    return out / max(len(notes) * 2, 1)


def _sine_note(freq: float, seconds: float, attack=0.02, release=0.3, harmonics=(1.0, 0.0)) -> np.ndarray:
    n = int(seconds * SAMPLE_RATE)
    t = np.arange(n) / SAMPLE_RATE
    wave = harmonics[0] * np.sin(2 * np.pi * freq * t)
    if harmonics[1]:
        wave += harmonics[1] * np.sin(2 * np.pi * 2 * freq * t)
    return wave * _envelope(n, attack, release)


def _pluck(freq: float, seconds: float) -> np.ndarray:
    n = int(seconds * SAMPLE_RATE)
    t = np.arange(n) / SAMPLE_RATE
    wave = np.sin(2 * np.pi * freq * t) + 0.3 * np.sin(2 * np.pi * 2 * freq * t) + 0.1 * np.sin(2 * np.pi * 3 * freq * t)
    decay = np.exp(-t * 3.5)
    attack = np.minimum(1.0, t / 0.005)
    return wave * decay * attack * 0.6


def _kick(seconds: float = 0.4) -> np.ndarray:
    n = int(seconds * SAMPLE_RATE)
    t = np.arange(n) / SAMPLE_RATE
    freq = 45 + 70 * np.exp(-t * 30)
    phase = 2 * np.pi * np.cumsum(freq) / SAMPLE_RATE
    return np.sin(phase) * np.exp(-t * 9)


def _hat(rng: np.random.Generator, seconds: float = 0.06) -> np.ndarray:
    n = int(seconds * SAMPLE_RATE)
    noise = rng.standard_normal(n)
    sos = signal.butter(2, 6000, btype="high", fs=SAMPLE_RATE, output="sos")
    return signal.sosfilt(sos, noise) * np.exp(-np.arange(n) / SAMPLE_RATE * 60) * 0.3


def _reverb(x: np.ndarray, rng: np.random.Generator, seconds: float = 2.2, wet: float = 0.28) -> np.ndarray:
    n = int(seconds * SAMPLE_RATE)
    ir = rng.standard_normal(n) * np.exp(-np.arange(n) / SAMPLE_RATE * (6.9 / seconds))
    ir = _lowpass(ir, 5000)
    ir /= np.sqrt(np.sum(ir**2)) + 1e-9
    tail = signal.fftconvolve(x, ir)[: len(x)]
    return (1 - wet) * x + wet * tail


def generate(duration: float, seed: int = 0, style: str | None = None) -> tuple[np.ndarray, TrackInfo]:
    """Return (stereo float32 array of shape (n, 2) in [-1, 1], info)."""
    if duration <= 0:
        raise ValueError("duration must be positive")
    rng = random.Random(seed)
    nrng = np.random.default_rng(seed)
    style = style if style in STYLES else rng.choice(STYLES)
    minor = rng.random() < 0.4
    key_root = rng.choice([48, 50, 51, 53, 55, 57, 58])  # C3..Bb3
    bpm = rng.randint(68, 88)
    beat = 60.0 / bpm
    bar = 4 * beat
    progression = rng.choice(MINOR_PROGRESSIONS if minor else MAJOR_PROGRESSIONS)
    scale = MINOR_PENTATONIC if minor else MAJOR_PENTATONIC

    total = int((duration + 0.5) * SAMPLE_RATE)
    pad_l = np.zeros(total)
    pad_r = np.zeros(total)
    bass = np.zeros(total)
    melody = np.zeros(total)
    drums = np.zeros(total)

    bars = int(np.ceil(duration / bar)) + 1
    chord_bars = 2 if bpm < 76 else 1  # slow tempos hold chords longer
    melody_density = rng.uniform(0.18, 0.35)
    last_melody_note = None
    for b in range(bars):
        start = int(b * bar * SAMPLE_RATE)
        offset, quality = progression[(b // chord_bars) % len(progression)]
        chord_root = key_root + offset
        notes = [chord_root + 12 + i for i in CHORD_INTERVALS[quality]]
        if b % chord_bars == 0:
            pad = _pad_chord(notes, chord_bars * bar + 0.8, rng)
            _add(pad_l, start, pad)
            _add(pad_r, start + int(0.013 * SAMPLE_RATE), pad)  # slight stereo width
        # Bass: root on beats 1 and 3.
        for beat_i in (0, 2):
            s = start + int(beat_i * beat * SAMPLE_RATE)
            _add(bass, s, _sine_note(midi_to_hz(chord_root - 12), beat * 1.8, attack=0.03, release=0.4, harmonics=(1.0, 0.15)))
        # Melody: sparse pentatonic notes on eighth notes, mostly stepwise.
        for eighth in range(8):
            if rng.random() > melody_density:
                continue
            if last_melody_note is None or rng.random() < 0.3:
                degree = rng.randrange(len(scale))
            else:
                degree = max(0, min(len(scale) - 1, last_melody_note + rng.choice([-1, 1])))
            last_melody_note = degree
            octave = 24 if rng.random() < 0.8 else 36
            note = key_root + octave + scale[degree]
            s = start + int(eighth * beat / 2 * SAMPLE_RATE)
            _add(melody, s, _pluck(midi_to_hz(note), 1.6))
        if style == "lofi":
            for beat_i in range(4):
                s = start + int(beat_i * beat * SAMPLE_RATE)
                swing = int(0.06 * beat * SAMPLE_RATE)
                if beat_i in (0, 2) or (beat_i == 3 and rng.random() < 0.3):
                    _add(drums, s, _kick() * 0.55)
                _add(drums, s + int(beat / 2 * SAMPLE_RATE) + swing, _hat(nrng) * 0.5)
                _add(drums, s, _hat(nrng) * 0.25)

    mix_l = 0.55 * pad_l + 0.45 * bass + 0.32 * melody + 0.4 * drums
    mix_r = 0.55 * pad_r + 0.45 * bass + 0.32 * melody + 0.4 * drums
    # Melody slightly panned with a short delay for space.
    delay = int(0.18 * SAMPLE_RATE)
    echo = np.zeros(total)
    echo[delay:] = melody[:-delay] * 0.25
    mix_l += echo * 0.6
    mix_r += echo

    if style == "lofi":
        crackle = np.zeros(total)
        pops = nrng.random(total) < 0.0004
        crackle[pops] = nrng.uniform(-1, 1, pops.sum())
        hiss = _lowpass(nrng.standard_normal(total), 3000) * 0.006
        mix_l += crackle * 0.05 + hiss
        mix_r += crackle * 0.05 + hiss
        # Warm, slightly dull tone.
        mix_l = _lowpass(mix_l, 7000)
        mix_r = _lowpass(mix_r, 7000)

    mix_l = _reverb(mix_l, nrng)
    mix_r = _reverb(mix_r, np.random.default_rng(seed + 1))

    stereo = np.stack([mix_l, mix_r], axis=1)[: int(duration * SAMPLE_RATE)]
    # Gentle high-pass to remove rumble, then normalise to -1 dBFS peak.
    sos = signal.butter(2, 35, btype="high", fs=SAMPLE_RATE, output="sos")
    stereo = signal.sosfilt(sos, stereo, axis=0)
    peak = np.max(np.abs(stereo)) or 1.0
    stereo = stereo / peak * 10 ** (-1 / 20)
    # Fade in/out.
    n = len(stereo)
    fade_in = min(int(1.5 * SAMPLE_RATE), n // 4)
    fade_out = min(int(3.0 * SAMPLE_RATE), n // 3)
    if fade_in:
        stereo[:fade_in] *= np.linspace(0, 1, fade_in)[:, None]
    if fade_out:
        stereo[-fade_out:] *= np.linspace(1, 0, fade_out)[:, None] ** 1.5
    info = TrackInfo(seed=seed, style=style, bpm=bpm, key_root=key_root, minor=minor, duration=n / SAMPLE_RATE)
    return stereo.astype(np.float32), info


def write_wav(path: str, audio: np.ndarray) -> None:
    pcm = np.clip(audio, -1.0, 1.0)
    wavfile.write(path, SAMPLE_RATE, (pcm * 32767).astype(np.int16))


def encode_aac(wav_path: str, out_path: str, bitrate: str = "192k") -> None:
    """Encode a WAV file to AAC (.m4a) with ffmpeg."""
    import subprocess

    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", wav_path, "-c:a", "aac", "-b:a", bitrate, "-movflags", "+faststart", out_path],
        check=True,
        timeout=300,
    )


def create_track(duration: float, seed: int, style: str | None = None):
    """Generate a track, encode it to AAC and save it as a MusicTrack."""
    import os
    import tempfile

    from django.core.files import File

    from studio.models import MusicTrack

    audio, info = generate(duration, seed=seed, style=style)
    with tempfile.TemporaryDirectory() as tmp:
        wav = os.path.join(tmp, "track.wav")
        m4a = os.path.join(tmp, f"generated_{seed}.m4a")
        write_wav(wav, audio)
        encode_aac(wav, m4a)
        track = MusicTrack(
            title=f"Generated {info.description} (seed {seed})",
            source=MusicTrack.GENERATED,
            mood=info.style,
            duration=info.duration,
        )
        with open(m4a, "rb") as fh:
            track.file.save(f"generated_{seed}.m4a", File(fh), save=False)
        track.save()
    return track
