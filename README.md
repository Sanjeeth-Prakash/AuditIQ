# AuditIQ

AI-powered call center QA platform. Upload a recording, get back a scored call report with compliance flags, agent coaching notes, and propensity-to-pay prediction — across any industry, fully local.

Built with Whisper (transcription) + Qwen 2.5 via Ollama (analysis + scoring) + FastAPI + SQLite. No cloud calls, no API keys required.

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

The single-prompt design matters: running analysis and scoring as one Ollama call cuts inference time ~40% vs two separate calls.

---

## Benchmark results

Tested against 12 synthetic debt-collection scenarios (wrong person, PTP made, dispute, hardship, fraud, etc.) plus real call recordings from public YouTube sources.

| Model | Prompt version | PTP accuracy | Avg QA score | Avg time/call |
|---|---|---|---|---|
| qwen2.5:14b | baseline — vague rule | 22% (2/9) | 64.9 | ~95s (CPU) |
| qwen2.5:14b | v2 — 11-rule table | 1/1 confirmed ✓ | 58.5 | ~95s (CPU) |
| qwen2.5:7b | GPU (RTX 3070) | pending | — | ~26s |

**Baseline failures**: wrong_person→7.0 (should be 1), great_agent→3.0 (should be 7–9), already_paid→4.5 (should be 1–2). All caused by a single vague line in the prompt. Fixed in v2 with an explicit 11-rule priority table — see [`PROMPTS.md`](PROMPTS.md).

**Real call results** (5 public YouTube recordings processed so far):

| Call | Duration | QA score | PTP | Category |
|---|---|---|---|---|
| Mock collection call #12 | 2m 58s | 61.4 | 7.0 | — |
| Mock collection call #24 | 2m 18s | 59.0 | 8.0 | — |
| Effective collections training | 9m 44s | 92.0 | 7.0 | dispute_amount |
| Interview Q&A | 14m 51s | 96.0 | 7.0 | — |
| Tamil/Hindi recovery call | 14m 46s | 96.0 | 7.0 | — |

---

## Setup

```bash
git clone <repo>
cd AI_QA_System
python -m venv venv
venv\Scripts\activate          # Windows
pip install -r requirements.txt

# Pull a model
ollama pull qwen2.5:7b          # ~4.5 GB VRAM, ~26s/call on RTX 3070
# or
ollama pull qwen2.5:14b         # 10 GB RAM, ~95s/call on CPU

cp .env.example .env
# set OLLAMA_MODEL, WHISPER_MODEL_SIZE

uvicorn backend.main:app --port 8000
# open http://localhost:8000
```

Whisper model sizes: `base` (fastest, lower accuracy) → `small` → `medium` (recommended) → `large-v3` (best, slow).

---

## Improving accuracy

The eval loop:

```bash
# 1. generate synthetic test calls
python scripts/generate_calls.py --count 12 --out data/synthetic

# 2. run them through the pipeline, record PTP vs expected
python scripts/batch_process.py --dir data/synthetic --eval

# 3. see which scenarios are failing and why
python scripts/eval_prompts.py --fix

# 4. edit the prompt
#    backend/services/combined.py  →  COMBINED_PROMPT

# 5. benchmark the new version
python scripts/benchmark_models.py --model qwen2.5:14b --note "prompt v3"
```

Results accumulate in `benchmarks/results.json` and are visualised at `/benchmarks.html`.

The prompt itself is documented in [`PROMPTS.md`](PROMPTS.md) — that file explains every scoring rule, why it exists, and how to change it without breaking other scenarios.

---

## Real call audio

The download script pulls public YouTube recordings:

```bash
pip install yt-dlp
python scripts/download_yt_calls.py --queries --count 10 --out data/real_calls
python scripts/batch_process.py --dir data/real_calls --audio
```

---

## Project layout

```
backend/
  main.py                 FastAPI app + /api/benchmarks endpoint
  config.py               settings from .env
  services/
    combined.py           single LLM call (analysis + scoring)
    transcription.py      faster-whisper wrapper
    pipeline.py           job orchestration + WebSocket progress
  routes/
    upload.py             /api/upload/audio  /api/upload/transcript
    calls.py              /api/calls  /api/stats
    ws.py                 WebSocket progress stream

frontend/
  index.html              main dashboard
  call.html               call detail + scorecard
  upload.html             upload page
  benchmarks.html         model comparison charts
  css/style.css           design tokens + components (light/dark)
  js/

scripts/
  generate_calls.py       synthetic transcript generator
  batch_process.py        bulk upload via API (audio or txt)
  benchmark_models.py     per-scenario accuracy runner
  eval_prompts.py         failure analysis + prompt suggestions
  download_yt_calls.py    real call audio via yt-dlp

benchmarks/
  results.json            benchmark history (append-only)

PROMPTS.md                prompt documentation + tuning guide
rubric.yaml               QA scoring rubric (edit to customise)
```

---

## Roadmap

- [ ] faster-whisper on GPU (currently CPU — 4× speedup available)
- [ ] qwen2.5:7b full benchmark on GPU
- [ ] fine-tune on collected real call data
- [ ] Cloudflare Tunnel for shareable demo URL
- [ ] PDF / Excel export

---

## License

MIT
