from __future__ import annotations

import os
import threading
from time import perf_counter

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from prometheus_client import Counter, Histogram, start_http_server

REQUESTS = Counter("mcp_demo_requests_total", "Total REST requests", ["endpoint"])
AGENT_RUNS = Counter("mcp_demo_agent_runs_total", "Total agent executions", ["intent"])
TOOL_LATENCY = Histogram("mcp_demo_tool_latency_seconds", "Tool execution latency", ["operation"])
AUDITS_TOTAL = Counter("mcp_demo_audits_total", "Total audits executed", ["status"])

_started = False


def setup_observability(app):
    global _started
    if _started:
        return
    _started = True

    resource = Resource.create({"service.name": os.getenv("OTEL_SERVICE_NAME", "mcp-agent-demo-api")})
    provider = TracerProvider(resource=resource)
    endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT")
    if endpoint:
        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint, insecure=True)))
    trace.set_tracer_provider(provider)

    FastAPIInstrumentor.instrument_app(app)
    HTTPXClientInstrumentor().instrument()

    # Prometheus exporter metrics endpoint on 9100
    threading.Thread(target=start_http_server, args=(9100,), daemon=True).start()


class timed_operation:
    def __init__(self, operation: str):
        self.operation = operation
        self.start = 0.0

    def __enter__(self):
        self.start = perf_counter()
        return self

    def __exit__(self, exc_type, exc, tb):
        TOOL_LATENCY.labels(self.operation).observe(perf_counter() - self.start)
