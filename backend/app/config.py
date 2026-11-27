"""
Pata Bolo – application configuration.
All keys are optional; missing keys show a chip in the UI, never crash.
"""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


def _default_db_path() -> str:
    docker_data = Path("/app/data")
    if docker_data.is_dir() or os.access("/app", os.W_OK):
        return "/app/data/patabolo.db"
    local_data = Path(__file__).resolve().parents[2] / "data"
    return str(local_data / "patabolo.db")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    gemini_api_key: str = ""
    openrouter_api_key: str = ""
    nominatim_email: str = "patabolo@example.com"
    demo_fixture: str = ""  # set to "1" to force fixture mode
    db_path: str = _default_db_path()

    @property
    def use_demo_fixture(self) -> bool:
        return self.demo_fixture.strip().lower() in ("1", "true", "yes")

    @property
    def has_llm(self) -> bool:
        return bool(self.gemini_api_key or self.openrouter_api_key)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
