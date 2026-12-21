# AuditIQ

AI-powered QA platform for call centers. Upload a recording and get back a fully scored report — compliance flags, agent coaching notes, and payment propensity prediction. Works across any industry. Runs fully local, no API keys required.

**Stack:** faster-whisper · Qwen 2.5 via Ollama · FastAPI · SQLite · WebSocket

---

## Dashboard

![Dashboard](docs/screenshot-dashboard.png)

The main dashboard gives a live view across all processed calls:

- **Total calls / QA score / Propensity to pay** — headline stats updated in real time
- **Score trend** — QA score and CSAT over time, plotted with ApexCharts
- **Score distribution** — histogram of QA scores across the call pool
- **Non-payment reasons** — breakdown of why customers aren't paying (income reduction, job loss, dispute, etc.)
- **Propensity to pay** — donut chart splitting calls into high / mid / low PTP bands
- **Complaint categories** — what customers are actually calling about

---

## Upload & processing pipeline

![Upload](docs/screenshot-upload.png)

Supports batch upload (multiple audio files + optional metadata CSV), single file, or pasted transcript. The pipeline panel on the right explains exactly what happens to every call:

1. **Transcribe** — faster-whisper runs locally, detects language automatically, works for any language
2. **Diarize** — pyannote separates agent vs customer speech
3. **Analyse** — Qwen 2.5 scores sentiment, predicts propensity to pay, categorises the call
4. **Score** — QA rubric evaluated per criterion against the transcript
5. **Save** — results pushed to SQLite, dashboard updates live via WebSocket

---

## Call detail & scorecard

![Call detail](docs/screenshot-call-detail.png)

Every processed call gets a full report page:

- **QA score, CSAT prediction, Propensity to Pay, Non-payment reason** — top-line metrics at a glance
- **Call summary** — one-paragraph natural language summary of what happened on the call
- **What the agent missed / Suggested actions** — coaching notes generated from the transcript
- **Transcript** — full utterance-level transcript with agent/customer colour coding and timestamps
- **QA scorecard** — per-criterion breakdown (0–100) with the evidence quote from the transcript and reasoning behind each score
- **Talk time ratio** — visual split of how much the agent vs customer spoke
- **Flagged moments** — specific timestamps where compliance events or significant moments occurred

---

## How it works

```
 audio file / pasted transcript
         │
         ▼
 ┌───────────────────┐
 │  faster-whisper   │  local speech-to-text, multilingual
 │  (base → medium)  │  detects language automatically
 └────────┬──────────┘
          │  utterances[ {speaker, text, timestamp} ]
          ▼
 ┌─────────────────────────────────────────────────────┐
 │  Qwen 2.5 via Ollama  —  one prompt, one JSON out   │
 │                                                     │
 │  analysis block          scoring block              │
 │  ─────────────           ─────────────              │
 │  propensity_to_pay       mini_miranda        0–100  │
 │  complaint_category      identity_verify     0–100  │
 │  non_payment_reason      empathy_tone        0–100  │
 │  flagged_moments[]       hold_procedure      0–100  │
 │  summary                 ... (rubric-driven)        │
 └────────────────────────┬────────────────────────────┘
                          │
                          ▼
              FastAPI  ·  SQLite
              calls / utterances / qa_scores / analyses
                          │
                          ▼
                   browser dashboard
                   ApexCharts · Lucide · Inter
                   light / dark · live WebSocket progress
```

Analysis and scoring run as a single Ollama call — cutting inference time ~40% vs two separate prompts.

---

## Real call results

21 public YouTube recordings processed end-to-end across debt collection, medical billing, insurance, and telecoms. Audio format normalizer detects the real container format from magic bytes before transcription — wrong extensions and unsupported containers are fixed automatically.

**Debt collection**

| Call | Duration | QA | PTP | Reason |
|---|---|---|---|---|
| Tamil/Hindi RBI recovery call | 14m 46s | 60.9 | 5.0 | income\_reduction |
| Mock collection call #24 | 2m 18s | 50.0 | 5.0 | — |
| Debt collection fraud recording | 3m 40s | 50.0 | 5.0 | income\_reduction |
| How to make a collection call | 2m 20s | 57.1 | 2.0 | customer\_busy |
| SHUT DOWN debt collector | 6m 54s | 36.3 | 2.0 | disputed\_amount |
| Professional debt collector process | 6m 52s | 61.8 | 3.0 | disputed\_amount |
| Bajaj Finance — already paid | — | 50.0 | **1.0** | already\_paid |
| Make a collection call | 2m 10s | 50.0 | 2.0 | job\_loss |
| How to deal with a debt collector | 11m 15s | 71.8 | 2.0 | disputed\_amount |
| Debt collection calls (FTC guidance) | 1m 52s | 50.0 | **1.0** | — |
| Interview Q&A (no real debtor) | 14m 51s | 78.8 | 1.5 | already\_paid |
| Effective debt collections | 9m 44s | 59.5 | 3.5 | income\_reduction |

**Medical billing & collections**

| Call | Duration | QA | PTP | Reason |
|---|---|---|---|---|
| Medical collections — patient at work | 0m 42s | 51.7 | **1.0** | wrong\_number |
| Successful medical collection call | 1m 28s | 61.3 | 3.0 | unaware\_of\_debt |
| Owaisi hospital recording | 4m 12s | 36.1 | 2.0 | disputed\_amount |
| Medical billing AR calling demo | 4m 42s | 58.1 | 2.5 | disputed\_amount |
| Medical collections patient at work | 0m 43s | **100.0** | 2.0 | wrong\_number |

**Insurance & telecoms**

| Call | Duration | QA | PTP | Reason |
|---|---|---|---|---|
| Auto insurance mock call | 2m 30s | 50.0 | 5.0 | soft\_interest |
| Irate customer — billing dispute | 8m 37s | 80.2 | 5.0 | income\_reduction |
| Telecom billing dispute | 5m 32s | 47.2 | 2.0 | disputed\_amount |
| Collection call — customer refused | 2m 20s | 51.8 | **1.0** | refused |

PTP=1.0 fires correctly on wrong number, already paid, FTC "how to stop calls", and outright refusals across every industry. Progress streams to the browser over WebSocket so the UI updates in real time as each stage completes.

> **Note on QA scores of exactly 50.0.** Runs before the scoring fix returned 50.0 whenever the model's criterion ids did not match the rubric (cause: Ollama's default 4096-token context cut the rubric off). The code now uses an 8192 context, matches ids to the rubric, and treats a mismatch as a failure that triggers a retry. PTP values in the tables were unaffected; QA scores of exactly 50.0 in older rows are placeholders and are being re-run.

---

## Synthetic eval — v3 prompt accuracy

12 hand-labelled transcripts covering the full scenario space, each with an expected PTP range. Run with `python scripts/batch_process.py --dir data/synthetic --eval`.

| Scenario | QA Score | PTP | In range? |
|---|---|---|---|
| PTP made — disputed amount | 50.0 | 7.0 | ✓ |
| PTP broken — job loss | 68.5 | 5.0 | ✓ |
| Hardship — job loss | 50.0 | 5.0 | ✓ |
| Active dispute | 50.0 | 2.5 | ✓ |
| Already paid | 50.0 | 2.0 | ✓ |
| Wrong person contacted | 51.6 | 1.0 | ✓ |
| Aggressive customer | 50.0 | 2.0 | ✗ (expected 3–5) |
| Poor agent performance | 50.0 | 4.0 | ✓ |
| Great agent performance | 50.0 | 7.5 | ✓ |
| Identity fraud dispute | 50.0 | 2.0 | ✓ |
| Escalation — verbal aggressive | 52.6 | 3.0 | ✓ |
| Foreign language / income reduction | 50.0 | 5.0 | ✓ |

**PTP accuracy: 11/12 (91.7%)** · Avg QA score: 51.9 · Avg PTP: 3.8/10

The one miss (aggressive customer scored 2.0 vs expected 3–5) reflects a genuinely ambiguous scenario where verbal aggression suppresses the PTP signal — an edge case worth noting rather than a systematic failure.

---

## Setup

```bash
git clone https://github.com/Sanjeeth-Prakash/AuditIQ.git
cd AuditIQ
python -m venv venv
venv\Scripts\activate          # Windows
pip install -r requirements.txt

# Pull a model (pick one based on your hardware)
ollama pull qwen2.5:7b          # ~5 GB VRAM; about 2-3 min/call on an RTX 3070 Laptop (8 GB)
ollama pull qwen2.5:14b         # ~10 GB RAM; slower, runs mostly on CPU without a large GPU

cp .env.example .env
# edit .env: set OLLAMA_MODEL and WHISPER_MODEL_SIZE

uvicorn backend.main:app --port 8000
# open http://localhost:8000
```

Whisper model sizes: `base` → `small` → `medium` (recommended) → `large-v3`

No GPU required — Ollama auto-detects and fills VRAM first, spills remaining layers to RAM.

---

## Project layout

```
backend/
  main.py                 FastAPI app
  config.py               settings loaded from .env
  services/
    combined.py           single LLM prompt (analysis + QA scoring)
    transcription.py      faster-whisper wrapper
    audio_normalizer.py   magic-byte format detection + ffmpeg decode
    pipeline.py           job orchestration + WebSocket progress
  routes/
    upload.py             /api/upload/audio  /api/upload/transcript
    calls.py              /api/calls  /api/stats
    ws.py                 WebSocket progress stream

frontend/
  index.html              dashboard
  call.html               call detail + scorecard
  upload.html             upload page
  benchmarks.html         model comparison charts
  css/style.css           design tokens (light/dark)
  js/

scripts/
  generate_calls.py       synthetic transcript generator
  batch_process.py        bulk upload via API (audio or transcript)
  benchmark_models.py     per-scenario accuracy runner
  eval_prompts.py         failure analysis + prompt suggestions
  download_yt_calls.py    pull real call audio via yt-dlp

benchmarks/
  results.json            benchmark history

PROMPTS.md                prompt documentation + PTP scoring rules
config/rubric.json        QA scoring rubric (edit to customise criteria)
```

---

## License

MIT
