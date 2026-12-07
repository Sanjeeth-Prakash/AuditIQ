"""
Audio format normalizer — runs before transcription on every uploaded file.

Reads the first 16 bytes to detect the true container format, corrects wrong or
missing extensions in-place, pre-decodes unsupported containers to WAV via
ffmpeg, and measures the exact duration via ffprobe.

A corrupt/unreadable file is returned unchanged so the pipeline can still write
it as a failed call rather than silently disappearing.
"""
from __future__ import annotations

import logging
import os
import subprocess
from pathlib import Path

logger = logging.getLogger(__name__)

# (magic_bytes, byte_offset, canonical_ext, faster-whisper-handles-natively)
_SIGNATURES: list[tuple[bytes, int, str, bool]] = [
    (b"RIFF",          0, ".wav",  True),
    (b"fLaC",          0, ".flac", True),
    (b"OggS",          0, ".ogg",  True),
    (b"\x1a\x45\xdf\xa3", 0, ".webm", True),   # WebM / MKV
    (b"ID3",           0, ".mp3",  True),
    (b"\xff\xfb",      0, ".mp3",  True),
    (b"\xff\xf3",      0, ".mp3",  True),
    (b"\xff\xf2",      0, ".mp3",  True),
    (b"\xff\xf1",      0, ".aac",  True),   # ADTS AAC — whisper/ffmpeg handles it
    (b"\xff\xf9",      0, ".aac",  True),
    (b"#!AMR",         0, ".amr",  False),  # AMR — needs explicit decode
    (b"\x00\x00\x00",  0, ".m4a",  True),   # MP4/M4A — confirmed by ftyp check
]


def _detect(header: bytes) -> tuple[str, bool] | None:
    """Return (canonical_ext, whisper_ok) from the first 16 bytes, or None."""
    # MP4/M4A: ftyp box sits at byte 4
    if len(header) >= 8 and header[4:8] == b"ftyp":
        return ".m4a", True

    for magic, offset, ext, ok in _SIGNATURES:
        end = offset + len(magic)
        if header[offset:end] == magic:
            return ext, ok

    return None


def _measure_duration(path: str) -> float:
    """Return audio duration in seconds via ffprobe; 0.0 on failure."""
    try:
        r = subprocess.run(
            [
                "ffprobe", "-v", "error",
                "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1",
                path,
            ],
            capture_output=True, text=True, timeout=15,
        )
        return float(r.stdout.strip())
    except Exception as exc:
        logger.debug("ffprobe failed for %s: %s", path, exc)
        return 0.0


def _decode_to_wav(src: str, dst: str) -> bool:
    """Convert src → dst as 16 kHz mono PCM WAV. Returns True on success."""
    try:
        subprocess.run(
            [
                "ffmpeg", "-y", "-i", src,
                "-ac", "1", "-ar", "16000", "-sample_fmt", "s16",
                dst,
            ],
            capture_output=True, timeout=120, check=True,
        )
        return True
    except Exception as exc:
        logger.warning("ffmpeg decode failed for %s: %s", src, exc)
        return False


def normalize_audio(path: str) -> tuple[str, float]:
    """
    Normalize *path* in-place:
      1. Detect true format from magic bytes.
      2. Rename to canonical extension if the current extension is wrong.
      3. Decode unsupported containers (e.g. AMR) to WAV.
      4. Measure and return the audio duration.

    Returns:
        (normalized_path, duration_seconds)
        normalized_path == path when no changes were needed.
    """
    try:
        with open(path, "rb") as fh:
            header = fh.read(16)
    except OSError:
        return path, 0.0

    if not header:
        return path, 0.0

    detected = _detect(header)
    current_ext = Path(path).suffix.lower()

    # ── 1. Fix wrong extension ────────────────────────────────────────────────
    if detected is not None:
        canonical_ext, whisper_ok = detected
        if current_ext != canonical_ext:
            corrected = str(Path(path).with_suffix(canonical_ext))
            try:
                os.rename(path, corrected)
                logger.info("audio_normalizer: %s → %s", Path(path).name, Path(corrected).name)
                path = corrected
            except OSError as exc:
                logger.warning("Could not rename %s: %s", path, exc)
    else:
        whisper_ok = True  # unknown format — let whisper try

    # ── 2. Measure duration ───────────────────────────────────────────────────
    duration = _measure_duration(path)

    # ── 3. Decode unsupported containers ─────────────────────────────────────
    if detected is not None and not whisper_ok:
        wav_path = str(Path(path).with_suffix(".wav"))
        if _decode_to_wav(path, wav_path):
            os.remove(path)
            path = wav_path
            if duration == 0.0:
                duration = _measure_duration(path)
        else:
            logger.warning("audio_normalizer: could not decode %s — passing as-is", path)

    return path, duration
