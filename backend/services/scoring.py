"""
QA scoring service.

Loads criteria + evaluation prompts from config/rubric.json.
Sends CSV transcript + all criteria to Claude (or Ollama fallback).
Returns one score per criterion with reasoning and evidence quote.

This mirrors the Yuverse pattern: prompt sheet + CSV → structured QA output.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Optional

from pydantic import BaseModel

logger = logging.getLogger(__name__)


# ── Output schemas ────────────────────────────────────────────────────────────

class CriterionScoreResult(BaseModel):
    criterion_id: str
    criterion_name: str
    category: str
    score: float        # 0–100
    weight: float
    weighted_score: float
    reasoning: str
    evidence: Optional[str] = None


class QAScoringResult(BaseModel):
    overall_score: float
    scores: list[CriterionScoreResult]


# ── Rubric loader ─────────────────────────────────────────────────────────────

def load_rubric(rubric_path: str) -> dict:
    with open(rubric_path, "r", encoding="utf-8") as f:
        return json.load(f)


# ── Prompt ────────────────────────────────────────────────────────────────────

SCORING_PROMPT = """You are a senior call center QA evaluator. Score the following call against each criterion.

TRANSCRIPT CSV:
{csv_transcript}

QA RUBRIC CRITERIA (scoring guide per criterion):
{criteria_text}

Return ONLY valid JSON (no markdown fences):
{{
  "scores": [
    {{
      "criterion_id": "<id>",
      "score": <float 0-100>,
      "reasoning": "<2-3 sentence explanation based on what you heard>",
      "evidence": "<direct quote from transcript, or null>"
    }}
  ]
}}

Scoring rules:
- Base every score on actual transcript evidence, not assumptions.
- Quote the specific utterance text in evidence where possible.
- Apply each criterion's scoring rubric exactly as described.
- N/A criteria (e.g. hold procedure when no hold occurred) → score 100 and note N/A.
- Return one entry per criterion_id, in any order.
"""


def _build_criteria_text(criteria: list[dict]) -> str:
    return "\n\n".join(
        f"[{c['id']}] {c['name']} (weight: {c['weight']}%)\n{c['prompt']}"
        for c in criteria
    )


# ── LLM calls ─────────────────────────────────────────────────────────────────

def _run_claude(prompt: str, api_key: str, model: str) -> str:
    import anthropic
    client = anthropic.Anthropic(api_key=api_key)
    with client.messages.stream(
        model=model,
        max_tokens=16000,
        messages=[{"role": "user", "content": prompt}],
    ) as stream:
        return stream.get_final_message().content[0].text


def _run_ollama(prompt: str, base_url: str, model: str) -> str:
    from langchain_ollama import ChatOllama
    from langchain_core.messages import HumanMessage
    llm = ChatOllama(base_url=base_url, model=model, num_ctx=8192, format="json")
    return llm.invoke([HumanMessage(content=prompt)]).content


# ── Public entry point ────────────────────────────────────────────────────────

def score_call(csv_transcript: str, rubric_path: str, settings) -> QAScoringResult:
    rubric = load_rubric(rubric_path)
    criteria = rubric["criteria"]

    prompt = SCORING_PROMPT.format(
        csv_transcript=csv_transcript,
        criteria_text=_build_criteria_text(criteria),
    )

    if settings.use_claude:
        try:
            raw = _run_claude(prompt, settings.anthropic_api_key, settings.claude_model)
        except Exception as e:
            logger.warning("Claude scoring failed (%s), falling back to Ollama", e)
            raw = _run_ollama(prompt, settings.ollama_base_url, settings.ollama_model)
    else:
        raw = _run_ollama(prompt, settings.ollama_base_url, settings.ollama_model)

    raw = raw.strip()
    raw = re.sub(r"^```json\s*", "", raw)
    raw = re.sub(r"^```\s*", "", raw)
    raw = re.sub(r"\s*```$", "", raw)
    data = json.loads(raw)

    score_map = {s["criterion_id"]: s for s in data.get("scores", []) if "criterion_id" in s}
    matched = sum(1 for c in criteria if c["id"] in score_map)
    if matched * 2 < len(criteria):
        raise ValueError(f"model returned scores for {matched}/{len(criteria)} rubric criteria")
    result_scores: list[CriterionScoreResult] = []
    total_weighted = total_weight = 0.0

    for c in criteria:
        returned = score_map.get(c["id"], {})
        raw_score = float(returned.get("score", 50))
        weighted = raw_score * c["weight"] / 100.0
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
        total_weight += c["weight"]

    overall = (total_weighted / total_weight * 100) if total_weight else 0.0
    return QAScoringResult(overall_score=round(overall, 1), scores=result_scores)
