"""Módulo de compatibilidad retroactiva para observabilidad."""

from __future__ import annotations

from app.core.observability import (
    AGENT_RUNS,
    AUDITS_TOTAL,
    REQUESTS,
    TOOL_LATENCY,
    setup_observability,
    timed_operation,
)

__all__ = [
    "AGENT_RUNS",
    "AUDITS_TOTAL",
    "REQUESTS",
    "TOOL_LATENCY",
    "setup_observability",
    "timed_operation",
]

