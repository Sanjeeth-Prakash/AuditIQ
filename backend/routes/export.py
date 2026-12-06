"""
Export endpoints.

GET /api/calls/{id}/export/csv           → QA scorecard as CSV
GET /api/calls/{id}/export/pdf           → Full QA report as PDF (reportlab)
GET /api/calls/{id}/export/transcript    → Raw transcript CSV
GET /api/calls/{id}/export/excel         → Full customer + QA + analytics as Excel (openpyxl)
GET /api/batches/{id}/export/excel       → Batch export — one row per call in the batch
"""

from __future__ import annotations

import csv
import io
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response, StreamingResponse
from sqlalchemy.orm import Session

from ..database import get_db
from ..models.schemas import Call, CallAnalysis, CallBatch, CustomerMetadata, QAScore, Utterance

router = APIRouter(prefix="/api", tags=["export"])


# ── Single call exports ───────────────────────────────────────────────────────

@router.get("/calls/{call_id}/export/csv")
def export_qa_csv(call_id: int, db: Session = Depends(get_db)):
    call, scores, analysis, meta = _load(call_id, db)

    buf = io.StringIO()
    w = csv.writer(buf)

    w.writerow(["QA Report", call.original_filename or call.filename])
    w.writerow(["Agent", call.agent_name])
    w.writerow(["Date", call.created_at.strftime("%Y-%m-%d %H:%M") if call.created_at else ""])
    w.writerow(["Overall Score", f"{call.overall_score or 0:.1f}"])
    w.writerow(["CSAT Prediction", f"{call.csat_prediction or 0:.2f} / 5.0"])
    w.writerow(["Duration (s)", call.duration_seconds or 0])

    if meta:
        w.writerow([])
        w.writerow(["Customer Number", meta.customer_number or ""])
        w.writerow(["Customer Name", meta.customer_name or ""])
        w.writerow(["Loan Type", meta.loan_type or ""])
        w.writerow(["Outstanding Balance", f"{meta.outstanding_balance or 0:.2f}"])
        w.writerow(["Days Past Due", meta.days_past_due or ""])

    if analysis:
        w.writerow([])
        w.writerow(["Propensity to Pay (1-10)", f"{analysis.propensity_to_pay or 0:.1f}"])
        w.writerow(["Non-Payment Reason", analysis.non_payment_reason or ""])
        w.writerow(["Complaint Category", analysis.complaint_category or ""])
        w.writerow(["Summary"])
        w.writerow([analysis.summary or ""])
        if analysis.what_agent_missed:
            w.writerow([])
            w.writerow(["What Agent Missed"])
            for item in analysis.what_agent_missed:
                w.writerow(["", item])
        if analysis.suggested_actions:
            w.writerow(["Suggested Actions"])
            for item in analysis.suggested_actions:
                w.writerow(["", item])

    w.writerow([])
    w.writerow(["Criterion", "Category", "Weight (%)", "Score (0-100)", "Weighted Score", "Reasoning", "Evidence"])
    for s in scores:
        w.writerow([
            s.criterion_name, s.category, s.weight,
            f"{s.score:.1f}", f"{s.weighted_score:.2f}",
            s.reasoning or "", s.evidence or "",
        ])

    buf.seek(0)
    fname = f"qa_{call_id}_{datetime.now().strftime('%Y%m%d')}.csv"
    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.get("/calls/{call_id}/export/transcript")
def export_transcript_csv(call_id: int, db: Session = Depends(get_db)):
    call = db.get(Call, call_id)
    if not call:
        raise HTTPException(404, "Call not found")

    analysis = db.query(CallAnalysis).filter(CallAnalysis.call_id == call_id).first()
    if analysis and analysis.raw_transcript_csv:
        fname = f"transcript_{call_id}.csv"
        return Response(
            content=analysis.raw_transcript_csv,
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )

    utterances = (
        db.query(Utterance)
        .filter(Utterance.call_id == call_id)
        .order_by(Utterance.sequence)
        .all()
    )
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["sequence", "speaker", "role", "start_time", "end_time", "text", "sentiment"])
    for u in utterances:
        w.writerow([u.sequence, u.speaker_label, u.speaker_role, u.start_time, u.end_time, u.text, u.sentiment])

    buf.seek(0)
    fname = f"transcript_{call_id}.csv"
    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.get("/calls/{call_id}/export/pdf")
def export_qa_pdf(call_id: int, db: Session = Depends(get_db)):
    call, scores, analysis, meta = _load(call_id, db)

    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.lib.units import cm
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    except ImportError:
        raise HTTPException(500, "reportlab is not installed. Run: pip install reportlab")

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=2*cm, rightMargin=2*cm, topMargin=2*cm, bottomMargin=2*cm)
    styles = getSampleStyleSheet()
    story = []

    story.append(Paragraph("Call QA Evaluation Report", styles["Title"]))
    story.append(Spacer(1, 0.3*cm))

    meta_rows = [
        ["File", call.original_filename or call.filename],
        ["Agent", call.agent_name or "Unknown"],
        ["Date", call.created_at.strftime("%Y-%m-%d %H:%M") if call.created_at else ""],
        ["Overall Score", f"{call.overall_score or 0:.1f} / 100"],
        ["CSAT Prediction", f"{call.csat_prediction or 0:.2f} / 5.0"],
        ["Duration", f"{int(call.duration_seconds or 0) // 60}m {int(call.duration_seconds or 0) % 60}s"],
    ]
    if meta:
        meta_rows += [
            ["Customer", meta.customer_name or ""],
            ["Customer No.", meta.customer_number or ""],
            ["Loan Type", meta.loan_type or ""],
            ["Outstanding", f"${meta.outstanding_balance or 0:,.2f}"],
            ["Days Past Due", str(meta.days_past_due or "")],
        ]
    if analysis:
        meta_rows += [
            ["Propensity to Pay", f"{analysis.propensity_to_pay or 0:.1f} / 10"],
            ["Non-Payment Reason", analysis.non_payment_reason or ""],
            ["Complaint Category", analysis.complaint_category or ""],
        ]

    t = Table(meta_rows, colWidths=[4*cm, 13*cm])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#1a2535")),
        ("TEXTCOLOR", (0, 0), (0, -1), colors.white),
        ("FONTNAME", (0, 0), (-1, -1), "Helvetica"),
        ("FONTSIZE", (0, 0), (-1, -1), 10),
        ("PADDING", (0, 0), (-1, -1), 6),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
    ]))
    story.append(t)
    story.append(Spacer(1, 0.5*cm))

    if analysis and analysis.summary:
        story.append(Paragraph("Call Summary", styles["Heading2"]))
        story.append(Paragraph(analysis.summary, styles["Normal"]))
        story.append(Spacer(1, 0.4*cm))

    if analysis and analysis.what_agent_missed:
        story.append(Paragraph("What Agent Missed", styles["Heading2"]))
        for item in analysis.what_agent_missed:
            story.append(Paragraph(f"• {item}", styles["Normal"]))
        story.append(Spacer(1, 0.3*cm))

    if analysis and analysis.suggested_actions:
        story.append(Paragraph("Suggested Actions", styles["Heading2"]))
        for item in analysis.suggested_actions:
            story.append(Paragraph(f"• {item}", styles["Normal"]))
        story.append(Spacer(1, 0.4*cm))

    story.append(Paragraph("QA Scorecard", styles["Heading2"]))
    headers = ["Criterion", "Category", "Score", "Weight", "Reasoning"]
    rows = [headers]
    for s in scores:
        rows.append([
            s.criterion_name, s.category,
            f"{s.score:.0f}", f"{s.weight:.0f}%",
            Paragraph(s.reasoning or "", styles["Normal"]),
        ])

    tbl = Table(rows, colWidths=[4*cm, 2.5*cm, 1.5*cm, 1.5*cm, 7.5*cm])
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f1721")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("PADDING", (0, 0), (-1, -1), 5),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cbd5e1")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    story.append(tbl)

    doc.build(story)
    buf.seek(0)
    fname = f"qa_report_{call_id}_{datetime.now().strftime('%Y%m%d')}.pdf"
    return Response(
        content=buf.read(),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.get("/calls/{call_id}/export/excel")
def export_qa_excel(call_id: int, db: Session = Depends(get_db)):
    """Single call Excel export with all customer info, QA scores and banking analytics."""
    call, scores, analysis, meta = _load(call_id, db)
    buf = _build_excel_workbook([call], {call.id: scores}, {call.id: analysis}, {call.id: meta})
    fname = f"qa_{call_id}_{datetime.now().strftime('%Y%m%d')}.xlsx"
    return Response(
        content=buf.read(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


# ── Batch export ──────────────────────────────────────────────────────────────

@router.get("/batches/{batch_id}/export/excel")
def export_batch_excel(batch_id: int, db: Session = Depends(get_db)):
    """Full batch Excel export — one row per call with customer info, QA scores and analytics."""
    batch = db.get(CallBatch, batch_id)
    if not batch:
        raise HTTPException(404, "Batch not found")

    calls = [c for c in batch.calls if c.status == "complete"]
    if not calls:
        raise HTTPException(400, "No complete calls in this batch yet")

    call_ids = [c.id for c in calls]
    scores_map = {}
    analysis_map = {}
    meta_map = {}

    for cid in call_ids:
        scores_map[cid] = db.query(QAScore).filter(QAScore.call_id == cid).all()
        analysis_map[cid] = db.query(CallAnalysis).filter(CallAnalysis.call_id == cid).first()
        meta_map[cid] = db.query(CustomerMetadata).filter(CustomerMetadata.call_id == cid).first()

    buf = _build_excel_workbook(calls, scores_map, analysis_map, meta_map)
    fname = f"batch_{batch_id}_{datetime.now().strftime('%Y%m%d')}.xlsx"
    return Response(
        content=buf.read(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


# ── Excel builder ─────────────────────────────────────────────────────────────

def _build_excel_workbook(
    calls: list[Call],
    scores_map: dict,
    analysis_map: dict,
    meta_map: dict,
) -> io.BytesIO:
    try:
        import openpyxl
        from openpyxl.styles import Alignment, Font, PatternFill
    except ImportError:
        raise HTTPException(500, "openpyxl is not installed. Run: pip install openpyxl")

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "QA Results"

    # Collect all criterion names from first complete call
    criterion_names: list[str] = []
    for call in calls:
        sc = scores_map.get(call.id, [])
        if sc:
            criterion_names = [s.criterion_name for s in sorted(sc, key=lambda x: x.criterion_id)]
            break

    # Header row
    header = [
        # Customer info
        "Call File", "Agent", "Date", "Duration (s)",
        "Customer Number", "Customer Name", "Loan Type",
        "Loan Amount", "Outstanding Balance", "Days Past Due",
        "Payment History", "Agent Notes", "Contact Attempt",
        # QA scores
        "Overall Score",
    ] + [f"QA: {n}" for n in criterion_names] + [
        # Analytics
        "CSAT Prediction", "Propensity to Pay (1-10)",
        "Non-Payment Reason", "Complaint Category",
        "What Agent Missed", "Suggested Actions",
        "Call Summary",
    ]

    # Style header
    header_fill = PatternFill("solid", fgColor="0F1721")
    header_font = Font(bold=True, color="F1F5F9")
    for col_idx, h in enumerate(header, 1):
        cell = ws.cell(row=1, column=col_idx, value=h)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(wrap_text=True)

    # Data rows
    for row_idx, call in enumerate(calls, 2):
        scores = scores_map.get(call.id, [])
        analysis = analysis_map.get(call.id)
        meta = meta_map.get(call.id)

        score_by_name = {s.criterion_name: s.score for s in scores}

        row_data = [
            call.original_filename or call.filename,
            call.agent_name,
            call.created_at.strftime("%Y-%m-%d %H:%M") if call.created_at else "",
            round(call.duration_seconds or 0, 1),
            meta.customer_number if meta else "",
            meta.customer_name if meta else "",
            meta.loan_type if meta else "",
            meta.loan_amount if meta else "",
            meta.outstanding_balance if meta else "",
            meta.days_past_due if meta else "",
            meta.previous_payment_history if meta else "",
            meta.agent_notes if meta else "",
            meta.contact_attempt_number if meta else "",
            round(call.overall_score or 0, 1),
        ] + [round(score_by_name.get(n, 0), 1) for n in criterion_names] + [
            round(call.csat_prediction or 0, 2),
            round(analysis.propensity_to_pay or 0, 1) if analysis else "",
            analysis.non_payment_reason if analysis else "",
            analysis.complaint_category if analysis else "",
            "; ".join(analysis.what_agent_missed or []) if analysis else "",
            "; ".join(analysis.suggested_actions or []) if analysis else "",
            analysis.summary if analysis else "",
        ]

        for col_idx, val in enumerate(row_data, 1):
            cell = ws.cell(row=row_idx, column=col_idx, value=val)
            cell.alignment = Alignment(wrap_text=True, vertical="top")

        # Colour overall score cell
        score_col = 14  # Overall Score column
        score_val = call.overall_score or 0
        if score_val >= 80:
            ws.cell(row=row_idx, column=score_col).fill = PatternFill("solid", fgColor="0D2015")
            ws.cell(row=row_idx, column=score_col).font = Font(color="7DCF8D", bold=True)
        elif score_val >= 60:
            ws.cell(row=row_idx, column=score_col).fill = PatternFill("solid", fgColor="2A2210")
            ws.cell(row=row_idx, column=score_col).font = Font(color="E8C06A", bold=True)
        else:
            ws.cell(row=row_idx, column=score_col).fill = PatternFill("solid", fgColor="200E08")
            ws.cell(row=row_idx, column=score_col).font = Font(color="E08060", bold=True)

    # Auto-fit column widths (capped at 50)
    for col in ws.columns:
        max_len = max((len(str(cell.value or "")) for cell in col), default=10)
        ws.column_dimensions[col[0].column_letter].width = min(max_len + 2, 50)

    ws.freeze_panes = "A2"

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


# ── Helpers ───────────────────────────────────────────────────────────────────

def _load(call_id: int, db: Session):
    call = db.get(Call, call_id)
    if not call:
        raise HTTPException(404, "Call not found")
    if call.status != "complete":
        raise HTTPException(400, f"Call processing status: {call.status}")
    scores = db.query(QAScore).filter(QAScore.call_id == call_id).all()
    analysis = db.query(CallAnalysis).filter(CallAnalysis.call_id == call_id).first()
    meta = db.query(CustomerMetadata).filter(CustomerMetadata.call_id == call_id).first()
    return call, scores, analysis, meta
