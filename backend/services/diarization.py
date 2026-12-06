"""
Speaker diarization using pyannote.audio 3.x.

Only runs when:
  - HF_TOKEN is configured (license accepted at huggingface.co/pyannote/speaker-diarization-3.1)
  - Transcription source is 'whisper' (Gemini already returns speaker labels)

Aligns pyannote speaker segments with Whisper segments by maximum overlap.
"""

from __future__ import annotations

import logging
from typing import Optional

logger = logging.getLogger(__name__)

_pipeline = None  # cached between calls


def _load_pipeline(hf_token: str):
    global _pipeline
    if _pipeline is not None:
        return _pipeline

    import torch
    from pyannote.audio import Pipeline

    logger.info("Loading pyannote speaker-diarization-3.1 (first run downloads model ~1 GB)…")
    _pipeline = Pipeline.from_pretrained(
        "pyannote/speaker-diarization-3.1",
        use_auth_token=hf_token,
    )
    device = "cuda" if torch.cuda.is_available() else "cpu"
    _pipeline.to(torch.device(device))
    logger.info("pyannote loaded on %s", device)
    return _pipeline


def diarize(audio_path: str, utterances: list[dict], hf_token: str) -> list[dict]:
    """
    Run pyannote diarization and re-assign speaker_label for each utterance.
    Returns updated utterances list.
    """
    try:
        pipeline = _load_pipeline(hf_token)
    except Exception as e:
        logger.error("Failed to load pyannote pipeline: %s. Skipping diarization.", e)
        return utterances

    logger.info("Running diarization on %s…", audio_path)
    diarization = pipeline(audio_path)

    # Build list of (start, end, speaker) from pyannote
    segments: list[tuple[float, float, str]] = [
        (turn.start, turn.end, label)
        for turn, _, label in diarization.itertracks(yield_label=True)
    ]

    if not segments:
        logger.warning("Diarization returned no segments")
        return utterances

    # For each utterance, find the pyannote speaker with max overlap
    for utt in utterances:
        u_start, u_end = utt["start_time"], utt["end_time"]
        if u_end <= u_start:  # pasted transcript has no real timestamps
            continue

        best_speaker, best_overlap = "SPEAKER_00", 0.0
        for s_start, s_end, speaker in segments:
            overlap = min(u_end, s_end) - max(u_start, s_start)
            if overlap > best_overlap:
                best_overlap = overlap
                best_speaker = speaker

        utt["speaker_label"] = best_speaker

    return utterances
