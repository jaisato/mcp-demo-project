from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class ConvertRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=200_000, description="Texto o Markdown para convertir")
    target_format: str = Field("html", pattern="^(markdown|md|html|pdf|docx|txt)$")
    title: str = Field("Documento generado por MCP", min_length=1, max_length=150)


class DocumentResponse(BaseModel):
    id: str
    filename: str
    title: str
    format: str
    size_bytes: int
    download_url: str
    created_at: datetime


class DocumentListItem(BaseModel):
    id: str
    filename: str
    title: str
    format: str
    size_bytes: int
    download_count: int
    created_at: datetime
