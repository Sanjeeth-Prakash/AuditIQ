import pathlib
import logging
import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from .config import get_settings
from .database import init_db
from .routes import calls, export, upload, ws

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

settings = get_settings()

app = FastAPI(
    title="AI Call QA System — Banking Edition",
    version="2.0.0",
    docs_url="/api/docs",
    redoc_url="/api/redoc",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Routers
app.include_router(upload.router)
app.include_router(calls.router)
app.include_router(export.router)
app.include_router(ws.router)


@app.on_event("startup")
def startup():
    init_db()
    os.makedirs(settings.upload_path, exist_ok=True)
    logging.getLogger(__name__).info(
        "AI QA System (Banking Edition) started. Claude: %s | Diarization: %s | Whisper: %s",
        "enabled" if settings.use_claude else "disabled (Ollama fallback)",
        "enabled" if settings.use_diarization else "disabled",
        settings.whisper_model_size,
    )



from fastapi.responses import JSONResponse

@app.get("/api/benchmarks")
def get_benchmarks():
    """Serve benchmarks/results.json for the benchmark dashboard."""
    import json
    p = pathlib.Path(__file__).parent.parent / "benchmarks" / "results.json"
    if not p.exists():
        return JSONResponse({"runs": []})
    return JSONResponse(json.loads(p.read_text(encoding="utf-8")))

# Serve frontend — must be last so API routes take precedence
frontend_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "frontend")
if os.path.isdir(frontend_dir):
    app.mount("/", StaticFiles(directory=frontend_dir, html=True), name="static")
