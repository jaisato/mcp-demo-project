from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @model_validator(mode="before")
    @classmethod
    def _empty_env_uses_default(cls, values: Any) -> Any:
        """Una variable definida vacia en `.env` (p. ej. `GITHUB_TOKEN=` o `MARKDOWN_TIMEOUT_SECONDS=`)
        usa el valor por defecto de `Settings` en vez de fallar al validar tipos numericos."""
        if not isinstance(values, dict):
            return values
        fields = cls.model_fields
        return {k: v for k, v in values.items() if v != "" or k not in fields}

    APP_NAME: str = "RepoLens MCP Suite"
    APP_VERSION: str = "0.2.0"
    API_V1_PREFIX: str = "/api/v1"

    # Database
    DATABASE_URL: str = "postgresql+asyncpg://postgres:postgres@localhost:5434/mcp_demo"
    DATABASE_POOL_SIZE: int = 10
    DATABASE_MAX_OVERFLOW: int = 20

    # Storage
    APP_OUTPUT_DIR: Path = Path("data/outputs")

    # GitHub
    GITHUB_TOKEN: str | None = None
    GITHUB_API_BASE: str = "https://api.github.com"
    GITHUB_CACHE_TTL: int = 300  # seconds
    # Respuestas de GitHub guardadas como maximo (LRU); las mas antiguas salen primero.
    GITHUB_CACHE_MAX_ENTRIES: int = 512

    # MCP
    MCP_SERVER_CMD: str = "python -m app.mcp.server"
    # Tiempo maximo para que el subproceso MCP responda al initialize; sin el, un servidor
    # que no responde dejaba colgados todos los endpoints MCP.
    MCP_INIT_TIMEOUT_SECONDS: float = 30.0
    # Tiempo maximo de espera de la respuesta a cada peticion MCP (read_timeout_seconds de ClientSession).
    MCP_READ_TIMEOUT_SECONDS: float = 120.0

    # Documents
    # Plazo de la conversion Markdown -> HTML (HTML y PDF), que corre en un
    # subproceso: python-markdown es cuadratico con algunas entradas.
    MARKDOWN_TIMEOUT_SECONDS: float = 10.0
    # Subprocesos de conversion a la vez (los de Markdown y los que generan DOCX y PDF
    # comparten el tope); el resto espera turno hasta el mismo plazo.
    MARKDOWN_MAX_WORKERS: int = max(1, os.cpu_count() or 2)
    # Tope del HTML convertido (caracteres): diez veces el texto maximo. python-markdown repite entera cada
    # definicion (abreviaturas, enlaces por referencia) alli donde se usa.
    MARKDOWN_MAX_HTML_CHARS: int = 2_000_000
    # Plazo de la generacion de un DOCX o un PDF, que tambien corre en un subproceso:
    # python-docx y reportlab crecen mal con el numero de parrafos, vinetas o filas.
    DOCUMENT_TIMEOUT_SECONDS: float = 10.0

    # Observability
    LOG_LEVEL: str = "INFO"
    OTEL_SERVICE_NAME: str = "mcp-agent-demo-api"
    OTEL_EXPORTER_OTLP_ENDPOINT: str | None = None

    # CORS: origenes, separados por comas, a los que el navegador deja leer la API
    # (p. ej. "https://panel.example.com"). Vacio, que es el valor por defecto, no envia
    # cabeceras CORS: la API no tiene autenticacion y actua con el GITHUB_TOKEN del
    # servidor, asi que abrirla a cualquier origen era abrirla a cualquier web que visite
    # quien la ejecuta. Swagger (/docs) y las insignias en <img> no necesitan CORS.
    CORS_ALLOWED_ORIGINS: str = ""

    @property
    def cors_allowed_origins(self) -> list[str]:
        return [origin.strip() for origin in self.CORS_ALLOWED_ORIGINS.split(",") if origin.strip()]

    @property
    def output_dir(self) -> Path:
        self.APP_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        return self.APP_OUTPUT_DIR


settings = Settings()
