"""
Transcription service — faster-whisper (local, free, no API key).

Claude doesn't support audio input, so Whisper is always the ASR engine.
Speaker labels come from pyannote (pipeline.py) or from the pasted transcript parser.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

logger = logging.getLogger(__name__)


# ── Shared utterance format ───────────────────────────────────────────────────

def _utterance(seq: int, speaker: str, start: float, end: float, text: str) -> dict:
    return {
        "sequence": seq,
        "speaker_label": speaker,
        "start_time": round(start, 2),
        "end_time": round(end, 2),
        "text": text.strip(),
        "translated_text": None,
    }


# ── faster-whisper ────────────────────────────────────────────────────────────

def transcribe_with_whisper(audio_path: str, model_size: str = "medium", device: str = "cpu") -> dict:
    from faster_whisper import WhisperModel

    logger.info("Loading faster-whisper (%s on %s)…", model_size, device)
    model = WhisperModel(
        model_size,
        device=device,
        compute_type="int8" if device == "cpu" else "float16",
    )

    segments, info = model.transcribe(audio_path, beam_size=5, word_timestamps=False)

    utterances = []
    for seg in segments:
        utterances.append(_utterance(len(utterances), "SPEAKER_UNKNOWN", seg.start, seg.end, seg.text))

    return {
        "language": info.language,
        "duration_seconds": info.duration,
        "utterances": utterances,
        "source": "whisper",
    }


# ── Public entry point ────────────────────────────────────────────────────────

def transcribe(audio_path: str, settings) -> dict:
    return transcribe_with_whisper(
        audio_path,
        model_size=settings.whisper_model_size,
        device=settings.resolved_whisper_device,  # auto-picks cuda if available
    )


# ── Paste transcript parser ───────────────────────────────────────────────────

def parse_pasted_transcript(text: str) -> dict:
    """
    Parse pasted transcript into the shared utterance format.

    Supported formats:
      [00:01:23] Agent: Hello...
      Agent: Hello...
      SPEAKER_00: Hello...
      Plain paragraphs (single speaker)
    """
    utterances = []
    lines = [l.strip() for l in text.strip().splitlines() if l.strip()]

    ts_pattern = re.compile(r"^\[?(\d{1,2}:\d{2}(?::\d{2})?)\]?\s+([^:]+):\s+(.+)$")
    sp_pattern = re.compile(r"^([^:]{2,30}):\s+(.+)$")

    for line in lines:
        m = ts_pattern.match(line)
        if m:
            t_str, speaker, utt_text = m.groups()
            parts = t_str.split(":")
            secs = (
                int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])
                if len(parts) == 3
                else int(parts[0]) * 60 + int(parts[1])
            )
            utterances.append(_utterance(len(utterances), _norm_label(speaker), float(secs), float(secs), utt_text))
            continue

        m = sp_pattern.match(line)
        if m:
            speaker, utt_text = m.groups()
            utterances.append(_utterance(len(utterances), _norm_label(speaker), 0.0, 0.0, utt_text))
            continue

        # Plain text — append to last or start new SPEAKER_00
        if utterances:
            utterances[-1]["text"] += " " + line
        else:
            utterances.append(_utterance(0, "SPEAKER_00", 0.0, 0.0, line))

    return {
        "language": "en",
        "duration_seconds": 0.0,
        "utterances": utterances,
        "source": "paste",
    }


def _norm_label(name: str) -> str:
    n = name.strip().lower()
    if n in ("agent", "rep", "representative", "csr", "advisor", "support"):
        return "AGENT"
    if n in ("customer", "caller", "client", "user", "caller"):
        return "CUSTOMER"
    if re.match(r"^speaker[_\s]?\d+$", n):
        return name.strip().upper().replace(" ", "_")
    return f"SPEAKER_{hash(n) % 2:02d}"
