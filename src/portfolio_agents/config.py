"""Settings read from the environment and from the .env file."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
PORTFOLIO_DIR = PROJECT_ROOT / "data" / "portfolios"
UPLOAD_DIR = PORTFOLIO_DIR / "uploads"
OUTPUT_DIR = PROJECT_ROOT / "outputs"

DEFAULT_MODEL = "openai/gpt-oss-120b"


class ConfigError(RuntimeError):
    """A required key is missing or a setting is invalid."""


@dataclass(frozen=True)
class Settings:
    llm_provider: str  # "groq" or "mock"
    groq_api_key: str | None
    groq_model: str
    tavily_api_key: str | None
    max_iterations: int = 6
    max_searches: int = 6

    @property
    def mock(self) -> bool:
        return self.llm_provider == "mock"


def load_settings() -> Settings:
    load_dotenv(PROJECT_ROOT / ".env", override=False)
    provider = (os.getenv("LLM_PROVIDER") or "groq").strip().lower()
    if provider not in {"groq", "mock"}:
        raise ConfigError(f"LLM_PROVIDER must be 'groq' or 'mock', not '{provider}'.")
    settings = Settings(
        llm_provider=provider,
        groq_api_key=os.getenv("GROQ_API_KEY") or None,
        groq_model=os.getenv("GROQ_MODEL") or DEFAULT_MODEL,
        tavily_api_key=os.getenv("TAVILY_API_KEY") or None,
    )
    if not settings.mock:
        missing = [n for n, v in (("GROQ_API_KEY", settings.groq_api_key),
                                  ("TAVILY_API_KEY", settings.tavily_api_key)) if not v]
        if missing:
            raise ConfigError(
                f"Missing {', '.join(missing)}. Add it to .env, or set LLM_PROVIDER=mock."
            )
    return settings
