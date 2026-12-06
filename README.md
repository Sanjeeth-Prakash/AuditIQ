# AuditIQ

AI-powered QA platform for call centers. Upload a recording, get back a scored report — compliance flags, agent coaching notes, and payment propensity prediction. Works across any industry. Runs fully local, no API keys required.

**Stack:** faster-whisper · Qwen 2.5 via Ollama · FastAPI · SQLite · WebSocket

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

## Setup

```bash
git clone https://github.com/Sanjeeth-Prakash/AuditIQ.git
cd AuditIQ
python -m venv venv
venv\Scripts\activate          # Windows
pip install -r requirements.txt

# Pull a model (pick one based on your hardware)
ollama pull qwen2.5:7b          # ~4.5 GB VRAM, ~26s/call on GPU
ollama pull qwen2.5:14b         # 10 GB RAM, ~95s/call on CPU

cp .env.example .env
# edit .env: set OLLAMA_MODEL and WHISPER_MODEL_SIZE

uvicorn backend.main:app --port 8000
# open http://localhost:8000
```

Whisper model sizes: `base` → `small` → `medium` (recommended) → `large-v3`

---

## Project layout

```
backend/
  main.py                 FastAPI app
  config.py               settings loaded from .env
  services/
    combined.py           single LLM prompt (analysis + QA scoring)
    transcription.py      faster-whisper wrapper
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
rubric.yaml               QA scoring rubric
```

---

## License

MIT
