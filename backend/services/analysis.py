"""
AI analysis service — banking / debt collection domain.

Primary path:  Claude API via Anthropic SDK
Fallback path: Ollama (free, local)

Takes the CSV transcript, returns structured analysis including:
  - agent/customer speaker identification
  - per-utterance sentiment
  - flagged moments (anger, dispute, escalation, compliance issues, dead air)
  - AI summary, key topics, CSAT prediction
  - Banking analytics: propensity to pay, non-payment reason,
    what the agent missed, suggested collection actions
"""

from __future__ import annotations

import csv
import io
import json
import logging
import re
from typing import Optional

from pydantic import BaseModel

logger = logging.getLogger(__name__)


# ── Output schemas ────────────────────────────────────────────────────────────

class UtteranceSentimentResult(BaseModel):
    sequence: int
    sentiment: str           # positive | neutral | negative
    sentiment_score: float   # -1.0 to 1.0
    is_flagged: bool
    flag_reason: Optional[str] = None


class FlaggedMoment(BaseModel):
    time_seconds: float
    type: str                # anger | dispute | dead_air | escalation | compliance | positive
    description: str


class CallAnalysisResult(BaseModel):
    agent_speaker_label: str
    summary: str
    key_topics: list[str]
    complaint_topics: list[str]
    complaint_category: str
    csat_prediction: float
    propensity_to_pay: float        # 1–10 scale
    non_payment_reason: str
    what_agent_missed: list[str]
    suggested_actions: list[str]
    utterance_sentiments: list[UtteranceSentimentResult]
    flagged_moments: list[FlaggedMoment]


# ── CSV transcript builder ────────────────────────────────────────────────────

def build_transcript_csv(utterances: list[dict]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["sequence", "speaker", "start_time", "end_time", "text"])
    for u in utterances:
        writer.writerow([
            u["sequence"], u["speaker_label"],
            u.get("start_time", ""), u.get("end_time", ""),
            u.get("translated_text") or u.get("text", ""),
        ])
    return buf.getvalue()


# ── Prompt ────────────────────────────────────────────────────────────────────

ANALYSIS_PROMPT = """You are a senior QA analyst at a bank specialising in debt collection and loan recovery calls. Analyse the following call transcript and return structured JSON for the QA system.

TRANSCRIPT CSV:
{csv_transcript}

Return ONLY valid JSON (no markdown fences) matching this exact structure:
{{
  "agent_speaker_label": "<speaker label for the agent, e.g. SPEAKER_00 or AGENT>",
  "summary": "<3-4 sentence summary of the call covering: purpose, outcome, key customer response, and collection result>",
  "key_topics": ["<topic1>", "<topic2>"],
  "complaint_topics": ["<specific complaint raised if any, else empty list>"],
  "complaint_category": "<one of: dispute_amount | harassment_complaint | unauthorised_charges | identity_fraud | payment_arrangement_refused | wrong_person_contacted | already_settled | regulatory_violation | general_complaint | none>",
  "csat_prediction": <float 1.0-5.0 from customer's perspective>,
  "propensity_to_pay": <float 1.0-10.0 where 10=will definitely pay, 1=will not pay>,
  "non_payment_reason": "<one of: job_loss | medical_hardship | income_reduction | disputed_amount | identity_dispute | unaware_of_debt | already_paid | refused_no_reason | escalated_complaint | other | not_applicable>",
  "what_agent_missed": [
    "<specific action the agent failed to take, e.g. 'Did not offer a payment instalment plan when customer said they cannot pay in full'>",
    "<another missed action if applicable>"
  ],
  "suggested_actions": [
    "<concrete suggestion that would have improved collection outcome, e.g. 'Offer a 3-month instalment plan starting next Friday'>",
    "<another suggestion if applicable>"
  ],
  "utterance_sentiments": [
    {{
      "sequence": <int>,
      "sentiment": "<positive|neutral|negative>",
      "sentiment_score": <float -1.0 to 1.0>,
      "is_flagged": <bool>,
      "flag_reason": "<reason or null>"
    }}
  ],
  "flagged_moments": [
    {{
      "time_seconds": <float>,
      "type": "<anger|dispute|dead_air|escalation|compliance|positive>",
      "description": "<what happened>"
    }}
  ]
}}

Analysis rules:
- Identify which speaker is the AGENT vs CUSTOMER from context (agent uses collection language, asks for payment).
- Include every utterance sequence in utterance_sentiments.
- sentiment_score: 1.0=very positive, 0=neutral, -1.0=very negative.
- csat_prediction: 5=very satisfied customer, 1=very dissatisfied.
- propensity_to_pay: Based on the entire call — the customer's attitude, stated reason for non-payment, verbal commitment made (or not), tone, and any promises. If a PTP (promise to pay) was made, score 7-9. If customer refused entirely, score 1-3.
- what_agent_missed: Be specific. If the agent did everything correctly, return an empty list. If the customer said they cannot pay in full but the agent did not offer instalments — flag it. If the customer showed signs of hardship but the agent pushed hard without empathy — flag it.
- suggested_actions: Concrete, actionable steps the agent should have taken. If nothing was missed, return an empty list.
- Flag: compliance concerns, disputes, escalation requests, angry moments, and also strong positive moments (customer agreed to pay, PTP made).
"""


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


def _parse_json(raw: str) -> dict:
    raw = raw.strip()
    raw = re.sub(r"^```json\s*", "", raw)
    raw = re.sub(r"^```\s*", "", raw)
    raw = re.sub(r"\s*```$", "", raw)
    return json.loads(raw)


# ── Public entry point ────────────────────────────────────────────────────────

def analyze_call(utterances: list[dict], settings) -> CallAnalysisResult:
    csv_transcript = build_transcript_csv(utterances)
    prompt = ANALYSIS_PROMPT.format(csv_transcript=csv_transcript)

    if settings.use_claude:
        try:
            raw = _run_claude(prompt, settings.anthropic_api_key, settings.claude_model)
        except Exception as e:
            logger.warning("Claude analysis failed (%s), falling back to Ollama", e)
            raw = _run_ollama(prompt, settings.ollama_base_url, settings.ollama_model)
    else:
        raw = _run_ollama(prompt, settings.ollama_base_url, settings.ollama_model)

    data = _parse_json(raw)

    # Ensure defaults for new banking fields
    data.setdefault("complaint_category", "none")
    data.setdefault("propensity_to_pay", 5.0)
    data.setdefault("non_payment_reason", "not_applicable")
    data.setdefault("what_agent_missed", [])
    data.setdefault("suggested_actions", [])

    # Ensure every utterance has an entry
    seq_set = {u["sequence"] for u in utterances}
    returned = {s["sequence"] for s in data.get("utterance_sentiments", [])}
    for seq in seq_set - returned:
        data.setdefault("utterance_sentiments", []).append({
            "sequence": seq, "sentiment": "neutral",
            "sentiment_score": 0.0, "is_flagged": False, "flag_reason": None,
        })

    return CallAnalysisResult(**data)
