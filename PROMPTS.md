# Prompt Documentation

The LLM prompt lives in `backend/services/combined.py` as `COMBINED_PROMPT`. It runs once per call and returns a single JSON block containing both the call analysis and the QA scores.

This file documents every scoring rule, the reasoning behind it, and how to change things without accidentally breaking other scenarios.

---

## Prompt structure

```
COMBINED_PROMPT
├── Role definition
├── Task: return ONE JSON block with two sections
├── analysis {}
│   ├── propensity_to_pay         (1–10 score)
│   ├── complaint_category
│   ├── non_payment_reason
│   ├── flagged_moments[]
│   └── summary
└── qa_scores {}
    └── per-criterion scores (0–100) + reasoning + evidence quote
```

The transcript is appended below the prompt, capped at `_MAX_UTTERANCES = 120` lines (~10–15 min of a typical call).

---

## Propensity to Pay (PTP) scoring

PTP is the most important field. It predicts how likely the customer is to pay, on a 1–10 scale.

### Current rules (v3 — 12-rule priority table)

Apply the **first matching rule** in order:

| Priority | Scenario | Score |
|---|---|---|
| 1 | Wrong person / wrong number contacted | **exactly 1** |
| 2 | Customer claims already paid, gives reference | 1–2 |
| 3 | Identity fraud / account opened fraudulently | 1–2 |
| 4 | Customer demands supervisor or regulatory complaint, hangs up with no payment | 2–3 |
| 5 | Customer disputes the amount owed and refuses any discussion of payment | 2–4 |
| 6 | Customer is verbally aggressive throughout, no payment commitment | 3–5 |
| 7 | Customer references a previous PTP but calls to cancel or reschedule with no new commitment | 3–5 |
| 8 | Customer acknowledges debt but cannot commit, genuine hardship, partial openness to plan | 5–7 |
| 9 | Customer asks for callback or more time, soft interest but no firm commitment | 4–6 |
| 10 | Customer makes a clear Promise To Pay with specific date and amount | 7–9 |
| 11 | Perfect call: textbook compliance, explicit PTP with date and amount confirmed by both sides | 8–9 |
| 12 | None of the above match | default 5 |

**Key clarification added in v3:** PTP scores the *customer's* likelihood to pay — not the agent's quality. A great agent on a call where the customer refuses still scores low. A poor agent where the customer commits still scores high.

### Why explicit rules matter

The baseline prompt had one vague line: *"propensity_to_pay: 7-9 if PTP made, 1-3 if customer refused, 4-6 if uncertain."* Accuracy on the 9-scenario eval set was **22%** (2/9 correct).

Main baseline failures:
- `wrong_person` → 7.0 (the agent did make contact, technically)
- `great_agent` → 3.0 (model scored agent performance, not customer payment likelihood)
- `already_paid` → 4.5 (uncertain, because there's no payment *during* the call)

**v2 fixes:** Added the priority table. `wrong_person` → 1.0 immediately.

**v3 fixes:**
- `aggressive` range adjusted from 2–4 → 3–5 to match expected scoring
- `ptp_broken` added as rule 7 (previously fired rule 10 incorrectly, scoring 6–7)
- Added explicit note that PTP measures customer payment intent, not agent quality — fixes `great_agent` scoring low

---

## QA scoring rubric

Criteria are defined in `config/rubric.json`. Each criterion has an `id`, `name`, `weight`, and description. The LLM scores 0–100 per criterion and must include a one-line `reasoning` and an `evidence` quote from the transcript.

Current criteria (from `config/rubric.json`, weights sum to 100):

- `greeting_identification` (8) — did the agent greet and identify themselves and the company?
- `customer_verification` (10) — did the agent verify the customer's identity before discussing the account?
- `call_purpose_disclosure` (7) — did the agent clearly state why they were calling?
- `payment_request` (20) — did the agent clearly ask for payment?
- `payment_arrangement` (15) — did the agent negotiate or offer a payment plan?
- `objection_handling` (12) — did the agent handle objections constructively?
- `regulatory_compliance` (12) — did the agent give required disclosures and avoid non-compliant language?
- `dispute_handling` (8) — did the agent handle disputes correctly?
- `tone_professionalism` (5) — did the agent stay professional and empathetic?
- `call_closing` (3) — did the agent summarise and close the call properly?

To add or change a criterion, edit `config/rubric.json`. The criteria text is injected into `COMBINED_PROMPT` automatically, and the returned `criterion_id`s must match the rubric ids exactly (the scorer rejects a response where fewer than half match).

---

## Running the eval loop

```bash
# Generate 12 synthetic scenarios (one per scenario type)
python scripts/generate_calls.py --count 12 --out data/synthetic

# Process them and compare PTP vs expected ranges
python scripts/batch_process.py --dir data/synthetic --eval

# See which scenarios fail and get suggested prompt edits
python scripts/eval_prompts.py --fix
```

`eval_prompts.py --fix` prints specific text to add to `COMBINED_PROMPT` for each failing scenario. Add it, re-run, check if the accuracy improves before committing.

---

## Benchmarking

```bash
python scripts/benchmark_models.py --model qwen2.5:7b --note "your note here"
python scripts/benchmark_models.py --compare   # compare all runs
```

Results append to `benchmarks/results.json`. The `/benchmarks.html` dashboard visualises all runs — PTP accuracy, QA score, and inference speed per model.

---

## Changing the model

Edit `.env`:

```
OLLAMA_MODEL=qwen2.5:7b
```

Restart the backend. The model is read at startup via `get_settings()`.

Models tested so far:
- `qwen2.5:14b` — best accuracy, 10 GB RAM, ~95s/call on CPU
- `qwen2.5:7b` — slightly lower accuracy, 4.5 GB VRAM, ~26s/call on GPU

The prompt was written and tested against Qwen 2.5. Other instruction-tuned models should work but may need prompt adjustments, especially around JSON output format.
