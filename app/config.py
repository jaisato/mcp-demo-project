from __future__ import annotations

import os
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "RepoLens MCP Suite"
    APP_VERSION: str = "0.2.0"
    API_V1_PREFIX: str = "/api/v1"

    # Database
    DATABASE_URL: str = os.getenv(
        "DATABASE_URL",
        "postgresql+asyncpg://postgres:postgres@localhost:5434/mcp_demo",
    )
    DATABASE_POOL_SIZE: int = 10
    DATABASE_MAX_OVERFLOW: int = 20

    # Storage
    APP_OUTPUT_DIR: Path = Path(os.getenv("APP_OUTPUT_DIR", "data/outputs"))

    # GitHub
    GITHUB_TOKEN: str | None = None
    GITHUB_API_BASE: str = "https://api.github.com"
    GITHUB_CACHE_TTL: int = 300  # seconds
    # Respuestas de GitHub guardadas como maximo (LRU); las mas antiguas salen primero.
    GITHUB_CACHE_MAX_ENTRIES: int = 512

    # MCP
    MCP_SERVER_CMD: str = os.getenv("MCP_SERVER_CMD", "python -m app.mcp.server")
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

    @property
    def output_dir(self) -> Path:
        self.APP_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        return self.APP_OUTPUT_DIR


settings = Settings()
