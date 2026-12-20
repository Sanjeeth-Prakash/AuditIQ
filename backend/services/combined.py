"""
Combined analysis + scoring in a single LLM call.

Sends the transcript ONCE instead of twice (once for analysis, once for
scoring), which cuts Ollama inference time roughly in half (~82s → ~90-100s
total vs ~164s previously).

Falls back to separate calls if the combined response fails to parse.
"""

from __future__ import annotations

import json
import logging
import re

from .analysis import (
    CallAnalysisResult,
    UtteranceSentimentResult,
    FlaggedMoment,
    build_transcript_csv,
    _run_claude as _claude_raw,
    _run_ollama as _ollama_raw,
)
from .scoring import QAScoringResult, CriterionScoreResult, load_rubric, _build_criteria_text
from .analysis import analyze_call
from .scoring import score_call

logger = logging.getLogger(__name__)

# Max utterances sent to LLM — prevents absurdly long prompts on 1-hour calls.
# 120 utterances ≈ 10-15 min of a typical debt-collection call; enough for all criteria.
_MAX_UTTERANCES = 120

COMBINED_PROMPT = """\
You are a senior QA analyst and call center evaluator. You work across all industries — \
debt collection, insurance, banking, telecoms, utilities, healthcare, and any other call center domain.

Analyse the transcript below and return ONE JSON block containing both:
1. Call analysis (speaker, sentiment, intent, outcome)
2. QA scores for every criterion in the rubric

TRANSCRIPT CSV:
{csv_transcript}

QA RUBRIC CRITERIA:
{criteria_text}

Return ONLY valid JSON — no markdown fences, no commentary, no extra keys:
{{
  "agent_speaker_label": "<SPEAKER_XX or AGENT>",
  "summary": "<3-4 sentence summary: purpose, outcome, customer response, resolution>",
  "key_topics": ["<topic>"],
  "complaint_topics": ["<specific complaint or empty list>"],
  "complaint_category": "<dispute_amount|harassment_complaint|unauthorised_charges|identity_fraud|payment_arrangement_refused|wrong_person_contacted|already_settled|regulatory_violation|general_complaint|none>",
  "csat_prediction": <float 1.0-5.0>,
  "propensity_to_pay": <float 1.0-10.0>,
  "non_payment_reason": "<job_loss|medical_hardship|income_reduction|disputed_amount|identity_dispute|unaware_of_debt|already_paid|refused_no_reason|escalated_complaint|other|not_applicable>",
  "what_agent_missed": ["<specific missed action>"],
  "suggested_actions": ["<concrete suggestion>"],
  "utterance_sentiments": [
    {{"sequence": <int>, "sentiment": "<positive|neutral|negative>", "sentiment_score": <float -1 to 1>, "is_flagged": <bool>, "flag_reason": "<str or null>"}}
  ],
  "flagged_moments": [
    {{"time_seconds": <float>, "type": "<anger|dispute|dead_air|escalation|compliance|positive>", "description": "<what happened>"}}
  ],
  "scores": [
    {{"criterion_id": "<id>", "score": <float 0-100>, "reasoning": "<2-3 sentences>", "evidence": "<quote or null>"}}
  ]
}}

Rules:
- Identify AGENT vs CUSTOMER from context (agent initiates, uses professional language, asks for action).
- Include every utterance sequence in utterance_sentiments.
- what_agent_missed: specific only — empty list if the agent did everything correctly.
- N/A scoring criteria (e.g. hold procedure with no hold) → score 100, note N/A in reasoning.
- Base every QA score on transcript evidence, not assumptions.

PROPENSITY_TO_PAY — CRITICAL: this score measures the CUSTOMER's likelihood to pay, not the agent's quality.
A great agent on a call where the customer refuses to pay still scores low PTP. A poor agent where the
customer commits to pay still scores high PTP. Score based solely on what the customer said and committed to.

Apply the FIRST matching rule in order:
  1.  Wrong person / wrong number contacted → score EXACTLY 1.
  2.  Customer claims already paid and gives a reference or states it clearly → score 1-2.
  3.  Identity fraud / account opened fraudulently claimed → score 1-2.
  4.  Customer demands supervisor or regulatory complaint, hangs up with no payment → score 2-3.
  5.  Customer disputes the amount owed and refuses any discussion of payment → score 2-4.
  6.  Customer is verbally aggressive throughout, makes no payment commitment → score 3-5.
  7.  Customer references a previous promise to pay but is calling to cancel or reschedule with no new commitment → score 3-5.
  8.  Customer acknowledges debt but cannot commit due to genuine hardship, partial openness to future plan → score 5-7.
  9.  Customer asks for a callback or more time, shows soft interest but no firm commitment → score 4-6.
  10. Customer makes a clear Promise To Pay with a specific date and amount → score 7-9.
  11. Perfect call: textbook compliance, explicit PTP with date and amount confirmed by both sides → score 8-9.
  12. If none of the above match, default to 5.
"""


def _parse(raw: str) -> dict:
    raw = raw.strip()
    raw = re.sub(r"^```json\s*", "", raw)
    raw = re.sub(r"^```\s*", "", raw)
    raw = re.sub(r"\s*```$", "", raw)
    return json.loads(raw)


def _llm(prompt: str, settings) -> str:
    if settings.use_claude:
        try:
            return _claude_raw(prompt, settings.anthropic_api_key, settings.claude_model)
        except Exception as e:
            logger.warning("Claude failed (%s), falling back to Ollama", e)
    return _ollama_raw(prompt, settings.ollama_base_url, settings.ollama_model)


def analyze_and_score_call(
    utterances: list[dict],
    rubric_path: str,
    settings,
) -> tuple[CallAnalysisResult, QAScoringResult]:
    """
    Single LLM call that returns both analysis and scoring results.
    Falls back to separate calls if combined JSON fails to parse.
    """
    # Truncate very long calls to avoid token explosion
    utts = utterances[:_MAX_UTTERANCES]
    csv_transcript = build_transcript_csv(utts)

    rubric = load_rubric(rubric_path)
    criteria = rubric["criteria"]
    criteria_text = _build_criteria_text(criteria)

    prompt = COMBINED_PROMPT.format(
        csv_transcript=csv_transcript,
        criteria_text=criteria_text,
    )

    try:
        raw = _llm(prompt, settings)
        data = _parse(raw)
        analysis_result  = _build_analysis(data, utts)
        scoring_result   = _build_scoring(data, criteria)
        logger.info("Combined analysis+scoring succeeded")
        return analysis_result, scoring_result
    except Exception as exc:
        logger.warning("Combined call failed (%s) — falling back to separate calls", exc)
        analysis_result = analyze_call(utterances, settings)
        csv_full = build_transcript_csv(utterances)
        scoring_result  = score_call(csv_full, rubric_path, settings)
        return analysis_result, scoring_result


# ── Builders ──────────────────────────────────────────────────────────────────

def _build_analysis(data: dict, utterances: list[dict]) -> CallAnalysisResult:
    data.setdefault("complaint_category", "none")
    data.setdefault("propensity_to_pay", 5.0)
    data.setdefault("non_payment_reason", "not_applicable")
    data.setdefault("what_agent_missed", [])
    data.setdefault("suggested_actions", [])
    data.setdefault("key_topics", [])
    data.setdefault("complaint_topics", [])
    data.setdefault("flagged_moments", [])

    # Fill in any missing utterance sentiments with neutral
    seq_set  = {u["sequence"] for u in utterances}
    returned = {s["sequence"] for s in data.get("utterance_sentiments", [])}
    for seq in seq_set - returned:
        data.setdefault("utterance_sentiments", []).append({
            "sequence": seq, "sentiment": "neutral",
            "sentiment_score": 0.0, "is_flagged": False, "flag_reason": None,
        })

    return CallAnalysisResult(**{k: v for k, v in data.items() if k != "scores"})


def _build_scoring(data: dict, criteria: list[dict]) -> QAScoringResult:
    score_map = {s["criterion_id"]: s for s in data.get("scores", []) if "criterion_id" in s}
    matched = sum(1 for c in criteria if c["id"] in score_map)
    if matched * 2 < len(criteria):
        raise ValueError(f"model returned scores for {matched}/{len(criteria)} rubric criteria")
    result_scores: list[CriterionScoreResult] = []
    total_weighted = total_weight = 0.0

    for c in criteria:
        returned   = score_map.get(c["id"], {})
        raw_score  = float(returned.get("score", 50))
        weighted   = raw_score * c["weight"] / 100.0
        result_scores.append(CriterionScoreResult(
            criterion_id=c["id"],
            criterion_name=c["name"],
            category=c.get("category", "general"),
            score=raw_score,
            weight=float(c["weight"]),
            weighted_score=round(weighted, 2),
            reasoning=returned.get("reasoning") or "Not scored by the model (default 50 applied)",
            evidence=returned.get("evidence"),
        ))
        total_weighted += weighted
        total_weight   += c["weight"]

    overall = (total_weighted / total_weight * 100) if total_weight else 0.0
    return QAScoringResult(overall_score=round(overall, 1), scores=result_scores)
