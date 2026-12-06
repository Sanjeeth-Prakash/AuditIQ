from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import desc, func
from sqlalchemy.orm import Session

from ..database import get_db
from ..models.schemas import Call, CallAnalysis, CustomerMetadata, QAScore, Utterance

router = APIRouter(prefix="/api", tags=["calls"])


@router.get("/calls")
def list_calls(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=500),
    agent: str | None = Query(None),
    status: str | None = Query(None),
    min_score: float | None = Query(None),
    max_score: float | None = Query(None),
    batch_id: int | None = Query(None),
    db: Session = Depends(get_db),
):
    q = db.query(Call)
    if agent:
        q = q.filter(Call.agent_name.ilike(f"%{agent}%"))
    if status:
        q = q.filter(Call.status == status)
    if min_score is not None:
        q = q.filter(Call.overall_score >= min_score)
    if max_score is not None:
        q = q.filter(Call.overall_score <= max_score)
    if batch_id is not None:
        q = q.filter(Call.batch_id == batch_id)

    total = q.count()
    calls = q.order_by(desc(Call.created_at)).offset((page - 1) * page_size).limit(page_size).all()

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "calls": [_call_summary(c, db) for c in calls],
    }


@router.get("/calls/{call_id}")
def get_call(call_id: int, db: Session = Depends(get_db)):
    call = db.get(Call, call_id)
    if not call:
        raise HTTPException(404, "Call not found")

    utterances = (
        db.query(Utterance)
        .filter(Utterance.call_id == call_id)
        .order_by(Utterance.sequence)
        .all()
    )
    qa_scores = db.query(QAScore).filter(QAScore.call_id == call_id).all()
    analysis = db.query(CallAnalysis).filter(CallAnalysis.call_id == call_id).first()
    meta = db.query(CustomerMetadata).filter(CustomerMetadata.call_id == call_id).first()

    return {
        **_call_summary(call, db),
        "customer_metadata": _meta_dict(meta) if meta else None,
        "utterances": [_utterance_dict(u) for u in utterances],
        "qa_scores": [_score_dict(s) for s in qa_scores],
        "analysis": _analysis_dict(analysis) if analysis else None,
    }


@router.get("/stats")
def get_stats(db: Session = Depends(get_db)):
    total = db.query(func.count(Call.id)).scalar()
    complete = db.query(func.count(Call.id)).filter(Call.status == "complete").scalar()
    pending = db.query(func.count(Call.id)).filter(Call.status.in_(["pending", "processing"])).scalar()
    avg_score = db.query(func.avg(Call.overall_score)).filter(Call.status == "complete").scalar()
    avg_csat = db.query(func.avg(Call.csat_prediction)).filter(Call.status == "complete").scalar()

    # Average propensity to pay
    avg_ptp = db.query(func.avg(CallAnalysis.propensity_to_pay)).scalar()

    # Score distribution buckets
    buckets = []
    for lo, hi in [(0, 20), (20, 40), (40, 60), (60, 80), (80, 101)]:
        count = (
            db.query(func.count(Call.id))
            .filter(Call.status == "complete", Call.overall_score >= lo, Call.overall_score < hi)
            .scalar()
        )
        buckets.append({"range": f"{lo}-{min(hi,100)}", "count": count})

    # Agent leaderboard
    leaderboard = (
        db.query(
            Call.agent_name,
            func.count(Call.id).label("calls"),
            func.avg(Call.overall_score).label("avg_score"),
            func.avg(Call.csat_prediction).label("avg_csat"),
        )
        .filter(Call.status == "complete")
        .group_by(Call.agent_name)
        .order_by(desc("avg_score"))
        .limit(10)
        .all()
    )

    # Recent 20 calls for CSAT + score trend
    recent = (
        db.query(Call.created_at, Call.overall_score, Call.csat_prediction)
        .filter(Call.status == "complete")
        .order_by(desc(Call.created_at))
        .limit(20)
        .all()
    )

    # Complaint category breakdown
    cat_rows = db.query(CallAnalysis.complaint_category, func.count(CallAnalysis.id).label("n")).group_by(CallAnalysis.complaint_category).all()
    complaint_categories = [
        {"category": row.complaint_category or "none", "count": row.n}
        for row in sorted(cat_rows, key=lambda x: -x.n)
        if row.complaint_category and row.complaint_category != "none"
    ]

    # Non-payment reason breakdown
    reason_rows = db.query(CallAnalysis.non_payment_reason, func.count(CallAnalysis.id).label("n")).group_by(CallAnalysis.non_payment_reason).all()
    non_payment_reasons = [
        {"reason": row.non_payment_reason or "not_applicable", "count": row.n}
        for row in sorted(reason_rows, key=lambda x: -x.n)
        if row.non_payment_reason and row.non_payment_reason != "not_applicable"
    ]

    # Top complaint topics (legacy field)
    analyses = db.query(CallAnalysis.complaint_topics).all()
    topic_counts: dict[str, int] = {}
    for (topics,) in analyses:
        for t in (topics or []):
            topic_counts[t] = topic_counts.get(t, 0) + 1
    top_topics = sorted(topic_counts.items(), key=lambda x: -x[1])[:10]

    return {
        "total_calls": total,
        "complete_calls": complete,
        "pending_calls": pending,
        "avg_score": round(avg_score or 0, 1),
        "avg_csat": round(avg_csat or 0, 2),
        "avg_propensity_to_pay": round(avg_ptp or 0, 1),
        "score_distribution": buckets,
        "leaderboard": [
            {
                "agent": row.agent_name,
                "calls": row.calls,
                "avg_score": round(row.avg_score or 0, 1),
                "avg_csat": round(row.avg_csat or 0, 2),
            }
            for row in leaderboard
        ],
        "csat_trend": [
            {
                "date": row.created_at.strftime("%Y-%m-%d") if row.created_at else "",
                "score": round(row.overall_score or 0, 1),
                "csat": round(row.csat_prediction or 0, 2),
            }
            for row in reversed(recent)
        ],
        "complaint_categories": complaint_categories,
        "non_payment_reasons": non_payment_reasons,
        "top_complaint_topics": [{"topic": t, "count": c} for t, c in top_topics],
    }


# ── Serialisers ───────────────────────────────────────────────────────────────

def _call_summary(c: Call, db: Session) -> dict:
    meta     = db.query(CustomerMetadata).filter(CustomerMetadata.call_id == c.id).first()
    analysis = db.query(CallAnalysis).filter(CallAnalysis.call_id == c.id).first()
    return {
        "id": c.id,
        "filename": c.original_filename or c.filename,
        "agent_name": c.agent_name,
        "language": c.language,
        "duration_seconds": c.duration_seconds,
        "status": c.status,
        "overall_score": c.overall_score,
        "csat_prediction": c.csat_prediction,
        "agent_talk_ratio": c.agent_talk_ratio,
        "dead_air_seconds": c.dead_air_seconds,
        "batch_id": c.batch_id,
        "created_at": c.created_at.isoformat() if c.created_at else None,
        "processed_at": c.processed_at.isoformat() if c.processed_at else None,
        "error_message": c.error_message,
        "customer_number": meta.customer_number if meta else None,
        "customer_name": meta.customer_name if meta else None,
        "non_payment_reason": analysis.non_payment_reason if analysis else None,
        "propensity_to_pay": analysis.propensity_to_pay if analysis else None,
        "complaint_category": analysis.complaint_category if analysis else None,
    }


def _meta_dict(m: CustomerMetadata) -> dict:
    return {
        "customer_number": m.customer_number,
        "customer_name": m.customer_name,
        "loan_type": m.loan_type,
        "loan_amount": m.loan_amount,
        "outstanding_balance": m.outstanding_balance,
        "days_past_due": m.days_past_due,
        "previous_payment_history": m.previous_payment_history,
        "agent_notes": m.agent_notes,
        "contact_attempt_number": m.contact_attempt_number,
    }


def _utterance_dict(u: Utterance) -> dict:
    return {
        "sequence": u.sequence,
        "speaker_label": u.speaker_label,
        "speaker_role": u.speaker_role,
        "start_time": u.start_time,
        "end_time": u.end_time,
        "text": u.text,
        "translated_text": u.translated_text,
        "sentiment": u.sentiment,
        "sentiment_score": u.sentiment_score,
        "is_flagged": u.is_flagged,
        "flag_reason": u.flag_reason,
    }


def _score_dict(s: QAScore) -> dict:
    return {
        "criterion_id": s.criterion_id,
        "criterion_name": s.criterion_name,
        "category": s.category,
        "score": s.score,
        "weight": s.weight,
        "weighted_score": s.weighted_score,
        "reasoning": s.reasoning,
        "evidence": s.evidence,
    }


def _analysis_dict(a: CallAnalysis) -> dict:
    return {
        "agent_speaker_label": a.agent_speaker_label,
        "summary": a.summary,
        "key_topics": a.key_topics or [],
        "complaint_topics": a.complaint_topics or [],
        "complaint_category": a.complaint_category or "none",
        "flagged_moments": a.flagged_moments or [],
        "propensity_to_pay": a.propensity_to_pay,
        "non_payment_reason": a.non_payment_reason,
        "what_agent_missed": a.what_agent_missed or [],
        "suggested_actions": a.suggested_actions or [],
    }
