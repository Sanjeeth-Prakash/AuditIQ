"""
Main processing pipeline — orchestrates:
  transcribe → diarize → analyze → score → DB push

Emits progress events to a thread-safe list so the WebSocket handler
can poll and forward them without asyncio cross-thread complexity.
"""

from __future__ import annotations

import logging
import threading
import time
import traceback
from datetime import datetime, timezone
from typing import Callable

from sqlalchemy.orm import Session

from ..config import get_settings
from ..models.schemas import Call, CallAnalysis, CallBatch, CustomerMetadata, QAScore, Utterance
from .analysis import build_transcript_csv
from .combined import analyze_and_score_call
from .diarization import diarize
from .transcription import parse_pasted_transcript, transcribe

logger = logging.getLogger(__name__)

# ── Global job state (thread-safe) ────────────────────────────────────────────

_lock = threading.Lock()
_job_events: dict[str, list[dict]] = {}
_job_done: dict[str, bool] = {}


def init_job(job_id: str):
    with _lock:
        _job_events[job_id] = []
        _job_done[job_id] = False


def emit(job_id: str, event_type: str, payload: dict):
    with _lock:
        _job_events[job_id].append({"type": event_type, **payload})


def get_events_since(job_id: str, since_idx: int) -> tuple[list[dict], bool]:
    with _lock:
        events = list(_job_events.get(job_id, []))
        done = _job_done.get(job_id, False)
    return events[since_idx:], done


def cleanup_job(job_id: str):
    with _lock:
        _job_events.pop(job_id, None)
        _job_done.pop(job_id, None)


def _heartbeat(job_id: str, stop_event: threading.Event, base_progress: int):
    """Emit a progress ping every 5s while the LLM is running so the WS stays alive."""
    elapsed = 0
    while not stop_event.is_set():
        time.sleep(5)
        elapsed += 5
        if stop_event.is_set():
            break
        emit(job_id, "progress", {
            "step": "analyzing",
            "progress": base_progress,
            "detail": f"Local model thinking… ({elapsed}s)",
        })


# ── Pipeline ──────────────────────────────────────────────────────────────────

def run_pipeline(
    job_id: str,
    call_id: int,
    audio_path: str | None,
    pasted_text: str | None,
    db_session_factory: Callable[[], Session],
):
    settings = get_settings()

    def step(name: str, progress: int, detail: str = ""):
        logger.info("[%s] %s (%d%%)", job_id, name, progress)
        emit(job_id, "progress", {"step": name, "progress": progress, "detail": detail})

    def fail(msg: str):
        emit(job_id, "error", {"message": msg})
        with _lock:
            _job_done[job_id] = True
        db = db_session_factory()
        try:
            call = db.get(Call, call_id)
            if call:
                call.status = "failed"
                call.error_message = msg
                db.commit()
        finally:
            db.close()

    try:
        # ── 1. Transcription ──────────────────────────────────────────────
        step("transcribing", 5, "Starting transcription…")

        if pasted_text:
            step("transcribing", 20, "Parsing pasted transcript…")
            result = parse_pasted_transcript(pasted_text)
        else:
            step("transcribing", 10, "Using Whisper (local)…")
            result = transcribe(audio_path, settings)

        utterances = result["utterances"]
        language = result["language"]
        duration = result["duration_seconds"]

        step("transcribing", 40, f"Got {len(utterances)} utterances ({language})")

        # ── 2. Diarization (only for local Whisper path) ──────────────────
        if result["source"] == "whisper" and settings.use_diarization and audio_path:
            step("diarizing", 45, "Running speaker diarization (pyannote)…")
            utterances = diarize(audio_path, utterances, settings.hf_token)
            step("diarizing", 60, "Speaker labels assigned")
        else:
            step("diarizing", 60, "Skipping diarization (no HF token or pasted transcript)")

        # ── 3 + 4. Combined AI analysis + QA scoring (single LLM call) ───────
        dur_hint = f"{int(duration)}s audio — " if duration > 0 else ""
        step("analyzing", 62, f"Running AI analysis + QA scoring ({dur_hint}~90s on CPU)…")

        stop_hb = threading.Event()
        hb_thread = threading.Thread(target=_heartbeat, args=(job_id, stop_hb, 65), daemon=True)
        hb_thread.start()

        try:
            analysis_result, scoring_result = analyze_and_score_call(
                utterances, settings.rubric_path, settings
            )
        finally:
            stop_hb.set()
            hb_thread.join(timeout=1)

        step("scoring", 92, f"Score: {scoring_result.overall_score:.1f} · PTP: {analysis_result.propensity_to_pay:.1f}/10")

        # ── 5. DB push ────────────────────────────────────────────────────
        csv_transcript = build_transcript_csv(utterances)
        step("saving", 94, "Pushing results to database…")

        sentiment_map = {s.sequence: s for s in analysis_result.utterance_sentiments}
        agent_label = analysis_result.agent_speaker_label.strip()

        db = db_session_factory()
        try:
            call = db.get(Call, call_id)
            if not call:
                return fail("Call record not found in DB")

            agent_time = sum(
                (u["end_time"] - u["start_time"])
                for u in utterances
                if _is_agent(u["speaker_label"], agent_label)
            )
            total_time = max(
                sum(u["end_time"] - u["start_time"] for u in utterances), 1.0
            )

            for u in utterances:
                is_agent = _is_agent(u["speaker_label"], agent_label)
                sent = sentiment_map.get(u["sequence"])
                db.add(Utterance(
                    call_id=call_id,
                    sequence=u["sequence"],
                    speaker_label=u["speaker_label"],
                    speaker_role="agent" if is_agent else "customer",
                    start_time=u["start_time"],
                    end_time=u["end_time"],
                    text=u["text"],
                    translated_text=u.get("translated_text"),
                    sentiment=sent.sentiment if sent else "neutral",
                    sentiment_score=sent.sentiment_score if sent else 0.0,
                    is_flagged=sent.is_flagged if sent else False,
                    flag_reason=sent.flag_reason if sent else None,
                ))

            for s in scoring_result.scores:
                db.add(QAScore(
                    call_id=call_id,
                    criterion_id=s.criterion_id,
                    criterion_name=s.criterion_name,
                    category=s.category,
                    score=s.score,
                    weight=s.weight,
                    weighted_score=s.weighted_score,
                    reasoning=s.reasoning,
                    evidence=s.evidence,
                ))

            db.add(CallAnalysis(
                call_id=call_id,
                agent_speaker_label=agent_label,
                summary=analysis_result.summary,
                key_topics=analysis_result.key_topics,
                complaint_topics=analysis_result.complaint_topics,
                complaint_category=analysis_result.complaint_category,
                flagged_moments=[m.model_dump() for m in analysis_result.flagged_moments],
                raw_transcript_csv=csv_transcript,
                propensity_to_pay=analysis_result.propensity_to_pay,
                non_payment_reason=analysis_result.non_payment_reason,
                what_agent_missed=analysis_result.what_agent_missed,
                suggested_actions=analysis_result.suggested_actions,
            ))

            call.status = "complete"
            call.language = language
            call.duration_seconds = duration
            call.overall_score = scoring_result.overall_score
            call.csat_prediction = analysis_result.csat_prediction
            call.agent_talk_ratio = round(agent_time / total_time, 3)
            call.customer_talk_ratio = round(1 - agent_time / total_time, 3)
            call.total_utterances = len(utterances)
            call.processed_at = datetime.now(timezone.utc)

            # Update batch counter if this call belongs to a batch
            if call.batch_id:
                batch = db.get(CallBatch, call.batch_id)
                if batch:
                    batch.complete_calls = (batch.complete_calls or 0) + 1
                    db.add(batch)

            db.commit()
        finally:
            db.close()

        step("complete", 100, "")
        emit(job_id, "complete", {"call_id": call_id})

    except Exception:
        err = traceback.format_exc()
        logger.error("Pipeline failed for job %s:\n%s", job_id, err)
        fail(f"Pipeline error: {err[-300:]}")
    finally:
        with _lock:
            _job_done[job_id] = True


def _is_agent(speaker_label: str, agent_label: str) -> bool:
    if not speaker_label or not agent_label:
        return False
    return (
        speaker_label.upper() == agent_label.upper()
        or speaker_label.upper() == "AGENT"
    )
