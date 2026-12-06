from pydantic_settings import BaseSettings, SettingsConfigDict
from functools import lru_cache
import os


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Claude API (optional cloud path)
    anthropic_api_key: str = ""
    claude_model: str = "claude-haiku-5-5"

    # Ollama (recommended — free, local)
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:14b"

    # Whisper (local ASR — always used)
    whisper_model_size: str = "medium"
    whisper_device: str = "auto"   # cpu | cuda | auto

    # Pyannote speaker diarization (optional)
    hf_token: str = ""

    # App
    database_url: str = "sqlite:///./qa_system.db"
    upload_dir: str = "uploads"
    max_upload_size_mb: int = 500

    @property
    def use_claude(self) -> bool:
        return bool(self.anthropic_api_key)

    @property
    def use_diarization(self) -> bool:
        return bool(self.hf_token)

    @property
    def upload_path(self) -> str:
        path = os.path.abspath(self.upload_dir)
        os.makedirs(path, exist_ok=True)
        return path

    @property
    def rubric_path(self) -> str:
        return os.path.join(os.path.dirname(os.path.dirname(__file__)), "config", "rubric.json")

    @property
    def llm_backend(self) -> str:
        return "claude" if self.use_claude else "ollama"

    @property
    def resolved_whisper_device(self) -> str:
        if self.whisper_device != "auto":
            return self.whisper_device
        try:
            import torch
            return "cuda" if torch.cuda.is_available() else "cpu"
        except ImportError:
            return "cpu"


@lru_cache
def get_settings() -> Settings:
    return Settings()
