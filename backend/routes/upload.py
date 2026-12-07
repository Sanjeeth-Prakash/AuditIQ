from __future__ import annotations

import csv
import io
import os
import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

from ..config import get_settings
from ..database import get_db
from ..models.schemas import Call, CallBatch, CustomerMetadata
from ..services.audio_normalizer import normalize_audio
from ..services.pipeline import init_job, run_pipeline

router = APIRouter(prefix="/api", tags=["upload"])
settings = get_settings()

# Broad allow-list — normalizer corrects wrong extensions and decodes unsupported containers
ALLOWED_EXTENSIONS = {".mp3", ".wav", ".m4a", ".ogg", ".flac", ".webm",
                      ".aac", ".amr", ".3gp", ".mp4", ".mov", ".wma", ".opus"}

# Expected metadata CSV columns (case-insensitive, extras ignored)
METADATA_COLUMNS = {
    "filename", "customer_number", "customer_name", "loan_type",
    "loan_amount", "outstanding_balance", "days_past_due",
    "previous_payment_history", "agent_notes", "contact_attempt_number",
}


@router.post("/upload/audio")
async def upload_audio(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    agent_name: str = Form(default="Unknown"),
    db: Session = Depends(get_db),
):
    ext = os.path.splitext(file.filename or "")[1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(400, f"Unsupported file type '{ext}'. Allowed: {', '.join(ALLOWED_EXTENSIONS)}")

    max_bytes = settings.max_upload_size_mb * 1024 * 1024
    contents = await file.read()
    if len(contents) > max_bytes:
        raise HTTPException(413, f"File exceeds {settings.max_upload_size_mb} MB limit")

    filename = f"{uuid.uuid4().hex}{ext}"
    save_path = os.path.join(settings.upload_path, filename)
    with open(save_path, "wb") as f_out:
        f_out.write(contents)

    # Detect real format, fix extension if wrong, decode unsupported containers
    save_path, duration = normalize_audio(save_path)
    filename = os.path.basename(save_path)

    call = Call(
        filename=filename,
        original_filename=file.filename,
        agent_name=agent_name,
        status="pending",
        source="audio",
        duration_seconds=duration,
        created_at=datetime.now(timezone.utc),
    )
    db.add(call)
    db.commit()
    db.refresh(call)

    job_id = f"job_{call.id}_{uuid.uuid4().hex[:8]}"
    init_job(job_id)

    background_tasks.add_task(
        run_pipeline,
        job_id=job_id,
        call_id=call.id,
        audio_path=save_path,
        pasted_text=None,
        db_session_factory=lambda: next(get_db()),
    )

    return {"job_id": job_id, "call_id": call.id, "duration_seconds": duration}


@router.post("/upload/transcript")
async def upload_transcript(
    background_tasks: BackgroundTasks,
    transcript: str = Form(...),
    agent_name: str = Form(default="Unknown"),
    db: Session = Depends(get_db),
):
    if len(transcript.strip()) < 20:
        raise HTTPException(400, "Transcript is too short")

    call = Call(
        filename=f"paste_{uuid.uuid4().hex[:8]}.txt",
        original_filename="pasted_transcript",
        agent_name=agent_name,
        status="pending",
        source="transcript_paste",
        created_at=datetime.now(timezone.utc),
    )
    db.add(call)
    db.commit()
    db.refresh(call)

    job_id = f"job_{call.id}_{uuid.uuid4().hex[:8]}"
    init_job(job_id)

    background_tasks.add_task(
        run_pipeline,
        job_id=job_id,
        call_id=call.id,
        audio_path=None,
        pasted_text=transcript,
        db_session_factory=lambda: next(get_db()),
    )

    return {"job_id": job_id, "call_id": call.id}


@router.post("/upload/batch")
async def upload_batch(
    background_tasks: BackgroundTasks,
    files: list[UploadFile] = File(...),
    metadata_csv: Optional[UploadFile] = File(default=None),
    agent_name: str = Form(default="Unknown"),
    batch_name: str = Form(default=""),
    db: Session = Depends(get_db),
):
    """
    Batch upload: multiple audio files + optional metadata CSV.

    Metadata CSV columns (case-insensitive):
      filename, customer_number, customer_name, loan_type, loan_amount,
      outstanding_balance, days_past_due, previous_payment_history,
      agent_notes, contact_attempt_number

    The filename column links metadata rows to uploaded files.
    """
    if not files:
        raise HTTPException(400, "No files provided")

    max_bytes = settings.max_upload_size_mb * 1024 * 1024

    # Parse metadata CSV keyed by original filename
    meta_by_filename: dict[str, dict] = {}
    if metadata_csv and metadata_csv.filename:
        try:
            raw_csv = (await metadata_csv.read()).decode("utf-8-sig")
            reader = csv.DictReader(io.StringIO(raw_csv))
            for row in reader:
                # Normalise column names to lowercase
                norm = {k.strip().lower(): v.strip() for k, v in row.items()}
                fname = norm.get("filename", "").strip()
                if fname:
                    meta_by_filename[fname] = norm
        except Exception as e:
            raise HTTPException(400, f"Could not parse metadata CSV: {e}")

    # Create batch record
    batch = CallBatch(
        batch_name=batch_name or f"Batch {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M')}",
        created_at=datetime.now(timezone.utc),
        total_calls=len(files),
        complete_calls=0,
    )
    db.add(batch)
    db.commit()
    db.refresh(batch)

    results = []
    for file in files:
        ext = os.path.splitext(file.filename or "")[1].lower()
        if ext not in ALLOWED_EXTENSIONS:
            results.append({"filename": file.filename, "error": f"Unsupported type '{ext}'"})
            continue

        contents = await file.read()
        if len(contents) > max_bytes:
            results.append({"filename": file.filename, "error": "Exceeds size limit"})
            continue

        saved_name = f"{uuid.uuid4().hex}{ext}"
        save_path = os.path.join(settings.upload_path, saved_name)
        with open(save_path, "wb") as f_out:
            f_out.write(contents)

        # Detect real format, fix extension if wrong, decode unsupported containers
        save_path, duration = normalize_audio(save_path)
        saved_name = os.path.basename(save_path)

        call = Call(
            filename=saved_name,
            original_filename=file.filename,
            agent_name=agent_name,
            status="pending",
            source="audio",
            batch_id=batch.id,
            duration_seconds=duration,
            created_at=datetime.now(timezone.utc),
        )
        db.add(call)
        db.commit()
        db.refresh(call)

        # Attach metadata if CSV row exists for this filename
        meta_row = meta_by_filename.get(file.filename or "")
        if meta_row:
            def _safe_float(val: str) -> Optional[float]:
                try:
                    return float(val) if val else None
                except ValueError:
                    return None

            def _safe_int(val: str) -> Optional[int]:
                try:
                    return int(val) if val else None
                except ValueError:
                    return None

            db.add(CustomerMetadata(
                call_id=call.id,
                customer_number=meta_row.get("customer_number"),
                customer_name=meta_row.get("customer_name"),
                loan_type=meta_row.get("loan_type"),
                loan_amount=_safe_float(meta_row.get("loan_amount", "")),
                outstanding_balance=_safe_float(meta_row.get("outstanding_balance", "")),
                days_past_due=_safe_int(meta_row.get("days_past_due", "")),
                previous_payment_history=meta_row.get("previous_payment_history"),
                agent_notes=meta_row.get("agent_notes"),
                contact_attempt_number=_safe_int(meta_row.get("contact_attempt_number", "")) or 1,
            ))
            db.commit()

        job_id = f"job_{call.id}_{uuid.uuid4().hex[:8]}"
        init_job(job_id)

        background_tasks.add_task(
            run_pipeline,
            job_id=job_id,
            call_id=call.id,
            audio_path=save_path,
            pasted_text=None,
            db_session_factory=lambda: next(get_db()),
        )

        results.append({
            "filename": file.filename,
            "job_id": job_id,
            "call_id": call.id,
            "duration_seconds": duration,
            "has_metadata": bool(meta_row),
        })

    return {"batch_id": batch.id, "batch_name": batch.batch_name, "calls": results}


@router.get("/batches")
def list_batches(db: Session = Depends(get_db)):
    batches = db.query(CallBatch).order_by(CallBatch.created_at.desc()).limit(50).all()
    return [
        {
            "id": b.id,
            "batch_name": b.batch_name,
            "created_at": b.created_at.isoformat() if b.created_at else None,
            "total_calls": b.total_calls,
            "complete_calls": b.complete_calls,
        }
        for b in batches
    ]


@router.get("/batches/{batch_id}")
def get_batch(batch_id: int, db: Session = Depends(get_db)):
    batch = db.get(CallBatch, batch_id)
    if not batch:
        raise HTTPException(404, "Batch not found")
    return {
        "id": batch.id,
        "batch_name": batch.batch_name,
        "created_at": batch.created_at.isoformat() if batch.created_at else None,
        "total_calls": batch.total_calls,
        "complete_calls": batch.complete_calls,
        "calls": [
            {
                "id": c.id,
                "filename": c.original_filename or c.filename,
                "agent_name": c.agent_name,
                "status": c.status,
                "overall_score": c.overall_score,
                "csat_prediction": c.csat_prediction,
                "customer_number": c.customer_metadata.customer_number if c.customer_metadata else None,
                "customer_name": c.customer_metadata.customer_name if c.customer_metadata else None,
            }
            for c in batch.calls
        ],
    }
