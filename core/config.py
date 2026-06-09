"""
Centralized environment-based configuration using Pydantic Settings v2.

Subsystems are grouped into nested settings classes so each module pulls in
only what it needs (the Odoo client doesn't depend on Phoenix config, etc.).

Usage:
    from core.config import get_settings

    settings = get_settings()
    print(settings.openai.model_reasoning)
    print(settings.odoo.url)
"""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


_COMMON = {
    "env_file": ".env",
    "env_file_encoding": "utf-8",
    "extra": "ignore",
    "case_sensitive": False,
}


class OpenAISettings(BaseSettings):
    """OpenAI SDK config. By default targets local Ollama."""

    model_config = SettingsConfigDict(**_COMMON, env_prefix="OPENAI_")

    api_key: str = "ollama"
    base_url: str = "http://localhost:11434/v1"
    model_reasoning: str = "qwen3.5:9b"
    model_cheap: str = "llama3.2:1b"
    embed_model: str = "nomic-embed-text:latest"
    temperature: float = Field(default=0.2, ge=0.0, le=2.0)


class OdooSettings(BaseSettings):
    model_config = SettingsConfigDict(**_COMMON, env_prefix="ODOO_")

    url: str = "http://localhost:8069"
    db: str = "inventory_demo"
    username: str = "admin"
    password: str = "admin"
    master_password: str = "admin"
    # Scoped, non-superuser account the AGENT uses for every read/write.
    # Created by the seed with Inventory + Purchase user groups only.
    agent_username: str = "agent@demo.local"
    agent_password: str = "agent"


class QdrantSettings(BaseSettings):
    model_config = SettingsConfigDict(**_COMMON, env_prefix="QDRANT_")

    url: str = "http://localhost:6333"
    collection: str = "inventory_policies"


class PhoenixSettings(BaseSettings):
    """
    Phoenix uses two env vars with different naming conventions:
      - PHOENIX_COLLECTOR_ENDPOINT (prefixed)
      - TRACING_ENABLED            (un-prefixed, since it's a global toggle)
    So we use explicit aliases instead of env_prefix.
    """

    model_config = SettingsConfigDict(**_COMMON, populate_by_name=True)

    collector_endpoint: str = Field(
        default="http://localhost:6006",
        alias="PHOENIX_COLLECTOR_ENDPOINT",
    )
    tracing_enabled: bool = Field(
        default=True,
        alias="TRACING_ENABLED",
    )


class PolicySettings(BaseSettings):
    model_config = SettingsConfigDict(**_COMMON, env_prefix="PO_")

    approval_threshold_mxn: float = 50_000.0
    max_units_per_line: int = 2000


class Settings:
    """Root settings — composes all subsystem settings."""

    def __init__(self) -> None:
        self.openai = OpenAISettings()
        self.odoo = OdooSettings()
        self.qdrant = QdrantSettings()
        self.phoenix = PhoenixSettings()
        self.policy = PolicySettings()


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Cached entry point — call this from anywhere."""
    return Settings()
