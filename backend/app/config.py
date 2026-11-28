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

    # LLM (optional)
    gemini_api_key: str = ""
    openrouter_api_key: str = ""

    # Map services
    nominatim_email: str = ""
    overpass_urls: str = "https://overpass-api.de/api/interpreter,https://overpass.kumi.systems/api/interpreter,https://overpass.private.coffee/api/interpreter"
    nominatim_url: str = "https://nominatim.openstreetmap.org"
    public_url: str = ""
    repo_url: str = ""
    osrm_url: str = "https://router.project-osrm.org"
    tile_url: str = "https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
    contact_email: str = ""

    # Feature flags
    demo_fixture: str = ""  # set to "1" to force fixture mode
    stt_provider: str = "auto"   # auto | server | browser
    tts_provider: str = "auto"   # auto | sherpa-mms | http | browser
    llm_provider: str = "auto"   # auto | gemini | openrouter
    preload_models: str = "1"    # "1" to bake models at build time

    # Model dirs (resolved at runtime)
    runtime_models_dir: str = "/app/data/models"
    baked_models_dir: str = "/opt/models"
    tts_cache_dir: str = "/app/data/tts_cache"

    # Security
    admin_token: str = ""
    trust_cf_headers: str = ""
    tunnel_token: str = ""

    # Database
    db_path: str = _default_db_path()

    # Driver link signing
    driver_link_secret: str = ""
    driver_link_ttl_hours: int = 6

    # TTS HTTP adapter
    tts_http_url: str = ""
    tts_http_key: str = ""

    # Mirror for model downloads
    model_mirror_url: str = ""

    @property
    def use_demo_fixture(self) -> bool:
        return self.demo_fixture.strip().lower() in ("1", "true", "yes")

    @property
    def has_llm(self) -> bool:
        return bool(self.gemini_api_key or self.openrouter_api_key)

    @property
    def effective_stt_provider(self) -> str:
        return self.stt_provider

    @property
    def effective_tts_provider(self) -> str:
        return self.tts_provider

    @property
    def is_lite_mode(self) -> bool:
        return (
            self.stt_provider == "browser"
            and self.tts_provider == "browser"
            and self.preload_models in ("0", "false", "no")
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
